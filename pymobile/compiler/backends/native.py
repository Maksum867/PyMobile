"""Native APK backend — produces a real, installable, signed APK.

Pipeline of this backend:

1. compile the JNI bridge with the NDK          → ``libpymobile.so``
2. compile the launcher activity with ``javac`` → ``.class`` files
3. convert them with ``d8``                     → ``classes.dex``
4. compile resources with ``aapt2``             → ``resources.arsc`` + manifest
5. assemble assets (CPython stdlib + user code) → ``assets/``
6. align with ``zipalign`` and sign with ``apksigner``

Every external command goes through :func:`_run`, which turns a non-zero exit
code into a :class:`~pymobile.errors.PyMobileError` carrying the tool's own
error output — the user sees what ``aapt2`` said, not a Python traceback.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import struct
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from ...core.config import ProjectConfig
from ...errors import PyMobileError, ResourceError
from ...log import get_logger
from ...resources import resource_path
from ..icon import IconSet, round_icon_xml, write_adaptive_icon
from ..manifest import build_manifest, network_security_config
from ..packager import FIXED_TIMESTAMP
from ..toolchain import Toolchain

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..native_plugins import PreparedPlugins
    from ..wheels import PreparedWheels

__all__ = [
    "NativeBackend",
    "NativeBuildResult",
    "elf_load_alignments",
    "elf_load_alignments_bytes",
    "framework_asset_files",
    "ANDROID_16KB_PAGE_ALIGN",
]

_log = get_logger("compiler.native")

#: Android 15+ devices may run with 16 KB memory pages (and Google Play
#: requires 16 KB support from 2025). A native library whose ``PT_LOAD``
#: segments are only 4 KB aligned cannot be mapped there, whatever
#: ``zipalign`` says: ZIP alignment and ELF alignment are checked separately.
ANDROID_16KB_PAGE_ALIGN = 0x4000

#: Default keystore used for debug builds.
DEBUG_KEYSTORE_NAME = "pymobile-debug.jks"
DEBUG_KEY_ALIAS = "pymobile"
DEBUG_PASSWORD = "android"

#: Environment variables read for release-signing passwords, so they never
#: have to appear on the command line (shell history, ``ps``).
KS_PASS_ENV = "PYMOBILE_KS_PASS"
KEY_PASS_ENV = "PYMOBILE_KEY_PASS"
#: Directory for per-app debug keystores (default ``~/.pymobile/keystores``).
KEYSTORE_DIR_ENV = "PYMOBILE_KEYSTORE_DIR"

#: Framework files that only the desktop tooling uses. They used to be copied
#: into every APK: the build system, the CLI, the Java/JNI sources and prebuilt
#: artefacts (already packaged separately) and the Tk/browser previews.
_DESKTOP_ONLY_FRAMEWORK = (
    "compiler/",
    "resources/",
    "tests/",
    "cli.py",
    "cli_parser.py",
    "cli_preview.py",
    "cli_device.py",
    "cli_wheels.py",
    "cli_plugins.py",
    "cli_registry.py",
    "core/ui/mockup.py",
    "core/ui/_mockup_colors.py",
    "core/ui/_mockup_fonts.py",
    "core/ui/_mockup_paint.py",
    "core/ui/_mockup_layout.py",
    "core/ui/_mockup_widgets.py",
    "core/ui/_mockup_chrome.py",
    "core/ui/_mockup_context.py",
    "__main__.py",
    "core/watcher.py",
    "core/ui/gui.py",
    "core/ui/_gui_build.py",
    "core/ui/_gui_helpers.py",
    "core/ui/_gui_paint.py",
    "core/ui/_gui_surface.py",
    "core/ui/web/",
    "core/ui/preview.py",
    "core/ui/extras_preview.py",
)


def framework_asset_files() -> list[Path]:
    """Every framework file that is packaged into an APK, sorted.

    Shared by the asset collector and by the build fingerprint: a framework
    change (a renderer fix in ``pymobile/core``) must invalidate a cached APK
    exactly like an application change does, or ``build`` keeps answering
    "up to date" with the old code inside.
    """
    package_root = Path(__file__).resolve().parent.parent.parent
    files: list[Path] = []
    for path in package_root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(package_root)
        parts = relative.parts
        if any(part in ("__pycache__", "tests") for part in parts):
            continue
        if path.suffix in (".pyc", ".pyo"):
            continue
        posix = relative.as_posix()
        if any(
            posix.startswith(item) if item.endswith("/") else posix == item
            for item in _DESKTOP_ONLY_FRAMEWORK
        ):
            continue
        files.append(path)
    return sorted(files)


def elf_load_alignments_bytes(data: bytes) -> tuple[int, ...]:
    """``p_align`` of every ``PT_LOAD`` segment of an in-memory ELF binary."""
    if len(data) < 64 or data[:4] != b"\x7fELF":
        return ()
    if data[5] != 1:  # big-endian: no Android ABI uses it
        return ()
    is64 = data[4] == 2
    if is64:
        e_phoff = struct.unpack_from("<Q", data, 32)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", data, 54)
    else:
        e_phoff = struct.unpack_from("<I", data, 28)[0]
        e_phentsize, e_phnum = struct.unpack_from("<HH", data, 42)
    alignments: list[int] = []
    for index in range(e_phnum):
        start = e_phoff + index * e_phentsize
        header = data[start : start + e_phentsize]
        if len(header) < e_phentsize:
            break
        if struct.unpack_from("<I", header, 0)[0] != 1:  # PT_LOAD
            continue
        alignments.append(struct.unpack_from("<Q" if is64 else "<I", header, 48 if is64 else 28)[0])
    return tuple(alignments)


def elf_load_alignments(path: Path) -> tuple[int, ...]:
    """``p_align`` of every ``PT_LOAD`` segment of an ELF file.

    The 16 KB page-size requirement is about the ELF *program headers*, and it
    was verified on the shipped bridge: both prebuilt libraries now have
    ``p_align = 0x4000`` (16 KB), matching the official CPython runtime
    libraries they link against. Reading the headers here keeps that a build
    gate rather than a FAQ entry — an APK that ships a 4 KB-aligned bridge
    installs and then cannot start on a 16 KB-page device.
    """
    try:
        data = path.read_bytes()
    except OSError:
        return ()
    return elf_load_alignments_bytes(data)


def debug_keystore_path(package: str) -> Path:
    """Where the debug key for ``package`` lives: outside the build directory.

    Android only installs an update signed with the same key. The key used to
    be created in ``build/``, so ``pymobile clean`` / ``build --clean`` (or a
    fresh CI checkout) produced a new one and the next APK could not be
    installed over the previous build without uninstalling it — and losing
    the app's data.
    """
    base = os.environ.get(KEYSTORE_DIR_ENV)
    folder = Path(base).expanduser() if base else Path.home() / ".pymobile" / "keystores"
    return folder / f"{package}-debug.jks"


#: Parts of the standard library that are never needed on a phone.
#:
#: ``config-*`` is matched by prefix rather than by name: the directory is
#: really ``config-3.14-aarch64-linux-android``, so the old exact match never
#: fired and 262 KB of build headers shipped in every APK.
STDLIB_EXCLUDES = (
    "test",
    "tests",
    "idlelib",
    "tkinter",
    "turtledemo",
    "lib2to3",
    "ensurepip",
    "distutils",
    "__pycache__",
    "site-packages",
)

#: Prefixes of stdlib directories that are never needed on a phone.
STDLIB_EXCLUDE_PREFIXES = ("config-",)

#: Dropped by ``--minimal-stdlib``: development and desktop-only machinery
#: that an application is very unlikely to import on a phone. Roughly 1.7 MB.
MINIMAL_STDLIB_EXCLUDES = (
    "pydoc_data",
    "unittest",
    "_pyrepl",
    "xmlrpc",
    "wsgiref",
    "curses",
    "venv",
    "turtle.py",
    "doctest.py",
    "pdb.py",
    "profile.py",
    "cProfile.py",
    "pstats.py",
    "pydoc.py",
    "this.py",
    "antigravity.py",
    # An app on a phone has no terminal, no GUI toolkit and no use for the
    # developer tooling around tkinter/idlelib. Shipping them was most of what
    # made a minimal build only 0.5 MB smaller than a full one.
    "tkinter",
    "idlelib",
    "turtledemo",
    "ensurepip",
    "lib2to3",
    "asyncio",
    "concurrent",
    "multiprocessing",
    "cgi.py",
    "pipes.py",
    "smtplib.py",
    "ftplib.py",
    "telnetlib.py",
    "imaplib.py",
    "poplib.py",
    "nntplib.py",
    "distutils",
)

#: Dropped by ``--no-ssl`` alongside the OpenSSL shared libraries.
SSL_STDLIB_EXCLUDES = ("ssl.py",)

#: Extension modules dropped by ``--no-ssl``.
SSL_DYNLOAD_PREFIXES = ("_ssl.", "_hashlib.")


@dataclass(slots=True)
class NativeBuildResult:
    """Outcome of a native build."""

    apk: Path
    size: int
    signed: bool
    abis: tuple[str, ...]

    @property
    def size_mb(self) -> float:
        """Artifact size in megabytes."""
        return self.size / (1024 * 1024)


#: One javac diagnostic: ``ViewBuilder.java:37: error: ';' expected``.
_JAVAC_DIAGNOSTIC = re.compile(
    r"^(?P<file>(?:[A-Za-z]:)?[^:\n]+?\.java):(?P<line>\d+):\s+"
    r"(?P<kind>error|warning|note):\s+(?P<text>.+)$",
    re.MULTILINE,
)

#: javac problems with a known, common cause; the hint names it.
_JAVAC_ADVICE: tuple[tuple[str, str], ...] = (
    (
        "is public, should be declared in a file named",
        "rename the file to match the public class name (Java requires it)",
    ),
    (
        "package org.pymobile.app",
        "keep the package line identical to the rest of the launcher — a "
        "project renderer lives in org.pymobile.app.widgets",
    ),
    (
        "cannot find symbol",
        "check imports and the spelling of the identifier; a widget renderer "
        "must implement WidgetRenderer (see `pymobile widget add`)",
    ),
    (
        "package android",
        "the class is missing from the android.jar of this build-tools "
        "version — check the API level, or avoid the newer API",
    ),
    (
        "unreported exception",
        "handle or declare the checked exception; renderer methods run on the "
        "UI thread and cannot throw",
    ),
)


def format_javac_failure(
    detail: str, *, overlay: bool, root: Path | None = None
) -> tuple[str, str]:
    """Turn javac's error output into a framework-style ``message`` + ``hint``.

    The raw compiler text used to be pasted into ``hint`` verbatim: the useful
    part was buried under the command line, absolute work-directory paths and
    javac's own "1 error" trailer. Here the diagnostics are kept, stripped to
    ``File.java:line: error: text`` (paths relative to the project's ``java/``
    directory when the overlay is what failed), and the most common causes are
    named explicitly.
    """

    def relative(name: str) -> str:
        """Drop the scratch-directory prefix; a build path is noise to a user."""
        if root is None:
            return name
        try:
            return Path(name).relative_to(root).as_posix()
        except (OSError, ValueError):
            return name

    diagnostics = [
        f"{relative(match.group('file'))}:{match.group('line')}: "
        f"{match.group('kind')}: {match.group('text').strip()}"
        for match in _JAVAC_DIAGNOSTIC.finditer(detail)
    ]
    errors = [line for line in diagnostics if ": error:" in line]
    count = len(errors)
    summary = (
        f"javac reported {count} error{'s' if count != 1 else ''}" if count else "javac failed"
    )
    shown = (errors or diagnostics)[:6]
    more = ""
    remaining = count - len(shown) if count else 0
    if remaining > 0:
        more = f"\n  … and {remaining} more error{'s' if remaining != 1 else ''}"
    elif not shown:
        # No parseable diagnostic (a crashed compiler, a missing file): show
        # the tail of whatever it printed, without the command line.
        tail = [line.rstrip() for line in detail.splitlines() if line.strip()][-6:]
        shown = tail
    body = "\n".join(f"  {line}" for line in shown)
    where = (
        "the project's java/ directory"
        if overlay
        else "the bundled launcher sources (javac output above)"
    )
    advice = ""
    lowered = detail.lower()
    for needle, sentence in _JAVAC_ADVICE:
        if needle.lower() in lowered:
            advice = f"\nMost likely: {sentence}."
            break
    hint = (
        f"javac says:\n{body}{more}\n\n"
        f"The file paths are relative to {where}. Fix the source and rebuild.{advice}"
    )
    return summary, hint


def _run(
    command: list[str | Path],
    *,
    cwd: Path | None = None,
    step: str = "",
    java_home: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> str:
    """Run an external tool, converting failures into framework errors.

    ``apksigner`` and ``d8`` are shell wrappers that need a JDK on PATH, so the
    discovered ``java_home`` is injected rather than relying on the caller's
    environment being set up correctly.
    """
    text_command = [str(part) for part in command]
    _log.debug("$ %s", " ".join(text_command))
    environment = dict(os.environ)
    if extra_env:
        environment.update(extra_env)
    if java_home is not None:
        environment["JAVA_HOME"] = str(java_home)
        environment["PATH"] = f"{java_home / 'bin'}{os.pathsep}{environment.get('PATH', '')}"
    completed = subprocess.run(
        text_command,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
        env=environment,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise PyMobileError(
            f"{step or text_command[0]} failed (exit {completed.returncode})",
            hint=detail[:800] or "The tool produced no output.",
        )
    return completed.stdout


class NativeBackend:
    """Builds a real APK from a project configuration."""

    def __init__(
        self,
        config: ProjectConfig,
        toolchain: Toolchain,
        python_runtime: Path,
        *,
        keystore: Path | None = None,
        keystore_password: str | None = None,
        key_alias: str | None = None,
        key_password: str | None = None,
        abi: str = "arm64-v8a",
        debuggable: bool = False,
    ) -> None:
        self.config = config
        self.toolchain = toolchain
        self.python_runtime = python_runtime
        #: ``android:debuggable="true"`` — ``build --native --debug`` only.
        self.debuggable = debuggable
        self.app_name = _literal_app_name(config.entrypoint_path) or config.name
        #: True when the caller supplied a keystore path (release signing).
        self._release_keystore = keystore is not None
        # Passwords may come from the environment instead of the command line.
        if keystore_password is None:
            keystore_password = os.environ.get(KS_PASS_ENV) or None
        if key_password is None:
            key_password = os.environ.get(KEY_PASS_ENV) or None
        #: True when a password was given; never silently reuse the debug one.
        self._keystore_password_given = keystore_password is not None
        self.keystore = keystore
        self.keystore_password = keystore_password or DEBUG_PASSWORD
        self.key_alias = key_alias or DEBUG_KEY_ALIAS
        self.key_password = key_password or keystore_password or DEBUG_PASSWORD
        #: The target ABI (e.g. "arm64-v8a" or "x86_64").
        self.abi = abi
        #: Non-fatal problems worth surfacing to the user.
        self.warnings: list[str] = []
        #: True when the packaged launcher dex is used.
        self._prebuilt_dex = False
        #: Whether that dex reads assets/pymobile.properties (see
        #: :meth:`_use_prebuilt_dex`). An ancient launcher calls "main.py"
        #: unconditionally, so it needs a generated bootstrap.
        self._prebuilt_dex_reads_metadata = True
        #: Assets that are generated rather than copied from a file:
        #: ``assets/pymobile.properties`` and the entry-point bootstrap.
        self._extra_assets: dict[str, bytes] = {}
        #: Assets written by the last :meth:`collect_assets` call (read by the
        #: ``--bundle`` stage).
        self.last_assets: dict[str, Path] = {}
        #: Entry point as declared in pymobile.toml, and how it was packaged.
        self._entrypoint = "main.py"
        self._entrypoint_type = "py"
        #: Build fingerprint, recorded in the APK so the launcher re-extracts
        #: its payload when the content changes (see ``set_payload_digest``).
        self._payload_digest = ""
        self._prepared_wheels: PreparedWheels | None = None
        self._prepared_plugins: PreparedPlugins | None = None

    def set_prepared_wheels(self, prepared: PreparedWheels) -> None:
        """Attach prepared native/universal wheels to be packaged into this APK."""
        self._prepared_wheels = prepared

    def set_prepared_plugins(self, prepared: PreparedPlugins) -> None:
        """Attach prepared native plugins (JARs, Java, .so, manifest, assets)."""
        self._prepared_plugins = prepared

    # -- 0. entry point ----------------------------------------------------
    @property
    def entrypoint_name(self) -> str:
        """The entry point recorded for the launcher (see ``set_entrypoint``)."""
        return self._entrypoint

    @property
    def entrypoint_type(self) -> str:
        """``py`` or ``pyc``: how the entry point was packaged."""
        return self._entrypoint_type

    @property
    def payload_digest(self) -> str:
        """The payload digest the launcher compares to decide re-extraction."""
        return self._payload_digest

    def set_payload_digest(self, digest: str) -> None:
        """Record the build fingerprint the launcher uses as an install stamp.

        ``PythonRuntime`` extracts its Python payload once per versionCode.
        ``edit → build → adb install -r`` keeps versionCode at 1, so the APK
        was replaced and the old application files stayed on disk behind a
        successful reinstall. The digest makes the stamp change
        whenever the packaged content does.
        """
        self._payload_digest = digest[:32]

    def set_entrypoint(self, name: str, entrypoint_type: str = "py") -> None:
        """Record what the launcher must run, and in which form it was packaged.

        ``assets/pymobile.properties`` describes it to the launcher; the
        metadata used to exist only in structural builds, so a native APK with
        ``entrypoint = "startup.py"`` shipped the file and then ran
        ``main.py`` — which was not in the archive at all.
        """
        self._entrypoint = name
        self._entrypoint_type = entrypoint_type

    def _asset_metadata(self) -> bytes:
        """The ``pymobile.properties`` payload written into the APK."""
        return (
            f"name={self.app_name}\n"
            f"package={self.config.package}\n"
            f"version={self.config.version}\n"
            f"entrypoint={self._entrypoint}\n"
            f"entrypoint_type={self._entrypoint_type}\n"
            f"payload={self._payload_digest}\n"
            f"optimize={int(self.config.optimize)}\n"
        ).encode()

    #: Bootstrap written to ``assets/app/main.py`` when the launcher packaged
    #: in this APK can only run ``main.py`` (the prebuilt dex), while the
    #: project uses a custom entry point or ships bytecode only.
    _LAUNCHER_SHIM = """# Generated by PyMobile for the packaged launcher, which runs main.py.
