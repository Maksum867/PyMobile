"""Native Android plugin packaging: ``.aar`` / ``.so`` / manifest / Python wrappers.

A native plugin extends a PyMobile app with Android AAR archives, JARs, Java
sources, ABI-specific ``.so`` shared libraries, AndroidManifest components
(services, receivers, activities, providers, metadata, permissions), and a
Python wrapper module built on :class:`pymobile.core.plugins.NativePlugin`.
"""

from __future__ import annotations

import shutil
import stat
import struct
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from ..core.config import CONFIG_FILENAME, ProjectConfig, load_config
from ..errors import PyMobileError
from ..log import get_logger
from .backends.native import ANDROID_16KB_PAGE_ALIGN, elf_load_alignments_bytes
from .wheels import _update_toml_list_key

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib  # type: ignore[no-redef]

__all__ = [
    "ANDROID_NS",
    "LoadedNativePlugin",
    "PLUGIN_MANIFEST_FILENAME",
    "PluginCheckResult",
    "PluginManifestAdditions",
    "PreparedPlugins",
    "add_native_plugin",
    "check_native_plugins",
    "inspect_aar",
    "load_native_plugin",
    "prepare_native_plugins",
    "scaffold_native_plugin",
]

_log = get_logger("compiler.native_plugins")

PLUGIN_MANIFEST_FILENAME = "pymobile-plugin.toml"
ANDROID_NS = "http://schemas.android.com/apk/res/android"
_ANDROID_ATTR = f"{{{ANDROID_NS}}}"

_ELF_MACHINES = {
    "arm64-v8a": 183,  # EM_AARCH64
    "x86_64": 62,  # EM_X86_64
}


@dataclass(slots=True)
class PluginManifestAdditions:
    """AndroidManifest.xml declarations contributed by native plugins."""

    permissions: list[str] = field(default_factory=list)
    features: list[dict[str, str]] = field(default_factory=list)
    queries: list[ET.Element] = field(default_factory=list)
    application_elements: list[ET.Element] = field(default_factory=list)

    def merge(self, other: PluginManifestAdditions) -> None:
        """Merge ``other`` into ``self`` while preserving order and deduplicating permissions."""
        for perm in other.permissions:
            if perm not in self.permissions:
                self.permissions.append(perm)
        seen_features = {(item.get("name", ""), item.get("required", "")) for item in self.features}
        for feat in other.features:
            key = (feat.get("name", ""), feat.get("required", ""))
            if key not in seen_features:
                seen_features.add(key)
                self.features.append(dict(feat))
        self.queries.extend(other.queries)
        self.application_elements.extend(other.application_elements)


@dataclass(slots=True)
class LoadedNativePlugin:
    """Resolved native plugin ready for Java/NDK/manifest/asset packaging."""

    name: str
    version: str
    root: Path
    package: str
    min_sdk: int | None
    jars: list[Path]
    java_files: list[Path]
    native_libs: dict[str, dict[str, Path]]
    res_dirs: list[Path]
    assets: dict[str, Path]
    manifest: PluginManifestAdditions
    warnings: list[str]


@dataclass(slots=True)
class PreparedPlugins:
    """Merged native plugin outputs passed to :class:`NativeBackend` and :class:`BuildPipeline`."""

    jars: list[Path] = field(default_factory=list)
    java_files: list[Path] = field(default_factory=list)
    native_libs: dict[str, dict[str, Path]] = field(default_factory=dict)
    res_dirs: list[Path] = field(default_factory=list)
    assets: dict[str, Path] = field(default_factory=dict)
    manifest: PluginManifestAdditions = field(default_factory=PluginManifestAdditions)
    warnings: list[str] = field(default_factory=list)
    plugins: list[LoadedNativePlugin] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PluginCheckResult:
    """Validation summary for one configured native plugin."""

    entry: str
    ok: bool
    detail: str
    warnings: tuple[str, ...] = ()


def _safe_resolve_under(base: Path, rel_str: str) -> Path:
    candidate = (base / rel_str).resolve()
    base_resolved = base.resolve()
    if candidate != base_resolved and not candidate.is_relative_to(base_resolved):
        raise PyMobileError(f"Plugin path escapes plugin directory: {rel_str!r}")
    return candidate


