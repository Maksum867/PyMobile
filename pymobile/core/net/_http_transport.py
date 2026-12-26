"""Connection pools, TLS context and the body encoding helpers of the HTTP client."""

from __future__ import annotations

import contextlib
import functools
import http.client
import queue
import secrets
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...errors import NetworkError
from ...log import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only; `ssl` is imported lazily
    import ssl

_log = get_logger("http")


COMPRESS_THRESHOLD = 1024


FileValue = "bytes | str | Path | tuple[str, Any] | tuple[str, Any, str]"


def _read_file_value(name: str, value: Any) -> tuple[str, bytes, str]:
    """Normalise one ``files=`` entry into ``(filename, content, content_type)``."""
    if isinstance(value, (bytes, bytearray)):
        return name, bytes(value), "application/octet-stream"
    if isinstance(value, tuple):
        if len(value) == 2:
            filename, content = value
            content_type = "application/octet-stream"
        elif len(value) == 3:
            filename, content, content_type = value
        else:
            raise ValueError(
                f"files[{name!r}] must be (filename, content) or (filename, content, content_type)"
            )
        return str(filename), _coerce_upload(content), str(content_type)
    # A path is read here rather than by the caller: streaming a file upload
    # from disk is the common case, and reading it lazily would mean holding
    # the request open across a retry.
    path = Path(value)
    return path.name, path.read_bytes(), "application/octet-stream"


def _coerce_upload(content: Any) -> bytes:
    if isinstance(content, (bytes, bytearray)):
        return bytes(content)
    if isinstance(content, str):
        return content.encode("utf-8")
    if isinstance(content, Path):
        return content.read_bytes()
    raise TypeError(f"file content must be bytes, str or a Path, got {type(content).__name__!r}")


def _encode_multipart(
    fields: Mapping[str, Any] | None, files: Mapping[str, Any]
) -> tuple[bytes, str]:
    """Build a ``multipart/form-data`` body.

    Uploads used to mean hand-rolling the boundary, the ``Content-Length`` and
    the CRLF rules; a missing CRLF between parts is the classic bug, and it
    fails silently on the server side. This does it once, correctly.
    """
    boundary = f"----PyMobileBoundary{secrets.token_hex(16)}"
    lines: list[bytes] = []
    for name, value in (fields or {}).items():
        lines.append(f"--{boundary}".encode())
        lines.append(f'Content-Disposition: form-data; name="{name}"'.encode())
        lines.append(b"")
        lines.append(str(value).encode("utf-8"))
    for name, entry in files.items():
        filename, content, content_type = _read_file_value(name, entry)
        lines.append(f"--{boundary}".encode())
        disposition = f'Content-Disposition: form-data; name="{name}"'
        if filename:
            disposition += f'; filename="{filename}"'
        lines.append(disposition.encode())
        lines.append(f"Content-Type: {content_type}".encode())
        lines.append(b"")
        lines.append(content)
    lines.append(f"--{boundary}--".encode())
    lines.append(b"")
    return b"\r\n".join(lines), f"multipart/form-data; boundary={boundary}"


#: Query parameters whose value is a credential, masked before a URL reaches
#: the log. A debug log that carries ``?access_token=…`` ends up in logcat,
#: in bug reports and in a support ticket.


def _header_value(headers: Mapping[str, str], name: str) -> str:
    """Case-insensitive header lookup; ``""`` when the header is absent."""
    wanted = name.casefold()
    for key, value in headers.items():
        if key.casefold() == wanted:
            return value
    return ""


ACCEPT_ENCODING = "gzip, deflate"

#: Enough for a phone: a pool entry is one idle socket, and these are cheap.


MAX_IDLE_CONNECTIONS = 4
#: Servers close idle sockets after ~5-60 s; dropping ours sooner avoids
#: writing a request into a socket the peer has already shut down.


IDLE_CONNECTION_TIMEOUT = 20.0


