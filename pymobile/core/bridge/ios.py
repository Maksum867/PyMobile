"""Experimental iOS bridge connecting CPython iOS to the SwiftUI renderer.

This backend is an early, experimental verification bridge for iOS devices and
simulators. It forwards rendered JSON widget trees to ``PythonRuntime.swift``
and dispatches platform calls through an injected or native Swift invoker.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from ...log import get_logger
from .base import Bridge, NotificationSpec, PickedFile

__all__ = ["IosBridge"]

_log = get_logger("bridge.ios")

SwiftInvoker = Callable[[str, str, tuple[Any, ...]], Any]


class IosBridge(Bridge):
    """Experimental bridge targeting CPython iOS + SwiftUI renderer."""

    name = "ios"
    experimental = True
    accepts_theme = True
    accepts_chrome = True

    def __init__(
        self,
        *,
        swift_invoker: SwiftInvoker | None = None,
    ) -> None:
        self._swift_invoker = swift_invoker
        self.last_tree: dict[str, Any] | None = None
        self.last_rendered_json: str = ""
        self._secrets: dict[str, str] = {}
        self._events: list[tuple[str, str, str]] = []

    def is_available(self) -> bool:
        """Whether the experimental iOS Swift runtime is active in this process."""
        return self._swift_invoker is not None or bool(os.environ.get("PYMOBILE_IOS_BUNDLE"))

    def _invoke(self, service: str, method: str, *args: Any, default: Any = None) -> Any:
        if self._swift_invoker is None:
            return default
        try:
            return self._swift_invoker(service, method, args)
        except Exception:
            _log.exception("experimental iOS call %s.%s failed", service, method)
            return default

    # -- UI ----------------------------------------------------------------
    def render(self, tree: dict[str, Any]) -> None:
        self.last_tree = tree
        payload = json.dumps(tree, ensure_ascii=False)
        self.last_rendered_json = payload
        self._invoke("SwiftRenderer", "updateTree", payload)

    def push_event(self, widget_id: str, kind: str, value: str = "") -> None:
        """Queue an event originating from SwiftUI."""
        self._events.append((str(widget_id), str(kind), str(value)))

    def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
        if self._events:
            return self._events.pop(0)
        res = self._invoke("PythonRuntime", "popEvent", int(timeout_ms), default=None)
        if isinstance(res, (tuple, list)) and len(res) == 3:
            return str(res[0]), str(res[1]), str(res[2])
        return None

    # -- System & Dialogs --------------------------------------------------
    def toast(self, message: str, long: bool = False) -> None:
        self._invoke("IosSystem", "toast", message, bool(long))

    def open_url(self, url: str) -> bool:
        return bool(self._invoke("IosSystem", "openUrl", url, default=False))

    def copy_to_clipboard(self, text: str) -> bool:
        return bool(self._invoke("IosSystem", "copyClipboard", text, default=False))

    def share(self, text: str = "", url: str = "", subject: str = "") -> bool:
        return bool(self._invoke("IosSystem", "share", text, url, subject, default=False))

    def pick_file(self, accept: str = "*/*", *, multiple: bool = False) -> list[PickedFile]:
        res = self._invoke("IosPicker", "pickFile", accept, bool(multiple), default=[])
        return [PickedFile(path=str(item)) for item in res] if isinstance(res, list) else []

    # -- Notifications & Haptics & Permissions -----------------------------
    def ensure_channel(self, channel_id: str, channel_name: str, importance: int) -> None:
        self._invoke("IosNotifications", "ensureChannel", channel_id, channel_name, int(importance))

    def notify(self, spec: NotificationSpec) -> None:
        self._invoke(
            "IosNotifications",
            "notify",
            spec.title,
            spec.body,
            spec.notification_id,
        )

    def cancel_notification(self, notification_id: int) -> None:
        self._invoke("IosNotifications", "cancel", int(notification_id))

    def vibrate(self, milliseconds: int, amplitude: int = -1) -> None:
        self._invoke("IosHaptics", "impact", int(milliseconds), int(amplitude))

    def vibrate_pattern(self, pattern: list[int], repeat: int = -1) -> None:
        self._invoke("IosHaptics", "pattern", list(pattern), int(repeat))

    def cancel_vibration(self) -> None:
        self._invoke("IosHaptics", "cancel")

    def has_permission(self, permission: str) -> bool:
        return bool(self._invoke("IosPermissions", "has", permission, default=False))

    def request_permissions(self, permissions: list[str]) -> dict[str, bool]:
        res = self._invoke("IosPermissions", "request", permissions, default=None)
        if isinstance(res, dict):
            return {str(k): bool(v) for k, v in res.items()}
        return {perm: False for perm in permissions}

    # -- Keychain Secrets --------------------------------------------------
    def store_secret(self, name: str, value: str) -> bool:
        if self._swift_invoker is not None:
            return bool(self._invoke("IosKeychain", "set", name, value, default=False))
        self._secrets[name] = value
        return True

    def load_secret(self, name: str) -> str | None:
        if self._swift_invoker is not None:
            res = self._invoke("IosKeychain", "get", name, default=None)
            return str(res) if res is not None else None
        return self._secrets.get(name)

    def delete_secret(self, name: str) -> bool:
        if self._swift_invoker is not None:
            return bool(self._invoke("IosKeychain", "delete", name, default=False))
        return self._secrets.pop(name, None) is not None

    # -- Device Info & Hardware Services -----------------------------------
    def device_info(self) -> dict[str, Any]:
        res = self._invoke("IosDevice", "details", default=None)
        if isinstance(res, dict):
            return res
        return {
            "platform": "ios",
            "model": "iOS Device (Experimental)",
            "manufacturer": "Apple",
            "os_version": "16.0+",
            "is_physical_device": True,
        }

    def battery_info(self) -> dict[str, Any]:
        res = self._invoke("IosDevice", "battery", default=None)
        if isinstance(res, dict):
            return res
        return {"level": 100, "charging": False, "power_save_mode": False}

    def network_status(self) -> dict[str, Any]:
        res = self._invoke("IosNetwork", "status", default=None)
        if isinstance(res, dict):
            return res
        return {"connected": True, "connection_type": "wifi", "metered": False}

    def biometric_status(self) -> str:
        return str(self._invoke("IosBiometrics", "status", default="unavailable") or "unavailable")

    def authenticate_biometric(
        self,
        reason: str,
        *,
        title: str = "Authenticate",
        subtitle: str = "",
        negative_button: str = "Cancel",
        allow_device_credential: bool = True,
    ) -> dict[str, Any]:
        res = self._invoke(
            "IosBiometrics",
            "authenticate",
            reason,
            bool(allow_device_credential),
            default=None,
        )
        if isinstance(res, dict):
            return res
        return {
            "authenticated": False,
            "error_code": "unavailable",
            "error_message": "Experimental iOS biometrics require native LocalAuthentication hook",
            "method": "",
        }
