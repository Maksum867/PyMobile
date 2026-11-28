"""Android native wheel validation, management (``pymobile wheels``) and APK packaging.

Supports PEP 738 Android binary wheels (``android_<api>_arm64_v8a`` and
``android_<api>_x86_64``) as well as universal ``py3-none-any`` wheels for
CPython 3.14, including the five flagship native ecosystems:

* ``numpy`` (C/C++/Fortran extensions + BLAS support libraries)
* ``Pillow`` (C imaging extensions)
* ``cryptography`` (Rust ``abi3`` extension)
* ``orjson`` (Rust ``cp314`` / ``abi3`` extension)
* ``pydantic-core`` (Rust ``cp314`` / ``abi3`` extension)
"""

from __future__ import annotations

import json
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from ..core.config import CONFIG_FILENAME, ProjectConfig, load_config
from ..core.wheel_loader import MANIFEST_FILENAME, mangle_extension_filename
from ..errors import PyMobileError
from ..log import get_logger
from .backends.native import ANDROID_16KB_PAGE_ALIGN, elf_load_alignments_bytes
from .runtime import PYTHON_VERSION

__all__ = [
    "NativePackageSpec",
    "PreparedWheels",
    "SUPPORTED_NATIVE_PACKAGES",
    "WheelCheckResult",
    "WheelInfo",
    "add_wheel",
    "check_wheels",
    "inspect_wheel",
    "list_wheels",
    "normalize_package_name",
    "parse_wheel_filename",
    "prepare_wheels",
    "remove_wheel",
]

_log = get_logger("compiler.wheels")

_DEVICE_MAJOR, _DEVICE_MINOR = (int(p) for p in PYTHON_VERSION.split(".")[:2])
_DEVICE_PY_TAG = f"cp{_DEVICE_MAJOR}{_DEVICE_MINOR}"

_ANDROID_PLATFORM_RE = re.compile(r"^android_(\d+)_(arm64_v8a|x86_64)$")
_DESKTOP_PLATFORM_PREFIXES = (
    "manylinux",
    "musllinux",
    "linux_",
    "macosx",
    "win32",
    "win_amd64",
    "win_arm64",
)
_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

# ELF e_machine values for supported Android ABIs.
_ELF_MACHINES = {
    "arm64-v8a": 183,  # EM_AARCH64
    "x86_64": 62,  # EM_X86_64
}


@dataclass(frozen=True, slots=True)
class NativePackageSpec:
    """Metadata describing a supported native Python distribution on Android."""

    name: str
    import_name: str
    backend: str
    supports_abi3: bool
    summary: str
    pure_deps: tuple[str, ...] = ()


SUPPORTED_NATIVE_PACKAGES: dict[str, NativePackageSpec] = {
    "numpy": NativePackageSpec(
        name="numpy",
        import_name="numpy",
        backend="c/c++",
        supports_abi3=False,
        summary="Numerical computing with C/Fortran array extensions",
    ),
    "pillow": NativePackageSpec(
        name="Pillow",
        import_name="PIL",
        backend="c",
        supports_abi3=False,
        summary="Image processing via _imaging native extensions",
    ),
    "cryptography": NativePackageSpec(
        name="cryptography",
        import_name="cryptography",
        backend="rust/abi3",
        supports_abi3=True,
        summary="Cryptographic primitives built on Rust and OpenSSL",
        pure_deps=("cffi",),
    ),
    "orjson": NativePackageSpec(
        name="orjson",
        import_name="orjson",
        backend="rust/abi3",
        supports_abi3=True,
        summary="Fast JSON serialization via native Rust extension",
    ),
    "pydantic-core": NativePackageSpec(
        name="pydantic-core",
        import_name="pydantic_core",
        backend="rust/abi3",
        supports_abi3=True,
        summary="Core validation engine for Pydantic v2",
        pure_deps=("typing-extensions",),
    ),
}


@dataclass(frozen=True, slots=True)
class WheelInfo:
    """Metadata and validation summary for an Android or universal wheel."""

    path: Path
    name: str
    version: str
    python_tags: tuple[str, ...]
    abi_tags: tuple[str, ...]
    platform_tags: tuple[str, ...]
    abis: tuple[str, ...]
    android_api: int | None
    purelib: bool
    so_entries: tuple[str, ...]
    alignment_issues: tuple[str, ...]

    @property
    def is_native(self) -> bool:
        return bool(self.so_entries) or not self.purelib

    @property
    def is_supported_flagship(self) -> bool:
        return normalize_package_name(self.name) in SUPPORTED_NATIVE_PACKAGES


