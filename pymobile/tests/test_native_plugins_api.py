"""Tests for the native plugin API (.aar, .so, AndroidManifest merging, and Python wrappers)."""

from __future__ import annotations

import ctypes
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from pymobile import App, Label, NativePlugin, Screen, StubBridge, cli, plugins
from pymobile.compiler.manifest import ANDROID_NS, build_manifest
from pymobile.compiler.native_plugins import (
    PLUGIN_MANIFEST_FILENAME,
    add_native_plugin,
    check_native_plugins,
    inspect_aar,
    load_native_plugin,
    prepare_native_plugins,
)
from pymobile.compiler.pipeline import BuildPipeline
from pymobile.core.bridge.android import AndroidBridge
from pymobile.core.config import load_config
from pymobile.errors import PyMobileError


def _make_minimal_elf64(machine: int, align: int = 0x4000) -> bytes:
    e_ident = b"\x7fELF\x02\x01\x01" + b"\x00" * 9
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        e_ident,
        3,
        machine,
        1,
        0,
        64,
        0,
        0,
        64,
        56,
        1,
        64,
        0,
        0,
    )
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 0, 0, 0, 0x1000, 0x1000, align)
    return header + phdr + b"\x00" * 128


def _create_project(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "pymobile.toml").write_text(
        "[app]\n"
        'name = "PluginDemo"\n'
        'package = "com.example.plugindemo"\n'
        'version = "1.0.0"\n'
        'abis = ["arm64-v8a"]\n',
        encoding="utf-8",
    )
    (root / "main.py").write_text(
        "from pymobile import App, Label, Screen\n\n"
        "class Home(Screen):\n"
        "    def build(self):\n"
        '        return Label("PluginDemo")\n\n'
        'App("PluginDemo").run(Home())\n',
        encoding="utf-8",
    )
    return root


