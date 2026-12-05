"""On-device bridge backed by the ``_pymobile_android`` built-in module.

The module is injected by the JNI layer when the app runs inside an APK, so it
is imported lazily and its absence simply means "not on a device".

Compared with :class:`~pymobile.core.bridge.jni.JNIBridge` (which drives the
platform through pyjnius) this bridge speaks to purpose-built C functions, so
there is no reflection cost on the hot render path.
"""

from __future__ import annotations

import contextlib
import json
import threading
import time
from collections import deque
from typing import Any

from ...errors import BridgeError
from ...log import get_logger
from .base import Bridge, NotificationSpec, PickedFile, _check_openable_url

__all__ = [
    "AndroidBridge",
    "NativeAudioPlayer",
    "NativeAudioRecorder",
    "native_module",
]

_log = get_logger("bridge.android")


def native_module() -> Any | None:
    """Return the injected native module, or ``None`` off-device."""
    try:
        import _pymobile_android  # type: ignore[import-not-found]
    except ImportError:
        return None
    return _pymobile_android


class AndroidBridge(Bridge):
    """Talks to Android through the compiled PyMobile runtime."""

    name = "android"

    #: The device renderer draws its default colours from the app theme.
    accepts_theme = True
    # ``chrome`` carries the screen title and ``can_go_back``; the window needs
    # the second one to decide whether the back gesture belongs to the app or
    # to the platform (A9: a permanently registered callback swallowed it).
    accepts_chrome = True

    #: The tree goes to ``ViewBuilder.java``, which has one branch per built-in
    #: type and drops anything else. Apps are warned about unknown types (see
    #: ``App._check_widget_types``).
    native_widgets = True

    def __init__(self) -> None:
        self._native = native_module()
        self._granted: set[str] = set()
        self._service_invoker: Any = None
        self._init_service_rpc()

    @classmethod
    def with_native(cls, native: Any, *, service_invoker: Any = None) -> AndroidBridge:
        """Build a bridge around an explicit native module (tests, custom runtimes)."""
        bridge = cls.__new__(cls)
        bridge._native = native
        bridge._granted = set()
        bridge._service_invoker = service_invoker
        bridge._init_service_rpc()
        return bridge

    def _init_service_rpc(self) -> None:
        self._buffered_events: deque[tuple[str, str, str]] = deque()
        self._service_pending: set[str] = set()
        self._service_results: dict[str, tuple[bool, Any, str]] = {}
        self._service_seq = 0
        self._service_lock = threading.Lock()
        self._service_cv = threading.Condition(self._service_lock)
        self._next_event_owner: int | None = None

    def _record_service_result(self, call_id: str, raw_payload: str) -> None:
        try:
            payload = json.loads(raw_payload)
            ok = bool(payload.get("ok"))
            value = payload.get("value")
            err = str(payload.get("error") or "")
        except ValueError:
            ok, value, err = False, None, "invalid JSON service response"
        with self._service_cv:
            # Drop replies for calls that have already timed out or aborted so
            # ``_service_results`` cannot grow without bound.
            if call_id not in self._service_pending:
                return
            self._service_results[call_id] = (ok, value, err)
            self._service_cv.notify_all()

    def _invoke_service(self, class_name: str, method: str, *args: Any, default: Any = None) -> Any:
        """Call a static method on a Java service helper via RPC, ``jnius``, or an invoker."""
        invoker = getattr(self, "_service_invoker", None)
        if invoker is not None:
            return invoker(class_name, method, *args)
        try:
            from jnius import autoclass  # type: ignore[import-not-found]
        except Exception:
            return self._invoke_service_rpc(class_name, method, *args, default=default)
        try:
            target = autoclass(class_name)
            return getattr(target, method)(*args)
        except Exception:
            _log.exception("service call %s.%s failed", class_name, method)
            return default

    def _invoke_service_rpc(
        self, class_name: str, method: str, *args: Any, default: Any = None
    ) -> Any:
        """Invoke a static Java method through ``Native.render`` + ``dispatchEvent`` RPC."""
        native = self._native
        if native is None:
            return default
        render_fn = getattr(native, "render", None)
        next_ev_fn = getattr(native, "next_event", None)
        if render_fn is None or next_ev_fn is None:
            return default

        with self._service_lock:
            self._service_seq += 1
            call_id = f"__svc_{self._service_seq}"
            self._service_pending.add(call_id)
            owner = self._next_event_owner

        request = {
            "__service_call__": {
                "id": call_id,
                "class": class_name,
                "method": method,
                "args": list(args),
            }
        }
        try:
            try:
                render_fn(json.dumps(request, ensure_ascii=False))
            except Exception:
                _log.exception("service RPC dispatch %s.%s failed", class_name, method)
                return default

            if method in ("takePhoto", "recordVideo", "saveFile", "pickDirectory"):
                timeout_s = 185.0
            elif method in ("authenticate", "readTag", "writeText", "getCurrent"):
                timeout_s = 90.0
            else:
                timeout_s = 10.0
            deadline = time.monotonic() + timeout_s
            me = threading.get_ident()
            pump_directly = owner is None or owner == me

            if pump_directly:
                while True:
                    with self._service_lock:
                        if call_id in self._service_results:
                            ok, value, err = self._service_results.pop(call_id)
                            break
                    remaining_ms = max(1, int((deadline - time.monotonic()) * 1000))
                    if time.monotonic() >= deadline:
                        return default
                    try:
                        raw = next_ev_fn(min(remaining_ms, 500))
                    except Exception:
                        return default
                    if raw is None:
                        if time.monotonic() >= deadline:
                            return default
                        continue
                    wid, kind, val = str(raw[0]), str(raw[1]), str(raw[2])
                    if kind == "__service_result__":
                        self._record_service_result(wid, val)
                    else:
                        with self._service_lock:
                            self._buffered_events.append((wid, kind, val))
            else:
                with self._service_cv:
                    while call_id not in self._service_results:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            return default
                        self._service_cv.wait(timeout=rem)
                    ok, value, err = self._service_results.pop(call_id)
        finally:
            with self._service_lock:
                self._service_pending.discard(call_id)
                self._service_results.pop(call_id, None)

        if not ok:
            _log.warning("service RPC %s.%s failed: %s", class_name, method, err)
            return default
        return value

    def _invoke_service_json(
        self, class_name: str, method: str, *args: Any, default: Any = None
    ) -> Any:
        raw = self._invoke_service(class_name, method, *args, default=None)
        if raw is None or raw == "":
            return default
        if isinstance(raw, (dict, list, bool, int, float)):
            return raw
        try:
            return json.loads(str(raw))
        except ValueError:
            return default

    def is_available(self) -> bool:
        """Whether the app is running inside the Android runtime."""
        return self._native is not None

    # -- ui ----------------------------------------------------------------
    def render(self, tree: dict[str, Any]) -> None:
        """Serialise the widget tree and hand it to the Java renderer."""
        if self._native is None:
            return
        self._native.render(json.dumps(tree, ensure_ascii=False))

    #: Must match ``Native.WAKE`` in Native.java.
    WAKE_PAYLOAD = '{"__wake__":true}'

    def wake(self) -> None:
        """Make the blocked event loop return a ``__wake__`` event.

        Called from background threads by :meth:`App.dispatch` so that the
        dispatched callbacks run on the event-loop thread.
        """
        if self._native is None:
            return
        native_wake = getattr(self._native, "wake", None)
        if native_wake is not None:
            native_wake()  # pushes "__wake__" straight into the event queue
        else:
            # Bridges built before 0.8.0: Native.render() turns this payload
            # into a "__wake__" event instead of drawing it.
            self._native.render(self.WAKE_PAYLOAD)

    def toast(self, message: str, long: bool = False) -> None:
        """Show a short system message, or do nothing off the device."""
        if self._native is not None:
            self._native.toast(message, bool(long))

    # -- notifications -----------------------------------------------------
    def ensure_channel(self, channel_id: str, channel_name: str, importance: int) -> None:
        """Create the notification channel with the exact configured values.

        The prebuilt JNI bridge may not expose ``ensure_channel`` (older
        ``libpymobile.so``). Falling back silently is safe: ``DeviceServices``
        creates the channel on demand inside ``notify`` anyway.
        """
        if self._native is not None and hasattr(self._native, "ensure_channel"):
            self._native.ensure_channel(channel_id, channel_name, int(importance))

    def notify(self, spec: NotificationSpec) -> None:
        """Post the notification, falling back to the older native signature."""
        if self._native is None:
            return
        native = self._native
        try:
            # New bridge: full signature (channel id/name, small icon).
            native.notify(
                spec.title,
                spec.body,
                spec.notification_id,
                spec.ongoing,
                spec.channel_id,
                spec.channel_name,
                spec.small_icon,
            )
        except TypeError:
            # Older libpymobile.so only accepts (title, body, id, ongoing).
            native.notify(
                spec.title,
                spec.body,
                spec.notification_id,
                spec.ongoing,
            )
        except Exception:
            # Never let a bridge hiccup break the app.
            _log.exception("notify failed")

    def cancel_notification(self, notification_id: int) -> None:
        """Remove the notification with ``notification_id``."""
        if self._native is not None:
            self._native.cancel_notification(notification_id)

    # -- vibration ---------------------------------------------------------
    def vibrate(self, milliseconds: int, amplitude: int = -1) -> None:
        """Vibrate once for ``milliseconds`` at the given amplitude."""
        if self._native is None:
            return
        try:
            self._native.vibrate(int(milliseconds), int(amplitude))
        except TypeError:
            # Older libpymobile.so only accepts the duration.
            self._native.vibrate(int(milliseconds))

    def vibrate_pattern(self, pattern: list[int], repeat: int = -1) -> None:
        """Vibrate in the given on/off pattern, repeating it ``repeat`` times."""
        if self._native is not None:
            self._native.vibrate_pattern([int(v) for v in pattern], int(repeat))

    def cancel_vibration(self) -> None:
        """Stop any vibration in progress."""
        if self._native is not None:
            self._native.cancel_vibration()

    # -- permissions -------------------------------------------------------
    def has_permission(self, permission: str) -> bool:
        """Whether the runtime permission is currently granted."""
        if self._native is None:
            return False
        return bool(self._native.has_permission(permission))

    def request_permissions(self, permissions: list[str]) -> dict[str, bool]:
        """Show the system dialog for each permission and report the outcome.

        ``request_permission`` blocks until the user answers, so its return
        value is authoritative — re-reading ``has_permission`` afterwards used
        to race with the system and report a false "denied".
        """
        if self._native is None:
            return dict.fromkeys(permissions, False)
        results: dict[str, bool] = {}
        for permission in permissions:
            if self._native.has_permission(permission):
                results[permission] = True
                continue
            granted = bool(self._native.request_permission(permission))
            # Trust the dialog result, but fall back to a direct check in case
            # an older runtime returns None.
            results[permission] = granted or bool(self._native.has_permission(permission))
        return results

    # -- files -------------------------------------------------------------
    def pick_file(self, request: str = "*/*", *, multiple: bool = False) -> list[PickedFile]:
        """Open the system picker and copy the answer into the app's cache.

        The native side blocks until the user answers and returns absolute
        paths, so this is a plain call — a type error here (an older
        ``libpymobile.so`` without the picker) becomes "the user picked
        nothing" rather than a crash in the middle of a screen.
        """
        if self._native is None:
            return []
        picker = getattr(self._native, "pick_file", None)
        if picker is None:  # pragma: no cover - prebuilt bridge without pickers
            _log.warning("this runtime has no file picker; returning no files")
            return []
        paths = picker(request, bool(multiple)) or []
        return [self._describe(path) for path in paths if path]

    def pick_image(self) -> list[PickedFile]:
        """Ask the system picker for images and return what the user chose."""
        if self._native is None:
            return []
        picker = getattr(self._native, "pick_image", None)
        if picker is None:  # pragma: no cover - prebuilt bridge without pickers
            return []
        return [self._describe(path) for path in (picker() or []) if path]

    @staticmethod
    def _describe(path: str) -> PickedFile:
        """Fill in name/size/mime from the path the platform handed back."""
        import mimetypes
        from pathlib import Path as _Path

        file = _Path(str(path))
        size = -1
        with contextlib.suppress(OSError):  # pragma: no cover - a vanished cache file
            size = file.stat().st_size
        mime = mimetypes.guess_type(file.name)[0] or ""
        return PickedFile(path=str(file), name=file.name, size=size, mime=mime)

    # -- clipboard ---------------------------------------------------------
    def copy_to_clipboard(self, text: str) -> bool:
        """Copy the text to the system clipboard and report success."""
        if self._native is None:
            return False
        copy = getattr(self._native, "copy_to_clipboard", None)
        if copy is None:  # pragma: no cover - older runtime
            return False
        return bool(copy(text))

    def clipboard_text(self) -> str:
        """The text on the system clipboard, or an empty string."""
        if self._native is None:
            return ""
        getter = getattr(self._native, "clipboard_text", None)
        if getter is None:  # pragma: no cover - older runtime
            return ""
        return str(getter() or "")

    # -- share sheet -------------------------------------------------------
    def share(self, text: str = "", url: str = "", subject: str = "") -> bool:
        """Open the system share sheet and report whether it was shown."""
        if self._native is None:
            return False
        share = getattr(self._native, "share", None)
        if share is None:  # pragma: no cover - older runtime
            return False
        return bool(share(text, url, subject))

    # -- audio -------------------------------------------------------------
    def audio_player(self, source: str, **options: Any) -> Any:
        """Open a native player; the returned object is the Python-side handle."""
        if self._native is None:
            raise BridgeError(
                "the native audio player is not available in this runtime",
                hint="rebuild the APK, or play audio only on a device",
            )
        return NativeAudioPlayer(self._native, source, **options)

    def audio_recorder(self, *, directory: str = "") -> Any:
        """The on-device recorder, or an error when the runtime cannot record."""
        if self._native is None:
            raise BridgeError(
                "the native recorder is not available in this runtime",
                hint="rebuild the APK, or record only on a device",
            )
        return NativeAudioRecorder(self._native, directory)

    # -- locale ------------------------------------------------------------
    def device_language(self) -> str:
        """Ask Android for the current locale, e.g. ``uk-UA``."""
        if self._native is None:
            return ""
        getter = getattr(self._native, "device_language", None)
        if getter is None:  # runtime older than the current framework
            return ""
        return str(getter() or "")

    # -- secrets -----------------------------------------------------------
    def store_secret(self, name: str, value: str) -> bool:
        """Encrypt ``value`` with the Android keystore and persist it."""
        native = self._native
        setter = getattr(native, "put_secret", None) if native is not None else None
        if setter is None:
            raise NotImplementedError(
                "this device runtime has no put_secret; rebuild the APK with "
                "the current framework (pymobile rebuild-dex)"
            )
        try:
            return bool(setter(name, value))
        except Exception:
            _log.exception("put_secret(%r) failed", name)
            return False

    def load_secret(self, name: str) -> str | None:
        """The stored secret, or ``None`` when absent (or the key is gone)."""
        native = self._native
        getter = getattr(native, "get_secret", None) if native is not None else None
        if getter is None:
            raise NotImplementedError(
                "this device runtime has no get_secret; rebuild the APK with "
                "the current framework (pymobile rebuild-dex)"
            )
        try:
            value = getter(name)
        except Exception:
            _log.exception("get_secret(%r) failed", name)
            return None
        return None if value is None else str(value)

    def delete_secret(self, name: str) -> bool:
        """Remove a stored secret and report whether it existed."""
        native = self._native
        remover = getattr(native, "delete_secret", None) if native is not None else None
        if remover is None:
            raise NotImplementedError(
                "this device runtime has no delete_secret; rebuild the APK with "
                "the current framework (pymobile rebuild-dex)"
            )
        try:
            return bool(remover(name))
        except Exception:
            _log.exception("delete_secret(%r) failed", name)
            return False

    # -- external ----------------------------------------------------------
    def open_url(self, url: str) -> bool:
        """Open ``url`` in the system browser on Android.

        Falls back to the native module when it exposes ``open_url``; otherwise
        returns ``False`` (no crash, the app keeps running).
        """
        _check_openable_url(url)
        if self._native is not None and hasattr(self._native, "open_url"):
            try:
                return bool(self._native.open_url(url))
            except Exception:
                return False
        return False

    # -- lifecycle ---------------------------------------------------------
    def finish_app(self) -> bool:
        """Ask the Activity to finish (root back button).

        Returns True when the platform acknowledged the request; preview
        bridges return False so the app stops instead.
        """
        native = self._native
        if native is not None and hasattr(native, "finish_app"):
            try:
                native.finish_app()
                return True
            except Exception:
                _log.exception("finish_app failed")
        return False

    # -- native plugins ----------------------------------------------------
    def call_native_plugin(
        self,
        plugin: str,
        java_class: str,
        method: str,
        args: tuple[Any, ...] = (),
    ) -> Any:
        """Invoke a static method on a native plugin Java class."""
        return self._invoke_service(java_class, method, *args, default=None)

    # -- push notifications (FCM) ------------------------------------------
    def push_get_token(self) -> str:
        result = self._invoke_service(
            "org.pymobile.app.services.PushMessagingService", "getToken", default=""
        )
        return str(result or "")

    def push_delete_token(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PushMessagingService", "deleteToken", default=False
            )
        )

    def push_subscribe(self, topic: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PushMessagingService",
                "subscribe",
                topic,
                default=False,
            )
        )

    def push_unsubscribe(self, topic: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PushMessagingService",
                "unsubscribe",
                topic,
                default=False,
            )
        )

    # -- camera ------------------------------------------------------------
    def camera_available(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.CameraService", "isAvailable", default=False
            )
        )

    def capture_photo(
        self,
        *,
        facing: str = "back",
        flash: str = "auto",
        quality: int = 90,
        save_to: str = "",
    ) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.CameraService",
            "takePhoto",
            facing,
            flash,
            int(quality),
            save_to,
            default=None,
        )
        return result if isinstance(result, dict) else None

    def capture_video(
        self,
        *,
        facing: str = "back",
        max_duration_s: int = 0,
        quality: str = "high",
    ) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.CameraService",
            "recordVideo",
            facing,
            int(max_duration_s),
            quality,
            default=None,
        )
        return result if isinstance(result, dict) else None

    # -- geolocation -------------------------------------------------------
    def location_enabled(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.LocationService", "isEnabled", default=False
            )
        )

    def get_location(
        self,
        *,
        accuracy: str = "high",
        timeout_s: float = 15.0,
    ) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.LocationService",
            "getCurrent",
            accuracy,
            float(timeout_s),
            default=None,
        )
        return result if isinstance(result, dict) else None

    def start_location_updates(
        self,
        *,
        accuracy: str = "balanced",
        min_interval_ms: int = 5000,
        min_distance_m: float = 10.0,
    ) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.LocationService",
                "startUpdates",
                accuracy,
                int(min_interval_ms),
                float(min_distance_m),
                default=False,
            )
        )

    def stop_location_updates(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.LocationService", "stopUpdates", default=False
            )
        )

    # -- biometrics --------------------------------------------------------
    def biometric_status(self) -> str:
        result = self._invoke_service(
            "org.pymobile.app.services.BiometricService",
            "status",
            default="unavailable",
        )
        return str(result or "unavailable")

    def authenticate_biometric(
        self,
        reason: str,
        *,
        title: str = "Authenticate",
        subtitle: str = "",
        negative_button: str = "Cancel",
        allow_device_credential: bool = True,
    ) -> dict[str, Any]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.BiometricService",
            "authenticate",
            title,
            subtitle,
            reason,
            negative_button,
            bool(allow_device_credential),
            default=None,
        )
        if isinstance(result, dict):
            return result
        return {
            "authenticated": False,
            "error_code": "unavailable",
            "error_message": "Biometric service unavailable",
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
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileForegroundService",
                "start",
                title,
                body,
                service_type,
                int(notification_id),
                channel_id,
                channel_name,
                icon or "",
                default=False,
            )
        )

    def update_foreground_service(self, *, title: str, body: str = "") -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileForegroundService",
                "update",
                title,
                body,
                default=False,
            )
        )

    def stop_foreground_service(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileForegroundService",
                "stop",
                default=False,
            )
        )

    # -- BLE ---------------------------------------------------------------
    def ble_available(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.BleService", "isAvailable", default=False
            )
        )

    def ble_start_scan(self, *, service_uuids: list[str] | None = None) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.BleService",
            "startScan",
            json.dumps(service_uuids or []),
            default=[],
        )
        return result if isinstance(result, list) else []

    def ble_stop_scan(self) -> bool:
        return bool(
            self._invoke_service("org.pymobile.app.services.BleService", "stopScan", default=False)
        )

    def ble_connect(self, address: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.BleService", "connect", address, default=False
            )
        )

    def ble_disconnect(self, address: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.BleService", "disconnect", address, default=False
            )
        )

    def ble_read(self, address: str, service_uuid: str, char_uuid: str) -> bytes:
        raw = self._invoke_service(
            "org.pymobile.app.services.BleService",
            "readCharacteristic",
            address,
            service_uuid,
            char_uuid,
            default="",
        )
        if not raw:
            return b""
        import base64

        return base64.b64decode(str(raw))

    def ble_write(
        self,
        address: str,
        service_uuid: str,
        char_uuid: str,
        data: bytes,
        *,
        with_response: bool = True,
    ) -> bool:
        import base64

        return bool(
            self._invoke_service(
                "org.pymobile.app.services.BleService",
                "writeCharacteristic",
                address,
                service_uuid,
                char_uuid,
                base64.b64encode(data).decode("ascii"),
                bool(with_response),
                default=False,
            )
        )

    # -- NFC ---------------------------------------------------------------
    def nfc_available(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.NfcService", "isAvailable", default=False
            )
        )

    def nfc_read_tag(self, *, timeout_s: float = 10.0) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.NfcService",
            "readTag",
            float(timeout_s),
            default=None,
        )
        return result if isinstance(result, dict) else None

    def nfc_write_text(self, text: str, *, language: str = "en") -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.NfcService",
                "writeText",
                text,
                language,
                default=False,
            )
        )

    # -- Maps --------------------------------------------------------------
    def maps_open_location(
        self,
        latitude: float,
        longitude: float,
        *,
        label: str = "",
        zoom: int = 15,
    ) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.MapsService",
                "openLocation",
                float(latitude),
                float(longitude),
                label,
                int(zoom),
                default=False,
            )
        )

    def maps_open_directions(
        self,
        dest_lat: float,
        dest_lng: float,
        *,
        origin_lat: float | None = None,
        origin_lng: float | None = None,
        mode: str = "driving",
    ) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.MapsService",
                "openDirections",
                float(dest_lat),
                float(dest_lng),
                "" if origin_lat is None else str(origin_lat),
                "" if origin_lng is None else str(origin_lng),
                mode,
                default=False,
            )
        )

    def maps_geocode(self, address: str) -> dict[str, float] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.MapsService",
            "geocode",
            address,
            default=None,
        )
        return result if isinstance(result, dict) else None

    def maps_reverse_geocode(self, latitude: float, longitude: float) -> str:
        return str(
            self._invoke_service(
                "org.pymobile.app.services.MapsService",
                "reverseGeocode",
                float(latitude),
                float(longitude),
                default="",
            )
            or ""
        )

    # -- In-App Purchases --------------------------------------------------
    def iap_available(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.IapService", "isAvailable", default=False
            )
        )

    def iap_query_products(
        self, product_ids: list[str], *, product_type: str = "inapp"
    ) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.IapService",
            "queryProducts",
            json.dumps(product_ids),
            product_type,
            default=[],
        )
        return result if isinstance(result, list) else []

    def iap_purchase(
        self, product_id: str, *, product_type: str = "inapp"
    ) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.IapService",
            "purchase",
            product_id,
            product_type,
            default=None,
        )
        return result if isinstance(result, dict) else None

    def iap_acknowledge(self, purchase_token: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.IapService",
                "acknowledge",
                purchase_token,
                default=False,
            )
        )

    def iap_consume(self, purchase_token: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.IapService",
                "consume",
                purchase_token,
                default=False,
            )
        )

    def iap_restore_purchases(self) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.IapService", "restorePurchases", default=[]
        )
        return result if isinstance(result, list) else []

    # -- Deep links --------------------------------------------------------
    def initial_deep_link(self) -> str | None:
        result = self._invoke_service(
            "org.pymobile.app.services.DeepLinkService", "initialLink", default=""
        )
        text = str(result or "").strip()
        return text or None

    # -- Contacts ----------------------------------------------------------
    def contacts_list(self, *, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "listContacts",
            query,
            int(limit),
            default=[],
        )
        return result if isinstance(result, list) else []

    # -- Sensors -----------------------------------------------------------
    def sensor_read(self, sensor_type: str) -> dict[str, Any] | None:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "readSensor",
            sensor_type,
            default=None,
        )
        return result if isinstance(result, dict) else None

    def sensor_start(self, sensor_type: str, *, sampling_ms: int = 50) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.DeviceExtrasService",
                "startSensor",
                sensor_type,
                int(sampling_ms),
                default=False,
            )
        )

    def sensor_stop(self, sensor_type: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.DeviceExtrasService",
                "stopSensor",
                sensor_type,
                default=False,
            )
        )

    # -- Connectivity & Device Info & Calendar -----------------------------
    def network_status(self) -> dict[str, Any]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "networkStatus",
            default=None,
        )
        if isinstance(result, dict):
            return result
        return {"connected": False, "connection_type": "none", "metered": False}

    def device_info(self) -> dict[str, Any]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "deviceInfo",
            default=None,
        )
        if isinstance(result, dict):
            return result
        return {"platform": "android"}

    def battery_info(self) -> dict[str, Any]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "batteryInfo",
            default=None,
        )
        if isinstance(result, dict):
            return result
        return {"level": 100, "charging": False, "power_save_mode": False}

    def calendar_list_events(
        self, *, start_ts: float = 0.0, end_ts: float = 0.0
    ) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.DeviceExtrasService",
            "listCalendarEvents",
            float(start_ts),
            float(end_ts),
            default=[],
        )
        return result if isinstance(result, list) else []

    def calendar_create_event(
        self,
        *,
        title: str,
        start_ts: float,
        end_ts: float,
        description: str = "",
        location: str = "",
    ) -> str:
        return str(
            self._invoke_service(
                "org.pymobile.app.services.DeviceExtrasService",
                "createCalendarEvent",
                title,
                float(start_ts),
                float(end_ts),
                description,
                location,
                default="",
            )
            or ""
        )

    # -- file sharing & SAF document export / directory pick ---------------
    def share_files(
        self,
        paths: list[str],
        *,
        mime_type: str = "",
        text: str = "",
        subject: str = "",
    ) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.FileShareService",
                "shareFiles",
                json.dumps(list(paths), ensure_ascii=False),
                mime_type,
                text,
                subject,
                default=False,
            )
        )

    def save_file(
        self,
        source_path: str,
        *,
        suggested_name: str = "",
        mime_type: str = "",
    ) -> str | None:
        raw = self._invoke_service(
            "org.pymobile.app.services.FileShareService",
            "saveFile",
            source_path,
            suggested_name,
            mime_type,
            default="",
        )
        text = str(raw or "").strip()
        return text or None

    def pick_directory(self) -> str | None:
        raw = self._invoke_service(
            "org.pymobile.app.services.FileShareService",
            "pickDirectory",
            default="",
        )
        text = str(raw or "").strip()
        return text or None

    # -- live connectivity & NFC reader monitoring -------------------------
    def network_monitor_start(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.DeviceExtrasService",
                "startNetworkMonitor",
                default=False,
            )
        )

    def network_monitor_stop(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.DeviceExtrasService",
                "stopNetworkMonitor",
                default=False,
            )
        )

    def nfc_start_listening(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.NfcService",
                "startListening",
                default=False,
            )
        )

    def nfc_stop_listening(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.NfcService",
                "stopListening",
                default=False,
            )
        )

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
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileBackgroundJobService",
                "schedule",
                task_id,
                int(float(interval_s) * 1000.0),
                int(float(delay_s) * 1000.0),
                bool(periodic),
                bool(requires_network),
                bool(requires_unmetered),
                bool(requires_charging),
                bool(requires_battery_not_low),
                bool(persisted),
                json.dumps(payload or {}, ensure_ascii=False),
                default=False,
            )
        )

    def background_task_cancel(self, task_id: str) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileBackgroundJobService",
                "cancel",
                task_id,
                default=False,
            )
        )

    def background_task_cancel_all(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.PyMobileBackgroundJobService",
                "cancelAll",
                default=False,
            )
        )

    def background_task_list(self) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.PyMobileBackgroundJobService",
            "listScheduled",
            default=[],
        )
        return result if isinstance(result, list) else []

    def background_task_drain_pending(self) -> list[dict[str, Any]]:
        result = self._invoke_service_json(
            "org.pymobile.app.services.PyMobileBackgroundJobService",
            "drainPending",
            default=[],
        )
        return result if isinstance(result, list) else []

    # -- system app settings -----------------------------------------------
    def open_app_settings(self, section: str = "app") -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.AppSettingsService",
                "open",
                section,
                default=False,
            )
        )

    def notifications_enabled(self) -> bool:
        return bool(
            self._invoke_service(
                "org.pymobile.app.services.AppSettingsService",
                "notificationsEnabled",
                default=True,
            )
        )

    # -- events ------------------------------------------------------------
    def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
        """Block until the UI thread reports an interaction."""
        with self._service_lock:
            if self._buffered_events:
                return self._buffered_events.popleft()
        if self._native is None:
            return None
        me = threading.get_ident()
        while True:
            with self._service_lock:
                self._next_event_owner = me
            try:
                result = self._native.next_event(timeout_ms)
            finally:
                with self._service_lock:
                    if self._next_event_owner == me:
                        self._next_event_owner = None
            if result is None:
                return None
            widget_id, kind, value = str(result[0]), str(result[1]), str(result[2])
            if kind == "__service_result__":
                self._record_service_result(widget_id, value)
                continue
            return widget_id, kind, value