@dataclass(frozen=True, slots=True)
class WheelCheckResult:
    """Compatibility check result for one configured wheel entry."""

    entry: str
    compatible: bool
    detail: str
    warnings: tuple[str, ...] = ()


@dataclass(slots=True)
class PreparedWheels:
    """Extracted wheel files ready to be packaged into an APK."""

    assets: dict[str, Path]
    native_libs: dict[str, dict[str, Path]]
    extensions: dict[str, dict[str, str]]
    warnings: list[str]
    extra_assets: dict[str, bytes]


def normalize_package_name(name: str) -> str:
    """PEP 503 canonical distribution name."""
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _requirement_name(spec: str) -> str:
    match = _REQ_NAME_RE.match(spec)
    if not match:
        raise PyMobileError(
            f"Invalid package specification: {spec!r}",
            hint="Pass a distribution name (e.g. numpy) or a path to a .whl file.",
        )
    return normalize_package_name(match.group(1))


def parse_wheel_filename(
    filename: str,
) -> tuple[str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
    """Parse ``<dist>-<ver>(optional build)-<py>-<abi>-<plat>.whl``."""
    if not filename.endswith(".whl"):
        raise PyMobileError(f"Not a wheel file: {filename!r}")
    stem = filename[:-4]
    parts = stem.split("-")
    if len(parts) not in (5, 6):
        raise PyMobileError(
            f"Malformed wheel filename {filename!r}",
            hint="Expected <name>-<version>-<python>-<abi>-<platform>.whl",
        )
    dist, version = parts[0], parts[1]
    py_tag, abi_tag, plat_tag = parts[-3], parts[-2], parts[-1]
    return (
        dist,
        version,
        tuple(py_tag.split(".")),
        tuple(abi_tag.split(".")),
        tuple(plat_tag.split(".")),
    )


def _platform_tag_to_abi(platform_tag: str) -> tuple[str, int | None]:
    """Map a wheel platform tag to ``(abi_name, min_api)`` or raise."""
    if platform_tag == "any":
        return "any", None
    match = _ANDROID_PLATFORM_RE.match(platform_tag)
    if match:
        api = int(match.group(1))
        abi = "arm64-v8a" if match.group(2) == "arm64_v8a" else "x86_64"
        return abi, api
    if platform_tag.startswith(_DESKTOP_PLATFORM_PREFIXES):
        raise PyMobileError(
            f"Desktop wheel platform {platform_tag!r} cannot run on Android",
            hint="Use an Android wheel (android_24_arm64_v8a / android_24_x86_64) "
            "or a universal py3-none-any wheel.",
        )
    raise PyMobileError(
        f"Unsupported wheel platform tag {platform_tag!r}",
        hint="Supported platforms: android_<api>_arm64_v8a, android_<api>_x86_64, any.",
    )


def _is_compatible_python_abi(python_tags: tuple[str, ...], abi_tags: tuple[str, ...]) -> bool:
    py_ok = any(
        tag in (_DEVICE_PY_TAG, "py3", "cp3", f"py{_DEVICE_MAJOR}")
        or (tag.startswith("cp3") and tag[3:].isdigit() and "abi3" in abi_tags)
        for tag in python_tags
    )
    abi_ok = any(tag in (_DEVICE_PY_TAG, "abi3", "none") for tag in abi_tags)
    return py_ok and abi_ok


def _elf_machine(data: bytes) -> int | None:
    if len(data) < 20 or data[:4] != b"\x7fELF":
        return None
    if data[5] != 1:
        return None
    return int(struct.unpack_from("<H", data, 18)[0])


def inspect_wheel(
    wheel_path: Path,
    *,
    target_abis: Sequence[str] = ("arm64-v8a",),
    min_sdk: int = 24,
) -> WheelInfo:
    """Validate an Android or universal wheel without installing or executing code."""
    wheel_path = Path(wheel_path)
    if not wheel_path.is_file():
        raise PyMobileError(f"Wheel file not found: {wheel_path}")

    dist, version, py_tags, abi_tags, plat_tags = parse_wheel_filename(wheel_path.name)
    if not _is_compatible_python_abi(py_tags, abi_tags):
        raise PyMobileError(
            f"Wheel {wheel_path.name} does not match Android CPython {PYTHON_VERSION}",
            hint=f"Expected {_DEVICE_PY_TAG}, abi3, or py3-none tags; "
            f"got {'/'.join(py_tags)}-{'/'.join(abi_tags)}.",
        )

    matched_abis: list[str] = []
    api_levels: list[int] = []
    for tag in plat_tags:
        abi, api = _platform_tag_to_abi(tag)
        if abi == "any":
            matched_abis.append("any")
        elif abi in target_abis:
            matched_abis.append(abi)
            if api is not None:
                api_levels.append(api)
        elif not matched_abis:
            # Keep record of valid Android ABI even if not in requested target_abis yet.
            pass

    if not matched_abis:
        raise PyMobileError(
            f"Wheel {wheel_path.name} targets {', '.join(plat_tags)}, "
            f"not configured ABIs ({', '.join(target_abis)})",
            hint="Add the matching ABI in pymobile.toml or pass --abi.",
        )

    wheel_api = max(api_levels) if api_levels else None
    if wheel_api is not None and wheel_api > min_sdk:
        raise PyMobileError(
            f"Wheel {wheel_path.name} requires Android API {wheel_api}, "
            f"but project min_sdk is {min_sdk}",
            hint=f"Raise min_sdk = {wheel_api} in pymobile.toml or use an API {min_sdk} wheel.",
        )

    so_entries: list[str] = []
    alignment_issues: list[str] = []
    purelib = True
    wheel_meta_found = False

    try:
        with zipfile.ZipFile(wheel_path) as archive:
            for info in archive.infolist():
                posix = PurePosixPath(info.filename)
                if posix.is_absolute() or ".." in posix.parts:
                    raise PyMobileError(
                        f"Wheel {wheel_path.name} contains unsafe path: {info.filename}"
                    )
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise PyMobileError(
                        f"Wheel {wheel_path.name} contains a symlink: {info.filename}"
                    )
                if info.is_dir():
                    continue
                if info.filename.endswith(".dist-info/WHEEL"):
                    wheel_meta_found = True
                    meta_text = archive.read(info.filename).decode("utf-8", errors="replace")
                    if "Root-Is-Purelib: false" in meta_text:
                        purelib = False
                if info.filename.lower().endswith(".so"):
                    so_entries.append(info.filename)
                    data = archive.read(info.filename)
                    machine = _elf_machine(data)
                    if machine is not None:
                        expected_machines = {
                            _ELF_MACHINES[a] for a in matched_abis if a in _ELF_MACHINES
                        }
                        if expected_machines and machine not in expected_machines:
                            raise PyMobileError(
                                f"{wheel_path.name} ({info.filename}) ELF architecture "
                                f"{machine} does not match {', '.join(matched_abis)}",
                                hint="Re-download a wheel built for the target Android ABI.",
                            )
                    alignments = elf_load_alignments_bytes(data)
                    if alignments and min(alignments) < ANDROID_16KB_PAGE_ALIGN:
                        alignment_issues.append(
                            f"{info.filename} (aligned to {min(alignments):#x}, expected 0x4000)"
                        )
    except zipfile.BadZipFile as exc:
        raise PyMobileError(f"Corrupt wheel archive {wheel_path.name}: {exc}") from exc

    if not wheel_meta_found:
        raise PyMobileError(f"Wheel {wheel_path.name} is missing .dist-info/WHEEL metadata")

    return WheelInfo(
        path=wheel_path,
        name=dist,
        version=version,
        python_tags=py_tags,
        abi_tags=abi_tags,
        platform_tags=plat_tags,
        abis=tuple(dict.fromkeys(matched_abis)),
        android_api=wheel_api,
        purelib=purelib,
        so_entries=tuple(sorted(so_entries)),
        alignment_issues=tuple(alignment_issues),
    )


def _wheels_dir(root: Path) -> Path:
    return root / "wheels"


def _load_project_root(project_or_root: Path | ProjectConfig) -> tuple[Path, ProjectConfig]:
    if isinstance(project_or_root, ProjectConfig):
        return project_or_root.root, project_or_root
    config = load_config(project_or_root)
    return config.root, config


def _update_toml_list_key(toml_path: Path, key: str, new_items: list[str]) -> None:
    """Update or insert a list key inside ``pymobile.toml`` under ``[app]`` (or root)."""
    text = toml_path.read_text(encoding="utf-8") if toml_path.is_file() else '[app]\nname = "App"\n'
    formatted = json.dumps(new_items, ensure_ascii=False)
    lines = text.splitlines()

    # Find [app] section bounds if present.
    in_app = "[app]" not in text
    key_pattern = re.compile(rf"^(\s*){re.escape(key)}\s*=")
    start_idx = 0
    end_idx = len(lines)
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped == "[app]":
                in_app = True
                start_idx = idx + 1
            elif in_app:
                end_idx = idx
                break

    # Replace existing single-line or multi-line list assignment within [app]/top-level.
    for idx in range(start_idx, end_idx):
        match = key_pattern.match(lines[idx])
        if match:
            indent = match.group(1)
            # Consume multiline array if it spans lines.
            finish = idx
            bracket_balance = lines[idx].count("[") - lines[idx].count("]")
            while bracket_balance > 0 and finish + 1 < end_idx:
                finish += 1
                bracket_balance += lines[finish].count("[") - lines[finish].count("]")
            replacement = f"{indent}{key} = {formatted}"
            lines[idx : finish + 1] = [replacement]
            toml_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
            return

    insert_at = end_idx
    lines.insert(insert_at, f"{key} = {formatted}")
    toml_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _config_file_for(root: Path) -> Path:
    candidate = root / CONFIG_FILENAME
    if candidate.is_file():
        return candidate
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        raise PyMobileError(
            "Automatic config edits require pymobile.toml",
            hint=f"Create {CONFIG_FILENAME} or add the entry under [tool.pymobile] manually.",
        )
    raise PyMobileError(f"No {CONFIG_FILENAME} found in {root}")


def _copy_wheel_into_project(wheel_path: Path, root: Path, info: WheelInfo) -> Path:
    dest_dir = _wheels_dir(root) / (info.abis[0] if info.abis else "any")
    dest_dir.mkdir(parents=True, exist_ok=True)
    destination = dest_dir / wheel_path.name
    if wheel_path.resolve() != destination.resolve():
        shutil.copy2(wheel_path, destination)
    return destination


def _pip_download_android_wheel(
    requirement: str,
    dest_dir: Path,
    *,
    abi: str,
    min_sdk: int,
    index_url: str | None = None,
    find_links: Sequence[str] = (),
    no_deps: bool = False,
) -> list[Path]:
    """Download Android wheels for ``requirement`` into ``dest_dir``."""
    plat_abi = "arm64_v8a" if abi == "arm64-v8a" else "x86_64"
    platforms = [f"android_{level}_{plat_abi}" for level in range(min_sdk, 20, -1)]
    platforms.append("any")

    command = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--disable-pip-version-check",
        "--no-input",
        "--only-binary=:all:",
        "--python-version",
        f"{_DEVICE_MAJOR}.{_DEVICE_MINOR}",
        "--implementation",
        "cp",
        "--abi",
        _DEVICE_PY_TAG,
        "--abi",
        "abi3",
        "--abi",
        "none",
        "--dest",
        str(dest_dir),
    ]
    for platform_tag in platforms:
        command.extend(["--platform", platform_tag])
    if index_url:
        command.extend(["--index-url", index_url])
    for link in find_links:
        command.extend(["--find-links", link])
    if no_deps:
        command.append("--no-deps")
    command.append(requirement)

    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=180, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PyMobileError(f"Could not download Android wheel for {requirement!r}: {exc}") from exc

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[-700:]
        norm = _requirement_name(requirement)
        spec_note = (
            f" ({SUPPORTED_NATIVE_PACKAGES[norm].summary})"
            if norm in SUPPORTED_NATIVE_PACKAGES
            else ""
        )
        raise PyMobileError(
            f"Could not resolve Android wheel for {requirement!r}{spec_note}: {detail}",
            hint=(
                "Pass a local Android .whl path (`pymobile wheels add ./path/to.whl`), "
                "a wheelhouse (`--find-links ./wheelhouse`), or a custom `--index-url`."
            ),
        )
    wheels = sorted(dest_dir.glob("*.whl"))
    if not wheels:
        raise PyMobileError(f"pip returned no wheels for {requirement!r}")
    return wheels


