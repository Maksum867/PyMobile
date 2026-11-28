"""Tests for the 10 additional device APIs and 20+ client-requested API catalog parity."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from pymobile import (
    DEVICE_API_CATALOG,
    App,
    BleDevice,
    BleManager,
    CalendarService,
    ConnectionType,
    Connectivity,
    Contacts,
    DeepLinks,
    DeviceInfo,
    InAppPurchases,
    Maps,
    NfcManager,
    Permission,
    PermissionError_,
    ProductType,
    Screen,
    Sensors,
    SensorType,
    StubBridge,
)
from pymobile.compiler.manifest import build_manifest
from pymobile.core.bridge import AndroidBridge, set_bridge
from pymobile.core.config import ProjectConfig


class _DummyScreen(Screen):
    def build(self) -> Any:
        from pymobile import Label

        return Label("ok")


def test_device_api_catalog_covers_at_least_twenty_essential_apis(tmp_path: Path) -> None:
    assert len(DEVICE_API_CATALOG) >= 20
    expected_keys = {
        "storage",
        "typed_storage",
        "permissions",
        "notifications",
        "vibration",
        "share",
        "audio_player",
        "audio_recorder",
        "push_notifications",
        "camera",
        "location",
        "biometrics",
        "foreground_service",
        "ble",
        "nfc",
        "maps",
        "iap",
        "deep_links",
        "contacts",
        "sensors",
        "connectivity",
        "device_info",
        "calendar",
    }
    assert expected_keys.issubset(set(DEVICE_API_CATALOG))
    bridge = StubBridge(verbose=False)
    set_bridge(bridge)
    app = App("ParityApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    for attr in (
        "ble",
        "nfc",
        "maps",
        "iap",
        "deep_links",
        "contacts",
        "sensors",
        "connectivity",
        "device_info",
        "calendar",
        "push_notifications",
        "camera",
        "location",
        "biometrics",
        "foreground_service",
    ):
        assert hasattr(app, attr)
    app.stop()


def test_ble_manager_scans_connects_reads_and_writes_gatt_characteristics() -> None:
    bridge = StubBridge(verbose=False)
    ble = BleManager(bridge)
    assert ble.is_available() is True

    seen: list[BleDevice] = []
    devices = ble.start_scan(seen.append)
    assert len(devices) == 1
    assert devices[0].address == "AA:BB:CC:DD:EE:01"
    assert seen == devices
    assert ble.stop_scan() is True

    assert ble.connect("AA:BB:CC:DD:EE:01") is True
    assert ble.write_characteristic("AA:BB:CC:DD:EE:01", "180d", "2a37", b"\x00\x48") is True
    assert ble.read_characteristic("AA:BB:CC:DD:EE:01", "180d", "2a37") == b"\x00\x48"
    assert ble.disconnect("AA:BB:CC:DD:EE:01") is True


def test_ble_manager_raises_permission_error_when_scan_permission_denied() -> None:
    bridge = StubBridge(grant_permissions=False, verbose=False)
    ble = BleManager(bridge)
    with pytest.raises(PermissionError_):
        ble.start_scan()


def test_nfc_manager_reads_writes_and_delivers_tag_events(tmp_path: Path) -> None:
    bridge = StubBridge(verbose=False)
    nfc = NfcManager(bridge)
    assert nfc.is_available() is True
    tag = nfc.read_tag(timeout_s=2.0)
    assert tag is not None
    assert tag.tag_id == "04A1B2C3"
    assert tag.records[0].text == "hello-nfc"

    assert nfc.write_text("pymobile-tag") is True
    updated = nfc.read_tag()
    assert updated is not None and updated.records[0].text == "pymobile-tag"

    app = App("NfcApp", bridge=bridge, storage_path=str(tmp_path / "s.json"))
    app.run(_DummyScreen())
    received: list[str] = []
    app.nfc.on_tag(lambda t: received.append(t.tag_id))
    app.handle_ui_event("system", "nfc_tag", json.dumps({"tag_id": "DEAD01", "records": []}))
    assert received == ["DEAD01"]
    app.stop()


def test_maps_validates_coordinates_and_launches_locations_directions_and_geocoding() -> None:
    bridge = StubBridge(verbose=False)
    maps = Maps(bridge)
    assert maps.open_location(50.4501, 30.5234, label="Kyiv", zoom=14) is True
    assert maps.open_directions(50.4501, 30.5234, mode="walking") is True
    coord = maps.geocode("Kyiv")
    assert coord is not None and coord.latitude == pytest.approx(50.4501)
    assert "50.4501" in maps.reverse_geocode(50.4501, 30.5234)

    with pytest.raises(ValueError, match="latitude"):
        maps.open_location(120.0, 30.0)
    with pytest.raises(ValueError, match="mode"):
        maps.open_directions(50.0, 30.0, mode="teleport")


def test_in_app_purchases_queries_purchases_acknowledges_consumes_and_restores() -> None:
    bridge = StubBridge(verbose=False)
    iap = InAppPurchases(bridge)
    assert iap.is_available() is True

    products = iap.query_products(["pro_monthly"], product_type=ProductType.SUBSCRIPTION)
    assert len(products) == 1
    assert products[0].price == "$4.99"

    receipt = iap.purchase("coins_100", product_type=ProductType.INAPP)
    assert receipt is not None
    assert iap.acknowledge(receipt.purchase_token) is True
    restored = iap.restore_purchases()
    assert len(restored) == 1 and restored[0].acknowledged is True
    assert iap.consume(receipt.purchase_token) is True
    assert iap.restore_purchases() == []


def test_deep_links_parse_initial_uri_deliver_events_and_render_manifest_intent_filters(
    tmp_path: Path,
) -> None:
    bridge = StubBridge(verbose=False)
    bridge.launch_deep_link = "myapp://orders/42?tab=items"
    links = DeepLinks(bridge)
    initial = links.initial_link()
    assert initial is not None
    assert initial.scheme == "myapp"
    assert initial.host == "orders"
    assert initial.path == "/42"
    assert initial.query_params["tab"] == ["items"]

    app = App("DeepLinkApp", bridge=bridge, storage_path=str(tmp_path / "s.json"))
    app.run(_DummyScreen())
    handled: list[str] = []
    app.deep_links.on_link(lambda dl: handled.append(dl.url))
    app.handle_ui_event("system", "deep_link", "https://example.com/invite?code=abc")
    assert handled == ["https://example.com/invite?code=abc"]
    app.stop()

    cfg = ProjectConfig(
        name="DL",
        package="com.example.dl",
        deep_link_schemes=["myapp", "https://example.com/app"],
        root=tmp_path,
    )
    xml_text = build_manifest(cfg)
    root = ET.fromstring(xml_text)
    filters = root.findall(".//activity/intent-filter")
    assert len(filters) == 3
    assert 'android:scheme="myapp"' in xml_text
    assert 'android:host="example.com"' in xml_text
    assert 'android:pathPrefix="/app"' in xml_text


def test_contacts_sensors_connectivity_device_info_and_calendar_apis() -> None:
    bridge = StubBridge(verbose=False)

    contacts = Contacts(bridge)
    found = contacts.list(query="Ada")
    assert len(found) == 1 and found[0].display_name == "Ada Lovelace"

    sensors = Sensors(bridge)
    reading = sensors.read(SensorType.ACCELEROMETER)
    assert reading is not None and reading.values == (0.0, 9.81, 0.0)
    stream: list[float] = []
    unsub = sensors.subscribe(SensorType.GYROSCOPE, lambda r: stream.append(r.values[0]))
    assert "gyroscope" in bridge.active_sensors
    sensors._deliver_reading({"sensor": "gyroscope", "values": [1.5, 0.0, 0.0]})
    assert stream == [1.5]
    unsub()
    assert "gyroscope" not in bridge.active_sensors

    conn = Connectivity(bridge)
    status = conn.status()
    assert status.connected is True and status.connection_type is ConnectionType.WIFI

    info = DeviceInfo(bridge)
    assert info.details().platform == "stub"
    assert info.battery().level == 92

    cal = CalendarService(bridge)
    ev_id = cal.create_event("Standup", start_ts=1000.0, end_ts=2000.0, location="Kyiv")
    assert ev_id == "ev-1"
    events = cal.list_events()
    assert len(events) == 1 and events[0].title == "Standup"
    assert Permission.READ_CALENDAR.value in bridge.granted


def test_android_bridge_delegates_new_apis_via_service_bridge_reflection() -> None:
    calls: list[tuple[str, str, tuple[Any, ...]]] = []

    def _service_invoker(cls: str, method: str, *args: Any) -> Any:
        calls.append((cls, method, args))
        if cls.endswith("BleService") and method == "isAvailable":
            return True
        if cls.endswith("NfcService") and method == "readTag":
            return json.dumps({"tag_id": "AABB", "records": []})
        if cls.endswith("DeviceExtrasService") and method == "deviceInfo":
            return json.dumps({"platform": "android", "model": "Pixel 9"})
        if cls.endswith("DeepLinkService") and method == "initialLink":
            return "myapp://home"
        return ""

    bridge = AndroidBridge()
    bridge._service_invoker = _service_invoker
    assert bridge.ble_available() is True
    assert bridge.nfc_read_tag() == {"tag_id": "AABB", "records": []}
    assert bridge.device_info()["model"] == "Pixel 9"
    assert bridge.initial_deep_link() == "myapp://home"
    assert len(calls) == 4


def test_android_bridge_service_rpc_without_jnius_buffers_ui_events() -> None:
    from collections import deque

    from pymobile.core.api.ble import BleManager
    from pymobile.core.bridge.android import AndroidBridge

    class _FakeNative:
        def __init__(self) -> None:
            self.rendered: list[str] = []
            self.events: deque[tuple[str, str, str]] = deque()

        def render(self, payload: str) -> None:
            self.rendered.append(payload)
            data = json.loads(payload)
            call = data["__service_call__"]
            # Simulate a UI click arriving before the RPC reply
            self.events.append(("btn1", "press", ""))
            self.events.append(
                (
                    call["id"],
                    "__service_result__",
                    json.dumps(
                        {
                            "ok": True,
                            "value": json.dumps(
                                {
                                    "platform": "android",
                                    "model": "Pixel 9",
                                    "manufacturer": "Google",
                                }
                            ),
                        }
                    ),
                )
            )

        def next_event(self, _timeout_ms: int = -1) -> tuple[str, str, str] | None:
            return self.events.popleft() if self.events else None

    native = _FakeNative()
    bridge = AndroidBridge.with_native(native)
    info = bridge.device_info()
    assert info["manufacturer"] == "Google"
    assert info["model"] == "Pixel 9"
    # Buffered UI press was preserved for the event loop
    assert bridge.next_event() == ("btn1", "press", "")

    # BleManager.start_scan accepts optional timeout_ms without error
    ble = BleManager(bridge)
    native.events.clear()
    native.render = lambda p: native.events.append(  # type: ignore[method-assign]
        (
            json.loads(p)["__service_call__"]["id"],
            "__service_result__",
            json.dumps({"ok": True, "value": "[]"}),
        )
    )
    assert ble.start_scan(timeout_ms=500, request_permission=False) == []


def test_android_renderer_sources_preserve_edittext_focus_across_updates() -> None:
    from pymobile.resources import resource_path

    main_activity = resource_path("android", "java", "MainActivity.java").read_text(
        encoding="utf-8"
    )
    view_updates = resource_path("android", "java", "ViewUpdates.java").read_text(encoding="utf-8")
    service_rpc = resource_path("android", "java", "ServiceRpc.java").read_text(encoding="utf-8")

    assert "restoreEditTextFocus" in main_activity
    assert "showSoftInput" in main_activity
    assert "hasFocusedInput" in view_updates
    assert "__service_call__" in service_rpc
    assert "__service_result__" in service_rpc
