"""Motion and environmental device sensors."""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = ["SensorReading", "SensorType", "Sensors"]

_log = get_logger("sensors")


class SensorType(str, Enum):
    """Supported hardware sensor streams."""

    ACCELEROMETER = "accelerometer"
    GYROSCOPE = "gyroscope"
    MAGNETOMETER = "magnetometer"
    BAROMETER = "barometer"
    LIGHT = "light"
    PROXIMITY = "proximity"


@dataclass(frozen=True, slots=True)
class SensorReading:
    """A timestamped sample from a hardware sensor."""

    sensor: SensorType
    values: tuple[float, ...]
    timestamp: float = field(default_factory=time.time)

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> SensorReading:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        kind = SensorType(str(raw.get("sensor") or "accelerometer"))
        vals = tuple(float(v) for v in (raw.get("values") or ()))
        return cls(
            sensor=kind,
            values=vals,
            timestamp=float(raw.get("timestamp") or time.time()),
        )


class Sensors:
    """Read and subscribe to accelerometer, gyroscope, magnetometer, and barometer sensors."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._callbacks: dict[SensorType, list[Callable[[SensorReading], Any]]] = {}

    def read(self, sensor: str | SensorType) -> SensorReading | None:
        """Read the latest sample for ``sensor``."""
        kind = sensor if isinstance(sensor, SensorType) else SensorType(str(sensor))
        raw = self._bridge.sensor_read(kind.value)
        if not raw:
            return None
        return SensorReading.from_payload({**raw, "sensor": raw.get("sensor", kind.value)})

    def subscribe(
        self,
        sensor: str | SensorType,
        callback: Callable[[SensorReading], Any],
        *,
        sampling_ms: int = 50,
    ) -> Callable[[], None]:
        """Start listening to ``sensor`` updates; returns an unsubscribe callable."""
        if not callable(callback):
            raise TypeError("sensor callback must be callable")
        if int(sampling_ms) <= 0:
            raise ValueError(f"sampling_ms must be positive, got {sampling_ms!r}")
        kind = sensor if isinstance(sensor, SensorType) else SensorType(str(sensor))
        listeners = self._callbacks.setdefault(kind, [])
        first = not listeners
        listeners.append(callback)
        if first:
            self._bridge.sensor_start(kind.value, sampling_ms=int(sampling_ms))
        return lambda: self._unsubscribe(kind, callback)

    def _unsubscribe(self, kind: SensorType, callback: Callable[[SensorReading], Any]) -> None:
        listeners = self._callbacks.get(kind, [])
        with contextlib.suppress(ValueError):
            listeners.remove(callback)
        if not listeners:
            self._callbacks.pop(kind, None)
            self._bridge.sensor_stop(kind.value)

    def stop_all(self) -> None:
        """Stop all active sensor subscriptions."""
        for kind in list(self._callbacks):
            self._bridge.sensor_stop(kind.value)
        self._callbacks.clear()

    def _deliver_reading(self, payload: dict[str, Any] | str) -> SensorReading:
        reading = (
            payload if isinstance(payload, SensorReading) else SensorReading.from_payload(payload)
        )
        for cb in list(self._callbacks.get(reading.sensor, ())):
            try:
                cb(reading)
            except Exception:
                _log.exception("sensor callback failed for %s", reading.sensor.value)
        return reading