def _normalize_permission(name: str) -> str:
    clean = name.strip()
    if "." not in clean:
        return f"android.permission.{clean}"
    return clean


def _substitute_placeholders(text: str, package_name: str) -> str:
    return text.replace("${applicationId}", package_name)


def _rewrite_element_placeholders(elem: ET.Element, package_name: str) -> ET.Element:
    clone = ET.fromstring(
        _substitute_placeholders(ET.tostring(elem, encoding="unicode"), package_name)
    )
    return clone


def _parse_manifest_snippet(
    xml_text: str, *, package_name: str, source_name: str
) -> PluginManifestAdditions:
    """Extract permissions, features, queries and ``<application>`` children from manifest XML."""
    additions = PluginManifestAdditions()
    substituted = _substitute_placeholders(xml_text, package_name)
    try:
        root = ET.fromstring(substituted)
    except ET.ParseError as exc:
        raise PyMobileError(f"Invalid AndroidManifest XML in {source_name}: {exc}") from exc

    for perm in root.findall("uses-permission"):
        name = perm.get(f"{_ANDROID_ATTR}name") or perm.get("android:name")
        if name:
            norm = _normalize_permission(name)
            if norm not in additions.permissions:
                additions.permissions.append(norm)

    for feat in root.findall("uses-feature"):
        name = feat.get(f"{_ANDROID_ATTR}name") or feat.get("android:name")
        required = feat.get(f"{_ANDROID_ATTR}required") or feat.get("android:required") or "true"
        if name:
            additions.features.append({"name": name, "required": required})

    for queries in root.findall("queries"):
        additions.queries.append(_rewrite_element_placeholders(queries, package_name))

    app_node = root.find("application")
    if app_node is not None:
        app_tags = {"service", "receiver", "activity", "provider", "meta-data", "uses-library"}
        for child in list(app_node):
            if child.tag in app_tags:
                additions.application_elements.append(
                    _rewrite_element_placeholders(child, package_name)
                )
    elif root.tag in {"service", "receiver", "activity", "provider", "meta-data", "uses-library"}:
        additions.application_elements.append(_rewrite_element_placeholders(root, package_name))

    return additions


def _check_so_binary(path: Path, abi: str, source_label: str) -> list[str]:
    data = path.read_bytes()
    warnings: list[str] = []
    if len(data) >= 20 and data[:4] == b"\x7fELF" and data[5] == 1:
        machine = int(struct.unpack_from("<H", data, 18)[0])
        expected = _ELF_MACHINES.get(abi)
        if expected is not None and machine != expected:
            raise PyMobileError(
                f"{source_label} ({path.name}) ELF machine {machine} does not match {abi}",
                hint="Provide an .so compiled for the target Android ABI.",
            )
    alignments = elf_load_alignments_bytes(data)
    if alignments and min(alignments) < ANDROID_16KB_PAGE_ALIGN:
        warnings.append(
            f"{source_label} ({abi}/{path.name}): PT_LOAD aligned to "
            f"{min(alignments):#x}, expected 0x4000 (16 KB)"
        )
    return warnings


