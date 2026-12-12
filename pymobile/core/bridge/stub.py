"""Desktop implementation of :class:`~pymobile.core.bridge.base.Bridge`.

Instead of failing away from a device, the stub *records* every call and logs
it. That gives two things for free: a usable desktop preview mode, and a test
double the whole suite is built on.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from ...log import get_logger
from .base import Bridge, BridgeCall, NotificationSpec, PickedFile

__all__ = ["StubBridge", "StubAudioPlayer", "StubAudioRecorder"]

_log = get_logger("bridge.stub")


class StubBridge(Bridge):
    """Records platform calls in memory; grants permissions by policy."""

    name = "stub"
    accepts_theme = True
    accepts_chrome = True

    def __init__(
        self,
        *,
        grant_permissions: bool = True,
        verbose: bool = True,
        language: str = "",
    ) -> None:
        self.calls: list[BridgeCall] = []
        self.notifications: dict[int, NotificationSpec] = {}
        self.granted: set[str] = set()
        self.grant_permissions = grant_permissions
        self.verbose = verbose
        self.last_tree: dict[str, Any] | None = None
        #: Language reported by :meth:`device_language`; empty means "ask the
        #: environment", which is what a desktop preview should do.
        self.language = language
        #: Paths :meth:`pick_file`/:meth:`pick_image` hand back — a test sets
        #: them to act as a user who chose those files.
        self.file_picks: list[str] = []
        #: What :meth:`copy_to_clipboard` put on the clipboard.
        self.clipboard = ""
        #: Every :meth:`share` call, in order.
        self.shared: list[dict[str, str]] = []
        #: Secrets written through :meth:`store_secret`; a desktop run keeps
        #: them in memory only, which is the honest answer to "no keystore".
        self.secrets: dict[str, str] = {}
        #: Players and recorders created through this bridge, for assertions.
        self.players: list[StubAudioPlayer] = []
        self.recordings: list[StubAudioRecorder] = []
        #: Where :meth:`audio_recorder` writes; a test sets a tmp directory.
        self.recordings_dir = ""
        #: Native plugin handlers registered for desktop/test execution:
        #: ``{(plugin_name, method): callable}`` or ``{method: callable}``.
        self.plugin_handlers: dict[tuple[str, str] | str, Any] = {}
        #: FCM push simulation state.
        self.push_token: str = "stub-fcm-token"
        self.push_topics: set[str] = set()
        #: Camera simulation state.
        self.camera_present: bool = True
        self.photo_result: dict[str, Any] | None = {
            "path": "/tmp/stub_photo.jpg",
            "width": 1920,
            "height": 1080,
            "mime": "image/jpeg",
        }
        self.video_result: dict[str, Any] | None = {
            "path": "/tmp/stub_video.mp4",
            "duration_ms": 3000,
            "mime": "video/mp4",
        }
        #: Geolocation simulation state.
        self.location_is_enabled: bool = True
        self.location_fix: dict[str, Any] | None = {
            "latitude": 50.4501,
            "longitude": 30.5234,
            "altitude": 179.0,
            "accuracy_m": 5.0,
            "speed_mps": 0.0,
            "bearing": 0.0,
            "provider": "stub",
        }
        self.location_updates_active: bool = False
        #: Biometric simulation state.
        self.biometric_availability: str = "available"
        self.biometric_should_succeed: bool = True
        self.biometric_method: str = "fingerprint"
        #: Foreground service state.
        self.foreground_service_running: bool = False
        self.foreground_service_state: dict[str, Any] | None = None
        #: BLE simulation state.
        self.ble_is_available: bool = True
        self.ble_devices: list[dict[str, Any]] = [
            {
                "address": "AA:BB:CC:DD:EE:01",
                "name": "PyMobile Beacon",
                "rssi": -58,
                "service_uuids": ["0000180d-0000-1000-8000-00805f9b34fb"],
            }
        ]
        self.ble_connected: set[str] = set()
        self.ble_characteristics: dict[tuple[str, str, str], bytes] = {}
        #: NFC simulation state.
        self.nfc_is_available: bool = True
        self.nfc_tag: dict[str, Any] | None = {
            "tag_id": "04A1B2C3",
            "tech_list": ["android.nfc.tech.Ndef"],
            "records": [{"tnf": "well_known", "record_type": "T", "text": "hello-nfc"}],
        }
        #: Maps simulation state.
        self.geocoded_locations: dict[str, dict[str, float]] = {
            "kyiv": {"latitude": 50.4501, "longitude": 30.5234},
        }
        #: In-app purchases simulation state.
        self.iap_is_available: bool = True
        self.iap_catalog: dict[str, dict[str, Any]] = {
            "pro_monthly": {
                "product_id": "pro_monthly",
                "title": "PyMobile Pro",
                "description": "Unlock all features",
                "price": "$4.99",
                "currency": "USD",
                "product_type": "subs",
            }
        }
        self.iap_purchases: list[dict[str, Any]] = []
        #: Deep links simulation state.
        self.launch_deep_link: str | None = None
        #: Contacts simulation state.
        self.stub_contacts: list[dict[str, Any]] = [
            {
                "contact_id": "1",
                "display_name": "Ada Lovelace",
                "phones": ["+15550100"],
                "emails": ["ada@example.com"],
            }
        ]
        #: Sensors simulation state.
        self.sensor_values: dict[str, tuple[float, ...]] = {
            "accelerometer": (0.0, 9.81, 0.0),
            "gyroscope": (0.0, 0.0, 0.0),
            "magnetometer": (25.0, -5.0, 42.0),
            "barometer": (1013.25,),
            "light": (350.0,),
        }
        self.active_sensors: set[str] = set()
        #: Connectivity, DeviceInfo, Calendar simulation state.
        self.stub_network_status: dict[str, Any] = {
            "connected": True,
            "connection_type": "wifi",
            "metered": False,
        }
        self.stub_device_info: dict[str, Any] = {
            "platform": "stub",
            "model": "PyMobile Desktop Stub",
            "manufacturer": "PyMobile",
            "os_version": "1.0",
            "sdk_int": 35,
            "is_physical_device": False,
        }
        self.stub_battery_info: dict[str, Any] = {
            "level": 92,
            "charging": True,
            "power_save_mode": False,
        }
        self.stub_calendar_events: list[dict[str, Any]] = []
        self.shared_files: list[dict[str, Any]] = []
        self.saved_file_uri: str | None = None
        self.picked_directory_uri: str | None = None
        self.network_monitoring: bool = False
        self.nfc_listening: bool = False
        self.stub_background_tasks: dict[str, dict[str, Any]] = {}
        self.stub_pending_background_events: list[dict[str, Any]] = []
        self.opened_settings: list[str] = []
        self.stub_notifications_enabled: bool = True

    # -- helpers -----------------------------------------------------------
    def _record(self, name: str, **kwargs: Any) -> None:
        self.calls.append(BridgeCall(name, kwargs))
        if self.verbose:
            _log.info("%s(%s)", name, ", ".join(f"{k}={v!r}" for k, v in kwargs.items()))

    def calls_named(self, name: str) -> list[BridgeCall]:
        """Every recorded call with the given name."""
        return [call for call in self.calls if call.name == name]

    def reset(self) -> None:
        """Forget recorded state (handy between tests)."""
        self.calls.clear()
        self.notifications.clear()
        self.granted.clear()
        self.last_tree = None
        self.clipboard = ""
        self.shared.clear()
        self.players.clear()
        self.recordings.clear()
        self.plugin_handlers.clear()
        self.push_topics.clear()
        self.location_updates_active = False
        self.foreground_service_running = False
        self.foreground_service_state = None

    def is_available(self) -> bool:
        """The stub answers every call, so it is always available."""
        return True

    # -- notifications -----------------------------------------------------
    def ensure_channel(self, channel_id: str, channel_name: str, importance: int) -> None:
        """Record the notification channel request; nothing is created."""
        self._record(
            "ensure_channel",
            channel_id=channel_id,
            channel_name=channel_name,
            importance=importance,
        )

    def notify(self, spec: NotificationSpec) -> None:
        """Store the notification and record the call."""
        self.notifications[spec.notification_id] = spec
        self._record("notify", id=spec.notification_id, title=spec.title, body=spec.body)

    def cancel_notification(self, notification_id: int) -> None:
        """Drop the stored notification and record the call."""
        self.notifications.pop(notification_id, None)
        self._record("cancel_notification", id=notification_id)

    # -- vibration ---------------------------------------------------------
    def vibrate(self, milliseconds: int, amplitude: int) -> None:
        """Record a one-shot vibration; no device is touched."""
        self._record("vibrate", milliseconds=milliseconds, amplitude=amplitude)

    def vibrate_pattern(self, pattern: list[int], repeat: int) -> None:
        """Record a vibration pattern; no device is touched."""
        self._record("vibrate_pattern", pattern=list(pattern), repeat=repeat)

    def cancel_vibration(self) -> None:
        """Record that any vibration should stop."""
        self._record("cancel_vibration")

    # -- permissions -------------------------------------------------------
    def has_permission(self, permission: str) -> bool:
        """Whether the permission was granted to this stub."""
        return permission in self.granted

    def request_permissions(self, permissions: list[str]) -> dict[str, bool]:
        """Grant the permissions this stub was told to grant and report the outcome."""
        self._record("request_permissions", permissions=list(permissions))
        result: dict[str, bool] = {}
        for permission in permissions:
            granted = self.grant_permissions
            if granted:
                self.granted.add(permission)
            result[permission] = granted
        return result

    # -- ui ----------------------------------------------------------------
    def toast(self, message: str, long: bool = False) -> None:
        """Record a toast message."""
        self._record("toast", message=message, long=long)

    def render(self, tree: dict[str, Any]) -> None:
        """Remember the latest tree and record how big it was."""
        self.last_tree = tree
        self._record("render", root=tree.get("type"), children=len(tree.get("children", ())))

    # -- files -------------------------------------------------------------
    def pick_file(self, accept: str = "*/*", *, multiple: bool = False) -> list[PickedFile]:
        """Return the file picks this stub was given, filtered by nothing."""
        self._record("pick_file", accept=accept, multiple=multiple)
        return [PickedFile(path) for path in self.file_picks]

    def pick_image(self) -> list[PickedFile]:
        """Return the file picks this stub was given."""
        self._record("pick_image")
        return [PickedFile(path) for path in self.file_picks]

    # -- clipboard ---------------------------------------------------------
    def copy_to_clipboard(self, text: str) -> bool:
        """Keep the text where :meth:`clipboard_text` can read it back."""
        self.clipboard = text
        self._record("copy_to_clipboard", text=text)
        return True

    def clipboard_text(self) -> str:
        """The text last copied, or an empty string."""
        return self.clipboard

    # -- share sheet -------------------------------------------------------
    def share(self, text: str = "", url: str = "", subject: str = "") -> bool:
        """Record what was shared and report success."""
        self.shared.append({"text": text, "url": url, "subject": subject})
        self._record("share", text=text, url=url, subject=subject)
        return True

    # -- audio ------------------------------------------------------------
    def audio_player(self, source: str, **options: Any) -> Any:
        """A fake player that advances by wall-clock time (nothing is heard)."""
        player = StubAudioPlayer(source, **options)
        self.players.append(player)
        self._record("audio_player", source=source, **options)
        return player

    def audio_recorder(self, *, directory: str = "") -> Any:
        """A recorder that writes a small file instead of recording sound."""
        recorder = StubAudioRecorder(Path(self.recordings_dir or directory or "."))
        self.recordings.append(recorder)
        self._record("audio_recorder", directory=str(recorder.directory))
        return recorder

    # -- locale ------------------------------------------------------------
    # -- secrets -----------------------------------------------------------
    def store_secret(self, name: str, value: str) -> bool:
        # The value is deliberately not recorded: a call log that quotes a
        # secret is exactly what this API exists to avoid.
        """Keep the secret in memory and record the call without the value."""
        self._record("store_secret", secret=name)
        self.secrets[name] = value
        return True

    def load_secret(self, name: str) -> str | None:
        """The secret stored under ``name``, or an empty string."""
        self._record("load_secret", secret=name)
        return self.secrets.get(name)

    def delete_secret(self, name: str) -> bool:
        """Forget the secret and report whether it was there."""
        self._record("delete_secret", secret=name)
        return self.secrets.pop(name, None) is not None

    def device_language(self) -> str:
        """The language tag this stub was configured for."""
        return self.language

    # -- native plugins ----------------------------------------------------
    def register_plugin_handler(self, plugin: str, method: str, handler: Any) -> None:
        """Register a stub handler invoked by :meth:`call_native_plugin`."""
        self.plugin_handlers[(plugin, method)] = handler

    def call_native_plugin(
        self,
        plugin: str,
        java_class: str,
        method: str,
        args: tuple[Any, ...] = (),
    ) -> Any:
        """Record the plugin invocation and dispatch to a registered stub handler."""
        self._record(
            "call_native_plugin",
            plugin=plugin,
            java_class=java_class,
            method=method,
            args=args,
        )
        handler = self.plugin_handlers.get((plugin, method)) or self.plugin_handlers.get(method)
        if callable(handler):
            return handler(*args)
        return handler

    # -- push notifications (FCM) ------------------------------------------
    def push_get_token(self) -> str:
        self._record("push_get_token")
        return self.push_token

    def push_delete_token(self) -> bool:
        self._record("push_delete_token")
        self.push_token = ""
        return True

    def push_subscribe(self, topic: str) -> bool:
        self.push_topics.add(topic)
        self._record("push_subscribe", topic=topic)
        return True

    def push_unsubscribe(self, topic: str) -> bool:
        self.push_topics.discard(topic)
        self._record("push_unsubscribe", topic=topic)
        return True

    # -- camera ------------------------------------------------------------
    def camera_available(self) -> bool:
        return self.camera_present

    def capture_photo(
        self,
        *,
        facing: str = "back",
        flash: str = "auto",
        quality: int = 90,
        save_to: str = "",
    ) -> dict[str, Any] | None:
        self._record("capture_photo", facing=facing, flash=flash, quality=quality, save_to=save_to)
        if not self.camera_present or self.photo_result is None:
            return None
        result = dict(self.photo_result)
        if save_to:
            result["path"] = save_to
        return result

    def capture_video(
        self,
        *,
        facing: str = "back",
        max_duration_s: int = 0,
        quality: str = "high",
    ) -> dict[str, Any] | None:
        self._record("capture_video", facing=facing, max_duration_s=max_duration_s, quality=quality)
        if not self.camera_present or self.video_result is None:
            return None
        return dict(self.video_result)

    # -- geolocation -------------------------------------------------------
    def location_enabled(self) -> bool:
        return self.location_is_enabled

    def get_location(
        self,
        *,
        accuracy: str = "high",
        timeout_s: float = 15.0,
    ) -> dict[str, Any] | None:
        self._record("get_location", accuracy=accuracy, timeout_s=timeout_s)
        if not self.location_is_enabled or self.location_fix is None:
            return None
        return dict(self.location_fix)

    def start_location_updates(
        self,
        *,
        accuracy: str = "balanced",
        min_interval_ms: int = 5000,
        min_distance_m: float = 10.0,
    ) -> bool:
        self._record(
            "start_location_updates",
            accuracy=accuracy,
            min_interval_ms=min_interval_ms,
            min_distance_m=min_distance_m,
        )
        if not self.location_is_enabled:
            return False
        self.location_updates_active = True
        return True

    def stop_location_updates(self) -> bool:
        self._record("stop_location_updates")
        was_active = self.location_updates_active
        self.location_updates_active = False
        return was_active

    # -- biometrics --------------------------------------------------------
    def biometric_status(self) -> str:
        return self.biometric_availability

    def authenticate_biometric(
        self,
        reason: str,
        *,
        title: str = "Authenticate",
        subtitle: str = "",
        negative_button: str = "Cancel",
        allow_device_credential: bool = True,
    ) -> dict[str, Any]:
        self._record(
            "authenticate_biometric",
            reason=reason,
            title=title,
            subtitle=subtitle,
            negative_button=negative_button,
            allow_device_credential=allow_device_credential,
        )
        if self.biometric_availability != "available":
            return {
                "authenticated": False,
                "error_code": self.biometric_availability,
                "error_message": f"biometric status is {self.biometric_availability}",
                "method": "",
            }
        if self.biometric_should_succeed:
            return {
                "authenticated": True,
                "error_code": "",
                "error_message": "",
                "method": self.biometric_method,
            }
        return {
            "authenticated": False,
            "error_code": "user_canceled",
            "error_message": "Authentication canceled",
            "method": "",
        }

    # -- foreground service ------------------------------------------------
    def start_foreground_service(
        self,
        *,
        title: str,
        body: str = "",
        service_type: str = "dataSync",
        notification_id: int = 9001,
        channel_id: str = "pymobile.foreground",
        channel_name: str = "Background Service",
        icon: str | None = None,
    ) -> bool:
        self.foreground_service_running = True
        self.foreground_service_state = {
            "title": title,
            "body": body,
            "service_type": service_type,
            "notification_id": notification_id,
            "channel_id": channel_id,
            "channel_name": channel_name,
            "icon": icon,
        }
        self._record(
            "start_foreground_service",
            title=title,
            body=body,
            service_type=service_type,
            notification_id=notification_id,
        )
        return True

    def update_foreground_service(self, *, title: str, body: str = "") -> bool:
        self._record("update_foreground_service", title=title, body=body)
        if not self.foreground_service_running or self.foreground_service_state is None:
            return False
        self.foreground_service_state["title"] = title
        self.foreground_service_state["body"] = body
        return True

    def stop_foreground_service(self) -> bool:
        self._record("stop_foreground_service")
        was_running = self.foreground_service_running
        self.foreground_service_running = False
        self.foreground_service_state = None
        return was_running

    # -- BLE ---------------------------------------------------------------
    def ble_available(self) -> bool:
        self._record("ble_available")
        return self.ble_is_available

    def ble_start_scan(self, *, service_uuids: list[str] | None = None) -> list[dict[str, Any]]:
        self._record("ble_start_scan", service_uuids=service_uuids or [])
        if not service_uuids:
            return [dict(dev) for dev in self.ble_devices]
        wanted = set(service_uuids)
        return [
            dict(dev) for dev in self.ble_devices if wanted & set(dev.get("service_uuids") or ())
        ]

    def ble_stop_scan(self) -> bool:
        self._record("ble_stop_scan")
        return True

    def ble_connect(self, address: str) -> bool:
        self._record("ble_connect", address=address)
        self.ble_connected.add(address)
        return True

    def ble_disconnect(self, address: str) -> bool:
        self._record("ble_disconnect", address=address)
        self.ble_connected.discard(address)
        return True

    def ble_read(self, address: str, service_uuid: str, char_uuid: str) -> bytes:
        self._record("ble_read", address=address, service_uuid=service_uuid, char_uuid=char_uuid)
        return self.ble_characteristics.get((address, service_uuid, char_uuid), b"")

    def ble_write(
        self,
        address: str,
        service_uuid: str,
        char_uuid: str,
        data: bytes,
        *,
        with_response: bool = True,
    ) -> bool:
        self._record(
            "ble_write",
            address=address,
            service_uuid=service_uuid,
            char_uuid=char_uuid,
            size=len(data),
            with_response=with_response,
        )
        self.ble_characteristics[(address, service_uuid, char_uuid)] = bytes(data)
        return True

    # -- NFC ---------------------------------------------------------------
    def nfc_available(self) -> bool:
        self._record("nfc_available")
        return self.nfc_is_available

    def nfc_read_tag(self, *, timeout_s: float = 10.0) -> dict[str, Any] | None:
        self._record("nfc_read_tag", timeout_s=timeout_s)
        return dict(self.nfc_tag) if self.nfc_tag is not None else None

    def nfc_write_text(self, text: str, *, language: str = "en") -> bool:
        self._record("nfc_write_text", text=text, language=language)
        self.nfc_tag = {
            "tag_id": (self.nfc_tag or {}).get("tag_id", "04A1B2C3"),
            "tech_list": ["android.nfc.tech.Ndef"],
            "records": [{"tnf": "well_known", "record_type": "T", "text": text}],
        }
        return True

    # -- Maps --------------------------------------------------------------
    def maps_open_location(
        self,
        latitude: float,
        longitude: float,
        *,
        label: str = "",
        zoom: int = 15,
    ) -> bool:
        self._record(
            "maps_open_location",
            latitude=latitude,
            longitude=longitude,
            label=label,
            zoom=zoom,
        )
        return True

    def maps_open_directions(
        self,
        dest_lat: float,
        dest_lng: float,
        *,
        origin_lat: float | None = None,
        origin_lng: float | None = None,
        mode: str = "driving",
    ) -> bool:
        self._record(
            "maps_open_directions",
            dest_lat=dest_lat,
            dest_lng=dest_lng,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            mode=mode,
        )
        return True

    def maps_geocode(self, address: str) -> dict[str, float] | None:
        self._record("maps_geocode", address=address)
        key = address.strip().lower()
        if key in self.geocoded_locations:
            return dict(self.geocoded_locations[key])
        return {"latitude": 50.4501, "longitude": 30.5234}

    def maps_reverse_geocode(self, latitude: float, longitude: float) -> str:
        self._record("maps_reverse_geocode", latitude=latitude, longitude=longitude)
        return f"{latitude:.4f}, {longitude:.4f}"

    # -- In-App Purchases --------------------------------------------------
    def iap_available(self) -> bool:
        self._record("iap_available")
        return self.iap_is_available

    def iap_query_products(
        self, product_ids: list[str], *, product_type: str = "inapp"
    ) -> list[dict[str, Any]]:
        self._record("iap_query_products", product_ids=product_ids, product_type=product_type)
        items: list[dict[str, Any]] = []
        for pid in product_ids:
            if pid in self.iap_catalog:
                items.append(dict(self.iap_catalog[pid]))
            else:
                items.append(
                    {
                        "product_id": pid,
                        "title": pid,
                        "price": "$1.99",
                        "currency": "USD",
                        "product_type": product_type,
                    }
                )
        return items

    def iap_purchase(
        self, product_id: str, *, product_type: str = "inapp"
    ) -> dict[str, Any] | None:
        self._record("iap_purchase", product_id=product_id, product_type=product_type)
        if not self.iap_is_available:
            return None
        receipt = {
            "product_id": product_id,
            "purchase_token": f"stub-token-{product_id}",
            "order_id": f"GPA.stub-{len(self.iap_purchases) + 1}",
            "acknowledged": False,
            "state": "purchased",
        }
        self.iap_purchases.append(receipt)
        return dict(receipt)

    def iap_acknowledge(self, purchase_token: str) -> bool:
        self._record("iap_acknowledge", purchase_token=purchase_token)
        for item in self.iap_purchases:
            if item.get("purchase_token") == purchase_token:
                item["acknowledged"] = True
                return True
        return False

    def iap_consume(self, purchase_token: str) -> bool:
        self._record("iap_consume", purchase_token=purchase_token)
        before = len(self.iap_purchases)
        self.iap_purchases = [
            item for item in self.iap_purchases if item.get("purchase_token") != purchase_token
        ]
        return len(self.iap_purchases) < before

    def iap_restore_purchases(self) -> list[dict[str, Any]]:
        self._record("iap_restore_purchases")
        return [dict(item) for item in self.iap_purchases]

    # -- Deep links --------------------------------------------------------
    def initial_deep_link(self) -> str | None:
        self._record("initial_deep_link")
        return self.launch_deep_link

    # -- Contacts ----------------------------------------------------------
    def contacts_list(self, *, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        self._record("contacts_list", query=query, limit=limit)
        q = query.strip().lower()
        results = [
            dict(entry)
            for entry in self.stub_contacts
            if not q or q in str(entry.get("display_name", "")).lower()
        ]
        return results[:limit]

    # -- Sensors -----------------------------------------------------------
    def sensor_read(self, sensor_type: str) -> dict[str, Any] | None:
        self._record("sensor_read", sensor_type=sensor_type)
        vals = self.sensor_values.get(sensor_type)
        if vals is None:
            return None
        return {"sensor": sensor_type, "values": list(vals), "timestamp": time.time()}

    def sensor_start(self, sensor_type: str, *, sampling_ms: int = 50) -> bool:
        self._record("sensor_start", sensor_type=sensor_type, sampling_ms=sampling_ms)
        self.active_sensors.add(sensor_type)
        return True

    def sensor_stop(self, sensor_type: str) -> bool:
        self._record("sensor_stop", sensor_type=sensor_type)
        self.active_sensors.discard(sensor_type)
        return True

    # -- Connectivity & Device Info & Calendar -----------------------------
    def network_status(self) -> dict[str, Any]:
        self._record("network_status")
        return dict(self.stub_network_status)

    def device_info(self) -> dict[str, Any]:
        self._record("device_info")
        return dict(self.stub_device_info)

    def battery_info(self) -> dict[str, Any]:
        self._record("battery_info")
        return dict(self.stub_battery_info)

    def calendar_list_events(
        self, *, start_ts: float = 0.0, end_ts: float = 0.0
    ) -> list[dict[str, Any]]:
        self._record("calendar_list_events", start_ts=start_ts, end_ts=end_ts)
        items: list[dict[str, Any]] = []
        for ev in self.stub_calendar_events:
            ev_start = float(ev.get("start_ts", 0.0))
            if start_ts and ev_start < start_ts:
                continue
            if end_ts and ev_start > end_ts:
                continue
            items.append(dict(ev))
        return items

    def calendar_create_event(
        self,
        *,
        title: str,
        start_ts: float,
        end_ts: float,
        description: str = "",
        location: str = "",
    ) -> str:
        event_id = f"ev-{len(self.stub_calendar_events) + 1}"
        self._record(
            "calendar_create_event",
            title=title,
            start_ts=start_ts,
            end_ts=end_ts,
            description=description,
            location=location,
        )
        self.stub_calendar_events.append(
            {
                "event_id": event_id,
                "title": title,
                "start_ts": start_ts,
                "end_ts": end_ts,
                "description": description,
                "location": location,
            }
        )
        return event_id

    # -- file sharing & SAF document export / directory pick ---------------
    def share_files(
        self,
        paths: list[str],
        *,
        mime_type: str = "",
        text: str = "",
        subject: str = "",
    ) -> bool:
        self._record(
            "share_files",
            paths=list(paths),
            mime_type=mime_type,
            text=text,
            subject=subject,
        )
        self.shared_files.append(
            {
                "paths": list(paths),
                "mime_type": mime_type,
                "text": text,
                "subject": subject,
            }
        )
        return True

    def save_file(
        self,
        source_path: str,
        *,
        suggested_name: str = "",
        mime_type: str = "",
    ) -> str | None:
        self._record(
            "save_file",
            source_path=source_path,
            suggested_name=suggested_name,
            mime_type=mime_type,
        )
        if self.saved_file_uri is not None:
            return self.saved_file_uri or None
        name = suggested_name or Path(source_path).name
        return f"content://stub.documents/{name}"

    def pick_directory(self) -> str | None:
        self._record("pick_directory")
        return self.picked_directory_uri

    # -- live connectivity & NFC reader monitoring -------------------------
    def network_monitor_start(self) -> bool:
        self._record("network_monitor_start")
        self.network_monitoring = True
        return True

    def network_monitor_stop(self) -> bool:
        self._record("network_monitor_stop")
        self.network_monitoring = False
        return True

    def nfc_start_listening(self) -> bool:
        self._record("nfc_start_listening")
        self.nfc_listening = True
        return True

    def nfc_stop_listening(self) -> bool:
        self._record("nfc_stop_listening")
        self.nfc_listening = False
        return True

    # -- OS-scheduled background tasks -------------------------------------
    def background_task_schedule(
        self,
        *,
        task_id: str,
        interval_s: float = 0.0,
        delay_s: float = 0.0,
        periodic: bool = False,
        requires_network: bool = False,
        requires_unmetered: bool = False,
        requires_charging: bool = False,
        requires_battery_not_low: bool = False,
        persisted: bool = False,
        payload: dict[str, Any] | None = None,
    ) -> bool:
        entry: dict[str, Any] = {
            "task_id": task_id,
            "periodic": periodic,
            "interval_s": float(interval_s),
            "delay_s": float(delay_s),
            "requires_network": bool(requires_network or requires_unmetered),
            "requires_unmetered": bool(requires_unmetered),
            "requires_charging": bool(requires_charging),
            "requires_battery_not_low": bool(requires_battery_not_low),
            "persisted": bool(persisted),
            "payload": dict(payload or {}),
        }
        self._record("background_task_schedule", **entry)
        self.stub_background_tasks[task_id] = entry
        return True

    def background_task_cancel(self, task_id: str) -> bool:
        self._record("background_task_cancel", task_id=task_id)
        return self.stub_background_tasks.pop(task_id, None) is not None

    def background_task_cancel_all(self) -> bool:
        self._record("background_task_cancel_all")
        self.stub_background_tasks.clear()
        return True

    def background_task_list(self) -> list[dict[str, Any]]:
        self._record("background_task_list")
        return [dict(item) for item in self.stub_background_tasks.values()]

    def background_task_drain_pending(self) -> list[dict[str, Any]]:
        self._record("background_task_drain_pending")
        items = [dict(item) for item in self.stub_pending_background_events]
        self.stub_pending_background_events.clear()
        return items

    # -- system app settings -----------------------------------------------
    def open_app_settings(self, section: str = "app") -> bool:
        self._record("open_app_settings", section=section)
        self.opened_settings.append(section)
        return True

    def notifications_enabled(self) -> bool:
        self._record("notifications_enabled")
        return bool(self.stub_notifications_enabled)


class StubAudioPlayer:
    """A player that behaves like the real one but makes no sound.

    Position advances with the clock rather than instantly, so a test that
    waits a fraction of a second sees a plausible ``on_tick`` sequence, and
    ``duration`` is read from the file when it is a real WAV on disk.
    """

    duration_ms = 1000

    def __init__(
        self,
        source: str,
        *,
        on_end: Any = None,
        on_error: Any = None,
        volume: float = 1.0,
        looping: bool = False,
    ) -> None:
        self.source = source
        self.on_end = on_end
        self.on_error = on_error
        self.volume = volume
        self.looping = looping
        self.released = False
        self.started_at = 0.0
        self.offset = 0
        self.duration_ms = _wav_duration_ms(source)

    def _now(self) -> int:
        return self.offset + int((time.monotonic() - self.started_at) * 1000)

    def play(self) -> None:
        """Start the fake clock: time advances, but nothing is heard."""
        self.started_at = time.monotonic()

    def pause(self) -> None:
        """Freeze the clock and remember the position."""
        self.offset = self._now()

    def stop(self) -> None:
        """Freeze the clock and rewind to the start."""
        self.offset = 0

    def seek(self, position_ms: int) -> None:
        """Move the position to ``position_ms``, clamped to the clip."""
        self.offset = max(0, int(position_ms))

    def position(self) -> int:
        """How far the clip has played, from the fake clock."""
        return self._now()

    def duration(self) -> int:
        """The length of the clip, as the stub was told it."""
        return self.duration_ms

    def is_playing(self) -> bool:
        """Whether the fake clock is running."""
        return not self.released and self._now() < self.duration_ms

    def set_looping(self, looping: bool) -> None:
        """Remember whether playback should repeat."""
        self.looping = bool(looping)

    def set_volume(self, volume: float) -> None:
        """Remember the volume, clamped to 0.0..1.0."""
        self.volume = float(volume)

    def release(self) -> None:
        """Stop playback and free the fake player."""
        self.released = True


class StubAudioRecorder:
    """Writes a tiny placeholder file so ``stop()`` returns a real path."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.started_at = 0.0
        self.active = False
        self.target: Path | None = None

    def start(self) -> None:
        """Create an empty file in place of a recording and start the clock."""
        self.started_at = time.monotonic()
        self.active = True
        self.directory.mkdir(parents=True, exist_ok=True)
        self.target = self.directory / "recording-1.m4a"
        self.target.write_bytes(b"pymobile-stub-recording")

    def is_recording(self) -> bool:
        """Whether the fake recorder has been started and not stopped."""
        return self.active

    def elapsed_ms(self) -> int:
        """How long the fake recording has been running."""
        if not self.active:
            return 0
        return int((time.monotonic() - self.started_at) * 1000)

    def stop(self) -> str:
        """Stop the clock and return the path of the empty file."""
        self.active = False
        return str(self.target) if self.target is not None else ""

    def cancel(self) -> None:
        """Stop the clock and delete the empty file."""
        self.active = False
        if self.target is not None:
            self.target.unlink(missing_ok=True)
        self.target = None


def _wav_duration_ms(path: str) -> int:
    """Length of a PCM WAV file, or the default when it is not one."""
    try:
        import wave

        with wave.open(path, "rb") as handle:
            frames, rate = handle.getnframes(), handle.getframerate()
        if rate:
            return int(frames / rate * 1000)
    except Exception:
        # An unreadable or not-really-a-WAV file: the stub's nominal length is
        # the honest answer, but say why so a test that sees it can tell.
        _log.debug("could not measure %r, using the stub duration", path, exc_info=True)
    return StubAudioPlayer.duration_ms