def add_wheel(
    project_or_root: Path | ProjectConfig,
    spec_or_path: str,
    *,
    abis: Sequence[str] | None = None,
    index_url: str | None = None,
    find_links: Sequence[str] = (),
    no_deps: bool = False,
) -> list[WheelInfo]:
    """Add a native Android wheel (file path or requirement) to the project."""
    root, config = _load_project_root(project_or_root)
    target_abis = tuple(abis or config.abis)
    toml_path = _config_file_for(root)
    added: list[WheelInfo] = []
    config_entries = list(config.wheels)

    candidate = Path(spec_or_path).expanduser()
    if not candidate.is_absolute():
        rel_candidate = (root / candidate).resolve()
        if rel_candidate.exists():
            candidate = rel_candidate

    if candidate.is_file() and candidate.suffix.lower() == ".whl":
        info = inspect_wheel(
            candidate,
            target_abis=(*target_abis, "arm64-v8a", "x86_64"),
            min_sdk=config.effective_min_sdk,
        )
        # Ensure requested target ABIs match unless universal.
        if "any" not in info.abis and not (set(info.abis) & set(target_abis)):
            raise PyMobileError(
                f"Wheel {candidate.name} targets {', '.join(info.abis)}, "
                f"but project builds for {', '.join(target_abis)}"
            )
        stored = _copy_wheel_into_project(candidate, root, info)
        rel_entry = stored.relative_to(root).as_posix()
        if rel_entry not in config_entries:
            config_entries.append(rel_entry)
        added.append(
            WheelInfo(
                path=stored,
                name=info.name,
                version=info.version,
                python_tags=info.python_tags,
                abi_tags=info.abi_tags,
                platform_tags=info.platform_tags,
                abis=info.abis,
                android_api=info.android_api,
                purelib=info.purelib,
                so_entries=info.so_entries,
                alignment_issues=info.alignment_issues,
            )
        )
    elif candidate.is_dir():
        wheel_files = sorted(candidate.glob("*.whl"))
        if not wheel_files:
            raise PyMobileError(f"No .whl files found in {candidate}")
        for whl in wheel_files:
            added.extend(
                add_wheel(
                    root,
                    str(whl),
                    abis=target_abis,
                    index_url=index_url,
                    find_links=find_links,
                    no_deps=no_deps,
                )
            )
        return added
    else:
        if spec_or_path.endswith(".whl"):
            raise PyMobileError(f"Wheel file not found: {spec_or_path}")
        # Package requirement: check existing local wheelhouse/wheels dir or download via pip.
        norm_name = _requirement_name(spec_or_path)
        local_links = [str(_wheels_dir(root))] if _wheels_dir(root).is_dir() else []
        local_links.extend(find_links)
        for abi in target_abis:
            with tempfile.TemporaryDirectory(prefix="pymobile-wheel-dl-") as tmp:
                downloaded = _pip_download_android_wheel(
                    spec_or_path,
                    Path(tmp),
                    abi=abi,
                    min_sdk=config.effective_min_sdk,
                    index_url=index_url,
                    find_links=local_links,
                    no_deps=no_deps,
                )
                for whl in downloaded:
                    info = inspect_wheel(
                        whl,
                        target_abis=(abi,),
                        min_sdk=config.effective_min_sdk,
                    )
                    stored = _copy_wheel_into_project(whl, root, info)
                    added.append(
                        WheelInfo(
                            path=stored,
                            name=info.name,
                            version=info.version,
                            python_tags=info.python_tags,
                            abi_tags=info.abi_tags,
                            platform_tags=info.platform_tags,
                            abis=info.abis,
                            android_api=info.android_api,
                            purelib=info.purelib,
                            so_entries=info.so_entries,
                            alignment_issues=info.alignment_issues,
                        )
                    )
        if spec_or_path not in config_entries and norm_name not in {
            _requirement_name(item) for item in config_entries if not item.endswith(".whl")
        }:
            config_entries.append(spec_or_path)

    _update_toml_list_key(toml_path, "wheels", config_entries)
    return added


