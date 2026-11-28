"""Deep links, App Links, and custom URL scheme routing."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ...log import get_logger
from ..bridge import Bridge, get_bridge

__all__ = ["DeepLink", "DeepLinks"]

_log = get_logger("deep_links")


@dataclass(frozen=True, slots=True)
class DeepLink:
    """Parsed incoming URL / deep link received by the application."""

    url: str
    scheme: str
    host: str
    path: str
    query_params: dict[str, list[str]]

    @classmethod
    def parse(cls, url: str) -> DeepLink:
        clean = url.strip()
        if not clean:
            raise ValueError("deep link url must not be empty")
        parts = urlsplit(clean)
        return cls(
            url=clean,
            scheme=parts.scheme.lower(),
            host=parts.netloc,
            path=parts.path,
            query_params=parse_qs(parts.query, keep_blank_values=True),
        )


class DeepLinks:
    """Inspect the launch deep link and subscribe to incoming URL events."""

    def __init__(self, bridge: Bridge | None = None) -> None:
        self._bridge = bridge or get_bridge()
        self._callbacks: list[Callable[[DeepLink], Any]] = []
        self._last_link: DeepLink | None = None

    @property
    def last_link(self) -> DeepLink | None:
        """Most recently handled :class:`DeepLink`, if any."""
        return self._last_link

    def initial_link(self) -> DeepLink | None:
        """Return the URI that launched the app, or ``None`` if launched normally."""
        raw = str(self._bridge.initial_deep_link() or "").strip()
        if not raw:
            return None
        link = DeepLink.parse(raw)
        self._last_link = link
        return link

    def on_link(self, callback: Callable[[DeepLink], Any]) -> Callable[[], None]:
        """Register a listener for incoming deep links; returns an unsubscribe callable."""
        if not callable(callback):
            raise TypeError("on_link callback must be callable")
        self._callbacks.append(callback)
        return lambda: self._remove_callback(callback)

    def _remove_callback(self, callback: Callable[[DeepLink], Any]) -> None:
        with contextlib.suppress(ValueError):
            self._callbacks.remove(callback)

    def _deliver_link(self, url: str) -> DeepLink:
        link = DeepLink.parse(url)
        self._last_link = link
        for cb in list(self._callbacks):
            try:
                cb(link)
            except Exception:
                _log.exception("deep_link callback failed")
        return link
