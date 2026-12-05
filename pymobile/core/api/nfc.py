"""Near Field Communication (NFC) NDEF tag reading and writing."""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = ["NdefRecord", "NfcManager", "NfcTag"]

_log = get_logger("nfc")


@dataclass(frozen=True, slots=True)
class NdefRecord:
    """A single NDEF record stored on an NFC tag."""

    tnf: str = "well_known"
    record_type: str = "T"
    payload: bytes = b""
    text: str = ""

    @classmethod
    def from_payload(cls, raw: dict[str, Any]) -> NdefRecord:
        text = str(raw.get("text") or "")
        payload_raw = raw.get("payload")
        if isinstance(payload_raw, (bytes, bytearray)):
            payload = bytes(payload_raw)
        elif isinstance(payload_raw, str):
            payload = payload_raw.encode("utf-8")
        else:
            payload = text.encode("utf-8")
        return cls(
            tnf=str(raw.get("tnf") or "well_known"),
            record_type=str(raw.get("record_type") or "T"),
            payload=payload,
            text=text,
        )


@dataclass(frozen=True, slots=True)
class NfcTag:
    """Scanned NFC tag metadata and NDEF records."""

    tag_id: str
    tech_list: tuple[str, ...] = ()
    records: tuple[NdefRecord, ...] = field(default_factory=tuple)

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | str) -> NfcTag:
        raw = json.loads(payload) if isinstance(payload, str) else dict(payload)
        records = tuple(
            NdefRecord.from_payload(item)
            for item in (raw.get("records") or ())
            if isinstance(item, dict)
        )
        return cls(
            tag_id=str(raw.get("tag_id") or raw.get("id") or ""),
            tech_list=tuple(str(t) for t in (raw.get("tech_list") or ())),
            records=records,
        )


class NfcManager:
    """Read and write NFC NDEF tags on Android and iOS."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._callbacks: list[Callable[[NfcTag], Any]] = []
        self._last_tag: NfcTag | None = None

    @property
    def last_tag(self) -> NfcTag | None:
        """Most recently scanned :class:`NfcTag`."""
        return self._last_tag

    def is_available(self) -> bool:
        """Whether NFC hardware is present and enabled."""
        return bool(self._bridge.nfc_available())

    def read_tag(self, *, timeout_s: float = 10.0) -> NfcTag | None:
        """Wait for or read the current NFC NDEF tag; returns ``None`` if none/timeout."""
        if float(timeout_s) <= 0:
            raise ValueError(f"timeout_s must be positive, got {timeout_s!r}")
        raw = self._bridge.nfc_read_tag(timeout_s=float(timeout_s))
        if not raw:
            return None
        tag = NfcTag.from_payload(raw)
        self._last_tag = tag
        return tag

    def write_text(self, text: str, *, language: str = "en") -> bool:
        """Write an NDEF UTF-8 text record to a discovered writable tag."""
        if not text:
            raise ValueError("NFC text payload must not be empty")
        return bool(self._bridge.nfc_write_text(text, language=language))

    def on_tag(self, callback: Callable[[NfcTag], Any]) -> Callable[[], None]:
        """Subscribe to incoming NFC tag discoveries."""
        if not callable(callback):
            raise TypeError("NFC on_tag callback must be callable")
        first = not self._callbacks
        self._callbacks.append(callback)
        if first:
            self._bridge.nfc_start_listening()
        return lambda: self._remove_callback(callback)

    def _remove_callback(self, callback: Callable[[NfcTag], Any]) -> None:
        with contextlib.suppress(ValueError):
            self._callbacks.remove(callback)
        if not self._callbacks:
            self._bridge.nfc_stop_listening()

    def stop_listening(self) -> None:
        """Clear all NFC listeners and disable foreground reader mode."""
        had = bool(self._callbacks)
        self._callbacks.clear()
        if had:
            self._bridge.nfc_stop_listening()

    def _deliver_tag(self, payload: dict[str, Any] | str) -> NfcTag:
        tag = payload if isinstance(payload, NfcTag) else NfcTag.from_payload(payload)
        self._last_tag = tag
        for cb in list(self._callbacks):
            try:
                cb(tag)
            except Exception:
                _log.exception("NFC on_tag callback failed")
        return tag