def inspect_aar(
    aar_path: Path,
    *,
    abis: Sequence[str],
    package_name: str,
    extract_to: Path,
) -> tuple[
    list[Path],
    dict[str, dict[str, Path]],
    list[Path],
    dict[str, Path],
    PluginManifestAdditions,
    list[str],
]:
    """Extract and validate an Android ``.aar`` archive."""
    aar_path = Path(aar_path)
    if not aar_path.is_file():
        raise PyMobileError(f"Android AAR archive not found: {aar_path}")

    extract_to.mkdir(parents=True, exist_ok=True)
    jars: list[Path] = []
    native_libs: dict[str, dict[str, Path]] = {abi: {} for abi in abis}
    res_dirs: list[Path] = []
    assets: dict[str, Path] = {}
    manifest = PluginManifestAdditions()
    warnings: list[str] = []

    try:
        with zipfile.ZipFile(aar_path) as archive:
            for info in archive.infolist():
                posix = PurePosixPath(info.filename)
                if posix.is_absolute() or ".." in posix.parts:
                    raise PyMobileError(
                        f"AAR {aar_path.name} contains unsafe path: {info.filename}"
                    )
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise PyMobileError(f"AAR {aar_path.name} contains a symlink: {info.filename}")
                if info.is_dir():
                    continue

                data = archive.read(info.filename)
                if info.filename == "AndroidManifest.xml":
                    manifest.merge(
                        _parse_manifest_snippet(
                            data.decode("utf-8", errors="replace"),
                            package_name=package_name,
                            source_name=aar_path.name,
                        )
                    )
                elif info.filename == "classes.jar" or (
                    len(posix.parts) == 2
                    and posix.parts[0] == "libs"
                    and posix.suffix.lower() == ".jar"
                ):
                    out = extract_to / "jars" / posix.name
                    if out.exists():
                        out = extract_to / "jars" / f"{aar_path.stem}-{posix.name}"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data)
                    jars.append(out)
                elif (
                    len(posix.parts) == 3
                    and posix.parts[0] == "jni"
                    and posix.suffix.lower() == ".so"
                ):
                    abi = posix.parts[1]
                    if abi in native_libs:
                        out = extract_to / "jni" / abi / posix.name
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(data)
                        warnings.extend(_check_so_binary(out, abi, aar_path.name))
                        native_libs[abi][posix.name] = out
                elif posix.parts[0] == "res" and len(posix.parts) >= 2:
                    out = extract_to / "res" / posix.relative_to("res").as_posix()
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data)
                    res_root = extract_to / "res"
                    if res_root not in res_dirs:
                        res_dirs.append(res_root)
                elif posix.parts[0] == "assets" and len(posix.parts) >= 2:
                    rel_asset = posix.relative_to("assets").as_posix()
                    out = extract_to / "assets" / rel_asset
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data)
                    assets[f"assets/{rel_asset}"] = out
    except zipfile.BadZipFile as exc:
        raise PyMobileError(f"Corrupt AAR archive {aar_path.name}: {exc}") from exc

    return jars, native_libs, res_dirs, assets, manifest, warnings


def _build_component_element(tag: str, spec: dict[str, object], package_name: str) -> ET.Element:
    elem = ET.Element(tag)
    for key, value in spec.items():
        if key in {"actions", "categories", "intent_filters"}:
            continue
        attr_name = {
            "foreground_service_type": "foregroundServiceType",
            "stop_with_task": "stopWithTask",
            "grant_uri_permissions": "grantUriPermissions",
        }.get(key, key)
        if isinstance(value, bool):
            elem.set(f"android:{attr_name}", "true" if value else "false")
        else:
            elem.set(f"android:{attr_name}", _substitute_placeholders(str(value), package_name))

    actions = spec.get("actions")
    categories = spec.get("categories")
    if isinstance(actions, list) and actions:
        intent_filter = ET.SubElement(elem, "intent-filter")
        for action in actions:
            ET.SubElement(intent_filter, "action", {"android:name": str(action)})
        if isinstance(categories, list):
            for category in categories:
                ET.SubElement(intent_filter, "category", {"android:name": str(category)})
    return elem


def _parse_manifest_table(
    manifest_cfg: dict[str, object], *, plugin_root: Path, package_name: str, plugin_name: str
) -> PluginManifestAdditions:
    additions = PluginManifestAdditions()
    xml_entry = manifest_cfg.get("xml")
    if isinstance(xml_entry, str) and xml_entry.strip():
        xml_path = _safe_resolve_under(plugin_root, xml_entry)
        if not xml_path.is_file():
            raise PyMobileError(f"Plugin {plugin_name!r} manifest XML not found: {xml_entry}")
        additions.merge(
            _parse_manifest_snippet(
                xml_path.read_text(encoding="utf-8"),
                package_name=package_name,
                source_name=f"{plugin_name}:{xml_entry}",
            )
        )

    for tag, key in (
        ("service", "services"),
        ("receiver", "receivers"),
        ("activity", "activities"),
        ("provider", "providers"),
        ("meta-data", "meta_data"),
    ):
        items = manifest_cfg.get(key)
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict):
                    additions.application_elements.append(
                        _build_component_element(tag, entry, package_name)
                    )
    return additions