def remove_wheel(project_or_root: Path | ProjectConfig, target: str) -> list[str]:
    """Remove matching wheel entries from ``pymobile.toml`` and project ``wheels/``."""
    root, config = _load_project_root(project_or_root)
    toml_path = _config_file_for(root)
    target_dist = Path(target).name.split("-")[0] if target.endswith(".whl") else target
    norm_target = normalize_package_name(target_dist)

    removed: list[str] = []
    kept: list[str] = []
    for entry in config.wheels:
        entry_name = (
            normalize_package_name(Path(entry).name.split("-")[0])
            if entry.endswith(".whl")
            else _requirement_name(entry)
        )
        if entry == target or entry_name == norm_target or Path(entry).name == target:
            removed.append(entry)
            wheel_file = (root / entry).resolve()
            if wheel_file.is_file() and wheel_file.is_relative_to(root):
                wheel_file.unlink()
        else:
            kept.append(entry)

    # Also remove orphaned wheels in wheels/ matching distribution name.
    wheels_root = _wheels_dir(root)
    if wheels_root.is_dir():
        for whl in sorted(wheels_root.rglob("*.whl")):
            dist = normalize_package_name(whl.name.split("-")[0])
            if dist == norm_target or whl.name == target:
                rel = whl.relative_to(root).as_posix()
                if rel not in removed:
                    removed.append(rel)
                whl.unlink()

    if removed:
        _update_toml_list_key(toml_path, "wheels", kept)
    return removed


