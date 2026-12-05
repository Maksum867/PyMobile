"""Tests for complete mobile APIs, SAF documents, file sharing, background tasks,
app settings, Android manifest declarations, and real Java service implementations.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from pymobile import (
    DEVICE_API_CATALOG,
    MIN_PERIODIC_INTERVAL_S,
    App,
    AppSettings,
    BackgroundTaskConstraints,
    BackgroundTasks,
    Label,
    Permission,
    Screen,
    SensorType,
    SettingsSection,
    Share,
)
from pymobile.compiler.manifest import build_manifest
from pymobile.core.bridge.android import AndroidBridge
from pymobile.core.config import ProjectConfig
from pymobile.resources import resource_path
from pymobile.testing import StubBridge

ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


class _Home(Screen):
    def build(self) -> Label:
        return Label("home")


def _make_app(tmp_path: Path) -> tuple[App, StubBridge]:
    bridge = StubBridge(verbose=False)
    app = App("MobileApis", bridge=bridge, storage_path=tmp_path / "store.json")
    return app, bridge


def test_catalog_and_app_expose_background_tasks_and_app_settings(tmp_path: Path) -> None:
    assert "background_tasks" in DEVICE_API_CATALOG
    assert "app_settings" in DEVICE_API_CATALOG
    app, _ = _make_app(tmp_path)
    try:
        assert isinstance(app.background_tasks, BackgroundTasks)
        assert isinstance(app.app_settings, AppSettings)
    finally:
        app.stop()


def test_share_file_and_files_validate_and_guess_mime(tmp_path: Path) -> None:
    report = tmp_path / "report.pdf"
    photo = tmp_path / "pic.jpg"
    report.write_bytes(b"%PDF-1.4")
    photo.write_bytes(b"\xff\xd8\xff")

    app, bridge = _make_app(tmp_path)
    try:
        assert app.share_file(report, text="See attached", subject="Invoice") is True
        assert len(bridge.shared_files) == 1
        assert bridge.shared_files[0]["paths"] == [str(report.resolve())]
        assert bridge.shared_files[0]["mime_type"] == "application/pdf"
        assert bridge.shared_files[0]["subject"] == "Invoice"

        assert app.share_files([report, photo], text="Bundle") is True
        assert len(bridge.shared_files) == 2
        assert bridge.shared_files[1]["paths"] == [str(report.resolve()), str(photo.resolve())]

        with pytest.raises(FileNotFoundError):
            app.share_file(tmp_path / "missing.txt")
        with pytest.raises(ValueError):
            app.share_files([])
        with pytest.raises(TypeError):
            Share(bridge).files(str(report))
    finally:
        app.stop()


def test_save_file_and_pick_directory_saf(tmp_path: Path) -> None:
    src = tmp_path / "export.csv"
    src.write_text("a,b\n1,2\n", encoding="utf-8")

    app, bridge = _make_app(tmp_path)
    try:
        uri = app.save_file(src, suggested_name="sales.csv", mime_type="text/csv")
        assert uri == "content://stub.documents/sales.csv"

        bridge.saved_file_uri = ""
        assert app.save_file(src) is None

        assert app.pick_directory() is None
        bridge.picked_directory_uri = "content://com.android.externalstorage/tree/primary%3ADocs"
        assert app.pick_directory() == bridge.picked_directory_uri

        with pytest.raises(FileNotFoundError):
            app.save_file(tmp_path / "nope.csv")
    finally:
        app.stop()


def test_background_tasks_schedule_list_cancel_and_deliver(tmp_path: Path) -> None:
    app, bridge = _make_app(tmp_path)
    received: list[tuple[str, bool, dict[str, Any]]] = []
    bus_events: list[str | None] = []
    app.on("app:background_task", lambda ev: bus_events.append(ev.source))

    try:
        app.run(_Home())
        unsub = app.background_tasks.on_task(
            lambda ev: received.append((ev.task_id, ev.periodic, ev.payload))
        )

        constraints = BackgroundTaskConstraints(
            requires_network=True,
            requires_charging=True,
            persisted=True,
        )
        assert (
            app.background_tasks.schedule_once(
                "upload-log",
                delay_s=30,
                constraints=constraints,
                payload={"batch": 7},
            )
            is True
        )
        assert (
            app.background_tasks.schedule_periodic(
                "sync-feed",
                MIN_PERIODIC_INTERVAL_S,
                payload={"scope": "delta"},
            )
            is True
        )
        with pytest.raises(ValueError, match="900"):
            app.background_tasks.schedule_periodic("too-fast", 60)
        with pytest.raises(ValueError):
            app.background_tasks.schedule_once("   ")
        with pytest.raises(ValueError):
            app.background_tasks.schedule_once("neg", delay_s=-1)

        scheduled = {t.task_id: t for t in app.background_tasks.list_scheduled()}
        assert set(scheduled) == {"upload-log", "sync-feed"}
        assert scheduled["upload-log"].constraints.requires_network is True
        assert scheduled["upload-log"].constraints.requires_charging is True
        assert scheduled["upload-log"].payload == {"batch": 7}
        assert scheduled["sync-feed"].periodic is True
        assert scheduled["sync-feed"].interval_s == MIN_PERIODIC_INTERVAL_S

        # Background task events are delivered even when the Activity window is stopped.
        app._lifecycle("stop")
        app.handle_ui_event(
            "",
            "background_task",
            json.dumps({"task_id": "sync-feed", "periodic": True, "payload": {"scope": "delta"}}),
        )
        assert received == [("sync-feed", True, {"scope": "delta"})]
        assert bus_events == ["sync-feed"]

        # Draining persisted cold-wake events delivers them once.
        bridge.stub_pending_background_events.append(
            {"task_id": "upload-log", "periodic": False, "payload": {"batch": 7}}
        )
        drained = app.background_tasks.drain_pending()
        assert len(drained) == 1 and drained[0].task_id == "upload-log"
        assert app.background_tasks.drain_pending() == []

        assert app.background_tasks.cancel("upload-log") is True
        assert app.background_tasks.cancel("upload-log") is False
        assert app.background_tasks.cancel_all() is True
        assert app.background_tasks.list_scheduled() == []
        unsub()
    finally:
        app.stop()


def test_app_settings_opens_every_section_and_reads_notifications_status(
    tmp_path: Path,
) -> None:
    app, bridge = _make_app(tmp_path)
    try:
        assert app.app_settings.open() is True
        assert app.app_settings.open_notifications() is True
        assert app.app_settings.open_location() is True
        assert app.app_settings.open_bluetooth() is True
        assert app.app_settings.open_wifi() is True
        assert app.app_settings.open_nfc() is True
        assert app.app_settings.open_security() is True
        assert app.app_settings.open_battery_optimization() is True
        assert app.app_settings.open_display() is True
        assert app.app_settings.open_sound() is True
        assert bridge.opened_settings == [s.value for s in SettingsSection]

        assert app.app_settings.notifications_enabled() is True
        bridge.stub_notifications_enabled = False
        assert app.app_settings.notifications_enabled() is False

        with pytest.raises(ValueError):
            app.app_settings.open("unknown-section")
    finally:
        app.stop()


def test_connectivity_and_nfc_toggle_native_monitoring_with_listeners(tmp_path: Path) -> None:
    app, bridge = _make_app(tmp_path)
    try:
        app.run(_Home())
        assert bridge.network_monitoring is False
        unsub1 = app.connectivity.on_change(lambda _s: None)
        unsub2 = app.connectivity.on_change(lambda _s: None)
        assert bridge.network_monitoring is True
        unsub1()
        assert bridge.network_monitoring is True
        unsub2()
        assert bridge.network_monitoring is False

        assert bridge.nfc_listening is False
        unsub_nfc = app.nfc.on_tag(lambda _t: None)
        assert bridge.nfc_listening is True
        unsub_nfc()
        assert bridge.nfc_listening is False

        # App.stop() also stops active native monitoring cleanly.
        app.connectivity.on_change(lambda _s: None)
        app.nfc.on_tag(lambda _t: None)
        assert bridge.network_monitoring is True
        assert bridge.nfc_listening is True
    finally:
        app.stop()
    assert bridge.network_monitoring is False
    assert bridge.nfc_listening is False


def test_new_permissions_and_proximity_sensor_enum() -> None:
    assert Permission.READ_MEDIA_VIDEO.runtime is True
    assert Permission.READ_MEDIA_AUDIO.runtime is True
    assert Permission.READ_MEDIA_VISUAL_USER_SELECTED.runtime is True
    assert Permission.BLUETOOTH_ADVERTISE.runtime is True
    assert Permission.RECEIVE_BOOT_COMPLETED.runtime is False
    assert Permission.SCHEDULE_EXACT_ALARM.runtime is False
    assert Permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS.runtime is False
    assert SensorType.PROXIMITY.value == "proximity"


def test_android_bridge_routes_new_service_rpcs() -> None:
    calls: list[tuple[str, str, tuple[Any, ...]]] = []
    bridge = AndroidBridge.with_native(object())

    def _invoker(cls: str, method: str, *args: Any) -> Any:
        calls.append((cls, method, args))
        if method in ("listScheduled", "drainPending"):
            return "[]"
        if method in ("saveFile", "pickDirectory"):
            return "content://doc/1"
        return True

    bridge._service_invoker = _invoker  # type: ignore[attr-defined]
    assert bridge.share_files(["/tmp/a.txt"], mime_type="text/plain", text="hi", subject="s")
    assert bridge.save_file("/tmp/a.txt", suggested_name="a.txt", mime_type="text/plain")
    assert bridge.pick_directory() == "content://doc/1"
    assert bridge.network_monitor_start() is True
    assert bridge.network_monitor_stop() is True
    assert bridge.nfc_start_listening() is True
    assert bridge.nfc_stop_listening() is True
    assert bridge.background_task_schedule(task_id="t1", delay_s=5.0, payload={"k": "v"}) is True
    assert bridge.background_task_list() == []
    assert bridge.background_task_drain_pending() == []
    assert bridge.background_task_cancel("t1") is True
    assert bridge.background_task_cancel_all() is True
    assert bridge.open_app_settings("notifications") is True
    assert bridge.notifications_enabled() is True

    pairs = {(cls.rsplit(".", 1)[-1], method) for cls, method, _ in calls}
    assert {
        ("FileShareService", "shareFiles"),
        ("FileShareService", "saveFile"),
        ("FileShareService", "pickDirectory"),
        ("DeviceExtrasService", "startNetworkMonitor"),
        ("DeviceExtrasService", "stopNetworkMonitor"),
        ("NfcService", "startListening"),
        ("NfcService", "stopListening"),
        ("PyMobileBackgroundJobService", "schedule"),
        ("PyMobileBackgroundJobService", "listScheduled"),
        ("PyMobileBackgroundJobService", "drainPending"),
        ("PyMobileBackgroundJobService", "cancel"),
        ("PyMobileBackgroundJobService", "cancelAll"),
        ("AppSettingsService", "open"),
        ("AppSettingsService", "notificationsEnabled"),
    }.issubset(pairs)


def test_manifest_declares_file_provider_and_background_job_service(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text("", encoding="utf-8")
    cfg = ProjectConfig(root=tmp_path, package="com.example.mobile")
    xml_text = build_manifest(cfg)
    root = ET.fromstring(xml_text)
    app_el = root.find("application")
    assert app_el is not None

    providers = {p.get(f"{ANDROID_NS}name"): p for p in app_el.findall("provider")}
    fp = providers.get("org.pymobile.app.services.PyMobileFileProvider")
    assert fp is not None
    assert fp.get(f"{ANDROID_NS}authorities") == "com.example.mobile.pymobile.fileprovider"
    assert fp.get(f"{ANDROID_NS}exported") == "false"
    assert fp.get(f"{ANDROID_NS}grantUriPermissions") == "true"

    services = {s.get(f"{ANDROID_NS}name"): s for s in app_el.findall("service")}
    bg = services.get("org.pymobile.app.services.PyMobileBackgroundJobService")
    assert bg is not None
    assert bg.get(f"{ANDROID_NS}permission") == "android.permission.BIND_JOB_SERVICE"
    assert bg.get(f"{ANDROID_NS}exported") == "false"


def test_android_java_services_contain_real_implementations_not_stubs() -> None:
    services_dir = resource_path("android", "services")
    camera = (services_dir / "CameraService.java").read_text(encoding="utf-8")
    assert "startActivityForResult" in camera
    assert "MediaStore.EXTRA_OUTPUT" in camera
    assert "PyMobileFileProvider.uriForFile" in camera
    assert "MediaMetadataRetriever" in camera

    ble = (services_dir / "BleService.java").read_text(encoding="utf-8")
    assert "BluetoothLeScanner" in ble
    assert "scanner.startScan" in ble
    assert "connectGatt" in ble
    assert "BluetoothGattCallback" in ble
    assert "discoverServices" in ble
    assert '"ble_scan"' in ble

    nfc = (services_dir / "NfcService.java").read_text(encoding="utf-8")
    assert "enableReaderMode" in nfc
    assert "disableReaderMode" in nfc
    assert "writeNdefMessage" in nfc
    assert "NdefRecord.createTextRecord" in nfc
    assert '"nfc_tag"' in nfc

    extras = (services_dir / "DeviceExtrasService.java").read_text(encoding="utf-8")
    assert "ContactsContract.Contacts.CONTENT_URI" in extras
    assert "ContactsContract.CommonDataKinds.Phone.CONTENT_URI" in extras
    assert "CalendarContract.Instances.CONTENT_URI" in extras
    assert "CalendarContract.Events.CONTENT_URI" in extras
    assert "registerDefaultNetworkCallback" in extras
    assert "isActiveNetworkMetered" in extras
    assert "isPowerSaveMode" in extras
    assert "activeSensors.put" in extras

    location = (services_dir / "LocationService.java").read_text(encoding="utf-8")
    assert "getCurrentLocation" in location
    assert "requestSingleUpdate" in location
    assert "isLocationEnabled" in location

    fg = (services_dir / "PyMobileForegroundService.java").read_text(encoding="utf-8")
    assert "STOP_FOREGROUND_REMOVE" in fg
    assert "private static volatile Context appContext;" in fg

    bio = (services_dir / "BiometricService.java").read_text(encoding="utf-8")
    assert "setAllowedAuthenticators" in bio
    assert "cancelPending()" in bio

    file_provider = (services_dir / "PyMobileFileProvider.java").read_text(encoding="utf-8")
    assert "extends ContentProvider" in file_provider
    assert "getCanonicalFile" in file_provider

    file_share = (services_dir / "FileShareService.java").read_text(encoding="utf-8")
    assert "ACTION_CREATE_DOCUMENT" in file_share
    assert "ACTION_OPEN_DOCUMENT_TREE" in file_share
    assert "FLAG_GRANT_READ_URI_PERMISSION" in file_share
    assert "ACTION_SEND_MULTIPLE" in file_share

    bg_job = (services_dir / "PyMobileBackgroundJobService.java").read_text(encoding="utf-8")
    assert "extends JobService" in bg_job
    assert "JobScheduler" in bg_job
    assert '"background_task"' in bg_job

    settings = (services_dir / "AppSettingsService.java").read_text(encoding="utf-8")
    assert "ACTION_APPLICATION_DETAILS_SETTINGS" in settings
    assert "ACTION_APP_NOTIFICATION_SETTINGS" in settings
    assert "areNotificationsEnabled" in settings

    dev_svc = resource_path("android", "java", "DeviceServices.java").read_text(encoding="utf-8")
    assert "copyToClipboardOnMain" in dev_svc
    assert "clipboardTextOnMain" in dev_svc
    assert "EXTRA_STREAM" not in dev_svc

    media_svc = resource_path("android", "java", "MediaServices.java").read_text(encoding="utf-8")
    assert "new MediaRecorder(context)" in media_svc
