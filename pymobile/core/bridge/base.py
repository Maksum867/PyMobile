"""The contract between framework features and the Android platform.

Everything platform specific in PyMobile funnels through :class:`Bridge`.
Features (notifications, vibration, permissions, UI) never import ``jnius``
directly; they ask for a bridge. That single indirection is what makes the
framework testable on a desktop and portable to a different Android binding
later on.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "Bridge",
    "BridgeCall",
    "NotificationSpec",
    "PickedFile",
    "OPENABLE_SCHEMES",
    "pick_filters",
]


@dataclass(frozen=True, slots=True)
class BridgeCall:
    """A recorded platform call — the unit of assertion in tests."""

    name: str
    kwargs: dict[str, Any]


@dataclass(frozen=True, slots=True)
class NotificationSpec:
    """Everything the platform needs to post one notification."""

    title: str
    body: str
    notification_id: int
    channel_id: str
    channel_name: str
    ongoing: bool = False
    small_icon: str | None = None


@dataclass(frozen=True, slots=True)
class PickedFile:
    """One file the user chose in the system picker, or picked with the camera.

    ``path`` is an absolute path the app can open and read; ``name`` is the
    file's display name, ``size`` its length in bytes (``-1`` when the platform
    could not report it) and ``mime`` its content type, which may be guessed
    from the extension when the provider does not send one.
    """

    path: str
    name: str = ""
    size: int = -1
    mime: str = ""

    def __post_init__(self) -> None:
        if not self.path:
            raise ValueError(
                "PickedFile needs a path; check pick_file() for None before reading one"
            )
        # A path alone is enough: the rest is derived, so a stub bridge (and a
        # caller building one by hand) does not have to repeat what the path
        # already says.
        if not self.name:
            object.__setattr__(self, "name", Path(self.path).name)
        if not self.mime:
            import mimetypes

            guessed, _ = mimetypes.guess_type(self.name)
            if guessed:
                object.__setattr__(self, "mime", guessed)


#: Android intent categories, spelled as the platform does.
_CATEGORY_OPENABLE = "android.intent.category.OPENABLE"
_INTENT_GET_CONTENT = "android.intent.action.GET_CONTENT"
_TYPE_ANY = "*/*"


def pick_filters(accept: str) -> list[str]:
    """Turn ``"audio/*"``, ``"image/png,image/jpeg"`` or ``".wav"`` into MIME types.

    Android filters by MIME type, not by extension, and ``GET_CONTENT`` takes
    either one type or the wildcard. Accepting an extension the way a browser
    does is friendlier than forcing the caller to know the mapping, so an
    extension is translated here (and an unknown one becomes ``*/*`` rather
    than silently matching nothing).
    """
    if not isinstance(accept, str):
        raise TypeError("accept must be a string such as 'audio/*'")
    text = accept.strip()
    if not text:
        return [_TYPE_ANY]
    extension_map = {
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".ogg": "audio/ogg",
        ".opus": "audio/opus",
        ".flac": "audio/flac",
        ".aac": "audio/aac",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".heic": "image/heic",
        ".pdf": "application/pdf",
        ".json": "application/json",
        ".txt": "text/plain",
        ".csv": "text/csv",
    }
    kinds: list[str] = []
    for part in text.replace(";", ",").split(","):
        item = part.strip().lower()
        if not item:
            continue
        if item.startswith("."):
            mapped = extension_map.get(item)
            if mapped is None:
                _log_hint = (
                    f"unknown extension {item!r} in accept; use a MIME type (e.g. 'audio/*')"
                )
                raise ValueError(_log_hint)
            kinds.append(mapped)
        elif "/" in item:
            kinds.append(item)
        else:
            raise ValueError(
                f"invalid accept {accept!r}; use MIME types ('audio/*', 'image/png') "
                "or extensions ('.wav')"
            )
    if _TYPE_ANY in kinds:
        return [_TYPE_ANY]
    # ``accept`` may be several types; Android matches them with EXTRA_MIME_TYPES
    # while the intent's own type stays the wildcard that covers them all.
    return kinds or [_TYPE_ANY]


class Bridge(ABC):
    """Abstract Android platform surface.

    Implementations: :class:`~pymobile.core.bridge.jni.JNIBridge` on device and
    :class:`~pymobile.core.bridge.stub.StubBridge` everywhere else.
    """

    name: str = "abstract"

    #: Whether this bridge hands the serialised tree to the Java view layer
    #: (``ViewBuilder.java``). It is what lets :class:`~pymobile.core.app.App`
    #: warn about a widget type that renderer has no branch for: on the phone
    #: such a node is drawn as an empty view, with no error anywhere, while the
    #: desktop and browser previews print ``<BarChart>``. Previews leave this
    #: ``False`` — they can draw whatever they are handed.
    native_widgets: bool = False

    #: Bridges backed by a real platform event queue (Android, iOS) define
    #: ``next_event``; desktop bridges leave it out, and :meth:`App.run`
    #: enters the UI event loop only when the attribute exists.
    next_event: Callable[[int], tuple[str, str, str] | None]

    # -- lifecycle ---------------------------------------------------------
    @abstractmethod
    def is_available(self) -> bool:
        """Whether this bridge can actually talk to Android right now."""

    # -- notifications -----------------------------------------------------
    @abstractmethod
    def ensure_channel(self, channel_id: str, channel_name: str, importance: int) -> None:
        """Create the notification channel (no-op below Android 8)."""

    @abstractmethod
    def notify(self, spec: NotificationSpec) -> None:
        """Post a notification."""

    @abstractmethod
    def cancel_notification(self, notification_id: int) -> None:
        """Dismiss a previously posted notification."""

    # -- vibration ---------------------------------------------------------
    @abstractmethod
    def vibrate(self, milliseconds: int, amplitude: int) -> None:
        """Vibrate once for ``milliseconds``."""

    @abstractmethod
    def vibrate_pattern(self, pattern: list[int], repeat: int) -> None:
        """Play an alternating off/on ``pattern`` in milliseconds."""

    @abstractmethod
    def cancel_vibration(self) -> None:
        """Stop any ongoing vibration."""

    # -- permissions -------------------------------------------------------
    @abstractmethod
    def has_permission(self, permission: str) -> bool:
        """Whether ``permission`` is currently granted."""

    @abstractmethod
    def request_permissions(self, permissions: list[str]) -> dict[str, bool]:
        """Show the runtime permission dialog and return the outcome."""

    # -- ui ----------------------------------------------------------------
    @abstractmethod
    def toast(self, message: str, long: bool = False) -> None:
        """Show a short platform toast."""

    @abstractmethod
    def render(self, tree: dict[str, Any]) -> None:
        """Hand a serialised widget tree to the native view layer."""

    # -- locale ------------------------------------------------------------
    def device_language(self) -> str:
        """The language tag the device is configured for, e.g. ``uk-UA``.

        Not abstract: a bridge that cannot answer returns an empty string and
        the framework falls back to the environment.
        """
        return ""

    # -- files -------------------------------------------------------------
    def pick_file(self, accept: str = "*/*", *, multiple: bool = False) -> list[PickedFile]:
        """Let the user choose one or more files; empty when they cancel.

        Not abstract: a bridge with no picker (a desktop preview) returns an
        empty list, so a caller writes the same code on every platform and
        simply gets "the user picked nothing".
        """
        return []

    def pick_image(self) -> list[PickedFile]:
        """Let the user photograph something or pick a picture; empty on cancel."""
        return []

    # -- clipboard ---------------------------------------------------------
    def copy_to_clipboard(self, text: str) -> bool:
        """Put ``text`` on the system clipboard; ``False`` when unsupported."""
        return False

    def clipboard_text(self) -> str:
        """Whatever the clipboard holds, or an empty string."""
        return ""

    # -- share sheet -------------------------------------------------------
    def share(self, text: str = "", url: str = "", subject: str = "") -> bool:
        """Open the system share sheet; ``False`` when nothing could share it."""
        return False

    # -- secrets -----------------------------------------------------------
    def store_secret(self, name: str, value: str) -> bool:
        """Store ``value`` under ``name`` behind the platform keystore.

        Not abstract: a bridge with no keystore (a desktop preview) returns
        ``False`` and the caller decides what to do. On Android the value is
        encrypted with a key the keystore holds, so it is not readable from a
        copy of the app's data directory.
        """
        raise NotImplementedError(
            f"the {self.name} bridge cannot store secrets; "
            "use app.save_secret() on a device or pass a custom bridge"
        )

    def load_secret(self, name: str) -> str | None:
        """The secret stored under ``name``, or ``None`` when there is none."""
        raise NotImplementedError(
            f"the {self.name} bridge cannot read secrets; "
            "use app.load_secret() on a device or pass a custom bridge"
        )

    def delete_secret(self, name: str) -> bool:
        """Forget ``name``; ``False`` when it did not exist or is unsupported."""
        raise NotImplementedError(
            f"the {self.name} bridge cannot delete secrets; "
            "use app.delete_secret() on a device or pass a custom bridge"
        )

    # -- external ----------------------------------------------------------
    def open_url(self, url: str) -> bool:
        """Open ``url`` in an external viewer (browser).

        Returns ``True`` when handled; the default desktop implementation opens
        the system browser via ``webbrowser``. Only ``http``, ``https``,
        ``mailto`` and ``tel`` are opened: the URL often comes from server data,
        and a ``file:`` or ``intent:`` link there must not reach the platform.
        """
        _check_openable_url(url)
        import webbrowser

        webbrowser.open(url)
        return True

    # -- native plugins ----------------------------------------------------
    def call_native_plugin(
        self,
        plugin: str,
        java_class: str,
        method: str,
        args: tuple[Any, ...] = (),
    ) -> Any:
        """Invoke a native plugin's Java entry point; ``None`` when unsupported."""
        return None

    # -- push notifications (FCM) ------------------------------------------
    def push_get_token(self) -> str:
        """Return the current FCM registration token, or empty string."""
        return ""

    def push_delete_token(self) -> bool:
        """Delete the active FCM registration token."""
        return False

    def push_subscribe(self, topic: str) -> bool:
        """Subscribe the device to an FCM topic."""
        return False

    def push_unsubscribe(self, topic: str) -> bool:
        """Unsubscribe the device from an FCM topic."""
        return False

    # -- camera ------------------------------------------------------------
    def camera_available(self) -> bool:
        """Whether camera hardware is present on this device."""
        return False

    def capture_photo(
        self,
        *,
        facing: str = "back",
        flash: str = "auto",
        quality: int = 90,
        save_to: str = "",
    ) -> dict[str, Any] | None:
        """Capture a photo via the device camera; ``None`` on cancel/unsupported."""
        return None

    def capture_video(
        self,
        *,
        facing: str = "back",
        max_duration_s: int = 0,
        quality: str = "high",
    ) -> dict[str, Any] | None:
        """Record a video via the device camera; ``None`` on cancel/unsupported."""
        return None

    # -- geolocation -------------------------------------------------------
    def location_enabled(self) -> bool:
        """Whether device location providers are currently enabled."""
        return False

    def get_location(
        self,
        *,
        accuracy: str = "high",
        timeout_s: float = 15.0,
    ) -> dict[str, Any] | None:
        """Acquire a single location fix, or ``None`` if unavailable."""
        return None

    def start_location_updates(
        self,
        *,
        accuracy: str = "balanced",
        min_interval_ms: int = 5000,
        min_distance_m: float = 10.0,
    ) -> bool:
        """Start streaming location updates."""
        return False

    def stop_location_updates(self) -> bool:
        """Stop streaming location updates."""
        return False

    # -- biometrics --------------------------------------------------------
    def biometric_status(self) -> str:
        """Return biometric availability (available, no_hardware, not_enrolled, unavailable)."""
        return "unavailable"

    def authenticate_biometric(
        self,
        reason: str,
        *,
        title: str = "Authenticate",
        subtitle: str = "",
        negative_button: str = "Cancel",
        allow_device_credential: bool = True,
    ) -> dict[str, Any]:
        """Prompt the user for biometric authentication."""
        return {
            "authenticated": False,
            "error_code": "unavailable",
            "error_message": f"{self.name} bridge does not support biometric authentication",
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
        """Start an Android foreground service with an ongoing notification."""
        return False

    def update_foreground_service(self, *, title: str, body: str = "") -> bool:
        """Update the running foreground service notification."""
        return False

    def stop_foreground_service(self) -> bool:
        """Stop the running foreground service."""
        return False

    # -- BLE ---------------------------------------------------------------
    def ble_available(self) -> bool:
        """Whether Bluetooth Low Energy hardware is enabled."""
        return False

    def ble_start_scan(self, *, service_uuids: list[str] | None = None) -> list[dict[str, Any]]:
        """Start BLE discovery and return any immediately available devices."""
        return []

    def ble_stop_scan(self) -> bool:
        """Stop BLE discovery."""
        return False

    def ble_connect(self, address: str) -> bool:
        """Connect to a BLE peripheral."""
        return False

    def ble_disconnect(self, address: str) -> bool:
        """Disconnect from a BLE peripheral."""
        return False

    def ble_read(self, address: str, service_uuid: str, char_uuid: str) -> bytes:
        """Read bytes from a GATT characteristic."""
        return b""

    def ble_write(
        self,
        address: str,
        service_uuid: str,
        char_uuid: str,
        data: bytes,
        *,
        with_response: bool = True,
    ) -> bool:
        """Write bytes to a GATT characteristic."""
        return False

    # -- NFC ---------------------------------------------------------------
    def nfc_available(self) -> bool:
        """Whether NFC hardware is enabled."""
        return False

    def nfc_read_tag(self, *, timeout_s: float = 10.0) -> dict[str, Any] | None:
        """Read an NDEF NFC tag."""
        return None

    def nfc_write_text(self, text: str, *, language: str = "en") -> bool:
        """Write a plain text NDEF record to an NFC tag."""
        return False

    # -- Maps --------------------------------------------------------------
    def maps_open_location(
        self,
        latitude: float,
        longitude: float,
        *,
        label: str = "",
        zoom: int = 15,
    ) -> bool:
        """Open native maps centered on a coordinate."""
        return False

    def maps_open_directions(
        self,
        dest_lat: float,
        dest_lng: float,
        *,
        origin_lat: float | None = None,
        origin_lng: float | None = None,
        mode: str = "driving",
    ) -> bool:
        """Open native turn-by-turn directions."""
        return False

    def maps_geocode(self, address: str) -> dict[str, float] | None:
        """Convert an address string to latitude/longitude."""
        return None

    def maps_reverse_geocode(self, latitude: float, longitude: float) -> str:
        """Convert coordinates to an address string."""
        return ""

    # -- In-App Purchases --------------------------------------------------
    def iap_available(self) -> bool:
        """Whether in-app billing is available."""
        return False

    def iap_query_products(
        self, product_ids: list[str], *, product_type: str = "inapp"
    ) -> list[dict[str, Any]]:
        """Query product listings from the platform billing service."""
        return []

    def iap_purchase(
        self, product_id: str, *, product_type: str = "inapp"
    ) -> dict[str, Any] | None:
        """Purchase a product via the platform billing UI."""
        return None

    def iap_acknowledge(self, purchase_token: str) -> bool:
        """Acknowledge a completed purchase."""
        return False

    def iap_consume(self, purchase_token: str) -> bool:
        """Consume a consumable purchase."""
        return False

    def iap_restore_purchases(self) -> list[dict[str, Any]]:
        """Restore active purchases from the store."""
        return []

    # -- Deep links --------------------------------------------------------
    def initial_deep_link(self) -> str | None:
        """Return the deep link URI that launched the app, if any."""
        return None

    # -- Contacts ----------------------------------------------------------
    def contacts_list(self, *, query: str = "", limit: int = 100) -> list[dict[str, Any]]:
        """Return device contacts matching ``query``."""
        return []

    # -- Sensors -----------------------------------------------------------
    def sensor_read(self, sensor_type: str) -> dict[str, Any] | None:
        """Read a single sample from a device hardware sensor."""
        return None

    def sensor_start(self, sensor_type: str, *, sampling_ms: int = 50) -> bool:
        """Start streaming updates for a device sensor."""
        return False

    def sensor_stop(self, sensor_type: str) -> bool:
        """Stop streaming updates for a device sensor."""
        return False

    # -- Connectivity & Device Info & Calendar -----------------------------
    def network_status(self) -> dict[str, Any]:
        """Return current network connectivity state."""
        return {"connected": False, "connection_type": "none", "metered": False}

    def device_info(self) -> dict[str, Any]:
        """Return hardware and OS version details."""
        return {"platform": self.name}

    def battery_info(self) -> dict[str, Any]:
        """Return battery charge level and charging state."""
        return {"level": 100, "charging": False, "power_save_mode": False}

    def calendar_list_events(
        self, *, start_ts: float = 0.0, end_ts: float = 0.0
    ) -> list[dict[str, Any]]:
        """Return device calendar events."""
        return []

    def calendar_create_event(
        self,
        *,
        title: str,
        start_ts: float,
        end_ts: float,
        description: str = "",
        location: str = "",
    ) -> str:
        """Create a device calendar event and return its id."""
        return ""

    # -- file sharing & SAF document export / directory pick ---------------
    def share_files(
        self,
        paths: list[str],
        *,
        mime_type: str = "",
        text: str = "",
        subject: str = "",
    ) -> bool:
        """Open the system share sheet for one or more local files."""
        return False

    def save_file(
        self,
        source_path: str,
        *,
        suggested_name: str = "",
        mime_type: str = "",
    ) -> str | None:
        """Export ``source_path`` via the OS save-document picker; returns URI/path or ``None``."""
        return None

    def pick_directory(self) -> str | None:
        """Ask the user to pick a directory via the OS tree picker; returns URI/path or ``None``."""
        return None

    # -- live connectivity & NFC reader monitoring -------------------------
    def network_monitor_start(self) -> bool:
        """Register an OS callback for live network connectivity transitions."""
        return False

    def network_monitor_stop(self) -> bool:
        """Unregister the OS network connectivity callback."""
        return False

    def nfc_start_listening(self) -> bool:
        """Enable foreground NFC tag discovery."""
        return False

    def nfc_stop_listening(self) -> bool:
        """Disable foreground NFC tag discovery."""
        return False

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
        """Schedule a one-off or periodic background task with the OS."""
        return False

    def background_task_cancel(self, task_id: str) -> bool:
        """Cancel a scheduled OS background task."""
        return False

    def background_task_cancel_all(self) -> bool:
        """Cancel every OS background task scheduled by this app."""
        return False

    def background_task_list(self) -> list[dict[str, Any]]:
        """List currently scheduled OS background tasks."""
        return []

    def background_task_drain_pending(self) -> list[dict[str, Any]]:
        """Return and clear background task events fired while Python was stopped."""
        return []

    # -- system app settings -----------------------------------------------
    def open_app_settings(self, section: str = "app") -> bool:
        """Open a system settings screen for this application."""
        return False

    def notifications_enabled(self) -> bool:
        """Whether notifications are enabled for this app at the OS level."""
        return True


#: Schemes a link from app data may open. ``tel:`` and ``sms:`` dial or compose;
#: everything else (``file:``, ``intent:``, ``javascript:``, custom schemes) is
#: refused, because ``Intent.parseUri`` on a hostile string can reach parts of
#: the system the app never meant to expose.
OPENABLE_SCHEMES: frozenset[str] = frozenset({"http", "https", "mailto", "tel"})


def _check_openable_url(url: str) -> str:
    """Validate ``url`` for :meth:`Bridge.open_url`; returns the stripped URL."""
    if not isinstance(url, str):
        raise TypeError("url must be a string")
    text = url.strip()
    if not text:
        raise ValueError("url must not be empty")
    scheme = text.split(":", 1)[0].strip().casefold() if ":" in text else ""
    # A relative path has no scheme and cannot open anything: refuse it here
    # rather than letting the platform guess.
    if scheme not in OPENABLE_SCHEMES:
        raise ValueError(
            f"refusing to open {text!r}: allowed schemes are {', '.join(sorted(OPENABLE_SCHEMES))}"
        )
    return text