class NativeAudioPlayer:
    """The on-device half of :class:`~pymobile.core.api.audio.AudioPlayer`.

    The native module keeps the ``MediaPlayer`` and hands Python an int handle;
    closing over that handle here keeps the JNI surface a list of small,
    strongly-typed calls instead of object juggling across the boundary.
    """

    def __init__(self, native: Any, source: str, **options: Any) -> None:
        self._native = native
        open_audio = getattr(native, "audio_open", None)
        if open_audio is None:  # pragma: no cover - older runtime
            raise BridgeError(
                "this runtime cannot play audio",
                hint="rebuild the APK so libpymobile.so includes audio_open()",
            )
        self.handle = int(open_audio(source, bool(options.get("looping", False))))
        if self.handle < 0:
            raise BridgeError(
                f"could not open {source!r} for playback",
                hint="check that the file exists in the APK (assets/…) or is a reachable URL",
            )
        self._on_end = options.get("on_end")
        self._on_error = options.get("on_error")
        self.set_volume(float(options.get("volume", 1.0)))

    # MediaPlayer has no end callback Python can safely re-enter, so the API
    # layer's polling detects the end; these are the plain transport calls.
    def play(self) -> None:
        """Start or resume playback."""
        self._native.audio_play(self.handle)

    def pause(self) -> None:
        """Pause playback, keeping the position."""
        self._native.audio_pause(self.handle)

    def stop(self) -> None:
        """Stop playback and rewind to the start."""
        self._native.audio_stop(self.handle)

    def seek(self, position_ms: int) -> None:
        """Jump to ``position_ms`` inside the clip."""
        self._native.audio_seek(self.handle, int(position_ms))

    def position(self) -> int:
        """How far the clip has played, in milliseconds."""
        return int(self._native.audio_position(self.handle))

    def duration(self) -> int:
        """The length of the clip, in milliseconds."""
        return int(self._native.audio_duration(self.handle))

    def is_playing(self) -> bool:
        """Whether the clip is playing right now."""
        return bool(self._native.audio_is_playing(self.handle))

    def set_volume(self, level: float) -> None:
        """Set the volume on a 0.0..1.0 scale."""
        self._native.audio_volume(self.handle, float(level))

    def set_looping(self, looping: bool) -> None:
        """Choose whether playback repeats at the end."""
        self._native.audio_looping(self.handle, bool(looping))

    def release(self) -> None:
        """Stop playback and release the native player handle."""
        if self.handle >= 0:
            self._native.audio_release(self.handle)
            self.handle = -1