def _resolve_wheel_files_for_entry(config: ProjectConfig, entry: str, abi: str) -> list[Path]:
    """Find ``.whl`` files in the project matching ``entry`` for ``abi``."""
    candidate = Path(entry)
    if not candidate.is_absolute():
        candidate = (config.root / candidate).resolve()
    if entry.endswith(".whl"):
        if not candidate.is_file():
            raise PyMobileError(
                f"Configured wheel not found: {entry}",
                hint=f"Run `pymobile wheels add {entry}` or fix `wheels` in {CONFIG_FILENAME}.",
            )
        return [candidate]

    norm = _requirement_name(entry)
    found: list[Path] = []
    wheels_root = _wheels_dir(config.root)
    search_dirs = [wheels_root / abi, wheels_root / "any", wheels_root]
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for whl in sorted(directory.glob("*.whl")):
            if normalize_package_name(whl.name.split("-")[0]) == norm:
                found.append(whl)
    return found


def list_wheels(config: ProjectConfig) -> list[WheelInfo]:
    """Inspect all wheels stored in the project's ``wheels/`` directory or config."""
    seen: set[Path] = set()
    infos: list[WheelInfo] = []
    for entry in config.wheels:
        for abi in config.abis:
            for whl in _resolve_wheel_files_for_entry(config, entry, abi):
                resolved = whl.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                infos.append(
                    inspect_wheel(
                        resolved,
                        target_abis=config.abis,
                        min_sdk=config.effective_min_sdk,
                    )
                )
    wheels_root = _wheels_dir(config.root)
    if wheels_root.is_dir():
        for whl in sorted(wheels_root.rglob("*.whl")):
            resolved = whl.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            infos.append(
                inspect_wheel(
                    resolved,
                    target_abis=(*config.abis, "arm64-v8a", "x86_64"),
                    min_sdk=config.effective_min_sdk,
                )
            )
    return infos


