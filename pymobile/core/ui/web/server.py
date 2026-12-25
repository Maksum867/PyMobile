"""The loopback HTTP plumbing behind the browser preview."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ....log import get_logger

_log = get_logger("ui.web")


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "[::1]", ""})

#: Largest accepted /event body. The widget protocol is tiny; a multi-megabyte
#: body is either a mistake or an attempt to make the server allocate it.


MAX_EVENT_BYTES = 64 * 1024

#: A rejected request is answered without using its body, but the bytes are
#: already in the socket. A client that is still sending then sees the
#: connection reset instead of the status line (Windows: WinError 10053), so
#: the body is consumed first — bounded, so a lying ``Content-Length`` cannot
#: make the preview read forever.


DRAIN_LIMIT = 8 * 1024 * 1024


DRAIN_CHUNK = 64 * 1024


class _Readable(Protocol):
    """What draining needs: ``BinaryIO`` refuses ``BufferedIOBase.read``."""

    """Read up to ``size`` bytes, or to the end of the stream."""

    def read(self, size: int = ..., /) -> bytes | None:
        """Read up to ``size`` bytes, or to the end of the stream."""
        ...  # pragma: no cover


def _drain_body(rfile: _Readable, length: int, limit: int = DRAIN_LIMIT) -> int:
    """Read and discard an unused request body; return how much was consumed.

    Stops at ``limit`` bytes or at end of file, whichever comes first.
    """
    remaining = min(max(length, 0), limit)
    consumed = 0
    while remaining > 0:
        chunk = rfile.read(min(DRAIN_CHUNK, remaining))
        if not chunk:
            break
        consumed += len(chunk)
        remaining -= len(chunk)
    return consumed


def _is_loopback(host: str) -> bool:
    """Whether ``host`` names this machine only (wildcards do not)."""
    text = (host or "").strip()
    return text in LOOPBACK_HOSTS or text.startswith("127.")


def _host_header_allowed(header: str, port: int, allow_hosts: Sequence[str] = ()) -> str | None:
    """Whether a ``Host`` header may reach a loopback preview; ``None`` if not.

    The loopback preview carries no token, so the *only* thing standing between
    a hostile page and the developer's screen was ``Origin`` — and a DNS-rebinding
    attack never sends one: the browser believes it is talking to
    ``evil.example``, so it sends ``Host: evil.example:8765`` and no ``Origin``
    on a top-level GET. The name resolves to 127.0.0.1, the request is served,
    and the attacker reads the screen and presses its buttons.

    A request addressed to this machine by name therefore has to *name* this
    machine: ``localhost``, ``127.0.0.1`` or ``[::1]``, with any port. Anything
    else is refused unless it was added to ``allow_hosts`` (a preview behind a
    reverse proxy legitimately sees its own public name here; that is also why
    the check is skipped for an exposed preview, which carries a token instead).

    Returns a short reason when the header is refused, so the caller can say
    which name was rejected.
    """
    if not header:
        # HTTP/1.0 clients and tests may omit it; nothing to verify.
        return None
    name = header.strip()
    hostname, _, port_text = name.rpartition(":")
    if not hostname:  # a bare host without a port
        hostname, port_text = name, ""
    if port_text and port_text.isdigit() and int(port_text) != port:
        return f"Host {name!r} names port {port_text}, not {port}"
    allowed_names = {allowed.lower() for allowed in allow_hosts}
    if allow_hosts and (name.lower() in allowed_names or hostname.lower() in allowed_names):
        return None
    if hostname.lower() in LOOPBACK_HOSTS or hostname.startswith("127."):
        return None
    return (
        f"Host {name!r} is not a loopback name. A local preview answers to "
        "localhost, 127.0.0.1 and [::1] only, so a DNS name that resolves here "
        "cannot reach it."
    )


def browser_url(host: str, port: int, token: str = "") -> str:
    """A URL a human can actually open in a browser.

    ``0.0.0.0`` and ``::`` are *bind* addresses ("listen on every interface");
    they are not destinations — Windows browsers refuse them outright with
    ``ERR_ADDRESS_INVALID``. Point humans at loopback instead, and keep the
    wildcard bind for containers, SSH tunnels and LAN devices.

    The session token travels in the query string, so the address printed on
    the terminal is the one that works; opening the bare host without it is
    refused when the preview is exposed.
    """
    if host in ("0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"
    suffix = f"/?t={token}" if token else ""
    return f"http://{host}:{port}{suffix}"
