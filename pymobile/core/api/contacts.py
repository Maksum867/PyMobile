"""Device contacts reader."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...errors import PermissionError_
from ..bridge import Bridge, get_bridge
from .permissions import Permission, PermissionManager

__all__ = ["ContactEntry", "Contacts"]


@dataclass(frozen=True, slots=True)
class ContactEntry:
    """A contact record from the device address book."""

    contact_id: str
    display_name: str
    phones: tuple[str, ...] = ()
    emails: tuple[str, ...] = ()

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> ContactEntry:
        return cls(
            contact_id=str(raw.get("contact_id") or raw.get("id") or ""),
            display_name=str(raw.get("display_name") or raw.get("name") or ""),
            phones=tuple(str(p) for p in (raw.get("phones") or ())),
            emails=tuple(str(e) for e in (raw.get("emails") or ())),
        )


class Contacts:
    """Query the user's contacts after requesting ``READ_CONTACTS``."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._permissions = PermissionManager(self._bridge)

    def _ensure_permission(self) -> None:
        if not self._permissions.has(Permission.READ_CONTACTS):
            granted = self._permissions.request(Permission.READ_CONTACTS)
            if not granted.get(Permission.READ_CONTACTS.value, False):
                raise PermissionError_(
                    Permission.READ_CONTACTS.value,
                    hint="Declare READ_CONTACTS in pymobile.toml permissions.",
                )

    def list(
        self, *, query: str = "", limit: int = 100, request_permission: bool = True
    ) -> list[ContactEntry]:
        """Return contacts optionally filtered by ``query``."""
        if int(limit) <= 0:
            raise ValueError(f"limit must be positive, got {limit!r}")
        if request_permission:
            self._ensure_permission()
        raw = self._bridge.contacts_list(query=query.strip(), limit=int(limit))
        return [ContactEntry.from_payload(item) for item in raw]
