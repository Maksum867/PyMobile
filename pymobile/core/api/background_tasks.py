"""OS-scheduled persistent one-off and periodic background tasks.

Backed on Android by :class:`org.pymobile.app.services.PyMobileBackgroundJobService`
(platform ``JobScheduler``, API 24+, no external Gradle/AndroidX libraries required).
Periodic intervals below Android's 15-minute floor (900 seconds) are rejected or
normalised explicitly so desktop tests match device semantics.
"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = [
    "MIN_PERIODIC_INTERVAL_S",
    "BackgroundTask",
    "BackgroundTaskConstraints",
    "BackgroundTaskEvent",
    "BackgroundTasks",
]

_log = get_logger("background_tasks")

#: Android ``JobScheduler`` enforces a 15-minute minimum period for repeating jobs.
MIN_PERIODIC_INTERVAL_S: float = 15 * 60.0


@dataclass(frozen=True, slots=True)
class BackgroundTaskConstraints:
    """Execution conditions respected by Android ``JobScheduler``."""

    requires_network: bool = False
    requires_unmetered: bool = False
    requires_charging: bool = False
    requires_battery_not_low: bool = False
    persisted: bool = False


@dataclass(frozen=True, slots=True)
class BackgroundTask:
    """Metadata describing a scheduled background task."""

    task_id: str
    periodic: bool = False
    interval_s: float = 0.0
    delay_s: float = 0.0
    constraints: BackgroundTaskConstraints = field(default_factory=BackgroundTaskConstraints)
    payload: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> BackgroundTask:
        payload_raw = raw.get("payload")
        payload = dict(payload_raw) if isinstance(payload_raw, dict) else {}
        return cls(
            task_id=str(raw.get("task_id") or ""),
            periodic=bool(raw.get("periodic", False)),
            interval_s=float(raw.get("interval_s") or 0.0),
            delay_s=float(raw.get("delay_s") or 0.0),
            constraints=BackgroundTaskConstraints(
                requires_network=bool(raw.get("requires_network", False)),
                requires_unmetered=bool(raw.get("requires_unmetered", False)),
                requires_charging=bool(raw.get("requires_charging", False)),
                requires_battery_not_low=bool(raw.get("requires_battery_not_low", False)),
                persisted=bool(raw.get("persisted", False)),
            ),
            payload=payload,
        )


@dataclass(frozen=True, slots=True)
class BackgroundTaskEvent:
    """A background job execution triggered by the operating system."""

    task_id: str
    periodic: bool = False
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    @classmethod
    def from_payload(cls, raw: dict[str, Any] | str) -> BackgroundTaskEvent:
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
        payload_raw = data.get("payload")
        if isinstance(payload_raw, str):
            try:
                parsed = json.loads(payload_raw)
                payload = parsed if isinstance(parsed, dict) else {}
            except ValueError:
                payload = {}
        elif isinstance(payload_raw, dict):
            payload = dict(payload_raw)
        else:
            payload = {}
        return cls(
            task_id=str(data.get("task_id") or ""),
            periodic=bool(data.get("periodic", False)),
            payload=payload,
            timestamp=float(data.get("timestamp") or time.time()),
        )


class BackgroundTasks:
    """Schedule, inspect, cancel, and handle OS-managed background tasks."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._callbacks: list[Callable[[BackgroundTaskEvent], Any]] = []
        self._last_event: BackgroundTaskEvent | None = None

    @property
    def last_event(self) -> BackgroundTaskEvent | None:
        """Most recently delivered :class:`BackgroundTaskEvent`."""
        return self._last_event

    def schedule_once(
        self,
        task_id: str,
        *,
        delay_s: float = 0.0,
        constraints: BackgroundTaskConstraints | None = None,
        payload: dict[str, Any] | None = None,
    ) -> bool:
        """Schedule a one-off background task identified by ``task_id``."""
        clean_id = _validate_task_id(task_id)
        if float(delay_s) < 0:
            raise ValueError(f"delay_s must be >= 0, got {delay_s!r}")
        cfg = constraints or BackgroundTaskConstraints()
        data = _validate_payload(payload)
        return bool(
            self._bridge.background_task_schedule(
                task_id=clean_id,
                interval_s=0.0,
                delay_s=float(delay_s),
                periodic=False,
                requires_network=cfg.requires_network,
                requires_unmetered=cfg.requires_unmetered,
                requires_charging=cfg.requires_charging,
                requires_battery_not_low=cfg.requires_battery_not_low,
                persisted=cfg.persisted,
                payload=data,
            )
        )

    def schedule_periodic(
        self,
        task_id: str,
        interval_s: float,
        *,
        constraints: BackgroundTaskConstraints | None = None,
        payload: dict[str, Any] | None = None,
    ) -> bool:
        """Schedule a repeating background task (minimum 900 s / 15 min on Android)."""
        clean_id = _validate_task_id(task_id)
        interval = float(interval_s)
        if interval < MIN_PERIODIC_INTERVAL_S:
            raise ValueError(
                f"interval_s must be at least {int(MIN_PERIODIC_INTERVAL_S)} seconds "
                f"(Android JobScheduler minimum), got {interval_s!r}"
            )
        cfg = constraints or BackgroundTaskConstraints()
        data = _validate_payload(payload)
        return bool(
            self._bridge.background_task_schedule(
                task_id=clean_id,
                interval_s=interval,
                delay_s=0.0,
                periodic=True,
                requires_network=cfg.requires_network,
                requires_unmetered=cfg.requires_unmetered,
                requires_charging=cfg.requires_charging,
                requires_battery_not_low=cfg.requires_battery_not_low,
                persisted=cfg.persisted,
                payload=data,
            )
        )

    def cancel(self, task_id: str) -> bool:
        """Cancel a scheduled background task by ``task_id``."""
        return bool(self._bridge.background_task_cancel(_validate_task_id(task_id)))

    def cancel_all(self) -> bool:
        """Cancel all background tasks scheduled by this app."""
        return bool(self._bridge.background_task_cancel_all())

    def list_scheduled(self) -> list[BackgroundTask]:
        """Return currently pending OS-scheduled background tasks."""
        raw = self._bridge.background_task_list()
        return [BackgroundTask.from_payload(item) for item in raw if isinstance(item, dict)]

    def drain_pending(self) -> list[BackgroundTaskEvent]:
        """Retrieve and deliver events triggered while Python was not running."""
        raw = self._bridge.background_task_drain_pending()
        events: list[BackgroundTaskEvent] = []
        for item in raw:
            if isinstance(item, (dict, str)):
                events.append(self._deliver_event(item))
        return events

    def on_task(self, callback: Callable[[BackgroundTaskEvent], Any]) -> Callable[[], None]:
        """Subscribe to background task execution events; returns an unsubscribe callable."""
        if not callable(callback):
            raise TypeError("background task callback must be callable")
        self._callbacks.append(callback)
        return lambda: self._remove_callback(callback)

    def _remove_callback(self, callback: Callable[[BackgroundTaskEvent], Any]) -> None:
        with contextlib.suppress(ValueError):
            self._callbacks.remove(callback)

    def _deliver_event(self, payload: dict[str, Any] | str) -> BackgroundTaskEvent:
        event = (
            payload
            if isinstance(payload, BackgroundTaskEvent)
            else BackgroundTaskEvent.from_payload(payload)
        )
        self._last_event = event
        for cb in list(self._callbacks):
            try:
                cb(event)
            except Exception:
                _log.exception("background task callback failed for %s", event.task_id)
        return event


def _validate_task_id(task_id: str) -> str:
    if not isinstance(task_id, str) or not task_id.strip():
        raise ValueError("task_id must be a non-empty string")
    return task_id.strip()


def _validate_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict or None")
    # Validate JSON serialisability upfront so Android PersistableBundle never fails silently.
    json.dumps(payload, ensure_ascii=False)
    return dict(payload)
