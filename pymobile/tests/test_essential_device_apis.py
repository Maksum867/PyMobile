"""Tests for FCM push, camera, geolocation, biometrics, and foreground service APIs."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from pymobile import (
    App,
    BiometricResult,
    Biometrics,
    BiometricStatus,
    Camera,
    ForegroundService,
    ForegroundServiceType,
    Label,
    LocationFix,
    LocationService,
    Permission,
    PhotoResult,
    PushMessage,
    PushNotifications,
    Screen,
    StubBridge,
    VideoResult,
)
from pymobile.compiler.manifest import ANDROID_NS, build_manifest
from pymobile.core.bridge.android import AndroidBridge
from pymobile.core.config import ProjectConfig
from pymobile.errors import PermissionError_


class _DummyScreen(Screen):
    def build(self):
        return Label("ok")


def test_fcm_push_notifications_manage_tokens_topics_and_app_events(tmp_path: Path) -> None:
    bridge = StubBridge()
    app = App("PushApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    messages: list[PushMessage] = []
    tokens: list[str] = []
    bus_events: list[tuple[str, str]] = []
    try:
        app.run(_DummyScreen())
        unsub_msg = app.push_notifications.on_message(messages.append)
        unsub_tok = app.push_notifications.on_token_refresh(tokens.append)
        app.events.on("push:message", lambda ev: bus_events.append((ev.name, ev.source)))
        app.events.on("push:token", lambda ev: bus_events.append((ev.name, ev.source)))

        assert app.push_notifications.get_token() == "stub-fcm-token"
        assert app.push_notifications.subscribe("news_ua") is True
        assert "news_ua" in bridge.push_topics
        assert app.push_notifications.unsubscribe("news_ua") is True
        assert "news_ua" not in bridge.push_topics

        with pytest.raises(ValueError, match="invalid FCM topic"):
            app.push_notifications.subscribe("bad topic!")

        app.handle_ui_event("", "fcm_token", "rotated-token-42")
        assert tokens == ["rotated-token-42"]
        assert app.push_notifications.token == "rotated-token-42"

        payload = json.dumps(
            {
                "title": "Alert",
                "body": "Build finished",
                "message_id": "msg-1",
                "data": {"env": "prod"},
            }
        )
        app.handle_ui_event("", "fcm_message", payload)
        assert len(messages) == 1
        assert messages[0].title == "Alert"
        assert messages[0].data == {"env": "prod"}
        assert app.push_notifications.last_message == messages[0]
        assert ("push:token", "rotated-token-42") in bus_events
        assert ("push:message", "msg-1") in bus_events

        unsub_msg()
        unsub_tok()
        assert app.push_notifications.delete_token() is True
        assert app.push_notifications.token == ""
    finally:
        app.stop()


def test_camera_captures_photos_and_videos_and_enforces_camera_permission(
    tmp_path: Path,
) -> None:
    bridge = StubBridge(grant_permissions=True)
    app = App("CamApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    try:
        app.run(_DummyScreen())
        assert app.camera.is_available() is True

        photo = app.camera.take_photo(
            facing="front", flash="off", quality=85, save_to="/tmp/pic.jpg"
        )
        assert isinstance(photo, PhotoResult)
        assert photo.path == "/tmp/pic.jpg"
        assert photo.mime == "image/jpeg"

        video = app.camera.record_video(facing="back", max_duration_s=15, quality="medium")
        assert isinstance(video, VideoResult)
        assert video.duration_ms == 3000
        assert video.mime == "video/mp4"

        with pytest.raises(ValueError, match="facing"):
            app.camera.take_photo(facing="left")
        with pytest.raises(ValueError, match="quality"):
            app.camera.take_photo(quality=101)
    finally:
        app.stop()

    denied_bridge = StubBridge(grant_permissions=False)
    camera = Camera(denied_bridge)
    with pytest.raises(PermissionError_, match="CAMERA"):
        camera.take_photo()


def test_geolocation_queries_current_fix_and_streams_updates_via_app_events(
    tmp_path: Path,
) -> None:
    bridge = StubBridge(grant_permissions=True)
    app = App("GeoApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    updates: list[LocationFix] = []
    try:
        app.run(_DummyScreen())
        assert app.location.is_enabled() is True

        fix = app.location.get_current(accuracy="high")
        assert isinstance(fix, LocationFix)
        assert fix.latitude == pytest.approx(50.4501)
        assert fix.longitude == pytest.approx(30.5234)
        assert app.location.last_fix == fix

        watch_id = app.location.watch(updates.append, accuracy="balanced", min_interval_ms=2000)
        assert watch_id
        assert bridge.location_updates_active is True

        app.handle_ui_event(
            "",
            "location",
            json.dumps({"latitude": 49.8397, "longitude": 24.0297, "provider": "gps"}),
        )
        assert len(updates) == 1
        assert updates[0].latitude == pytest.approx(49.8397)
        assert app.location.stop_watch(watch_id) is True
        assert bridge.location_updates_active is False

        with pytest.raises(ValueError, match="accuracy"):
            app.location.get_current(accuracy="ultra")
    finally:
        app.stop()

    denied = LocationService(StubBridge(grant_permissions=False))
    with pytest.raises(PermissionError_, match="ACCESS_FINE_LOCATION"):
        denied.get_current(accuracy="high")


def test_biometrics_checks_hardware_status_and_authenticates_user(tmp_path: Path) -> None:
    bridge = StubBridge()
    app = App("BioApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    try:
        app.run(_DummyScreen())
        assert app.biometrics.status() == BiometricStatus.AVAILABLE
        assert app.biometrics.is_available() is True

        ok = app.biometrics.authenticate("Unlock wallet", title="Confirm")
        assert isinstance(ok, BiometricResult)
        assert bool(ok) is True
        assert ok.method == "fingerprint"

        bridge.biometric_should_succeed = False
        canceled = app.biometrics.authenticate("Unlock wallet")
        assert bool(canceled) is False
        assert canceled.error_code == "user_canceled"

        bridge.biometric_availability = "not_enrolled"
        assert app.biometrics.status() == BiometricStatus.NOT_ENROLLED
        assert app.biometrics.is_available() is False
        not_enrolled = app.biometrics.authenticate("Unlock wallet")
        assert not_enrolled.authenticated is False
        assert not_enrolled.error_code == "not_enrolled"

        with pytest.raises(ValueError, match="reason"):
            Biometrics(bridge).authenticate("   ")
    finally:
        app.stop()


def test_foreground_service_starts_updates_and_stops_with_typed_config(tmp_path: Path) -> None:
    bridge = StubBridge()
    app = App("SvcApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    try:
        app.run(_DummyScreen())
        assert app.foreground_service.running is False
        assert (
            app.foreground_service.start(
                "Syncing data",
                "Uploading 3 files",
                service_type=ForegroundServiceType.DATA_SYNC,
                notification_id=77,
            )
            is True
        )
        assert app.foreground_service.running is True
        assert bridge.foreground_service_running is True
        assert bridge.foreground_service_state is not None
        assert bridge.foreground_service_state["service_type"] == "dataSync"

        assert app.foreground_service.update("Syncing data", "Complete") is True
        assert app.foreground_service.current is not None
        assert app.foreground_service.current.body == "Complete"

        assert app.foreground_service.stop() is True
        assert app.foreground_service.running is False
        assert bridge.foreground_service_running is False

        with pytest.raises(ValueError, match="service_type"):
            ForegroundService(bridge).start("Bad", service_type="invalidType")
    finally:
        app.stop()


def test_manifest_declares_fcm_camera_and_foreground_service_entries(tmp_path: Path) -> None:
    (tmp_path / "google-services.json").write_text("{}", encoding="utf-8")
    config = ProjectConfig(
        name="DeviceApp",
        package="com.example.device",
        root=tmp_path,
        permissions=[
            Permission.CAMERA.value,
            Permission.ACCESS_FINE_LOCATION.value,
            Permission.USE_BIOMETRIC.value,
            Permission.FOREGROUND_SERVICE.value,
            Permission.FOREGROUND_SERVICE_LOCATION.value,
            Permission.POST_NOTIFICATIONS.value,
        ],
    )
    xml = build_manifest(config)
    root = ET.fromstring(xml)

    perms = {el.get(f"{{{ANDROID_NS}}}name") for el in root.findall("uses-permission")}
    assert Permission.USE_BIOMETRIC.value in perms
    assert Permission.FOREGROUND_SERVICE_LOCATION.value in perms

    features = {el.get(f"{{{ANDROID_NS}}}name") for el in root.findall("uses-feature")}
    assert "android.hardware.camera" in features

    services = {
        el.get(f"{{{ANDROID_NS}}}name"): el for el in root.findall(".//application/service")
    }
    assert "org.pymobile.app.services.PyMobileForegroundService" in services
    assert (
        services["org.pymobile.app.services.PyMobileForegroundService"].get(
            f"{{{ANDROID_NS}}}foregroundServiceType"
        )
        == "location"
    )
    assert "org.pymobile.app.services.PyMobileMessagingService" in services


def test_android_bridge_delegates_all_five_device_apis_to_service_classes() -> None:
    calls: list[tuple[str, str, tuple[object, ...]]] = []

    def fake_invoker(cls_name: str, method: str, *args: object) -> object:
        calls.append((cls_name, method, args))
        responses = {
            ("org.pymobile.app.services.PushMessagingService", "getToken"): "fcm-abc",
            ("org.pymobile.app.services.PushMessagingService", "subscribe"): True,
            ("org.pymobile.app.services.CameraService", "isAvailable"): True,
            ("org.pymobile.app.services.CameraService", "takePhoto"): json.dumps(
                {"path": "/sdcard/img.jpg", "width": 800, "height": 600}
            ),
            ("org.pymobile.app.services.LocationService", "isEnabled"): True,
            ("org.pymobile.app.services.LocationService", "getCurrent"): json.dumps(
                {"latitude": 50.45, "longitude": 30.52}
            ),
            ("org.pymobile.app.services.BiometricService", "status"): "available",
            ("org.pymobile.app.services.BiometricService", "authenticate"): json.dumps(
                {"authenticated": True, "method": "biometric"}
            ),
            ("org.pymobile.app.services.PyMobileForegroundService", "start"): True,
            ("org.pymobile.app.services.PyMobileForegroundService", "stop"): True,
        }
        return responses.get((cls_name, method))

    bridge = AndroidBridge.with_native(None, service_invoker=fake_invoker)
    assert PushNotifications(bridge).get_token() == "fcm-abc"
    assert PushNotifications(bridge).subscribe("updates") is True
    assert Camera(bridge).is_available() is True
    photo = bridge.capture_photo(facing="back")
    assert photo is not None and photo["path"] == "/sdcard/img.jpg"
    assert LocationService(bridge).is_enabled() is True
    fix = bridge.get_location(accuracy="high")
    assert fix is not None and fix["latitude"] == 50.45
    assert Biometrics(bridge).is_available() is True
    assert Biometrics(bridge).authenticate("Verify").authenticated is True
    assert ForegroundService(bridge).start("Running") is True
    assert ForegroundService(bridge).stop() is True
    assert len(calls) == 10
