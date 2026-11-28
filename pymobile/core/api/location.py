"""Device geolocation (GPS / network location fixes and continuous updates)."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...errors import PermissionError_
from ...log import get_logger
from ..bridge import Bridge, get_bridge
from .permissions import Permission, PermissionManager

__all__ = ["LocationFix", "LocationService"]

_log = get_logger("location")

_ACCURACIES = frozenset({"low", "balanced", "high"})


@dataclass(frozen=True, slots=True)
class LocationFix:
    """A single geographic coordinate fix from the device."""

    latitude: float
    longitude: float
    altitude: float | None = None
    accuracy_m: float | None = None
    speed_mps: float | None = None
    bearing: float | None = None
    timestamp: float = field(default_factory=time.time)
    provider: str = ""

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> LocationFix:
        """Build a :class:`LocationFix` from a JSON string or dict."""
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        return cls(
            latitude=float(raw["latitude"]),
            longitude=float(raw["longitude"]),
            altitude=float(raw["altitude"]) if raw.get("altitude") is not None else None,
            accuracy_m=float(raw["accuracy_m"]) if raw.get("accuracy_m") is not None else None,
            speed_mps=float(raw["speed_mps"]) if raw.get("speed_mps") is not None else None,
            bearing=float(raw["bearing"]) if raw.get("bearing") is not None else None,
            timestamp=float(raw.get("timestamp") or time.time()),
            provider=str(raw.get("provider") or ""),
        )


class LocationService:
    """Query current device location and subscribe to continuous location updates."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._permissions = PermissionManager(self._bridge)
        self._watchers: dict[str, Callable[[LocationFix], Any]] = {}
        self._last_fix: LocationFix | None = None

    @property
    def last_fix(self) -> LocationFix | None:
        """Most recently obtained :class:`LocationFix`, if any."""
        return self._last_fix

    def is_enabled(self) -> bool:
        """Whether at least one location provider is enabled on the device."""
        return bool(self._bridge.location_enabled())

    def _ensure_permission(self, accuracy: str) -> None:
        needed = (
            Permission.ACCESS_FINE_LOCATION
            if accuracy == "high"
            else Permission.ACCESS_COARSE_LOCATION
        )
        if self._permissions.has(needed) or self._permissions.has(Permission.ACCESS_FINE_LOCATION):
            return
        granted = self._permissions.request(needed)
        if not granted.get(needed.value, False):
            raise PermissionError_(
                needed.value,
                hint="Declare ACCESS_FINE_LOCATION (or ACCESS_COARSE_LOCATION) in pymobile.toml.",
            )

    def get_current(
        self,
        *,
        accuracy: str = "high",
        timeout_s: float = 15.0,
        request_permission: bool = True,
    ) -> LocationFix | None:
        """Obtain a single current location fix, or ``None`` if unavailable."""
        if accuracy not in _ACCURACIES:
            raise ValueError(f"accuracy must be 'low', 'balanced' or 'high', got {accuracy!r}")
        if float(timeout_s) <= 0:
            raise ValueError(f"timeout_s must be positive, got {timeout_s!r}")

        if request_permission:
            self._ensure_permission(accuracy)

        raw = self._bridge.get_location(accuracy=accuracy, timeout_s=float(timeout_s))
        if not raw:
            return None
        fix = LocationFix.from_payload(raw)
        self._last_fix = fix
        return fix

    def watch(
        self,
        callback: Callable[[LocationFix], Any],
        *,
        accuracy: str = "balanced",
        min_interval_ms: int = 5000,
        min_distance_m: float = 10.0,
        request_permission: bool = True,
    ) -> str:
        """Start receiving location updates; returns an opaque watch ID."""
        if not callable(callback):
            raise TypeError("watch callback must be callable")
        if accuracy not in _ACCURACIES:
            raise ValueError(f"accuracy must be 'low', 'balanced' or 'high', got {accuracy!r}")
        if int(min_interval_ms) < 0:
            raise ValueError(f"min_interval_ms must be >= 0, got {min_interval_ms!r}")
        if float(min_distance_m) < 0:
            raise ValueError(f"min_distance_m must be >= 0, got {min_distance_m!r}")

        if request_permission:
            self._ensure_permission(accuracy)

        watch_id = uuid.uuid4().hex[:12]
        was_empty = not self._watchers
        self._watchers[watch_id] = callback
        if was_empty:
            started = self._bridge.start_location_updates(
                accuracy=accuracy,
                min_interval_ms=int(min_interval_ms),
                min_distance_m=float(min_distance_m),
            )
            if not started:
                self._watchers.pop(watch_id, None)
                return ""
        return watch_id

    def stop_watch(self, watch_id: str | None = None) -> bool:
        """Stop a specific location watch, or all watches when ``watch_id`` is ``None``."""
        if watch_id is None:
            had_watchers = bool(self._watchers)
            self._watchers.clear()
            stopped = bool(self._bridge.stop_location_updates())
            return had_watchers or stopped
        existed = self._watchers.pop(watch_id, None) is not None
        if existed and not self._watchers:
            self._bridge.stop_location_updates()
        return existed

    def _deliver_update(self, payload: dict[str, Any] | str) -> LocationFix:
        fix = payload if isinstance(payload, LocationFix) else LocationFix.from_payload(payload)
        self._last_fix = fix
        for cb in list(self._watchers.values()):
            try:
                cb(fix)
            except Exception:
                _log.exception("location watch callback failed")
        return fix