class NativeAudioRecorder:
    """The on-device half of :class:`~pymobile.core.api.audio.AudioRecorder`."""

    def __init__(self, native: Any, directory: str = "") -> None:
        self._native = native
        self._directory = directory
        self.handle = -1

    def start(self) -> None:
        """Start recording, or raise when the microphone is unavailable."""
        starter = getattr(self._native, "recorder_start", None)
        if starter is None:  # pragma: no cover - older runtime
            raise BridgeError("this runtime cannot record audio")
        self.handle = int(starter(self._directory))
        if self.handle < 0:
            raise BridgeError(
                "the microphone recorder could not start",
                hint="check that RECORD_AUDIO is declared and granted",
            )

    def stop(self) -> str:
        """Stop recording and return the path of the file written."""
        if self.handle < 0:
            return ""
        path = str(self._native.recorder_stop(self.handle) or "")
        self.handle = -1
        return path

    def cancel(self) -> None:
        """Stop recording and delete the partial file."""
        if self.handle >= 0:
            cancel = getattr(self._native, "recorder_cancel", None)
            if cancel is not None:
                cancel(self.handle)
            self.handle = -1

    def is_recording(self) -> bool:
        """Whether the recorder is capturing sound right now."""
        if self.handle < 0:
            return False
        return bool(self._native.recorder_is_recording(self.handle))

    def elapsed_ms(self) -> int:
        """How long the current recording has been running."""
        if self.handle < 0:
            return 0
        return int(self._native.recorder_elapsed(self.handle))
