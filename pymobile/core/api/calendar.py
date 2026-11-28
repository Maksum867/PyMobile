"""Device calendar events integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...errors import PermissionError_
from ..bridge import Bridge, get_bridge
from .permissions import Permission, PermissionManager

__all__ = ["CalendarEvent", "CalendarService"]


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    """An event stored in or created on the device calendar."""

    title: str
    start_ts: float
    end_ts: float
    description: str = ""
    location: str = ""
    event_id: str = ""

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> CalendarEvent:
        return cls(
            title=str(raw.get("title") or ""),
            start_ts=float(raw.get("start_ts") or 0.0),
            end_ts=float(raw.get("end_ts") or 0.0),
            description=str(raw.get("description") or ""),
            location=str(raw.get("location") or ""),
            event_id=str(raw.get("event_id") or raw.get("id") or ""),
        )


class CalendarService:
    """List and create events on the device calendar."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._permissions = PermissionManager(self._bridge)

    def _ensure_permission(self, permission: Permission) -> None:
        if not self._permissions.has(permission):
            granted = self._permissions.request(permission)
            if not granted.get(permission.value, False):
                raise PermissionError_(
                    permission.value,
                    hint=f"Declare {permission.short} in pymobile.toml permissions.",
                )

    def list_events(
        self,
        *,
        start_ts: float = 0.0,
        end_ts: float = 0.0,
        request_permission: bool = True,
    ) -> list[CalendarEvent]:
        """List device calendar events within the optional time window."""
        if request_permission:
            self._ensure_permission(Permission.READ_CALENDAR)
        raw = self._bridge.calendar_list_events(start_ts=float(start_ts), end_ts=float(end_ts))
        return [CalendarEvent.from_payload(item) for item in raw]

    def create_event(
        self,
        title: str,
        *,
        start_ts: float,
        end_ts: float,
        description: str = "",
        location: str = "",
        request_permission: bool = True,
    ) -> str:
        """Create a device calendar event and return its ID."""
        if not title.strip():
            raise ValueError("calendar event title must not be empty")
        if float(end_ts) < float(start_ts):
            raise ValueError("end_ts must be >= start_ts")
        if request_permission:
            self._ensure_permission(Permission.WRITE_CALENDAR)
        return str(
            self._bridge.calendar_create_event(
                title=title.strip(),
                start_ts=float(start_ts),
                end_ts=float(end_ts),
                description=description,
                location=location,
            )
            or ""
        )