def check_wheels(config: ProjectConfig) -> list[WheelCheckResult]:
    """Validate configured wheel entries against ABIs, Python 3.14, and 16 KB alignment."""
    results: list[WheelCheckResult] = []
    for entry in config.wheels:
        warnings: list[str] = []
        missing_abis: list[str] = []
        matched_files: list[str] = []
        try:
            for abi in config.abis:
                paths = _resolve_wheel_files_for_entry(config, entry, abi)
                if not paths:
                    missing_abis.append(abi)
                    continue
                for whl in paths:
                    info = inspect_wheel(
                        whl,
                        target_abis=(abi,),
                        min_sdk=config.effective_min_sdk,
                    )
                    matched_files.append(f"{abi}:{whl.name}")
                    for issue in info.alignment_issues:
                        warnings.append(f"{whl.name}: {issue}")
        except PyMobileError as exc:
            results.append(WheelCheckResult(entry, False, str(exc)))
            continue
        if missing_abis:
            results.append(
                WheelCheckResult(
                    entry,
                    False,
                    f"missing wheel for ABI(s): {', '.join(missing_abis)}",
                    tuple(warnings),
                )
            )
        else:
            results.append(
                WheelCheckResult(
                    entry,
                    True,
                    "ready: " + ", ".join(matched_files),
                    tuple(warnings),
                )
            )
    return results


