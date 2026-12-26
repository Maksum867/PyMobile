"""Experimental iOS bridge: CPython on the device, SwiftUI on the screen.

This backend began as a scaffolding-only bridge — it wrote JSON into the void
and answered every platform call with a default. It now has a real transport,
in two shapes:

* **native** (on a device) — the ``_pymobile_ios`` C module that
  ``pymobile/resources/ios/pymobile_ios.c`` compiles into the app. Rendering
  pushes the tree to SwiftUI, events arrive through a blocking queue, and the
  platform services below call iOS frameworks;
* **injected** — ``swift_invoker=`` / ``event_source=`` callables, which is what
  tests and the desktop preview use. The bridge behaves identically, so a bug
  in event handling shows up without a phone.

Nothing here pretends to be Android: ``native_widgets`` stays false, because the
Android renderer's extras (hot reload, native plugins, crash reporting) have no
iOS counterpart yet.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

from ...log import get_logger
from .base import Bridge, NotificationSpec, PickedFile

__all__ = ["IosBridge", "IosNativeModule"]

_log = get_logger("bridge.ios")

SwiftInvoker = Callable[[str, str, tuple[Any, ...]], Any]
EventSource = Callable[[int], "tuple[Any, ...] | None"]


class IosNativeModule:
    """The ``_pymobile_ios`` C module, when this build has it.

    Kept behind this thin wrapper so the bridge can be imported (and tested) on
    a desktop where the module does not exist, and so the two functions it needs
    are described in one place instead of through ``getattr`` guesses.
    """

    __slots__ = ("_module",)

    def __init__(self, module: Any) -> None:
        self._module = module

    @classmethod
    def find(cls) -> IosNativeModule | None:
        """Import the in-app module, or return ``None`` off the device."""
        try:
            import _pymobile_ios  # type: ignore[import-not-found]
        except ImportError:
            return None
        return cls(_pymobile_ios)

    def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
        """Block up to ``timeout_ms`` for one UI event; ``None`` on timeout."""
        event = self._module.next_event(int(timeout_ms))
        if isinstance(event, (tuple, list)) and len(event) == 3:
            return str(event[0]), str(event[1]), str(event[2])
        return None

    def emit_json(self, payload: str) -> None:
        """Hand one rendered tree to the SwiftUI renderer."""
        self._module.emit_json(payload)

    def push_event(self, widget_id: str, kind: str, value: str) -> None:
        """Queue one event from Python; the only channel into the event loop."""
        push = getattr(self._module, "push_event", None)
        if push is not None:
            push(str(widget_id), str(kind), str(value))


class IosBridge(Bridge):
    """Experimental bridge targeting CPython iOS + SwiftUI renderer."""

    name = "ios"
    experimental = True
    accepts_theme = True
    accepts_chrome = True
    #: The SwiftUI renderer draws ``drawing`` primitives, but the Android-only
    #: features that flag gates (crash reports, plugins, hot reload) do not
    #: exist here yet, so the framework must not assume them.
    native_widgets = False

    def __init__(
        self,
        *,
        swift_invoker: SwiftInvoker | None = None,
        native_module: IosNativeModule | None = None,
        event_source: EventSource | None = None,
    ) -> None:
        self._swift_invoker = swift_invoker
        self._native = native_module if native_module is not None else IosNativeModule.find()
        self._event_source = event_source
        self.last_tree: dict[str, Any] | None = None
        self.last_rendered_json: str = ""
        self._secrets: dict[str, str] = {}
        self._events: list[tuple[str, str, str]] = []

    # -- transport ---------------------------------------------------------
    def is_available(self) -> bool:
        """Whether an iOS transport is wired: native module, hook or bundle."""
        if self._native is not None or self._swift_invoker is not None:
            return True
        return bool(os.environ.get("PYMOBILE_IOS_BUNDLE"))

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
        if self._native is not None:
            # The device path: one C call into the app, then SwiftUI's diff.
            try:
                self._native.emit_json(payload)
            except Exception:
                _log.exception("could not hand the tree to the SwiftUI renderer")
            return
        self._invoke("SwiftRenderer", "updateTree", payload)

    def push_event(self, widget_id: str, kind: str, value: str = "") -> None:
        """Queue an event as if SwiftUI had sent it (tests, deep links)."""
        self._events.append((str(widget_id), str(kind), str(value)))

    def wake(self) -> None:
        """Make the blocked event loop return a ``__wake__`` event.

        Called from background threads by :meth:`App.dispatch` so that the
        dispatched callbacks run on the event-loop thread. Without it the calls
        queued by ``App._call_on_ui`` would sit there until the next touch, and
        state updates produced by jobs and timers would never be drawn.
        """
        if self._native is not None:
            self._native.push_event("", "__wake__", "")
            return
        # Injected transport (tests, desktop preview): queue it locally, which
        # the loop's ``next_event`` drains before anything else.
        self._events.append(("", "__wake__", ""))

    def finish_app(self) -> bool:
        """Ask iOS to tear the running app down (root back gesture).

        Returns True when the platform acknowledged the request. SwiftUI has no
        back button of its own, so on device the request goes through the Swift
        runtime, which stops the interpreter; a bridge without a transport
        returns False and the app stops itself instead.
        """
        return bool(self._invoke("PythonRuntime", "stop", default=False))

    def next_event(self, timeout_ms: int = -1) -> tuple[str, str, str] | None:
        """The next UI event: queued, native, injected — in that order.

        ``None`` ends the event loop (see ``App._event_loop``), so the timeout
        answer matters: a native queue returns ``None`` on a timeout and the
        loop then shuts the app down. On iOS the loop is only entered once the
        app is running, and the interpreter is shut down deliberately, so this
        matches the Android contract.
        """
        if self._events:
            return self._events.pop(0)
        if self._event_source is not None:
            event = self._event_source(int(timeout_ms))
            if isinstance(event, (tuple, list)) and len(event) == 3:
                return str(event[0]), str(event[1]), str(event[2])
            return None
        if self._native is not None:
            return self._native.next_event(int(timeout_ms))
        return None

    # -- System & Dialogs --------------------------------------------------
    def toast(self, message: str, long: bool = False) -> None:
        self._invoke("IosSystem", "toast", message, bool(long))

    def open_url(self, url: str) -> bool:
        return bool(self._invoke("IosSystem", "openUrl", url, default=False))

    def copy_to_clipboard(self, text: str) -> bool:
        return bool(self._invoke("IosSystem", "copyClipboard", text, default=False))

    def clipboard_text(self) -> str:
        """What the pasteboard holds; empty when the platform does not say."""
        return str(self._invoke("IosSystem", "clipboardText", default="") or "")

    def share(self, text: str = "", url: str = "", subject: str = "") -> bool:
        return bool(self._invoke("IosSystem", "share", text, url, subject, default=False))

    def pick_file(self, accept: str = "*/*", *, multiple: bool = False) -> list[PickedFile]:
        res = self._invoke("IosPicker", "pickFile", accept, bool(multiple), default=[])
        if not isinstance(res, list):
            return []
        picked: list[PickedFile] = []
        for item in res:
            if isinstance(item, dict):
                # The Swift side reports path + display name + size, which is
                # what PickedFile documents; a bare string is the old contract.
                picked.append(
                    PickedFile(
                        path=str(item.get("path", "")),
                        name=str(item.get("name", "")),
                        size=int(item.get("size", -1) or -1),
                        mime=str(item.get("mime", "")),
                    )
                )
            else:
                picked.append(PickedFile(path=str(item)))
        return picked

    # -- Notifications & Haptics & Permissions -----------------------------
    def ensure_channel(self, channel_id: str, channel_name: str, importance: int) -> None:
        # iOS has no notification channels: the call is kept so app code stays
        # portable, and the notification itself carries the title and body.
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

    def notifications_enabled(self) -> bool:
        return bool(self._invoke("IosNotifications", "enabled", default=False))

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