def load_native_plugin(
    plugin_path: Path,
    *,
    config: ProjectConfig,
    workdir: Path,
) -> LoadedNativePlugin:
    """Load and validate a native plugin directory or ``.aar`` archive."""
    resolved = Path(plugin_path)
    if not resolved.is_absolute():
        resolved = (config.root / resolved).resolve()
    if not resolved.exists():
        raise PyMobileError(
            f"Native plugin not found: {plugin_path}",
            hint=f"Check `native_plugins` in {CONFIG_FILENAME}.",
        )

    stage = workdir / "plugins-stage" / resolved.stem
    stage.mkdir(parents=True, exist_ok=True)

    # Direct .aar file path in native_plugins.
    if resolved.is_file() and resolved.suffix.lower() == ".aar":
        aar_jars, aar_libs, aar_res, aar_assets, aar_manifest, aar_warn = inspect_aar(
            resolved,
            abis=config.abis,
            package_name=config.package,
            extract_to=stage,
        )
        return LoadedNativePlugin(
            name=resolved.stem,
            version="0.0.0",
            root=resolved.parent,
            package="",
            min_sdk=None,
            jars=aar_jars,
            java_files=[],
            native_libs=aar_libs,
            res_dirs=aar_res,
            assets=aar_assets,
            manifest=aar_manifest,
            warnings=aar_warn,
        )

    if not resolved.is_dir():
        raise PyMobileError(f"Unsupported native plugin entry: {plugin_path}")

    manifest_toml = resolved / PLUGIN_MANIFEST_FILENAME
    if not manifest_toml.is_file():
        fallback = resolved / "plugin.toml"
        if fallback.is_file():
            manifest_toml = fallback
        else:
            raise PyMobileError(
                f"Plugin directory {resolved} is missing {PLUGIN_MANIFEST_FILENAME}",
                hint=f"Run `pymobile plugin add {resolved.name}` to scaffold a manifest.",
            )

    raw = tomllib.loads(manifest_toml.read_text(encoding="utf-8"))
    data = raw.get("plugin", raw) if isinstance(raw.get("plugin"), dict) else raw

    name = str(data.get("name") or resolved.name).strip()
    version = str(data.get("version") or "0.1.0").strip()
    java_package = str(data.get("package") or "").strip()
    min_sdk_raw = data.get("min_sdk")
    min_sdk = int(min_sdk_raw) if min_sdk_raw is not None else None
    if min_sdk is not None and min_sdk > config.effective_min_sdk:
        raise PyMobileError(
            f"Plugin {name!r} requires min_sdk={min_sdk}, "
            f"but project min_sdk is {config.effective_min_sdk}",
            hint=f"Raise min_sdk = {min_sdk} in {CONFIG_FILENAME}.",
        )

    jars: list[Path] = []
    java_files: list[Path] = []
    native_libs: dict[str, dict[str, Path]] = {abi: {} for abi in config.abis}
    res_dirs: list[Path] = []
    assets: dict[str, Path] = {}
    manifest = PluginManifestAdditions()
    warnings: list[str] = []

    for perm in data.get("permissions", []) or []:
        norm = _normalize_permission(str(perm))
        if norm not in manifest.permissions:
            manifest.permissions.append(norm)

    for feat in data.get("features", []) or []:
        if isinstance(feat, str):
            manifest.features.append({"name": feat, "required": "true"})
        elif isinstance(feat, dict) and feat.get("name"):
            manifest.features.append(
                {"name": str(feat["name"]), "required": str(feat.get("required", "true")).lower()}
            )

    manifest_section = data.get("manifest")
    if isinstance(manifest_section, dict):
        manifest.merge(
            _parse_manifest_table(
                manifest_section,
                plugin_root=resolved,
                package_name=config.package,
                plugin_name=name,
            )
        )

    for aar_rel in data.get("aar", []) or []:
        aar_path = _safe_resolve_under(resolved, str(aar_rel))
        a_jars, a_libs, a_res, a_assets, a_manifest, a_warn = inspect_aar(
            aar_path,
            abis=config.abis,
            package_name=config.package,
            extract_to=stage / "aar" / aar_path.stem,
        )
        jars.extend(a_jars)
        for abi, libs in a_libs.items():
            native_libs[abi].update(libs)
        res_dirs.extend(a_res)
        assets.update(a_assets)
        manifest.merge(a_manifest)
        warnings.extend(a_warn)

    for jar_rel in data.get("jars", []) or []:
        jar_path = _safe_resolve_under(resolved, str(jar_rel))
        if not jar_path.is_file():
            raise PyMobileError(f"Plugin {name!r} JAR not found: {jar_rel}")
        jars.append(jar_path)

    for java_rel in data.get("java", []) or []:
        java_target = _safe_resolve_under(resolved, str(java_rel))
        if java_target.is_file() and java_target.suffix == ".java":
            java_files.append(java_target)
        elif java_target.is_dir():
            java_files.extend(sorted(java_target.rglob("*.java")))
        else:
            raise PyMobileError(f"Plugin {name!r} Java source not found: {java_rel}")

    libs_section = data.get("libs") or {}
    if isinstance(libs_section, dict):
        for abi in config.abis:
            entries = libs_section.get(abi) or []
            for lib_rel in entries:
                lib_path = _safe_resolve_under(resolved, str(lib_rel))
                if not lib_path.is_file():
                    raise PyMobileError(
                        f"Plugin {name!r} native library not found for {abi}: {lib_rel}"
                    )
                warnings.extend(_check_so_binary(lib_path, abi, f"{name}:{lib_rel}"))
                native_libs[abi][lib_path.name] = lib_path

    python_entry = data.get("python")
    if isinstance(python_entry, str) and python_entry.strip():
        py_target = _safe_resolve_under(resolved, python_entry)
        if py_target.is_file() and py_target.suffix == ".py":
            assets[f"assets/app/{py_target.name}"] = py_target
        elif py_target.is_dir():
            for py_file in sorted(py_target.rglob("*")):
                if py_file.is_dir() or "__pycache__" in py_file.parts:
                    continue
                if py_file.suffix in {".pyc", ".pyo"}:
                    continue
                rel = py_file.relative_to(py_target).as_posix()
                assets[f"assets/app/{rel}"] = py_file
        else:
            raise PyMobileError(f"Plugin {name!r} Python wrapper not found: {python_entry}")

    res_entry = data.get("res")
    if isinstance(res_entry, str) and res_entry.strip():
        res_path = _safe_resolve_under(resolved, res_entry)
        if not res_path.is_dir():
            raise PyMobileError(f"Plugin {name!r} resource dir not found: {res_entry}")
        res_dirs.append(res_path)

    return LoadedNativePlugin(
        name=name,
        version=version,
        root=resolved,
        package=java_package,
        min_sdk=min_sdk,
        jars=jars,
        java_files=java_files,
        native_libs=native_libs,
        res_dirs=res_dirs,
        assets=assets,
        manifest=manifest,
        warnings=warnings,
    )