def _extension_module_name(archive_member: str) -> str | None:
    """Return dotted Python module name if ``archive_member`` is a CPython extension ``.so``."""
    posix = PurePosixPath(archive_member)
    filename = posix.name
    if not filename.endswith(".so"):
        return None
    # Support libraries live in *.libs/ or start with lib... without Python ABI tag.
    if any(part.endswith(".libs") for part in posix.parts):
        return None
    if filename.startswith("lib") and ".cpython-" not in filename and ".abi3" not in filename:
        return None
    # Strip .cpython-314-aarch64-linux-android.so / .abi3.so / .so
    stem = filename.split(".", 1)[0]
    parts = [*posix.parts[:-1], stem]
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(part.isidentifier() for part in parts):
        return None
    return ".".join(parts)


_SITECUSTOMIZE_BOOTSTRAP = """# Generated by PyMobile for native Android extension loading.
import os as _os
try:
    from pymobile.core.wheel_loader import install_wheel_loader as _install_wheels
    _install_wheels()
except Exception:
    pass
"""


def prepare_wheels(config: ProjectConfig, workdir: Path) -> PreparedWheels:
    """Extract configured native/universal wheels for APK packaging.

    Pure-Python code and package data are staged into ``assets`` under
    ``assets/app/``. Shared libraries (``.so``) are extracted per ABI into
    ``native_libs[abi]``: CPython extension modules are mapped to
    ``libpyext__<module>.so`` with an accompanying manifest
    (``_pymobile_native_wheels.json``) so Android's ``nativeLibraryDir``
    exposes them with executable SELinux permissions.
    """
    assets: dict[str, Path] = {}
    native_libs: dict[str, dict[str, Path]] = {abi: {} for abi in config.abis}
    extensions: dict[str, dict[str, str]] = {abi: {} for abi in config.abis}
    warnings: list[str] = []
    extra_assets: dict[str, bytes] = {}

    if not config.wheels:
        return PreparedWheels(assets, native_libs, extensions, warnings, extra_assets)

    stage = workdir / "wheels-stage"
    stage.mkdir(parents=True, exist_ok=True)

    for abi in config.abis:
        abi_stage = stage / abi
        abi_lib_stage = stage / "lib" / abi
        abi_stage.mkdir(parents=True, exist_ok=True)
        abi_lib_stage.mkdir(parents=True, exist_ok=True)

        for entry in config.wheels:
            wheel_paths = _resolve_wheel_files_for_entry(config, entry, abi)
            if not wheel_paths:
                raise PyMobileError(
                    f"No Android wheel found for {entry!r} ({abi})",
                    hint=f"Run `pymobile wheels add {entry} --abi {abi}` first.",
                )
            for whl in wheel_paths:
                info = inspect_wheel(
                    whl,
                    target_abis=(abi,),
                    min_sdk=config.effective_min_sdk,
                )
                for issue in info.alignment_issues:
                    warnings.append(
                        f"{whl.name} ({abi}): {issue} — may fail to load on 16 KB page devices"
                    )
                with zipfile.ZipFile(whl) as archive:
                    for member in archive.infolist():
                        if member.is_dir():
                            continue
                        rel = PurePosixPath(member.filename)
                        if any(part == "__pycache__" for part in rel.parts):
                            continue
                        data = archive.read(member.filename)
                        if rel.suffix.lower() == ".so":
                            mod_name = _extension_module_name(member.filename)
                            if mod_name is not None:
                                lib_name = mangle_extension_filename(mod_name)
                                extensions[abi][mod_name] = lib_name
                            else:
                                lib_name = rel.name
                                if not lib_name.startswith("lib"):
                                    lib_name = f"lib{lib_name}"
                            lib_file = abi_lib_stage / lib_name
                            lib_file.write_bytes(data)
                            native_libs[abi][lib_name] = lib_file
                        else:
                            out_file = abi_stage / rel.as_posix()
                            out_file.parent.mkdir(parents=True, exist_ok=True)
                            out_file.write_bytes(data)
                            assets[f"assets/app/{rel.as_posix()}"] = out_file

    # Write combined extension map when any ABI has native extension modules.
    merged_extensions: dict[str, str] = {}
    for abi_map in extensions.values():
        merged_extensions.update(abi_map)
    if merged_extensions:
        extra_assets[f"assets/app/{MANIFEST_FILENAME}"] = json.dumps(
            {"schema": 1, "extensions": dict(sorted(merged_extensions.items()))},
            indent=2,
            sort_keys=True,
        ).encode("utf-8")
        extra_assets["assets/python/lib/python3.14/sitecustomize.py"] = (
            _SITECUSTOMIZE_BOOTSTRAP.encode("utf-8")
        )

    return PreparedWheels(assets, native_libs, extensions, warnings, extra_assets)
