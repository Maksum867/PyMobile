"""Tests for the experimental iOS backend (SwiftUI renderer + CPython iOS)."""

from __future__ import annotations

import json
import plistlib
from pathlib import Path
from typing import Any

from pymobile import (
    App,
    Button,
    Column,
    IosBridge,
    Label,
    Platform,
    Screen,
    current_platform,
    is_ios,
)
from pymobile.cli import main as cli_main
from pymobile.compiler.backends import EXPERIMENTAL_IOS_WARNING, IosBackend
from pymobile.core.config import ProjectConfig


class _IosDemoScreen(Screen):
    title = "iOS Demo"

    def build(self) -> Column:
        return Column(
            Label("Hello iOS"),
            Button("Tap iOS", id="ios-btn"),
        )


def test_ios_bridge_renders_json_trees_handles_events_and_invokes_swift_hooks(
    tmp_path: Path,
) -> None:
    invoked: list[tuple[str, str, tuple[Any, ...]]] = []

    def _swift_invoker(service: str, method: str, args: tuple[Any, ...]) -> Any:
        invoked.append((service, method, args))
        if service == "IosDevice" and method == "details":
            return {"platform": "ios", "model": "iPhone 16 Pro", "os_version": "18.1"}
        if service == "IosBiometrics" and method == "status":
            return "available"
        return True

    bridge = IosBridge(swift_invoker=_swift_invoker)
    assert bridge.experimental is True
    assert bridge.is_available() is True

    app = App("IosTestApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.run(_IosDemoScreen())
    assert bridge.last_tree is not None
    rendered = json.loads(bridge.last_rendered_json)
    assert rendered["screen"] == "iOS Demo"
    assert any(call[0] == "SwiftRenderer" and call[1] == "updateTree" for call in invoked)

    bridge.push_event("ios-btn", "press", "")
    assert bridge.next_event() == ("ios-btn", "press", "")
    assert app.device_info.details().model == "iPhone 16 Pro"
    assert app.biometrics.status().value == "available"
    app.stop()


def test_platform_detects_experimental_ios_environment(monkeypatch: object) -> None:
    current_platform.cache_clear()
    monkeypatch.setenv("PYMOBILE_FORCE_PLATFORM", "ios")  # type: ignore[attr-defined]
    try:
        assert current_platform() is Platform.IOS
        assert is_ios() is True
    finally:
        monkeypatch.delenv("PYMOBILE_FORCE_PLATFORM", raising=False)  # type: ignore[attr-defined]
        current_platform.cache_clear()


def test_ios_backend_generates_swift_cpython_project_with_experimental_warning(
    tmp_path: Path,
) -> None:
    proj = tmp_path / "ios_demo"
    proj.mkdir()
    (proj / "main.py").write_text(
        "from pymobile import App, Label, Screen\n"
        "class Home(Screen):\n"
        "    def build(self):\n"
        '        return Label("iOS")\n'
        'App("IosDemo").run(Home())\n',
        encoding="utf-8",
    )
    cfg = ProjectConfig(
        name="IosDemo",
        package="com.example.iosdemo",
        ios_bundle_id="com.example.iosdemo.beta",
        ios_min_version="17.0",
        permissions=["CAMERA", "LOCATION"],
        root=proj,
    )
    result = IosBackend().generate_project(cfg)
    assert result.experimental is True
    assert EXPERIMENTAL_IOS_WARNING in result.warnings
    assert result.package_swift_path.is_file()
    assert "iOS(.v17)" in result.package_swift_path.read_text(encoding="utf-8")
    assert {p.name for p in result.swift_files} == {
        "PyMobileApp.swift",
        "PyMobileTheme.swift",
        "SwiftDrawing.swift",
        "SwiftRenderer.swift",
        "PythonRuntime.swift",
        "PyMobileStyle.swift",
        # Rendered from App.LIFECYCLE_EVENT so the Swift host never hard-codes
        # the string the event loop dispatches on.
        "Lifecycle.swift",
    }
    # The CPython shim is a target of its own: a .c file next to a public header
    # so Swift never includes Python.h.
    assert {p.name for p in result.native_files} == {"pymobile_ios.c", "pymobile_ios.h"}
    assert result.entry_file == "main.py"
    plist = plistlib.loads(result.plist_path.read_bytes())
    assert plist["CFBundleIdentifier"] == "com.example.iosdemo.beta"
    assert plist["MinimumOSVersion"] == "17.0"
    assert "NSCameraUsageDescription" in plist
    assert "NSLocationWhenInUseUsageDescription" in plist
    assert (result.bundle_dir / "app" / "main.py").is_file()
    assert (result.bundle_dir / "pymobile" / "__init__.py").is_file()


def test_cli_build_platform_ios_emits_experimental_warning_and_scaffolds_project(
    tmp_path: Path, capsys: object
) -> None:
    proj = tmp_path / "cli_ios"
    proj.mkdir()
    (proj / "pymobile.toml").write_text(
        '[app]\nname = "RawIos"\npackage = "com.example.rawios"\n', encoding="utf-8"
    )
    (proj / "main.py").write_text(
        "from pymobile import App, Label, Screen\n"
        "class Home(Screen):\n"
        "    def build(self):\n"
        '        return Label("Hello")\n'
        'App("RawIos").run(Home())\n',
        encoding="utf-8",
    )
    rc = cli_main(["build", "--platform", "ios", "--config", str(proj / "pymobile.toml")])
    assert rc == 0
    out = capsys.readouterr()  # type: ignore[attr-defined]
    combined = out.out + out.err
    assert "experimental" in combined.lower()
    assert (proj / "apk" / "ios" / "Package.swift").is_file()
