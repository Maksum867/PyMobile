"""Project configuration.

One dataclass describes an application completely: identity, entry point,
permissions, icon and build knobs. It is loaded from ``pymobile.toml`` (or the
``[tool.pymobile]`` table of a ``pyproject.toml``) and validated eagerly so the
build fails with a clear message instead of a broken APK.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

# tomllib is standard from Python 3.11 on; 3.10 gets the same parser from the
# tomli backport, which is where tomllib came from in the first place.
try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - exercised on Python 3.10 only
    import tomli as tomllib  # type: ignore[no-redef]

from ..errors import ConfigError

__all__ = [
    "ProjectConfig",
    "load_config",
    "CONFIG_FILENAME",
    "RUNTIME_MIN_SDK",
    "DEFAULT_EXCLUDE",
]

CONFIG_FILENAME = "pymobile.toml"

_PACKAGE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
_VERSION_RE = re.compile(r"^\d+(\.\d+){0,3}([-.][0-9A-Za-z.]+)?$")
_ORIENTATIONS = ("portrait", "landscape", "sensor", "user")
_ABI_CHOICES = ("arm64-v8a", "x86_64")  # only ABIs the packaged runtime ships

#: Oldest Android the embedded interpreter runs on. The python.org Android
#: builds of CPython 3.14 target API 24 (Android 7.0): ``libpython3.14.so``
#: imports ``preadv``, ``pwritev`` and ``lockf``, which older bionic lacks, so
#: on Android 5-6 the app died at launch. An APK never declares less than this.
RUNTIME_MIN_SDK = 24

#: Patterns that are always excluded from the APK. ``exclude`` in
#: ``pymobile.toml`` **adds** to these instead of replacing them: a project
#: that lists one pattern of its own used to lose ``build/**`` and ship the
#: previous APK (or anything else sitting in the output directory) inside the
#: new one. ``*.md`` is documentation, not app data — it keeps the
#: scaffolded ``README.md`` out of the APK so a fresh project builds with no
#: "not packaged" warning.
#:
#: Secret-like filenames are excluded by default: shipping keystores,
#: private keys or env files inside an APK leaks credentials the moment the
#: APK is unzipped.  ``google-services.json`` is intentionally **not** here —
#: it is a Firebase config that must ship; projects that name a file
#: ``secrets.json``/``credentials.json`` intentionally must list them
#: explicitly via ``asset_suffixes``/removing the pattern.
DEFAULT_EXCLUDE: tuple[str, ...] = (
    "**/__pycache__/**",
    "**/*.pyc",
    "**/*.pyo",
    "*.md",
    "**/tests/**",
    "tests/**",
    "**/test_*.py",
    ".git/**",
    ".github/**",
    ".idea/**",
    ".vscode/**",
    ".venv/**",
    "venv/**",
    "build/**",
    "dist/**",
    # the default output_dir; a project that keeps the default must not ship
    # the previous APK (see BuildPipeline._warn_unexcluded_output)
    "apk/**",
    # secret-like files
    ".env",
    ".env.*",
    "*.jks",
    "*.keystore",
    "*.pem",
    "*.key",
    "id_rsa",
    "id_rsa.*",
    "secrets/**",
    "secrets.json",
    "secrets.*.json",
    "credentials.json",
    "credentials.*.json",
    # A folder is matched by name, not only the exact `secrets/` one: projects
    # keep credentials in `secret/`, `config/private/`, `.aws/`. S6 in the 3.1
    # audit was a plain `secret/notes.txt` inside an APK.
    "secret/**",
    ".aws/**",
    ".ssh/**",
    "*.p12",
    "*.pfx",
    "*.ovpn",
    "token.json",
    "tokens.json",
    "auth.json",
)

#: File basenames that look like secrets (used to emit a warning when a
#: matching file is **not** covered by an exclude pattern, so the user notices
#: before shipping).
SECRET_LIKE_BASENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".env.local",
        ".env.production",
        ".env.development",
        "secrets.json",
        "secrets.yaml",
        "secrets.yml",
        "secrets.toml",
        "credentials.json",
        "credentials.yaml",
        "client_secret.json",
        "service_account.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "server.pem",
        "server.key",
        "release.jks",
        "debug.keystore",
    }
)

#: Extensions that strongly suggest a secret file, used to warn when they
#: would be packaged.
SECRET_LIKE_SUFFIXES: frozenset[str] = frozenset(
    {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}
)


@dataclass(slots=True)
class ProjectConfig:
    """Everything the compiler needs to build an APK."""

    # -- identity ----------------------------------------------------------
    #: Name shown under the icon and in the window title.
    name: str = "PyMobile App"
    #: Unique reverse-DNS id, for example com.example.myapp. Changing it makes a new app.
    package: str = "org.pymobile.app"
    #: Human-readable version shown to users, for example 1.2.0.
    version: str = "0.1.0"
    #: Whole number that must grow with each release, so Android can update the app.
    #: iOS reads the same value as ``CFBundleVersion``, where Apple requires a
    #: monotonically increasing integer: bump it for every TestFlight or App
    #: Store upload, or the upload is rejected.
    version_code: int = 1

    # -- entry point -------------------------------------------------------
    #: File that starts the app, relative to source_dir.
    entrypoint: str = "main.py"
    #: Folder with the app sources, relative to pymobile.toml.
    source_dir: str = "."

    # -- android -----------------------------------------------------------
    #: Projects created before 0.8.0 say ``min_sdk = 21``; that still loads,
    #: but the APK declares :attr:`effective_min_sdk` and the build warns.
    min_sdk: int = RUNTIME_MIN_SDK
    #: Android API level the app is tested against. 36 is what Google Play
    #: requires for new apps and updates from 31 August 2026.
    target_sdk: int = 36
    #: Screen orientation, for example "portrait" or "landscape".
    orientation: str = "portrait"
    #: Android permissions the app asks for, for example android.permission.CAMERA.
    permissions: list[str] = field(default_factory=lambda: ["android.permission.INTERNET"])
    #: Path to a square PNG (512x512 recommended). Leave it out for the default icon.
    icon: str | None = None
    #: Let Android back up the app's private data (cloud backup, adb backup).
    #: Off by default: the store often holds tokens and personal data.
    allow_backup: bool = False
    #: Trust only these certificates for the listed domains, ignoring the
    #: device's user-installed roots (a corporate proxy, a "Wi-Fi inspector"
    #: app, a malware profile with a CA). TOML:
    #: ``[network.pins] "api.example.com" = ["sha256/AAAA…="]`` — a pin is a
    #: base64 SHA-256 of the certificate's SubjectPublicKeyInfo, the same string
    #: ``openssl`` prints. Only domains listed are pinned; the rest of the app
    #: keeps the system trust store.
    network_pins: dict[str, list[str]] = field(default_factory=dict)

    # -- build -------------------------------------------------------------
    #: CPU architectures to build for: arm64-v8a for phones, x86_64 for the emulator.
    abis: list[str] = field(default_factory=lambda: ["arm64-v8a"])
    #: Where the APK lands. ``apk`` rather than ``build`` on purpose: ``build/``
    #: is in nearly every ``.gitignore`` and CI artefact rule, so a finished APK
    #: there looks like it vanished. ``build`` is still honoured when a project
    #: asks for it explicitly.
    output_dir: str = "apk"
    #: Ship bytecode instead of sources. Needs a Python 3.14 host.
    optimize: bool = False
    #: Remove docstrings and asserts from the shipped code.
    strip_debug: bool = True
    #: Drop desktop-only stdlib packages (pydoc, unittest, venv, ...) — ~0.5 MB.
    minimal_stdlib: bool = False
    #: Leave OpenSSL, ssl.py and the CA bundle out — ~4.4 MB, no HTTPS.
    no_ssl: bool = False
    #: Glob patterns of files that are not packaged into the APK.
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    #: Extra asset extensions to package on top of the defaults (``.py``,
    #: ``.json``, ``.txt``, ``.toml``, images, fonts). A ``data.csv`` or a
    #: seed ``.db`` in the source directory was silently left out of the APK:
    #: the collector only promised "common types", and nothing said so. List
    #: them here — ``asset_suffixes = [".csv", ".db"]`` — and they ship.
    asset_suffixes: list[str] = field(default_factory=list)
    #: Pure-Python PyPI distributions bundled into the APK (including transitive dependencies).
    dependencies: list[str] = field(default_factory=list)
    #: Android binary/native wheels (.whl paths or specs: numpy, Pillow, cryptography, orjson).
    wheels: list[str] = field(default_factory=list)
    #: Native Android plugin dirs or .aar archives providing Java/native code and manifest entries.
    native_plugins: list[str] = field(default_factory=list)
    #: Deep link URL schemes or prefixes (for example "myapp" or "https://example.com").
    deep_link_schemes: list[str] = field(default_factory=list)
    #: Optional Sentry DSN for automatic crash and ANR telemetry.
    sentry_dsn: str | None = None
    #: Experimental iOS bundle identifier; defaults to package when omitted.
    ios_bundle_id: str | None = None
    #: Minimum iOS deployment target for the experimental iOS backend.
    ios_min_version: str = "16.0"
    #: Apple Developer Team ID for experimental iOS Xcode project signing.
    ios_team_id: str = ""
    #: Path to the CPython ``Python.xcframework`` (PEP 730) the experimental iOS
    #: project links. Empty means "look for PYMOBILE_IOS_PYTHON_XCFRAMEWORK",
    #: and then the project builds in stub mode — it launches and explains what
    #: is missing instead of failing to compile.
    ios_python_framework: str = ""
    #: Replace :data:`DEFAULT_EXCLUDE` instead of adding to it. Only for
    #: projects that know exactly what they are doing — most users want the
    #: defaults (``build/**``, ``.git/**``, tests …) kept.
    exclude_only: bool = False

    #: Directory the config was loaded from; all relative paths resolve here.
    root: Path = field(default_factory=Path.cwd)

    @property
    def effective_min_sdk(self) -> int:
        """``min_sdk`` raised to :data:`RUNTIME_MIN_SDK`: what the APK declares."""
        return max(self.min_sdk, RUNTIME_MIN_SDK)

    # -- validation --------------------------------------------------------
    def __post_init__(self) -> None:
        # Coerce path-like scalars to strings early so a Path value
        # (e.g. passed from the API) round-trips cleanly, then validate()
        # runs the type gates before any range/path arithmetic.
        self.root = Path(self.root).resolve()
        if isinstance(self.source_dir, Path):
            self.source_dir = str(self.source_dir)
        if isinstance(self.output_dir, Path):
            self.output_dir = str(self.output_dir)
        # "no"/"yes"/"true"/"false" strings are a common TOML typo: refuse them.
        for bool_field in (
            "allow_backup",
            "optimize",
            "strip_debug",
            "minimal_stdlib",
            "no_ssl",
            "exclude_only",
        ):
            value = getattr(self, bool_field)
            if isinstance(value, str):
                low = value.strip().lower()
                if low in ("true", "yes", "on", "1"):
                    setattr(self, bool_field, True)
                elif low in ("false", "no", "off", "0", ""):
                    setattr(self, bool_field, False)
                # leave other strings for the type gate in validate()
        # Normalise list fields defensively: a bare string is one entry, not characters.
        for list_field in (
            "permissions",
            "abis",
            "asset_suffixes",
            "dependencies",
            "wheels",
            "native_plugins",
            "deep_link_schemes",
        ):
            value = getattr(self, list_field)
            if value is None:
                setattr(self, list_field, [])
        if self.exclude is None:
            self.exclude = list(DEFAULT_EXCLUDE)
        self.validate()
        self.normalise_exclude()

    def normalise_exclude(self) -> None:
        """Merge ``exclude`` with :data:`DEFAULT_EXCLUDE` (unless ``exclude_only``).

        Both construction paths go through here — the TOML loader and a direct
        ``ProjectConfig(...)`` — so an application cannot end up shipping its
        own output directory by listing a pattern of its own.
        """
        patterns = [str(pattern) for pattern in self.exclude]
        if self.exclude_only:
            self.exclude = patterns
            return
        self.exclude = [*DEFAULT_EXCLUDE, *(p for p in patterns if p not in DEFAULT_EXCLUDE)]

    def validate(self) -> None:
        """Raise :class:`ConfigError` if any field is invalid."""
        # ---- type gates ---------------------------------------------------
        # These come first so a wrong type gives a helpful message instead
        # of a raw ``TypeError`` from a downstream range/path comparison.
        self._check_type("name", self.name, str)
        self._check_type("package", self.package, str)
        self._check_type("version", self.version, str)
        self._check_type("entrypoint", self.entrypoint, str)
        self._check_type("orientation", self.orientation, str)

        for int_field in ("version_code", "min_sdk", "target_sdk"):
            self._check_type(int_field, getattr(self, int_field), int)

        for str_or_none in ("icon", "sentry_dsn", "ios_bundle_id"):
            value = getattr(self, str_or_none)
            if value is not None and not isinstance(value, str):
                raise ConfigError(
                    f"`{str_or_none}` must be a string path (or null), got {type(value).__name__}",
                    hint=f'Write e.g. `{str_or_none} = "assets/icon.png"`.',
                )

        self._check_type("ios_min_version", self.ios_min_version, str)
        self._check_type("ios_team_id", self.ios_team_id, str)
        self._check_type("ios_python_framework", self.ios_python_framework, str)

        for str_field in ("source_dir", "output_dir"):
            value = getattr(self, str_field)
            if not isinstance(value, (str, Path)):
                raise ConfigError(
                    f"`{str_field}` must be a string path, got {type(value).__name__}",
                    hint=f'Write e.g. `{str_field} = "src"`.',
                )

        for bool_field in (
            "allow_backup",
            "optimize",
            "strip_debug",
            "minimal_stdlib",
            "no_ssl",
            "exclude_only",
        ):
            value = getattr(self, bool_field)
            if not isinstance(value, bool):
                raise ConfigError(
                    f"`{bool_field}` must be a boolean (true/false without quotes), "
                    f"got {type(value).__name__}: {value!r}",
                    hint=f"Write `{bool_field} = false` (no quotes) — "
                    f'a quoted string like "no" or "pyc" is truthy and would '
                    f"silently enable the flag.",
                )

        for list_field in (
            "permissions",
            "exclude",
            "abis",
            "asset_suffixes",
            "dependencies",
            "wheels",
            "native_plugins",
            "deep_link_schemes",
        ):
            value = getattr(self, list_field)
            if isinstance(value, str):
                raise ConfigError(
                    f"`{list_field}` must be a list, not a string: got {value!r}",
                    hint=f"A string here would be iterated character-by-character. "
                    f'Write a TOML list, e.g. `{list_field} = ["{value}"]`.',
                )
            if not isinstance(value, (list, tuple)):
                raise ConfigError(
                    f"`{list_field}` must be a list of strings, got {type(value).__name__}",
                    hint=f"Write `{list_field} = [...]`.",
                )
            for item in value:
                if not isinstance(item, str):
                    raise ConfigError(
                        f"`{list_field}` entries must be strings; "
                        f"got {type(item).__name__}: {item!r}",
                    )

        for requirement in self.dependencies:
            if (
                not requirement.strip()
                or requirement.startswith("-")
                or "/" in requirement
                or "\\" in requirement
                or "@" in requirement
                or "\n" in requirement
                or "\r" in requirement
            ):
                raise ConfigError(
                    f"Unsupported dependency {requirement!r}",
                    hint="Use PyPI names and version constraints, not pip options, URLs or paths.",
                )

        for wheel in self.wheels:
            if not wheel.strip() or wheel.startswith("-") or "\n" in wheel or "\r" in wheel:
                raise ConfigError(
                    f"Unsupported wheel entry {wheel!r}",
                    hint="Use a package requirement or a .whl file path.",
                )

        for plugin in self.native_plugins:
            if not plugin.strip() or plugin.startswith("-") or "\n" in plugin or "\r" in plugin:
                raise ConfigError(
                    f"Unsupported native_plugins entry {plugin!r}",
                    hint="Use a relative path to a native plugin directory or .aar archive.",
                )

        # ---- value checks -------------------------------------------------
        if not self.name.strip():
            raise ConfigError("`name` must not be empty")
        if not _PACKAGE_RE.match(self.package):
            raise ConfigError(
                f"Invalid package name {self.package!r}",
                hint="Use reverse-DNS with lowercase segments, e.g. com.example.myapp",
            )
        if not _VERSION_RE.match(self.version):
            raise ConfigError(
                f"Invalid version {self.version!r}", hint="Use a numeric version such as 1.0.0"
            )
        if self.version_code < 1:
            raise ConfigError("`version_code` must be >= 1")
        if self.min_sdk < 21:
            raise ConfigError(
                f"`min_sdk` is {self.min_sdk}, but PyMobile requires at least {RUNTIME_MIN_SDK}",
                hint=f"Set min_sdk = {RUNTIME_MIN_SDK}: Android 7.0 is the oldest release "
                "the embedded CPython 3.14 runs on.",
            )
        if self.target_sdk < self.effective_min_sdk:
            raise ConfigError(
                f"`target_sdk` ({self.target_sdk}) must be >= {self.effective_min_sdk}",
                hint=f"The APK declares minSdkVersion {self.effective_min_sdk}; "
                "target_sdk cannot be lower.",
            )
        if self.orientation not in _ORIENTATIONS:
            raise ConfigError(
                f"Invalid orientation {self.orientation!r}",
                hint=f"Choose one of: {', '.join(_ORIENTATIONS)}",
            )

        # Normalise permissions now so every caller (manifest, info --json,
        # warnings) sees the fully-qualified form that actually ends up in
        # the APK.
        from ..core.api.permissions import normalize as _norm_perm

        self.permissions = [_norm_perm(p) for p in self.permissions]

        for suffix in self.asset_suffixes:
            if not str(suffix).startswith(".") or len(str(suffix)) < 2:
                raise ConfigError(
                    f"Invalid asset suffix {suffix!r}",
                    hint="Write extensions with a leading dot, e.g. asset_suffixes = ['.csv'].",
                )
        if not isinstance(self.network_pins, Mapping):
            raise ConfigError("`network_pins` must map a domain to a list of pins")
        for domain, pins in self.network_pins.items():
            if not isinstance(domain, str) or not domain.strip() or "/" in domain:
                raise ConfigError(
                    f"`network_pins` key {domain!r} is not a domain "
                    "(use `api.example.com`, without a scheme or a path)"
                )
            if isinstance(pins, str) or not isinstance(pins, Sequence) or not pins:
                raise ConfigError(f"`network_pins[{domain!r}]` must be a non-empty list of pins")
            for pin in pins:
                if not isinstance(pin, str) or not pin:
                    raise ConfigError(
                        f"`network_pins[{domain!r}]` entry {pin!r} is not a pin: "
                        'a pin looks like "sha256/<base64 of the SPKI digest>"'
                    )
                # Both forms are accepted: the one openssl prints with the
                # algorithm prefix, and the bare base64 Android's XML wants.
                encoded = pin[len("sha256/") :] if pin.startswith("sha256/") else pin
                try:
                    raw = base64.b64decode(encoded, validate=True)
                except Exception as error:
                    raise ConfigError(
                        f"`network_pins[{domain!r}]` entry {pin!r} is not valid base64: {error}"
                    ) from error
                if len(raw) != 32:
                    raise ConfigError(
                        f"`network_pins[{domain!r}]` entry {pin!r} is {len(raw)} bytes, "
                        "expected 32 (SHA-256)"
                    )

        unknown_abis = [abi for abi in self.abis if abi not in _ABI_CHOICES]
        if unknown_abis:
            raise ConfigError(
                f"Unsupported ABI(s): {', '.join(unknown_abis)}",
                hint=f"Supported: {', '.join(_ABI_CHOICES)}",
            )
        if not self.abis:
            raise ConfigError("`abis` must list at least one architecture")

    @staticmethod
    def _check_type(field_name: str, value: Any, expected: type) -> None:
        """Reject booleans passed as ints (``isinstance(True, int)`` is True)."""
        if expected is int and isinstance(value, bool):
            raise ConfigError(
                f"`{field_name}` must be an integer, got a boolean ({value!r})",
                hint=f"Write `{field_name} = 1` without quotes.",
            )
        if expected is str and isinstance(value, Path):
            return  # paths are acceptable as strings
        if not isinstance(value, expected):
            raise ConfigError(
                f"`{field_name}` must be {expected.__name__}, "
                f"got {type(value).__name__}: {value!r}",
            )

    # -- derived paths -----------------------------------------------------
    @property
    def source_path(self) -> Path:
        """Absolute path to the application sources."""
        return (self.root / self.source_dir).resolve()

    @property
    def entrypoint_path(self) -> Path:
        """Absolute path to the entry-point module."""
        return (self.source_path / self.entrypoint).resolve()

    @property
    def output_path(self) -> Path:
        """Absolute path to the build output directory."""
        return (self.root / self.output_dir).resolve()

    @property
    def icon_path(self) -> Path | None:
        """Absolute path to the custom icon, or ``None`` to use the default."""
        if not self.icon:
            return None
        return (self.root / self.icon).resolve()

    @property
    def apk_name(self) -> str:
        """File name of the installable (native) APK.

        Names written in a non-Latin script strip to nothing under the ASCII
        filter — and so do names whose Latin residue is digits only,
        ``Нотатки 2`` (com.example.notes) strips to ``2`` — so the last
        package segment is used instead of a generic or digit-only file name:
        both yield ``notes-0.1.0.apk``.

        Use :meth:`apk_name_for` when the build mode is known: a structural
        package gets its own name instead of overwriting this one.
        """
        return self.apk_name_for("native")

    def apk_name_for(self, mode: str | None = None) -> str:
        """File name of the APK a build in ``mode`` produces.

        ``mode`` is :meth:`pymobile.compiler.pipeline.BuildPipeline.build_mode`
        — ``native``, ``native+java``, ``structural`` and their variants. A
        structural build is not installable, so its artifact is named
        ``…-debug.apk``, the usual Android convention, and a following
        ``build --native`` cannot mistake it for its own output. The two used to
        share one name, so a quick structural build silently left an
        uninstallable file where ``pymobile install`` looked for the APK — and
        the install then failed with a signature error that said nothing about
        the real cause.

        An unknown mode is treated as native: the plain name belongs to the
        installable artifact.
        """
        safe = re.sub(r"[^A-Za-z0-9._-]+", "-", self.name).strip("-.").lower()
        if not re.search(r"[a-z]", safe):
            safe = self.package.rsplit(".", 1)[-1]
        # An emulator build must not be mistaken for (or overwrite) the phone
        # APK: it is suffixed with its ABI. The arm64 name is unchanged.
        abi = self.abis[0] if self.abis else "arm64-v8a"
        suffix = "" if abi == "arm64-v8a" else f"-{abi}"
        if mode is not None and not str(mode).startswith("native"):
            suffix += "-debug"
        return f"{safe}-{self.version}{suffix}.apk"

    # -- serialisation -----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """Plain-dict view (paths as strings) for manifests and reports."""
        data: dict[str, Any] = {}
        for spec in fields(self):
            value = getattr(self, spec.name)
            data[spec.name] = str(value) if isinstance(value, Path) else value
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, root: Path | None = None) -> ProjectConfig:
        """Build a config from a mapping, rejecting unknown keys."""
        known = {spec.name for spec in fields(cls)} - {"root"}
        unknown = set(data) - known
        if unknown:
            raise ConfigError(
                f"Unknown configuration key(s): {', '.join(sorted(unknown))}",
                hint=f"Valid keys: {', '.join(sorted(known))}",
            )
        payload = dict(data)
        if root is not None:
            payload["root"] = Path(root)
        return cls(**payload)


def load_config(path: str | Path | None = None) -> ProjectConfig:
    """Load configuration from ``pymobile.toml`` or ``pyproject.toml``.

    ``path`` may point at a directory or directly at a TOML file. When it is a
    directory (or omitted) the loader looks for ``pymobile.toml`` first, then
    for a ``[tool.pymobile]`` table in ``pyproject.toml``.
    """
    start = Path(path or Path.cwd()).resolve()
    if start.is_dir():
        candidate = start / CONFIG_FILENAME
        if not candidate.exists():
            pyproject = start / "pyproject.toml"
            if pyproject.exists() and _has_tool_table(pyproject):
                candidate = pyproject
            else:
                raise ConfigError(
                    f"No {CONFIG_FILENAME} found in {start}",
                    hint="Run `pymobile init` to create a new project.",
                )
    else:
        candidate = start
        if not candidate.exists():
            raise ConfigError(f"Configuration file not found: {candidate}")

    try:
        raw = tomllib.loads(candidate.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(
            f"{candidate.name} is not valid TOML: {exc}",
            hint="Check for missing quotes or brackets.",
        ) from exc
    except OSError as exc:
        raise ConfigError(f"Could not read {candidate}: {exc}") from exc

    if candidate.name == "pyproject.toml":
        section = raw.get("tool", {}).get("pymobile")
        if not isinstance(section, dict):
            raise ConfigError(f"No [tool.pymobile] table in {candidate}")
    else:
        section = raw.get("app", raw)
        if not isinstance(section, dict):
            raise ConfigError(f"The [app] table in {candidate} must be a table")

    values = dict(section)
    # [project].dependencies is a convenient alternative to [app].dependencies.
    # Explicit [] opts out even when a pyproject exists.
    if "dependencies" not in values:
        project = raw.get("project", {}) if candidate.name == "pyproject.toml" else {}
        if candidate.name != "pyproject.toml":
            pyproject = candidate.parent / "pyproject.toml"
            if pyproject.is_file():
                try:
                    project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get(
                        "project", {}
                    )
                except (OSError, tomllib.TOMLDecodeError) as exc:
                    raise ConfigError(
                        f"Cannot read project dependencies from {pyproject}: {exc}"
                    ) from exc
        if isinstance(project, dict) and "dependencies" in project:
            values["dependencies"] = project["dependencies"]
    # `[network.pins] "host" = ["sha256/…"]` nests under a TOML table, because
    # a domain key with dots in it (`api.example.com`) cannot be written flat.
    # A single flat `network_pins = { … }` value is accepted as well.
    network = raw.get("network")
    if isinstance(network, dict):
        # `[network.pins]` is a TOML table (a dotted host key cannot be a flat
        # key), and `[network]` must not reach ProjectConfig as an unknown key.
        values.pop("network", None)
        if isinstance(network.get("pins"), dict):
            values.setdefault("network_pins", dict(network["pins"]))
    return ProjectConfig.from_dict(values, root=candidate.parent)


def _has_tool_table(pyproject: Path) -> bool:
    """Whether a pyproject file contains a ``[tool.pymobile]`` table."""
    try:
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return isinstance(data.get("tool", {}).get("pymobile"), dict)