def _write_aar(path: Path, files: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for member, data in files.items():
            archive.writestr(member, data)
    return path


def test_plugin_cli_scaffolds_manifest_java_and_python_wrapper(tmp_path: Path, capsys) -> None:
    proj = _create_project(tmp_path / "app")
    assert cli.main(["plugin", "add", "camera-kit", "--config", str(proj)]) == 0

    plugin_dir = proj / "plugins" / "camera-kit"
    assert (plugin_dir / PLUGIN_MANIFEST_FILENAME).is_file()
    assert (
        plugin_dir / "java" / "org" / "pymobile" / "plugin" / "camera_kit" / "CameraKitPlugin.java"
    ).is_file()
    assert (plugin_dir / "python" / "camera_kit.py").is_file()

    config = load_config(proj)
    assert config.native_plugins == ["plugins/camera-kit"]

    assert cli.main(["plugin", "list", "--config", str(proj)]) == 0
    assert "plugins/camera-kit" in capsys.readouterr().out

    assert cli.main(["plugin", "check", "--config", str(proj)]) == 0
    assert "camera-kit 0.1.0" in capsys.readouterr().out


def test_inspect_aar_extracts_jars_so_resources_and_substitutes_application_id(
    tmp_path: Path,
) -> None:
    aar_path = _write_aar(
        tmp_path / "sdk.aar",
        {
            "AndroidManifest.xml": (
                b'<manifest xmlns:android="http://schemas.android.com/apk/res/android" '
                b'package="com.vendor.sdk">\n'
                b'  <uses-permission android:name="android.permission.CAMERA" />\n'
                b'  <uses-feature android:name="android.hardware.camera.autofocus" '
                b'android:required="false" />\n'
                b"  <application>\n"
                b'    <service android:name="com.vendor.sdk.WorkerService" '
                b'android:exported="false" />\n'
                b'    <provider android:name="com.vendor.sdk.InitProvider" '
                b'android:authorities="${applicationId}.sdkinit" android:exported="false" />\n'
                b"  </application>\n"
                b"</manifest>\n"
            ),
            "classes.jar": b"PK\x03\x04fake-classes-jar",
            "libs/helper.jar": b"PK\x03\x04fake-helper-jar",
            "jni/arm64-v8a/libvendor.so": _make_minimal_elf64(183, 0x4000),
            "jni/x86_64/libvendor.so": _make_minimal_elf64(62, 0x4000),
            "res/values/sdk_strings.xml": b"<resources><string name='sdk'>1</string></resources>",
            "assets/sdk_model.bin": b"model-bytes",
        },
    )

    jars, libs, res_dirs, assets, manifest, warnings = inspect_aar(
        aar_path,
        abis=("arm64-v8a",),
        package_name="com.example.plugindemo",
        extract_to=tmp_path / "extract",
    )

    assert len(jars) == 2
    assert "libvendor.so" in libs["arm64-v8a"]
    assert "x86_64" not in libs
    assert len(res_dirs) == 1 and (res_dirs[0] / "values" / "sdk_strings.xml").is_file()
    assert "assets/sdk_model.bin" in assets
    assert "android.permission.CAMERA" in manifest.permissions
    assert {"name": "android.hardware.camera.autofocus", "required": "false"} in manifest.features
    xml_out = ET.tostring(manifest.application_elements[1], encoding="unicode")
    assert "com.example.plugindemo.sdkinit" in xml_out
    assert warnings == []


def test_inspect_aar_rejects_path_traversal_and_wrong_abi_elf(tmp_path: Path) -> None:
    bad_zip = _write_aar(tmp_path / "traversal.aar", {"../../evil.txt": b"nope"})
    with pytest.raises(PyMobileError, match="unsafe path"):
        inspect_aar(
            bad_zip,
            abis=("arm64-v8a",),
            package_name="com.example.app",
            extract_to=tmp_path / "ext1",
        )

    wrong_elf = _write_aar(
        tmp_path / "wrong_abi.aar",
        {"jni/arm64-v8a/libbad.so": _make_minimal_elf64(62, 0x4000)},
    )
    with pytest.raises(PyMobileError, match="ELF machine"):
        inspect_aar(
            wrong_elf,
            abis=("arm64-v8a",),
            package_name="com.example.app",
            extract_to=tmp_path / "ext2",
        )


def test_plugin_with_aar_so_manifest_and_python_wrapper_packages_into_apk(
    tmp_path: Path,
) -> None:
    proj = _create_project(tmp_path / "app")
    plugin_dir = proj / "plugins" / "payments"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "python").mkdir()
    (plugin_dir / "jni" / "arm64-v8a").mkdir(parents=True)

    _write_aar(
        plugin_dir / "vendor.aar",
        {
            "classes.jar": b"PK\x03\x04classes",
            "jni/arm64-v8a/libpaycore.so": _make_minimal_elf64(183, 0x4000),
            "AndroidManifest.xml": (
                b'<manifest xmlns:android="http://schemas.android.com/apk/res/android">\n'
                b'  <uses-permission android:name="android.permission.NFC" />\n'
                b"  <application>\n"
                b'    <meta-data android:name="com.pay.ENV" android:value="prod" />\n'
                b"  </application>\n"
                b"</manifest>\n"
            ),
        },
    )
    (plugin_dir / "jni" / "arm64-v8a" / "libbridge_extra.so").write_bytes(
        _make_minimal_elf64(183, 0x1000)
    )
    (plugin_dir / "python" / "payments_sdk.py").write_text(
        "from pymobile import NativePlugin\n\n"
        "class PaymentsPlugin(NativePlugin):\n"
        '    name = "payments"\n'
        '    java_class = "com.pay.Sdk"\n',
        encoding="utf-8",
    )
    (plugin_dir / PLUGIN_MANIFEST_FILENAME).write_text(
        'name = "payments"\n'
        'version = "2.1.0"\n'
        'permissions = ["INTERNET"]\n'
        'aar = ["vendor.aar"]\n'
        'python = "python"\n\n'
        "[libs]\n"
        'arm64-v8a = ["jni/arm64-v8a/libbridge_extra.so"]\n\n'
        "[manifest]\n"
        "[[manifest.receivers]]\n"
        'name = "com.pay.InstallReceiver"\n'
        "exported = false\n"
        'actions = ["com.pay.ACTION_READY"]\n',
        encoding="utf-8",
    )

    add_native_plugin(proj, "plugins/payments")
    config = load_config(proj)
    results = check_native_plugins(config, tmp_path / "chk")
    assert len(results) == 1 and results[0].ok is True
    assert any("0x1000" in w for w in results[0].warnings)

    prepared = prepare_native_plugins(config, tmp_path / "prep")
    manifest_xml = build_manifest(config, plugin_manifest=prepared.manifest)
    root = ET.fromstring(manifest_xml)
    perm_names = {el.get(f"{{{ANDROID_NS}}}name") for el in root.findall("uses-permission")}
    assert {"android.permission.INTERNET", "android.permission.NFC"} <= perm_names
    receiver_names = {el.get(f"{{{ANDROID_NS}}}name") for el in root.findall(".//receiver")}
    assert "com.pay.InstallReceiver" in receiver_names

    build_res = BuildPipeline(config, use_cache=False).run()
    with zipfile.ZipFile(build_res.apk) as apk:
        entries = set(apk.namelist())
        assert "lib/arm64-v8a/libpaycore.so" in entries
        assert "lib/arm64-v8a/libbridge_extra.so" in entries
        assert "assets/app/payments_sdk.py" in entries