class _ConnectionPool:
    """Idle keep-alive connections, keyed by scheme/host/port.

    Every request used to open a fresh TCP connection (and, over HTTPS, a fresh
    TLS handshake). Reusing the socket turn is what makes a page of twenty API
    calls bearable on a phone. ``http.client`` connections are not thread safe,
    so a checked-out connection belongs to one caller until it is returned;
    connections handed back after an error are dropped rather than reused.
    """

    def __init__(
        self,
        *,
        max_idle: int = MAX_IDLE_CONNECTIONS,
        idle_timeout: float = IDLE_CONNECTION_TIMEOUT,
    ) -> None:
        self._idle: dict[
            tuple[str, str, int | None], list[tuple[http.client.HTTPConnection, float]]
        ] = {}
        self._lock = threading.Lock()
        self._max_idle = max_idle
        self._idle_timeout = idle_timeout

    def acquire(
        self, scheme: str, host: str, port: int | None, timeout: float
    ) -> http.client.HTTPConnection:
        """A reusable connection for the host, reusing an idle one when there is any."""
        key = (scheme, host, port)
        with self._lock:
            entries = self._idle.get(key, [])
            while entries:
                connection, returned_at = entries.pop()
                if time.monotonic() - returned_at <= self._idle_timeout:
                    connection.timeout = timeout
                    if connection.sock is not None:
                        return connection
                    connection.close()
        return self._new(scheme, host, port, timeout)

    @staticmethod
    def _new(
        scheme: str, host: str, port: int | None, timeout: float
    ) -> http.client.HTTPConnection:
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=timeout, context=_ssl_context())
        return http.client.HTTPConnection(host, port, timeout=timeout)

    def release(
        self, scheme: str, host: str, port: int | None, connection: http.client.HTTPConnection
    ) -> None:
        """Return a healthy connection; anything else is closed instead."""
        key = (scheme, host, port)
        with self._lock:
            entries = self._idle.setdefault(key, [])
            if len(entries) >= self._max_idle:
                connection.close()
                return
            entries.append((connection, time.monotonic()))

    def discard(self, connection: http.client.HTTPConnection) -> None:
        """Close and forget a connection that cannot be reused."""
        with self._lock:
            for entries in self._idle.values():
                entries[:] = [item for item in entries if item[0] is not connection]
        with contextlib.suppress(Exception):
            connection.close()

    def close(self) -> None:
        """Close every idle socket (called by ``App.stop`` and by tests)."""
        with self._lock:
            entries = [item for items in self._idle.values() for item in items]
            self._idle.clear()
        for connection, _ in entries:
            with contextlib.suppress(Exception):
                connection.close()

    def __len__(self) -> int:
        with self._lock:
            return sum(len(items) for items in self._idle.values())


def _http_worker_count(max_workers: int | None) -> int:
    """How many worker threads serve ``*_async`` requests."""
    if max_workers is None:
        import os

        return max(2, min(32, (os.cpu_count() or 2) * 2))
    if isinstance(max_workers, bool) or not isinstance(max_workers, int):
        raise TypeError("max_workers must be an int or None")
    if max_workers < 1:
        raise ValueError("max_workers must be >= 1")
    return max_workers