def prepare_native_plugins(config: ProjectConfig, workdir: Path) -> PreparedPlugins:
    """Load and merge all native plugins configured in ``config.native_plugins``."""
    prepared = PreparedPlugins(native_libs={abi: {} for abi in config.abis})
    for entry in config.native_plugins:
        loaded = load_native_plugin(Path(entry), config=config, workdir=workdir)
        prepared.plugins.append(loaded)
        prepared.jars.extend(loaded.jars)
        prepared.java_files.extend(loaded.java_files)
        for abi, libs in loaded.native_libs.items():
            prepared.native_libs.setdefault(abi, {}).update(libs)
        prepared.res_dirs.extend(loaded.res_dirs)
        prepared.assets.update(loaded.assets)
        prepared.manifest.merge(loaded.manifest)
        prepared.warnings.extend(loaded.warnings)
    return prepared


def check_native_plugins(config: ProjectConfig, workdir: Path) -> list[PluginCheckResult]:
    """Validate every configured native plugin without building an APK."""
    results: list[PluginCheckResult] = []
    for entry in config.native_plugins:
        try:
            loaded = load_native_plugin(Path(entry), config=config, workdir=workdir)
            so_count = sum(len(v) for v in loaded.native_libs.values())
            detail = (
                f"{loaded.name} {loaded.version}: "
                f"{len(loaded.jars)} jar(s), {len(loaded.java_files)} java, {so_count} .so"
            )
            results.append(PluginCheckResult(entry, True, detail, tuple(loaded.warnings)))
        except PyMobileError as exc:
            results.append(PluginCheckResult(entry, False, str(exc)))
    return results