def test_plugin_rejects_min_sdk_higher_than_project(tmp_path: Path) -> None:
    proj = _create_project(tmp_path / "app")
    plugin_dir = proj / "plugins" / "future"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / PLUGIN_MANIFEST_FILENAME).write_text(
        'name = "future"\nversion = "1.0.0"\nmin_sdk = 35\n',
        encoding="utf-8",
    )
    with pytest.raises(PyMobileError, match="min_sdk=35"):
        load_native_plugin(plugin_dir, config=load_config(proj), workdir=tmp_path / "work")


def test_native_plugin_python_wrapper_calls_stub_android_and_ctypes_library(
    tmp_path: Path,
) -> None:
    class DemoSdk(NativePlugin):
        name = "demo-sdk"
        java_class = "com.example.DemoSdk"
        native_library = "c"
        permissions = ("CAMERA",)

        def greet(self, who: str) -> str:
            return str(self.call_java("greet", who))

    class _Home(Screen):
        def build(self):
            return Label("Demo")

    sdk = DemoSdk()
    bridge = StubBridge(grant_permissions=True)
    bridge.register_plugin_handler("demo-sdk", "greet", lambda who: f"hi:{who}")
    app = App("Demo", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    plugins.clear()
    plugins.register(sdk)
    try:
        app.run(_Home())
        assert sdk.ensure_permissions() == {"android.permission.CAMERA": True}
        assert sdk.greet("world") == "hi:world"
        calls = bridge.calls_named("call_native_plugin")
        assert len(calls) == 1
        assert calls[0].kwargs["java_class"] == "com.example.DemoSdk"
        assert calls[0].kwargs["method"] == "greet"
    finally:
        app.stop()
        plugins.clear()

    # Verify AndroidBridge forwards call_native_plugin to its Java service invoker.
    recorded: list[tuple[str, str, tuple[object, ...]]] = []
    android_bridge = AndroidBridge.with_native(
        None,
        service_invoker=lambda cls, m, *args: (recorded.append((cls, m, args)), "native-ok")[1],
    )
    assert (
        android_bridge.call_native_plugin("demo-sdk", "com.example.DemoSdk", "greet", ("a",))
        == "native-ok"
    )
    assert recorded == [("com.example.DemoSdk", "greet", ("a",))]

    # Verify load_native_library loads a real shared library from search_dirs via ctypes.
    libc_path = Path("/lib/x86_64-linux-gnu/libc.so.6")
    if libc_path.is_file():
        lib_dir = tmp_path / "native_libs"
        lib_dir.mkdir()
        fake_so = lib_dir / "libdemo.so"
        fake_so.symlink_to(libc_path)

        class LibPlugin(NativePlugin):
            name = "lib-plugin"
            native_library = "demo"

        loaded = LibPlugin().load_native_library(search_dirs=[lib_dir])
        assert isinstance(loaded, ctypes.CDLL)