# Declared entry point: %(entry)s (%(kind)s).
import os
import runpy
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ENTRY = os.path.join(_HERE, %(entry_literal)s)

if os.path.exists(_ENTRY):
    runpy.run_path(_ENTRY, run_name="__main__")
else:
    # optimize = true ships bytecode only.
    import importlib.machinery
    import importlib.util

    _loader = importlib.machinery.SourcelessFileLoader("__main__", _ENTRY + "c")
    _spec = importlib.util.spec_from_loader("__main__", _loader)
    _module = importlib.util.module_from_spec(_spec)
    sys.modules["__main__"] = _module
    _loader.exec_module(_module)
"""

    # -- 1. native library -------------------------------------------------
    def compile_jni(self, workdir: Path) -> Path:
        """Provide ``libpymobile.so``, compiling it only when an NDK is present.

        The bridge contains no project-specific data, so the binary is
        byte-identical for every application. A prebuilt copy ships with the
        package, which lets users skip the 2 GB NDK download entirely.

        Set ``PYMOBILE_BUILD_JNI=1`` to compile it from source with the NDK.
        """
        output_dir = workdir / "lib" / self.abi
        output_dir.mkdir(parents=True, exist_ok=True)
        libdir = self.python_runtime / "lib"

        want_source_build = os.environ.get("PYMOBILE_BUILD_JNI") == "1"
        if not want_source_build or self.toolchain.clang_for(self.abi) is None:
            self._use_prebuilt_bridge(output_dir, libdir)
            self._check_page_alignment(output_dir / "libpymobile.so")
            return output_dir

        try:
            result = self._compile_jni_with_ndk(workdir, output_dir, libdir)
        except PyMobileError as error:
            self.warnings.append(f"falling back to the prebuilt JNI bridge: {error}")
            _log.warning("NDK build failed, using the prebuilt bridge: %s", error)
            self._use_prebuilt_bridge(output_dir, libdir)
            self._check_page_alignment(output_dir / "libpymobile.so")
            return output_dir
        self._check_page_alignment(result / "libpymobile.so")
        return result

    def _check_page_alignment(self, library: Path) -> None:
        """Report a ``libpymobile.so`` that is not ready for 16 KB pages.

        The shipped bridges are linked with 16 KB load segments, so this is a
        gate rather than a routine complaint: it fires for a bridge built by an
        older release, for a source build made with a pre-r27 NDK, or for a
        user-supplied binary. Such an APK installs but the library will not map
        on a device configured with 16 KB memory pages, so the build says so
        instead of shipping an artifact that dies at startup. Fix: rebuild with
        ``PYMOBILE_BUILD_JNI=1`` and a current NDK.
        """
        alignments = elf_load_alignments(library)
        if not alignments:
            return
        smallest = min(alignments)
        if smallest >= ANDROID_16KB_PAGE_ALIGN:
            _log.debug("%s is 16 KB page aligned (%#x)", library.name, smallest)
            return
        message = (
            f"{library.name} ({self.abi}) has ELF load segments aligned to "
            f"{smallest:#x}, not 0x4000: on Android devices with 16 KB memory "
            "pages the library cannot be mapped. Rebuild the bridge from source "
            "with a current NDK (PYMOBILE_BUILD_JNI=1; `pymobile setup-sdk "
            "--with-ndk`) to get a 16 KB-ready APK — zipalign alone does not "
            "change ELF program headers."
        )
        if message not in self.warnings:
            self.warnings.append(message)
        _log.warning("%s", message)

    def _use_prebuilt_bridge(self, output_dir: Path, libdir: Path) -> None:
        """Copy the packaged ``libpymobile.so`` and the interpreter libraries."""
        prebuilt = resource_path("android", "prebuilt", self.abi, "libpymobile.so")
        shutil.copy2(prebuilt, output_dir / "libpymobile.so")
        _log.debug("using the prebuilt JNI bridge")
        self._copy_runtime_libraries(libdir, output_dir)

    def _copy_runtime_libraries(self, libdir: Path, output_dir: Path) -> None:
        """Ship the interpreter and its shared dependencies next to the bridge.

        The official runtime carries each support library twice — libcrypto.so
        and libcrypto_python.so are byte-identical, and so are the ssl and
        sqlite3 pairs. Only the ``_python`` copies are named in the extension
        modules' DT_NEEDED entries, so the plain ones are dead weight: about
        5 MB of a 21 MB APK. They are skipped unless something actually links
        against them.

        With ``--no-ssl`` the TLS libraries are left out altogether, which
        saves a further ~4 MB for an app that makes no HTTPS requests.
        """
        wanted = ["libpython3.14", "libsqlite3"]
        if not self.config.no_ssl:
            wanted += ["libssl", "libcrypto"]

        for library in sorted(libdir.glob("*.so")):
            name = library.name
            if not name.startswith(tuple(wanted)):
                continue
            # Prefer the _python variant; drop the duplicate when both exist.
            if not name.startswith("libpython3.14"):
                stem = name[: -len(".so")]
                if not stem.endswith("_python") and (libdir / f"{stem}_python.so").exists():
                    _log.debug("skipping duplicate runtime library %s", name)
                    continue
            shutil.copy2(library, output_dir / name)

    def _compile_jni_with_ndk(self, workdir: Path, output_dir: Path, libdir: Path) -> Path:
        """Build the JNI bridge from source with the NDK."""
        clang = self.toolchain.clang_for(self.abi)
        assert clang is not None  # checked by the caller

        source = resource_path("android", "jni", "pymobile_jni.c")
        include = self.python_runtime / "include" / "python3.14"
        output = output_dir / "libpymobile.so"

        _run(
            [
                clang,
                "-shared",
                "-fPIC",
                "-O2",
                # 16 KB page support: link the load segments on 16 KB
                # boundaries so the library can be mapped on devices that run
                # with 16 KB memory pages (NDK r27+ defaults to this, older
                # toolchains do not).
                "-Wl,-z,max-page-size=16384",
                "-Wl,-z,common-page-size=16384",
                f"-I{include}",
                str(source),
                f"-L{libdir}",
                "-lpython3.14",
                "-llog",
                "-o",
                output,
            ],
            step="clang (JNI bridge)",
        )
        self._copy_runtime_libraries(libdir, output_dir)
        return output_dir

    # -- 2/3. java → dex ---------------------------------------------------
    def compile_java(self, workdir: Path) -> Path:
        """Provide ``classes.dex``; compile project-local Java overlays automatically.

        Rebuild the framework Java sources by default so the APK includes the
        runtime in this installed package. Any ``*.java`` in the project's
        top-level ``java/`` overlay joins that build automatically. Set
        ``PYMOBILE_BUILD_JAVA=0`` to explicitly use the architecture-neutral
        prebuilt dex instead. A broken project overlay is always a hard error:
        silently falling back would produce an APK without its renderer.
        """
        project_java = self.config.root / "java"
        overlay_sources = sorted(project_java.rglob("*.java")) if project_java.is_dir() else []
        plugin_java = bool(
            self._prepared_plugins
            and (self._prepared_plugins.java_files or self._prepared_plugins.jars)
        )
        project_overlay = bool(overlay_sources) or plugin_java
        use_prebuilt = os.environ.get("PYMOBILE_BUILD_JAVA") == "0" and not project_overlay
        if use_prebuilt:
            return self._use_prebuilt_dex(workdir)
        if project_overlay and (
            not self.toolchain.javac.exists() or not self.toolchain.d8.exists()
        ):
            raise PyMobileError(
                "project-local Java renderers need javac and d8",
                hint=(
                    "Run `pymobile setup-sdk` (no NDK is needed), or set ANDROID_HOME "
                    "to an SDK with build-tools and a JDK. The Java source lives in "
                    "your project's java/ directory."
                ),
            )
        if not self.toolchain.javac.exists() or not self.toolchain.d8.exists():
            if project_overlay:
                raise PyMobileError(
                    "project-local Java renderers need javac and d8",
                    hint="Run `pymobile setup-sdk` (no NDK is needed) and retry.",
                )
            self.warnings.append("falling back to prebuilt dex: javac/d8 unavailable")
            return self._use_prebuilt_dex(workdir)
        try:
            result = self._compile_java_from_source(workdir)
        except PyMobileError as error:
            if project_overlay:
                # The javac stage has already phrased the diagnostics in the
                # framework's message + hint style (see format_javac_failure);
                # the prefix keeps the stage name in the message.
                raise PyMobileError(
                    f"could not compile the project Java overlay: {error}",
                    hint=error.hint or "Check the Java sources in the project's java/ directory.",
                ) from error
            detail = f" {error.hint}" if error.hint else ""
            self.warnings.append(f"falling back to the prebuilt dex:{detail}")
            _log.warning("java build failed, using the prebuilt dex: %s", error)
            return self._use_prebuilt_dex(workdir)
        self._prebuilt_dex = False
        return result

    def _use_prebuilt_dex(self, workdir: Path) -> Path:
        """Copy the packaged launcher dex into the work directory.

        ``classes.dex`` is Dalvik bytecode, not native machine code, so one
        launcher dex is valid for every ABI. It is stored once, next to the
        arm64 bridge; x86_64 builds reuse it (the x86_64 directory carries only
        its own ``libpymobile.so``).
        """
        try:
            prebuilt = resource_path("android", "prebuilt", self.abi, "classes.dex")
        except ResourceError:
            prebuilt = resource_path("android", "prebuilt", "arm64-v8a", "classes.dex")
        target = workdir / "dex" / "classes.dex"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prebuilt, target)
        #: The shipped launcher reads assets/pymobile.properties (entry point,
        #: form it was packaged in, payload stamp), so no bootstrap is needed.
        #: A dex from an older release does not, and for it the entry-point
        #: shim below is generated; probing the bytes is the only way to tell
        #: them apart, and it costs one scan of a 100 KB file.
        self._prebuilt_dex_reads_metadata = b"pymobile.properties" in target.read_bytes()
        self._prebuilt_dex = True
        if not self._prebuilt_dex_reads_metadata:
            _log.debug("the packaged launcher dex predates the metadata lookup")
        _log.debug("using the prebuilt launcher dex")
        return target

    def _compile_java_from_source(self, workdir: Path) -> Path:
        """Compile the launcher classes and convert them with ``d8``."""
        src = workdir / "java"
        src.mkdir(parents=True, exist_ok=True)
        framework_sources = (
            "Native.java",
            "ServiceRpc.java",
            "DeviceServices.java",
            "MediaServices.java",
            "ViewBuilder.java",
            "FlowViews.java",
            "ViewContainers.java",
            "ViewUpdates.java",
            "ViewControls.java",
            "ViewInputs.java",
            "ViewStyles.java",
            "ViewOverlays.java",
            "ViewLists.java",
            "ViewGestures.java",
            "AdvancedViews.java",
            "PythonRuntime.java",
            "MainActivity.java",
            "WidgetRenderer.java",
            "CustomWidgetRegistry.java",
            "SignaturePadRenderer.java",
        )
        for name in framework_sources:
            shutil.copy2(resource_path("android", "java", name), src / name)

        # Include optional Android device service implementations (FCM, Camera,
        # Location, Biometrics, ForegroundService, PluginBridge) when present.
        try:
            services_dir = resource_path("android", "services")
        except ResourceError:
            services_dir = None
        if services_dir is not None and services_dir.is_dir():
            svc_dest = src / "org" / "pymobile" / "app" / "services"
            svc_dest.mkdir(parents=True, exist_ok=True)
            for svc_java in sorted(services_dir.glob("*.java")):
                shutil.copy2(svc_java, svc_dest / svc_java.name)

        # Native plugin Java sources and JARs.
        plugin_jars: list[Path] = []
        if self._prepared_plugins is not None:
            plugin_jars = list(self._prepared_plugins.jars)
            for p_java in self._prepared_plugins.java_files:
                target = src / p_java.name
                # Preserve package subdirectories when source lives under a java/ root.
                if "java" in p_java.parts:
                    idx = len(p_java.parts) - 1 - p_java.parts[::-1].index("java")
                    rel_parts = p_java.parts[idx + 1 :]
                    if rel_parts:
                        target = src.joinpath(*rel_parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p_java, target)

        # A project may replace a framework source with a same-named file at
        # java/<Name>.java, or add any number of package-organised Java files
        # (the generated widget renderers live under java/org/pymobile/app/…).
        project_java = self.config.root / "java"
        if project_java.is_dir():
            builtins = set(framework_sources)
            for overlay in sorted(project_java.rglob("*.java")):
                relative = overlay.relative_to(project_java)
                if relative.parent == Path(".") and overlay.name in builtins:
                    target = src / overlay.name
                else:
                    target = src / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(overlay, target)

        classpath = os.pathsep.join(
            [str(self.toolchain.platform_jar), *(str(jar) for jar in plugin_jars)]
        )
        classes = workdir / "classes"
        classes.mkdir(parents=True, exist_ok=True)
        try:
            _run(
                [
                    self.toolchain.javac,
                    "-source",
                    "8",
                    "-target",
                    "8",
                    # Sources may contain non-ASCII UI strings; javac defaults to
                    # the platform encoding, which is often US-ASCII in containers.
                    "-encoding",
                    "UTF-8",
                    "-nowarn",
                    "-bootclasspath",
                    self.toolchain.platform_jar,
                    "-classpath",
                    classpath,
                    "-d",
                    classes,
                    *sorted(src.rglob("*.java")),
                ],
                step="javac",
                java_home=self.toolchain.java_home,
            )
        except PyMobileError as error:
            # A raw compiler dump is not an explanation. The summary names the
            # stage and the hint keeps javac's diagnostics, one per line, next
            # to the advice a framework error is expected to carry.
            is_overlay = project_java.is_dir()
            summary, hint = format_javac_failure(
                error.hint or str(error), overlay=is_overlay, root=src
            )
            source = "the project's java/ overlay" if is_overlay else "the launcher sources"
            raise PyMobileError(f"{summary} while compiling {source}", hint=hint) from error

        # Feed d8 a single jar rather than every .class path: it keeps the
        # command line short (Windows caps it at ~32k characters) and lets d8
        # see the classes as one unit, which avoids inner-class resolution bugs.
        archive = workdir / "classes.jar"
        _run(
            [self.toolchain.java_home / "bin" / "jar", "cf", archive, "-C", classes, "."],
            step="jar",
            java_home=self.toolchain.java_home,
        )

        dex_dir = workdir / "dex"
        dex_dir.mkdir(parents=True, exist_ok=True)
        _run(
            [
                self.toolchain.d8,
                "--min-api",
                str(self.config.effective_min_sdk),
                "--lib",
                self.toolchain.platform_jar,
                "--output",
                dex_dir,
                archive,
                *plugin_jars,
            ],
            step="d8",
            java_home=self.toolchain.java_home,
        )
        return dex_dir / "classes.dex"

    # -- 4. resources ------------------------------------------------------
    def link_resources(self, workdir: Path, icons: IconSet) -> Path:
        """Compile resources and link the base APK with a binary manifest."""
        res = workdir / "res"
        for density, icon in icons.files.items():
            target = res / f"mipmap-{density}" / "ic_launcher.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            # The icon stage may already have written straight into res/.
            if icon.resolve() != target.resolve():
                shutil.copy2(icon, target)

        # Adaptive icon (Android 8+): legacy squares alone are shrunk into a
        # white tile by launchers that mask icons, and Android 13+ has nothing
        # to tint without a monochrome layer. The layers are drawn from the
        # original artwork, never from a prepared density: those are already
        # downscaled (mdpi is 48px) and upscaling one made the foreground a
        # blurry 48px bitmap on high-density screens.
        write_adaptive_icon(icons.source, res)
        anydpi = res / "mipmap-anydpi-v26"
        anydpi.mkdir(parents=True, exist_ok=True)
        (anydpi / "ic_launcher_round.xml").write_text(round_icon_xml(), encoding="utf-8")

        values = res / "values"
        values.mkdir(parents=True, exist_ok=True)
        (values / "strings.xml").write_text(
            '<?xml version="1.0" encoding="utf-8"?>\n'
            "<resources>\n"
            f'    <string name="app_name">{_xml_escape(self.app_name)}</string>\n'
            "</resources>\n",
            encoding="utf-8",
        )

        if self.config.network_pins:
            xml_dir = res / "xml"
            xml_dir.mkdir(parents=True, exist_ok=True)
            (xml_dir / "network_security_config.xml").write_text(
                network_security_config(self.config.network_pins), encoding="utf-8"
            )

        if self._prepared_plugins is not None:
            for plugin_res in self._prepared_plugins.res_dirs:
                if plugin_res.is_dir():
                    shutil.copytree(plugin_res, res, dirs_exist_ok=True)

        flat = workdir / "flat"
        flat.mkdir(parents=True, exist_ok=True)
        _run([self.toolchain.aapt2, "compile", "--dir", res, "-o", flat], step="aapt2 compile")

        manifest = workdir / "AndroidManifest.xml"
        manifest.write_text(
            build_manifest(
                self.config,
                activity="org.pymobile.app.MainActivity",
                app_name=self.app_name,
                debuggable=self.debuggable,
                plugin_manifest=(
                    self._prepared_plugins.manifest if self._prepared_plugins else None
                ),
            ),
            encoding="utf-8",
        )

        base = workdir / "base.apk"
        _run(
            [
                self.toolchain.aapt2,
                "link",
                "-o",
                base,
                "-I",
                self.toolchain.platform_jar,
                "--manifest",
                manifest,
                *sorted(flat.glob("*.flat")),
                "--min-sdk-version",
                str(self.config.effective_min_sdk),
                "--target-sdk-version",
                str(self.config.target_sdk),
                "--auto-add-overlay",
            ],
            step="aapt2 link",
        )
        return base

    # -- 5. assets ---------------------------------------------------------
    def _is_excluded(self, relative: Path) -> bool:
        """Whether a stdlib path is dropped by the current build options."""
        parts = relative.parts
        if any(part in STDLIB_EXCLUDES for part in parts):
            return True
        if any(part.startswith(STDLIB_EXCLUDE_PREFIXES) for part in parts):
            return True
        if self.config.minimal_stdlib and any(part in MINIMAL_STDLIB_EXCLUDES for part in parts):
            return True
        if self.config.no_ssl:
            if any(part in SSL_STDLIB_EXCLUDES for part in parts):
                return True
            if parts[0] == "lib-dynload" and relative.name.startswith(SSL_DYNLOAD_PREFIXES):
                return True
        return False

    def collect_assets(self, sources: list[tuple[str, Path]]) -> dict[str, Path]:
        """Map archive paths to files for the stdlib and the application.

        The map is also kept on the backend (``last_assets``) because the
        ``--bundle`` stage writes the same files into ``base/assets/`` and must
        not walk the runtime a second time.
        """
        assets: dict[str, Path] = {}

        stdlib = self.python_runtime / "lib" / "python3.14"
        for path in stdlib.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(stdlib)
            if self._is_excluded(relative):
                continue
            if path.suffix in (".pyc", ".pyo", ".a", ".exe"):
                continue
            assets[f"assets/python/lib/python3.14/{relative.as_posix()}"] = path

        # Android has no OpenSSL cert bundle at the path CPython expects, so
        # HTTPS fails with CERTIFICATE_VERIFY_FAILED unless we ship one.
        if self.config.no_ssl:
            _log.debug("--no-ssl: skipping the CA bundle")
        else:
            bundle = _find_ca_bundle()
            if bundle is not None:
                assets["assets/python/etc/ssl/cert.pem"] = bundle
            else:  # pragma: no cover - only on hosts without any CA store
                self.warnings.append(
                    "no CA bundle found, so HTTPS will fail on device — "
                    "fix it with: pip install certifi"
                )

        for name, path in sources:
            assets[f"assets/app/{name}"] = path

        if self._prepared_wheels is not None:
            assets.update(self._prepared_wheels.assets)
            self._extra_assets.update(self._prepared_wheels.extra_assets)

        if self._prepared_plugins is not None:
            assets.update(self._prepared_plugins.assets)

        # Bundle the framework itself: the app imports `pymobile` on device.
        assets.update(self._framework_assets())

        # Metadata the launcher reads (structural builds always had it; a
        # native APK did not, so the launcher could not know the entry point).
        self._extra_assets["assets/pymobile.properties"] = self._asset_metadata()
        shim = self._entrypoint_shim(sources)
        if shim is not None:
            self._extra_assets["assets/app/main.py"] = shim
        # The bundle stage writes exactly these files into base/assets/; keeping
        # the map here avoids walking the stdlib a second time.
        self.last_assets = dict(assets)
        return assets

    def _entrypoint_shim(self, sources: list[tuple[str, Path]]) -> bytes | None:
        """A ``main.py`` bootstrap for launchers that can only run ``main.py``.

        The prebuilt launcher calls ``main.py`` and nothing else, so a project
        with ``entrypoint = "startup.py"`` (or one packaged as bytecode only)
        used to install an APK that raised ``FileNotFoundError`` on start. A
        generated bootstrap forwards to the declared entry point; it is left
        out when the project ships its own ``main.py`` (that file is the
        app's, not ours) and the situation is reported instead.
        """
        needs_shim = self._entrypoint != "main.py" or self._entrypoint_type != "py"
        if not self._prebuilt_dex or not needs_shim:
            return None
        if self._prebuilt_dex_reads_metadata:
            # The packaged launcher runs whatever assets/pymobile.properties
            # declares, which is why the file is written above.
            return None
        if any(name == "main.py" for name, _ in sources):
            self.warnings.append(
                "the packaged launcher runs main.py, and this project ships its own "
                f"main.py as a module: the declared entry point ({self._entrypoint}) "
                "will not be used until the launcher is rebuilt from its Java sources."
            )
            return None
        _log.debug("adding a main.py bootstrap for the declared entry point %s", self._entrypoint)
        return (
            self._LAUNCHER_SHIM
            % {
                "entry": self._entrypoint,
                "kind": self._entrypoint_type,
                "entry_literal": repr(self._entrypoint),
            }
        ).encode("utf-8")

    def _framework_assets(self) -> dict[str, Path]:
        """Map the installed ``pymobile`` package into the APK assets."""
        package_root = Path(__file__).resolve().parent.parent.parent
        return {
            f"assets/app/pymobile/{path.relative_to(package_root).as_posix()}": path
            for path in framework_asset_files()
        }

    # -- 6. package --------------------------------------------------------
    def package(
        self,
        base_apk: Path,
        dex: Path,
        native_dir: Path,
        assets: dict[str, Path],
        output: Path,
        workdir: Path,
    ) -> Path:
        """Add dex, native libs and assets, then align and sign.

        Every entry is written with a fixed timestamp, and the resources APK
        produced by ``aapt2`` is copied entry by entry rather than appended to,
        so the same sources always yield the same bytes. Without this the zip
        carried the wall-clock time of the build and two identical builds
        differed.
        """
        staged = workdir / "unsigned.apk"

        def entry(name: str, *, stored: bool = False, mode: int | None = None) -> zipfile.ZipInfo:
            info = zipfile.ZipInfo(name, date_time=FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            if mode is not None:
                info.external_attr = mode << 16
            return info

        with zipfile.ZipFile(base_apk) as resources:
            base_entries = [(i, resources.read(i.filename)) for i in resources.infolist()]

        with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for info, data in base_entries:
                archive.writestr(
                    entry(info.filename, stored=info.compress_type == zipfile.ZIP_STORED),
                    data,
                )
            archive.writestr(entry("classes.dex"), dex.read_bytes())
            # ``native_dir`` is either one ABI's directory (lib/<abi>/) or the
            # shared lib/ root when the pipeline built more than one ABI; the
            # archive path keeps the ABI component either way.
            for library in sorted(native_dir.rglob("*.so")):
                relative = library.relative_to(native_dir)
                name = (
                    f"lib/{relative.as_posix()}"
                    if len(relative.parts) > 1
                    else f"lib/{self.abi}/{library.name}"
                )
                # Native libraries must be stored uncompressed and page-aligned
                # so Android can load them directly from the APK.
                archive.writestr(entry(name, stored=True, mode=0o755), library.read_bytes())
            for name, path in sorted(assets.items()):
                archive.writestr(entry(name), path.read_bytes())
            for name, payload in sorted(self._extra_assets.items()):
                archive.writestr(entry(name), payload)

        aligned = workdir / "aligned.apk"
        self._align(staged, aligned)

        keystore = self.keystore or self._ensure_debug_keystore(workdir)
        if self._release_keystore and not self._keystore_password_given:
            raise PyMobileError(
                "A release keystore was given without a password",
                hint=(
                    f"Set {KS_PASS_ENV} (and {KEY_PASS_ENV} if the key has its own "
                    "password) or pass --ks-pass. The debug password is not used."
                ),
            )
        output.parent.mkdir(parents=True, exist_ok=True)
        _run(
            [
                self.toolchain.apksigner,
                "sign",
                "--ks",
                keystore,
                "--ks-key-alias",
                self.key_alias,
                # env: keeps the passwords out of the process list.
                "--ks-pass",
                "env:PYMOBILE_SIGN_KS_PASS",
                "--key-pass",
                "env:PYMOBILE_SIGN_KEY_PASS",
                "--out",
                output,
                aligned,
            ],
            step="apksigner",
            java_home=self.toolchain.java_home,
            extra_env={
                "PYMOBILE_SIGN_KS_PASS": self.keystore_password,
                "PYMOBILE_SIGN_KEY_PASS": self.key_password,
            },
        )
        return output

    def _align(self, staged: Path, aligned: Path) -> None:
        """Page-align the archive for 16 KB-page devices when possible.

        Two shapes of the tool exist, and both are now exercised:

        * build-tools 35+ understand ``zipalign -f -P 16 4`` — 4-byte entries and
          uncompressed shared libraries on 16 KB boundaries, exactly what the
          Android guidance asks for;
        * older releases have no ``-P`` at all (``zipalign -f -p 4 -P 16`` fails
          with "unknown flag"), and the documented pre-guidance workaround is
          the alignment argument itself: ``zipalign -f 16384``. Only stored
          entries are padded, so in practice that is ``resources.arsc`` and the
          (few) shared libraries.

        The ELF side of the requirement is checked separately — see
        :meth:`_check_page_alignment`.
        """
        version = self.toolchain.build_tools_version
        modern: list[str | Path] = [
            self.toolchain.zipalign,
            "-f",
            "-P",
            "16",
            "4",
            staged,
            aligned,
        ]
        modern_error: PyMobileError | None = None
        if version >= (35,) or not version:
            try:
                _run(modern, step="zipalign")
                return
            except PyMobileError as exc:
                if version:  # the version promised the flag: a real failure
                    raise
                modern_error = exc
                _log.debug("zipalign -P 16 failed; trying the 16384 alignment argument")
        # No ``-p``: it pins shared libraries to the 4 KB page size, which is
        # the very thing being fixed here.
        try:
            _run([self.toolchain.zipalign, "-f", "16384", staged, aligned], step="zipalign")
        except PyMobileError as exc:
            if modern_error is None:
                raise
            raise PyMobileError(
                "zipalign failed with both shapes (-P 16 4 and 16384)",
                hint=(
                    f"-P 16 4: {modern_error}\n{modern_error.hint or ''}\n"
                    f"16384: {exc}\n{exc.hint or ''}"
                ),
            ) from exc
        # Measured on build-tools 34.0.0: this puts every stored entry —
        # ``resources.arsc`` and every ``lib/<abi>/*.so`` — on 16 KB
        # boundaries, so the artifact is equivalent to the modern flag for
        # everything a 16 KB-page device loads. Only a debug note, then, and
        # not a warning: nothing is wrong with the output.
        _log.debug(
            "zipalign %s: page alignment done through the alignment argument",
            ".".join(str(part) for part in version) or "unknown version",
        )

    def _ensure_debug_keystore(self, workdir: Path) -> Path:
        """Create (once) the app's debug keystore outside the build directory.

        A key left in ``build/`` by an older version is adopted, so existing
        installs keep accepting updates.
        """
        keystore = debug_keystore_path(self.config.package)
        if keystore.exists():
            return keystore
        keystore.parent.mkdir(parents=True, exist_ok=True)
        legacy = self.config.output_path / DEBUG_KEYSTORE_NAME
        if legacy.exists():
            shutil.copy2(legacy, keystore)
            _log.info("moved the debug keystore out of the build directory: %s", keystore)
            return keystore
        self.warnings.append(
            f"created a new debug signing key at {keystore}. Keep this file: APKs signed "
            "with another key cannot be installed over this build (set "
            f"{KEYSTORE_DIR_ENV} to share it, e.g. on CI)"
        )
        _run(
            [
                self.toolchain.keytool,
                "-genkeypair",
                "-keystore",
                keystore,
                "-storepass",
                DEBUG_PASSWORD,
                "-keypass",
                DEBUG_PASSWORD,
                "-alias",
                DEBUG_KEY_ALIAS,
                "-keyalg",
                "RSA",
                "-keysize",
                "2048",
                "-validity",
                "10000",
                "-dname",
                "CN=PyMobile Debug, OU=PyMobile, O=PyMobile, C=UA",
            ],
            cwd=workdir,
            step="keytool",
            java_home=self.toolchain.java_home,
        )
        return keystore

    def verify(self, apk: Path) -> bool:
        """Check the signature with ``apksigner verify``."""
        output = _run(
            [self.toolchain.apksigner, "verify", "--verbose", apk],
            step="apksigner verify",
            java_home=self.toolchain.java_home,
        )
        return "Verifies" in output


def _find_ca_bundle(cache_dir: Path | None = None) -> Path | None:
    """Locate a PEM bundle of root certificates on the build machine.

    Android ships no OpenSSL cert file, so one has to travel inside the APK or
    every HTTPS request fails with CERTIFICATE_VERIFY_FAILED. Sources are tried
    in order of reliability:

    1. ``certifi``, when installed;
    2. the paths OpenSSL was compiled with (typical on Linux and macOS);
    3. well-known distribution paths;
    4. the Windows system trust store, exported to PEM on the fly — Windows
       keeps certificates in a registry-backed store rather than a file, so
       steps 2 and 3 find nothing there.
    """
    try:
        import certifi

        candidate = Path(certifi.where())
        if candidate.exists():
            return candidate
    except ImportError:
        pass

    import ssl

    paths = ssl.get_default_verify_paths()
    for value in (paths.cafile, paths.openssl_cafile):
        if value and Path(value).exists():
            return Path(value)

    for fallback in (
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
        "/etc/ssl/cert.pem",
        "/usr/local/etc/openssl/cert.pem",
    ):
        candidate = Path(fallback)
        if candidate.exists():
            return candidate

    return _export_windows_trust_store(cache_dir)


def _export_windows_trust_store(cache_dir: Path | None = None) -> Path | None:
    """Write the Windows root store to a PEM file and return its path."""
    import ssl

    enumerate_certs = getattr(ssl, "enum_certificates", None)
    if enumerate_certs is None:
        return None

    chunks: list[str] = []
    for store in ("ROOT", "CA"):
        try:
            entries = enumerate_certs(store)
        except (OSError, PermissionError):  # pragma: no cover - locked-down hosts
            continue
        for der, encoding, trust in entries:
            # `trust` is True for "all purposes" or a set of allowed OIDs;
            # 1.3.6.1.5.5.7.3.1 is TLS server authentication.
            usable = trust is True or (isinstance(trust, set) and "1.3.6.1.5.5.7.3.1" in trust)
            if encoding == "x509_asn" and usable:
                chunks.append(ssl.DER_cert_to_PEM_cert(der))

    if not chunks:
        return None

    target_dir = cache_dir or (Path.home() / ".cache" / "pymobile")
    target_dir.mkdir(parents=True, exist_ok=True)
    bundle = target_dir / "windows-cacert.pem"
    bundle.write_text("".join(chunks), encoding="ascii")
    _log.debug("exported %d certificates from the Windows trust store", len(chunks))
    return bundle


def _xml_escape(text: str) -> str:
    """Escape a string for inclusion in an XML resource."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _literal_app_name(entrypoint: Path) -> str | None:
    """Read a literal ``App("Name")``/``App(name="Name")`` for manifest labels.

    The application is never imported during a build. Static extraction keeps
    user code (and its side effects) out of the build process; a dynamic name
    falls back to ``pymobile.toml`` until the running Android activity receives
    its actual ``App.name``.
    """
    try:
        tree = ast.parse(entrypoint.read_bytes(), filename=str(entrypoint))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = (
            node.func.id
            if isinstance(node.func, ast.Name)
            else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
        )
        if function != "App":
            continue
        value: ast.expr | None = node.args[0] if node.args else None
        if value is None:
            value = next((item.value for item in node.keywords if item.arg == "name"), None)
        if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value.strip():
            return value.value
    return None
