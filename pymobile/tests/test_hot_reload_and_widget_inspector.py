"""Tests for on-device hot reload delta server/client and the widget inspector."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

from pymobile import App, Button, Column, Label, Screen, StubBridge
from pymobile.cli import main as cli_main
from pymobile.core.devtools import (
    HotReloadClient,
    HotReloadServer,
    adb_reverse_port,
    find_inspected_node,
    format_inspector_tree,
    inspect_widget_tree,
)
from pymobile.core.ui.web import WebPreview


class _InspectorScreen(Screen):
    title = "Inspector Demo"

    def build(self) -> Column:
        return Column(
            Label("Hello Inspector", id="greeting"),
            Button("Increment", id="inc-btn"),
            id="root-col",
            spacing=10,
        )


def test_widget_inspector_builds_tree_with_data_wid_props_styles_and_bounds(
    tmp_path: Path,
) -> None:
    bridge = StubBridge(verbose=False)
    app = App("InspApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.run(_InspectorScreen())

    tree = inspect_widget_tree(app, width=360, height=640)
    assert tree["type"] == "Column"
    assert tree["bounds"]["width"] == 360

    btn = find_inspected_node(tree, "inc-btn")
    assert btn is not None
    assert btn["type"] == "Button"
    assert btn["props"]["text"] == "Increment"
    assert btn["data_wid"].endswith(":inc-btn") or btn["data_wid"] == "inc-btn"

    text_dump = format_inspector_tree(tree)
    assert "Hello Inspector" in text_dump
    assert "inc-btn" in text_dump
    app.stop()


def test_web_preview_exposes_inspect_endpoint_and_inspector_panel(tmp_path: Path) -> None:
    bridge = StubBridge(verbose=False)
    app = App("WebInspApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.run(_InspectorScreen())

    preview = WebPreview(app, host="127.0.0.1", port=0)
    assert bridge.last_tree is not None
    preview.update(bridge.last_tree)
    port = preview.start_background()
    try:
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3.0).read().decode()
        assert "inspect-toggle" in html
        assert "inspector-panel" in html

        raw_inspect = (
            urllib.request.urlopen(f"http://127.0.0.1:{port}/inspect?wid=greeting", timeout=3.0)
            .read()
            .decode()
        )
        data = json.loads(raw_inspect)
        assert data["selected"] is not None
        assert data["selected"]["props"]["text"] == "Hello Inspector"
    finally:
        preview.stop()
        app.stop()


def test_cli_inspect_prints_json_or_formatted_widget_tree(tmp_path: Path, capsys: object) -> None:
    proj = tmp_path / "app"
    proj.mkdir()
    (proj / "pymobile.toml").write_text(
        '[app]\nname = "Demo"\npackage = "com.example.demo"\n', encoding="utf-8"
    )
    (proj / "main.py").write_text(
        "from pymobile import App, Column, Label, Screen\n"
        "class Home(Screen):\n"
        "    def build(self):\n"
        '        return Column(Label("Hi", id="lbl-1"))\n'
        'App("Demo").run(Home())\n',
        encoding="utf-8",
    )
    rc = cli_main(["inspect", "--config", str(proj / "pymobile.toml"), "--wid", "lbl-1", "--json"])
    assert rc == 0
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    parsed = json.loads(captured.out)
    assert parsed["canonical_wid"] == "lbl-1"
    assert parsed["props"]["text"] == "Hi"


def test_hot_reload_server_and_client_push_delta_reload_module_and_rebuild_screen(
    tmp_path: Path, monkeypatch: object
) -> None:
    host_src = tmp_path / "host_src"
    device_dir = tmp_path / "device_app"
    host_src.mkdir()
    device_dir.mkdir()

    mod_name = "hot_reload_sample_screen_mod"
    host_file = host_src / f"{mod_name}.py"
    host_file.write_text(
        "from pymobile import Label, Screen\n"
        "class LiveScreen(Screen):\n"
        "    def build(self):\n"
        '        return Label("Version 1", id="status-lbl")\n',
        encoding="utf-8",
    )
    device_file = device_dir / f"{mod_name}.py"
    device_file.write_text(host_file.read_text(encoding="utf-8"), encoding="utf-8")

    monkeypatch.syspath_prepend(str(device_dir))  # type: ignore[attr-defined]
    sys.modules.pop(mod_name, None)
    import importlib

    mod = importlib.import_module(mod_name)

    class _DynamicScreen(Screen):
        def build(self) -> object:
            return mod.LiveScreen().build()

    bridge = StubBridge(verbose=False)
    app = App("HotApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.run(_DynamicScreen())
    assert bridge.last_tree is not None
    assert bridge.last_tree["props"]["text"] == "Version 1"

    server = HotReloadServer(host_src, port=0)
    port = server.start(watch=False)
    client = HotReloadClient(app, server_url=f"http://127.0.0.1:{port}", target_dir=device_dir)
    try:
        # Initial sync fetches version 0 files cleanly
        assert client.poll_once() is True
        # Modify the host file
        host_file.write_text(
            "from pymobile import Label, Screen\n"
            "class LiveScreen(Screen):\n"
            "    def build(self):\n"
            '        return Label("Version 2", id="status-lbl")\n',
            encoding="utf-8",
        )
        bundle = server.scan_once()
        assert bundle is not None and bundle.version == 1
        assert client.poll_once() is True

        assert bridge.last_tree is not None
        assert bridge.last_tree["props"]["text"] == "Version 2"
        assert server.latest_inspector is not None
    finally:
        client.stop()
        server.stop()
        app.stop()
        sys.modules.pop(mod_name, None)


def test_adb_reverse_port_invokes_adb_reverse_command(monkeypatch: object) -> None:
    recorded: list[list[str]] = []

    class _FakeProc:
        returncode = 0

    def _fake_run(cmd: list[str], **kwargs: object) -> _FakeProc:
        recorded.append(cmd)
        return _FakeProc()

    import subprocess

    monkeypatch.setattr(subprocess, "run", _fake_run)  # type: ignore[attr-defined]
    assert adb_reverse_port("/usr/bin/adb", 8766, serial="emulator-5554") is True
    assert recorded == [["/usr/bin/adb", "-s", "emulator-5554", "reverse", "tcp:8766", "tcp:8766"]]
