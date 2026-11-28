"""End-to-end tests for the crud-auth-sync, offline-first, and data-app starter templates."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from pymobile import App, StubBridge
from pymobile.compiler.precheck import check_project
from pymobile.compiler.scaffold import create_project
from pymobile.core.bridge import set_bridge


def _load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_crud_auth_sync_template_scaffolds_authenticates_creates_syncs_and_signs_out(
    tmp_path: Path,
) -> None:
    proj = create_project(
        tmp_path / "crud_app",
        "TaskSync",
        package="com.example.tasksync",
        template="crud-auth-sync",
    ).directory
    assert check_project(proj, run_app=False) == []

    mod = _load_module(proj / "main.py", "tpl_crud_auth_sync")
    bridge = StubBridge(verbose=False)
    set_bridge(bridge)
    app = App("TaskSync", bridge=bridge, storage_path=str(tmp_path / "crud_store.json"))
    login = mod.LoginScreen()
    app.run(login)

    # Validation rejects empty credentials, then accepts valid login
    login.on_login()
    assert app.navigator.current is login
    assert login.error_text

    login.email = "dev@example.com"
    login.password = "secret123"
    login.on_login()
    assert isinstance(app.navigator.current, mod.TasksScreen)
    assert app.load_secret("auth_token") == "demo-jwt-for:dev@example.com"

    tasks_screen = app.navigator.current
    tasks_screen.draft = "Ship release"
    tasks_screen.on_add()
    assert len(tasks_screen._store().all()) == 1

    tasks_screen.on_sync()
    assert tasks_screen._store().all()[0].synced is True
    assert "Synced 1" in tasks_screen.sync_status

    tasks_screen.on_sign_out()
    assert isinstance(app.navigator.current, mod.LoginScreen)
    assert app.load_secret("auth_token") is None
    app.stop()


def test_offline_first_template_queues_mutations_when_offline_and_flushes_online(
    tmp_path: Path,
) -> None:
    proj = create_project(
        tmp_path / "offline_app",
        "OfflineNotes",
        package="com.example.offlinenotes",
        template="offline-first",
    ).directory
    assert check_project(proj, run_app=False) == []

    mod = _load_module(proj / "main.py", "tpl_offline_first")
    bridge = StubBridge(verbose=False)
    bridge.stub_network_status = {"connected": False, "connection_type": "none", "metered": False}
    set_bridge(bridge)
    app = App("OfflineNotes", bridge=bridge, storage_path=str(tmp_path / "off_store.json"))
    screen = mod.OfflineNotesScreen()
    app.run(screen)

    screen.draft = "Field inspection note"
    screen.on_save()
    assert len(screen._notes().all()) == 1
    assert screen._notes().all()[0].synced is False
    assert len(screen._outbox().all()) == 1

    # Reconnect and deliver connectivity event -> outbox flushes automatically
    bridge.stub_network_status = {"connected": True, "connection_type": "wifi", "metered": False}
    app.handle_ui_event("system", "connectivity", '{"connected": true, "connection_type": "wifi"}')
    assert len(screen._outbox().all()) == 0
    assert screen._notes().all()[0].synced is True
    app.stop()


def test_data_app_template_filters_metrics_renders_chart_and_exports_json(
    tmp_path: Path,
) -> None:
    proj = create_project(
        tmp_path / "data_app",
        "MetricsPro",
        package="com.example.metricspro",
        template="data-app",
    ).directory
    assert check_project(proj, run_app=False) == []

    mod = _load_module(proj / "main.py", "tpl_data_app")
    bridge = StubBridge(verbose=False)
    set_bridge(bridge)
    app = App("MetricsPro", bridge=bridge, storage_path=str(tmp_path / "data_store.json"))
    screen = mod.AnalyticsScreen()
    app.run(screen)

    assert bridge.last_tree is not None
    screen.on_search("Core")
    assert len(screen._filtered()) == 2

    screen.on_export()
    exported = app.storage.get("last_export", [])
    assert len(exported) == 2
    assert all(row["group"] == "Core" for row in exported)
    app.stop()
