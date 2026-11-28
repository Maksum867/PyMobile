"""Runtime loader for native Python extension modules packaged in Android APKs.

Android's package manager only extracts shared libraries placed in ``lib/<abi>/``
with ``lib*.so`` filenames into the app's executable ``nativeLibraryDir``.
CPython extension modules (such as ``numpy._core._multiarray_umath`` or
``PIL._imaging``) are therefore shipped under ``lib/<abi>/libpyext__*.so`` and
mapped back to their dotted module names via ``_pymobile_native_wheels.json``.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

__all__ = [
    "MANIFEST_FILENAME",
    "NativeWheelFinder",
    "find_native_lib_dir",
    "install_wheel_loader",
    "mangle_extension_filename",
]

MANIFEST_FILENAME = "_pymobile_native_wheels.json"


def mangle_extension_filename(module_name: str) -> str:
    """Turn a dotted module name into an Android-extractable ``lib*.so`` filename."""
    safe = module_name.replace(".", "__")
    return f"libpyext__{safe}.so"


def find_native_lib_dir() -> Path | None:
    """Locate the directory containing extracted ``lib*.so`` binaries."""
    explicit = os.environ.get("PYMOBILE_NATIVE_LIB_DIR", "").strip()
    if explicit:
        candidate = Path(explicit)
        if candidate.is_dir():
            return candidate

    # On Android, libpymobile.so (and libpython3.14.so) are already mapped from
    # nativeLibraryDir; scanning /proc/self/maps finds the exact directory
    # without requiring any extra JNI calls.
    maps_path = Path("/proc/self/maps")
    if maps_path.is_file():
        try:
            for line in maps_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "libpymobile.so" in line or "libpython3.14.so" in line:
                    path_part = line.strip().split()[-1]
                    if path_part.startswith("/"):
                        parent = Path(path_part).parent
                        if parent.is_dir():
                            return parent
        except OSError:
            pass
    return None


class NativeWheelFinder(importlib.abc.MetaPathFinder):
    """Resolves mapped native extension modules from Android ``nativeLibraryDir``."""

    def __init__(self, mapping: dict[str, str], lib_dir: Path) -> None:
        self._mapping = dict(mapping)
        self._lib_dir = lib_dir

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None,
        target: object = None,
    ) -> importlib.machinery.ModuleSpec | None:
        del path, target
        filename = self._mapping.get(fullname)
        if not filename:
            return None
        library = self._lib_dir / filename
        if not library.is_file():
            return None
        loader = importlib.machinery.ExtensionFileLoader(fullname, str(library))
        return importlib.util.spec_from_file_location(
            fullname,
            str(library),
            loader=loader,
            submodule_search_locations=None,
        )


def _locate_manifest(search_dirs: Sequence[Path] | None = None) -> Path | None:
    candidates: list[Path] = []
    if search_dirs:
        candidates.extend(Path(d) for d in search_dirs)
    env_app = os.environ.get("ANDROID_APP_PATH", "").strip()
    if env_app:
        candidates.append(Path(env_app))
    candidates.append(Path.cwd())
    candidates.extend(Path(entry) for entry in sys.path if entry)
    seen: set[Path] = set()
    for directory in candidates:
        if directory in seen:
            continue
        seen.add(directory)
        manifest = directory / MANIFEST_FILENAME
        if manifest.is_file():
            return manifest
    return None


def install_wheel_loader(
    *,
    manifest_path: Path | None = None,
    lib_dir: Path | None = None,
) -> NativeWheelFinder | None:
    """Install :class:`NativeWheelFinder` on ``sys.meta_path`` when a manifest exists."""
    manifest = manifest_path or _locate_manifest()
    if manifest is None or not manifest.is_file():
        return None
    try:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    mapping = payload.get("extensions") if isinstance(payload, dict) else None
    if not isinstance(mapping, dict) or not mapping:
        return None
    resolved_lib_dir = lib_dir or find_native_lib_dir()
    if resolved_lib_dir is None:
        return None
    normalized = {str(k): str(v) for k, v in mapping.items()}
    for existing in sys.meta_path:
        if isinstance(existing, NativeWheelFinder) and existing._lib_dir == resolved_lib_dir:
            existing._mapping.update(normalized)
            return existing
    finder = NativeWheelFinder(normalized, resolved_lib_dir)
    sys.meta_path.insert(0, finder)
    return finder
