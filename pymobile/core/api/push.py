"""Firebase Cloud Messaging (FCM) push notifications."""

from __future__ import annotations

import contextlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = ["PushMessage", "PushNotifications"]

_log = get_logger("push")

_TOPIC_RE = re.compile(r"^[A-Za-z0-9\-_.~%]{1,900}$")


@dataclass(frozen=True, slots=True)
class PushMessage:
    """Incoming push notification / data payload delivered by FCM."""

    title: str = ""
    body: str = ""
    data: dict[str, str] = field(default_factory=dict)
    message_id: str = ""
    sender_id: str = ""
    topic: str = ""
    received_at: float = field(default_factory=time.time)

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> PushMessage:
        """Construct a :class:`PushMessage` from a JSON string or dict."""
        if isinstance(payload, str):
            raw = json.loads(payload) if payload.strip() else {}
        else:
            raw = dict(payload)
        data_raw = raw.get("data") or {}
        data = {str(k): str(v) for k, v in data_raw.items()} if isinstance(data_raw, dict) else {}
        return cls(
            title=str(raw.get("title") or ""),
            body=str(raw.get("body") or ""),
            data=data,
            message_id=str(raw.get("message_id") or raw.get("messageId") or ""),
            sender_id=str(raw.get("sender_id") or raw.get("senderId") or ""),
            topic=str(raw.get("topic") or raw.get("from") or ""),
            received_at=float(raw.get("received_at") or time.time()),
        )


class PushNotifications:
    """Manage FCM registration tokens, topic subscriptions, and incoming messages."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._token: str = ""
        self._last_message: PushMessage | None = None
        self._message_callbacks: list[Callable[[PushMessage], Any]] = []
        self._token_callbacks: list[Callable[[str], Any]] = []

    @property
    def token(self) -> str:
        """Last known FCM registration token (empty until fetched or refreshed)."""
        return self._token

    @property
    def last_message(self) -> PushMessage | None:
        """Most recently delivered :class:`PushMessage`, or ``None``."""
        return self._last_message

    def get_token(self) -> str:
        """Fetch the active FCM device registration token."""
        token = str(self._bridge.push_get_token() or "")
        if token:
            self._token = token
        return token

    def delete_token(self) -> bool:
        """Delete the current FCM token on this device."""
        ok = bool(self._bridge.push_delete_token())
        if ok:
            self._token = ""
        return ok

    def subscribe(self, topic: str) -> bool:
        """Subscribe to an FCM topic (e.g. ``'news'``)."""
        clean = topic.strip()
        if not _TOPIC_RE.match(clean):
            raise ValueError(f"invalid FCM topic {topic!r}; expected [A-Za-z0-9-_.~%]{{1,900}}")
        return bool(self._bridge.push_subscribe(clean))

    def unsubscribe(self, topic: str) -> bool:
        """Unsubscribe from an FCM topic."""
        clean = topic.strip()
        if not _TOPIC_RE.match(clean):
            raise ValueError(f"invalid FCM topic {topic!r}; expected [A-Za-z0-9-_.~%]{{1,900}}")
        return bool(self._bridge.push_unsubscribe(clean))

    def on_message(self, callback: Callable[[PushMessage], Any]) -> Callable[[], None]:
        """Register a handler for incoming push messages; returns an unsubscribe callable."""
        if not callable(callback):
            raise TypeError("on_message callback must be callable")
        self._message_callbacks.append(callback)
        return lambda: self._remove_callback(self._message_callbacks, callback)

    def on_token_refresh(self, callback: Callable[[str], Any]) -> Callable[[], None]:
        """Register a handler for FCM token refreshes; returns an unsubscribe callable."""
        if not callable(callback):
            raise TypeError("on_token_refresh callback must be callable")
        self._token_callbacks.append(callback)
        return lambda: self._remove_callback(self._token_callbacks, callback)

    @staticmethod
    def _remove_callback(callbacks: list[Any], target: Any) -> None:
        with contextlib.suppress(ValueError):
            callbacks.remove(target)

    def _deliver_message(self, payload: dict[str, Any] | str) -> PushMessage:
        message = payload if isinstance(payload, PushMessage) else PushMessage.from_payload(payload)
        self._last_message = message
        for cb in list(self._message_callbacks):
            try:
                cb(message)
            except Exception:
                _log.exception("push on_message callback failed")
        return message

    def _deliver_token(self, token: str) -> str:
        clean = str(token or "")
        self._token = clean
        for cb in list(self._token_callbacks):
            try:
                cb(clean)
            except Exception:
                _log.exception("push on_token_refresh callback failed")
        return clean
