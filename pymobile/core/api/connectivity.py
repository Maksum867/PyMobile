"""Network connectivity inspection and change notifications."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = ["ConnectionType", "Connectivity", "NetworkStatus"]

_log = get_logger("connectivity")


class ConnectionType(str, Enum):
    """Active device transport interface."""

    WIFI = "wifi"
    CELLULAR = "cellular"
    ETHERNET = "ethernet"
    VPN = "vpn"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class NetworkStatus:
    """Snapshot of current network availability."""

    connected: bool
    connection_type: ConnectionType = ConnectionType.NONE
    metered: bool = False

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> NetworkStatus:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        kind_raw = str(raw.get("connection_type") or "none").lower()
        try:
            kind = ConnectionType(kind_raw)
        except ValueError:
            kind = ConnectionType.NONE
        return cls(
            connected=bool(raw.get("connected", kind != ConnectionType.NONE)),
            connection_type=kind,
            metered=bool(raw.get("metered", kind == ConnectionType.CELLULAR)),
        )


class Connectivity:
    """Query current network transport and listen for online/offline transitions."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._callbacks: list[Callable[[NetworkStatus], Any]] = []
        self._last_status: NetworkStatus | None = None

    def status(self) -> NetworkStatus:
        """Query the current network connectivity status."""
        raw = self._bridge.network_status()
        current = NetworkStatus.from_payload(raw)
        self._last_status = current
        return current

    def is_online(self) -> bool:
        """Return ``True`` when the device has an active network connection."""
        return self.status().connected

    def on_change(self, callback: Callable[[NetworkStatus], Any]) -> Callable[[], None]:
        """Register a listener for connectivity changes."""
        if not callable(callback):
            raise TypeError("connectivity callback must be callable")
        first = not self._callbacks
        self._callbacks.append(callback)
        if first:
            self._bridge.network_monitor_start()
        return lambda: self._remove_callback(callback)

    def _remove_callback(self, callback: Callable[[NetworkStatus], Any]) -> None:
        with contextlib.suppress(ValueError):
            self._callbacks.remove(callback)
        if not self._callbacks:
            self._bridge.network_monitor_stop()

    def stop_monitoring(self) -> None:
        """Stop all connectivity listeners and unregister the OS callback."""
        had = bool(self._callbacks)
        self._callbacks.clear()
        if had:
            self._bridge.network_monitor_stop()

    def _deliver_change(self, payload: dict[str, Any] | str) -> NetworkStatus:
        current = (
            payload if isinstance(payload, NetworkStatus) else NetworkStatus.from_payload(payload)
        )
        self._last_status = current
        for cb in list(self._callbacks):
            try:
                cb(current)
            except Exception:
                _log.exception("connectivity callback failed")
        return current