class _RequestPool:
    """Fixed daemon workers for ``get_async`` and friends.

    One thread per request does not scale: a screen that fires twenty async
    loads, or a retry storm, used to create a thread each. A queued request
    waits here instead, and ``close()`` drains the queue.
    """

    def __init__(self, size: int) -> None:
        self._queue: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._closed = False
        self._lock = threading.RLock()
        self._size = size
        # Threads are started with the first async request, not with the client:
        # every ``HttpClient()`` used to spawn a worker pool on creation, and so
        # did every ``App`` and every test that built one, for requests a
        # synchronous app never makes.
        self._spawned = False

    def _ensure_started(self) -> None:
        """Start the pool once, while the caller holds ``_lock``."""
        if self._spawned:
            return
        for index in range(self._size):
            thread = threading.Thread(
                target=self._loop, name=f"pymobile-http-worker-{index}", daemon=True
            )
            self._threads.append(thread)
            thread.start()
        self._spawned = True

    def submit(self, task: Callable[[], None]) -> None:
        """Run ``task`` on one of the request threads, starting them on first use."""
        with self._lock:
            if self._closed:
                raise NetworkError("the HTTP client has been closed")
            self._ensure_started()
            self._queue.put(task)

    def _loop(self) -> None:
        while True:
            task = self._queue.get()
            if task is None:
                return
            try:
                task()
            except BaseException:  # pragma: no cover - futures capture their own errors
                _log.exception("an HTTP worker raised")
            finally:
                self._queue.task_done()

    def shutdown(self, wait: bool = False) -> None:
        """Stop the request threads once their current task is done."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            threads = list(self._threads)
            for _ in threads:
                self._queue.put(None)
        if wait:
            for thread in threads:
                thread.join(timeout=5)

    def __len__(self) -> int:
        return len(self._threads)


def _gzip_bytes(body: bytes) -> bytes:
    """gzip a request body (``zlib.compress`` cannot ask for the gzip format)."""
    import gzip

    return gzip.compress(body, 6)


def _decompress(body: bytes, encoding: str) -> bytes:
    """Undo ``Content-Encoding`` on a body that was compressed anyway.

    The client advertises ``Accept-Encoding: gzip, deflate`` and also sends
    ``Accept-Encoding: identity`` when the caller sets the header by hand. A
    server that compresses regardless used to hand the caller gzip bytes as
    ``response.text``; this decodes them, and falls back to the raw body when
    the stream is truncated or otherwise unreadable (a partial body beats an
    exception the app cannot act on).
    """
    name = encoding.strip().casefold()
    if not name or name == "identity":
        return body
    if not body:
        return body
    try:
        if name in ("gzip", "x-gzip"):
            return zlib.decompress(body, 16 + zlib.MAX_WBITS)
        if name == "deflate":
            try:
                return zlib.decompress(body)
            except zlib.error:
                return zlib.decompress(body, -zlib.MAX_WBITS)
    except zlib.error as exc:
        _log.warning("could not decode a %s response body (%s); returning it as-is", name, exc)
        return body
    _log.debug("unknown Content-Encoding %r; returning the body as-is", encoding)
    return body


@functools.lru_cache(maxsize=1)
def _ssl_context() -> ssl.SSLContext:
    """TLS context that prefers the packaged certifi bundle when available.

    Built once: loading the CA bundle on every request costs tens of ms.

    ``ssl`` is imported lazily — see :meth:`HttpClient._send`. When the module
    is absent (a ``--no-ssl`` build) the failure is reported as a targeted
    :class:`NetworkError` at the moment an HTTPS request is attempted, rather
    than as an ``ImportError`` while importing the framework.
    """
    try:
        import ssl
    except ImportError as exc:
        raise NetworkError(
            "This build was packaged with --no-ssl: HTTPS is unavailable",
            hint=(
                "Rebuild without `no_ssl` (pymobile.toml) / `--no-ssl` so the TLS "
                "libraries are packaged, or make the app work offline."
            ),
        ) from exc
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        import os
        from pathlib import Path

        env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
        if env_ca and Path(env_ca).is_file():
            return ssl.create_default_context(cafile=env_ca)
        # Android stores system root CAs in Conscrypt APEX (API 34+) or /system.
        for ca_dir in (
            "/apex/com.android.conscrypt/cacerts",
            "/system/etc/security/cacerts",
        ):
            if Path(ca_dir).is_dir():
                return ssl.create_default_context(capath=ca_dir)
        return ssl.create_default_context()


def _charset_from_headers(headers: Mapping[str, str]) -> str:
    """The charset named by a ``Content-Type`` header, or ``""``.

    MIME parameter names are case-insensitive — ``CHARSET=iso-8859-1`` is as
    valid as ``charset=…`` — values may be quoted, and spaces are allowed
    around the ``=``. The old implementation *checked* the lower-cased header
    but then split the original spelling, so any upper-case parameter raised
    ``IndexError`` out of an otherwise perfectly valid response.
    """
    for key, value in headers.items():
        if key.lower() != "content-type":
            continue
        for parameter in str(value).split(";"):
            name, separator, raw = parameter.partition("=")
            if separator and name.strip().casefold() == "charset":
                charset = raw.strip().strip("\"'")
                if charset:
                    return charset
    return ""