def add_native_plugin(
    project_or_root: Path | ProjectConfig,
    path_or_name: str,
    *,
    java_package: str | None = None,
) -> Path:
    """Register an existing plugin/AAR or scaffold a new native plugin under ``plugins/``."""
    if isinstance(project_or_root, ProjectConfig):
        config = project_or_root
        root = config.root
    else:
        config = load_config(project_or_root)
        root = config.root

    toml_path = root / CONFIG_FILENAME
    if not toml_path.is_file():
        raise PyMobileError(f"No {CONFIG_FILENAME} found in {root}")

    candidate = Path(path_or_name)
    if not candidate.is_absolute():
        rel_candidate = (root / candidate).resolve()
        if rel_candidate.exists():
            candidate = rel_candidate

    if candidate.exists():
        # Copy external .aar into plugins/ or register relative path.
        if candidate.is_file() and candidate.suffix.lower() == ".aar":
            target_dir = root / "plugins"
            target_dir.mkdir(parents=True, exist_ok=True)
            dest = target_dir / candidate.name
            if candidate.resolve() != dest.resolve():
                shutil.copy2(candidate, dest)
            rel_entry = dest.relative_to(root).as_posix()
        elif candidate.is_dir():
            rel_entry = (
                candidate.relative_to(root).as_posix()
                if candidate.resolve().is_relative_to(root.resolve())
                else str(candidate)
            )
        else:
            raise PyMobileError(f"Unsupported native plugin target: {path_or_name}")
        target_path = candidate
    else:
        if path_or_name.endswith(".aar") or "/" in path_or_name or "\\" in path_or_name:
            raise PyMobileError(f"Native plugin path not found: {path_or_name}")
        target_path = scaffold_native_plugin(root, path_or_name, java_package=java_package)
        rel_entry = target_path.relative_to(root).as_posix()

    entries = list(config.native_plugins)
    if rel_entry not in entries:
        entries.append(rel_entry)
        _update_toml_list_key(toml_path, "native_plugins", entries)
    return target_path


def scaffold_native_plugin(
    project_root: Path,
    name: str,
    *,
    java_package: str | None = None,
) -> Path:
    """Create a native plugin skeleton under ``plugins/<name>/``."""
    clean_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name.strip()).strip(
        "_-"
    )
    if not clean_name:
        raise PyMobileError(f"Invalid plugin name: {name!r}")
    py_name = clean_name.replace("-", "_")
    class_prefix = "".join(part.capitalize() for part in py_name.split("_") if part) or "Custom"
    pkg = java_package or f"org.pymobile.plugin.{py_name}"
    pkg_rel = pkg.replace(".", "/")

    plugin_dir = project_root / "plugins" / clean_name
    java_dir = plugin_dir / "java" / pkg_rel
    python_dir = plugin_dir / "python"
    jni_dir = plugin_dir / "jni" / "arm64-v8a"
    java_dir.mkdir(parents=True, exist_ok=True)
    python_dir.mkdir(parents=True, exist_ok=True)
    jni_dir.mkdir(parents=True, exist_ok=True)

    (plugin_dir / PLUGIN_MANIFEST_FILENAME).write_text(
        f'name = "{clean_name}"\n'
        'version = "0.1.0"\n'
        f'package = "{pkg}"\n'
        "min_sdk = 24\n"
        "permissions = []\n"
        'java = ["java"]\n'
        'python = "python"\n'
        "aar = []\n"
        "\n"
        "[libs]\n"
        "arm64-v8a = []\n"
        "x86_64 = []\n",
        encoding="utf-8",
    )

    (java_dir / f"{class_prefix}Plugin.java").write_text(
        f"package {pkg};\n\n"
        f"public final class {class_prefix}Plugin {{\n"
        f"    private {class_prefix}Plugin() {{}}\n\n"
        "    public static String ping(String input) {\n"
        '        return "ok:" + (input == null ? "" : input);\n'
        "    }\n"
        "}\n",
        encoding="utf-8",
    )

    (python_dir / f"{py_name}.py").write_text(
        f'"""Python wrapper for the {clean_name} native plugin."""\n\n'
        "from __future__ import annotations\n\n"
        "from pymobile.core.plugins import NativePlugin\n\n\n"
        f"class {class_prefix}Plugin(NativePlugin):\n"
        f'    name = "{clean_name}"\n'
        f'    java_class = "{pkg}.{class_prefix}Plugin"\n\n'
        '    def ping(self, value: str = "hello") -> str:\n'
        '        return str(self.call_java("ping", value))\n',
        encoding="utf-8",
    )

    return plugin_dir
