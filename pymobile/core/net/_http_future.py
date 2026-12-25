"""The immutable Response and the HttpFuture handle of the HTTP client."""

from __future__ import annotations

import codecs
import json as jsonlib
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...errors import NetworkError
from ...log import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only; `ssl` is imported lazily
    pass

if TYPE_CHECKING:
    from .http import HttpClient


_log = get_logger("http")


@dataclass(frozen=True, slots=True)
class Response:
    """An immutable HTTP response."""

    status: int
    headers: dict[str, str]
    content: bytes
    url: str
    elapsed: float = 0.0
    encoding: str = "utf-8"
    from_cache: bool = False
    #: ``True`` when the body was **not** read: use ``iter_content()`` and call
    #: ``close()`` (or use the response as a context manager) when done.
    stream: bool = False
    #: The reader behind a streaming response; other responses leave it None.
    _reader: Callable[[int], bytes] | None = field(default=None, repr=False, compare=False)
    _closer: Callable[[], None] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        # A server may send any junk in ``charset=…``. Decoding with a codec
        # Python does not have used to leak ``LookupError`` out of ``text``/
        # ``json()``; the contract is replacement decoding, so an unusable
        # charset falls back to UTF-8 here, once, where every Response —
        # live or served from the HTTP cache — passes through.
        try:
            codecs.lookup(self.encoding)
        except (LookupError, TypeError):
            _log.warning(
                "unknown charset %r for %s; decoding the body as utf-8",
                self.encoding,
                self.url,
            )
            object.__setattr__(self, "encoding", "utf-8")

    @property
    def ok(self) -> bool:
        """``True`` for 2xx status codes."""
        return 200 <= self.status < 300

    @property
    def text(self) -> str:
        """Body decoded as text (invalid bytes are replaced, never raised)."""
        try:
            return self.content.decode(self.encoding, errors="replace")
        except LookupError:  # pragma: no cover - construction already validates
            return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        """Parse the body as JSON."""
        if not self.content:
            raise NetworkError("Response body is empty; nothing to decode as JSON")
        try:
            return jsonlib.loads(self.text)
        except ValueError as exc:
            preview = self.text[:120]
            raise NetworkError(
                f"Response from {self.url} is not valid JSON: {exc}",
                hint=f"First bytes of the body: {preview!r}",
            ) from exc

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        """Yield the body in chunks.

        For ``stream=True`` responses the bytes are read from the socket as
        they arrive and the connection is held until the iterator is done, so
        a 30 MB download no longer sits in memory three times over. A response
        that was fully read (the default) simply yields its content in slices.
        """
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        if self._reader is None:
            for start in range(0, len(self.content), chunk_size):
                yield self.content[start : start + chunk_size]
            return
        try:
            while True:
                chunk = self._reader(chunk_size)
                if not chunk:
                    return
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        """Release the connection behind a streaming response (idempotent)."""
        closer = self._closer
        object.__setattr__(self, "_closer", None)
        if closer is not None:
            closer()

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def raise_for_status(self) -> Response:
        """Return ``self``, or raise :class:`NetworkError` for 4xx/5xx."""
        if not self.ok:
            raise NetworkError(
                f"HTTP {self.status} for {self.url}",
                hint=self.text[:200] or None,
            )
        return self


class HttpFuture:
    """A handle to an in-flight background HTTP request.

    Returned by the ``*_async`` verbs. The request runs on a daemon thread so
    the UI never blocks. Attach a callback with :meth:`then` or await the
    result with :meth:`get`. Cancelling prevents the callbacks from firing
    (the request itself continues to completion on its thread).

    .. note::
        With ``app.http`` (or any client given ``deliver=``) callbacks run on
        the UI side, like a button handler, and may update widgets directly.
        A standalone ``HttpClient()`` runs them on the **background thread**
        that performed the request (``pymobile-http-<METHOD>``) — or on the
        caller's thread when the request had already finished; hand UI work
        over with ``app.dispatch(...)`` there.

    An exception raised by a callback is logged with its traceback; it never
    replaces the request's result (``get()`` still returns the response).
    """

    __slots__ = (
        "_client",
        "_method",
        "_url",
        "_kwargs",
        "_done",
        "_result",
        "_error",
        "_callbacks",
        "_lock",
        "_cancelled",
    )

    def __init__(
        self,
        client: HttpClient,
        method: str,
        url: str,
        kwargs: dict[str, Any],
    ) -> None:
        self._client = client
        self._method = method
        self._url = url
        self._kwargs = kwargs
        self._done = threading.Event()
        self._result: Response | None = None
        self._error: BaseException | None = None
        self._callbacks: list[Callable[[], None]] = []
        self._lock = threading.Lock()
        self._cancelled = False

    # -- results -----------------------------------------------------------
    @property
    def done(self) -> bool:
        """Whether the request has finished."""
        return self._done.is_set()

    @property
    def cancelled(self) -> bool:
        """Whether :meth:`cancel` was called."""
        return self._cancelled

    def cancel(self) -> None:
        """Detach callbacks from this request.

        The network exchange itself still runs to completion on its daemon
        thread (``urllib`` cannot be interrupted portably) and ``get()`` keeps
        returning its result; only the registered callbacks are suppressed.
        """
        with self._lock:
            self._cancelled = True
            self._callbacks.clear()

    def get(self, timeout: float | None = None) -> Response:
        """Block until the request finishes and return the :class:`Response`.

        Raises :class:`TimeoutError` when ``timeout`` seconds elapse before the
        request completes. Raises :class:`NetworkError` if the request failed.
        ``timeout`` of ``None`` waits forever.

        .. warning::
            This blocks the calling thread. Never call it on the UI thread
            (e.g. inside ``on_show`` or a button handler) — it will freeze
            the screen. Use ``then(on_success=...)`` instead, or call ``get()``
            from a background job via ``app.run_job()``.
        """
        finished = self._done.wait(timeout)
        if not finished:
            raise TimeoutError(
                f"Request to {self._url} did not complete"
                + (f" within {timeout} seconds" if timeout is not None else "")
            )
        if self._error is not None:
            raise self._error
        if self._result is None:
            raise NetworkError("Request did not complete")
        return self._result

    def then(
        self,
        on_success: Callable[[Response], None],
        on_error: Callable[[BaseException], None] | None = None,
    ) -> HttpFuture:
        """Register callbacks to run once the request completes.

        ``on_success`` is called with the :class:`Response`; ``on_error`` (if
        given) with the exception. With ``app.http`` (a client given
        ``deliver=``) the callback runs on the UI side. A standalone client
        runs it on the request's background thread — or, if the request has
        already finished, immediately on the calling thread.

        An exception raised by the callback is logged either way: a callback
        that throws after the request has already completed used to raise out
        of ``then()`` into the caller, so the same broken callback was a
        traceback or a log line depending on whether the response had arrived.
        """
        callback: Callable[[], None] | None = None
        with self._lock:
            if self._cancelled:
                return self

            def callback() -> None:
                # Re-check at delivery time. ``cancel()`` can run after this
                # wrapper was queued (the request finished and its callbacks
                # were handed to the delivery queue) — the documented promise
                # is that cancelling suppresses the callbacks, so a wrapper
                # that is already in flight must honour it too.
                if self._cancelled:
                    return
                try:
                    self._fire(on_success, on_error)
                except Exception:
                    _log.exception(
                        "unhandled exception in an HttpFuture callback for %s", self._url
                    )

            if not self._done.is_set():
                self._callbacks.append(callback)
                return self
        # Never call user code while holding _lock: callbacks are allowed to
        # cancel this future or attach another callback.
        assert callback is not None
        self._run(callback)
        return self

    def _run(self, callback: Callable[[], None]) -> None:
        deliver = self._client.deliver
        if deliver is None:
            callback()
        else:
            deliver(callback)

    def _fire(
        self,
        on_success: Callable[[Response], None],
        on_error: Callable[[BaseException], None] | None,
    ) -> None:
        if self._error is not None:
            if on_error is not None:
                on_error(self._error)
        elif self._result is not None:
            on_success(self._result)

    def _complete(self, result: Response | None, error: BaseException | None) -> None:
        with self._lock:
            self._result = result
            self._error = error
            self._done.set()
            callbacks = [] if self._cancelled else list(self._callbacks)
            self._callbacks.clear()
        # User callbacks intentionally run after releasing _lock. A failing
        # callback must neither hide the others nor rewrite the result.
        for cb in callbacks:
            try:
                self._run(cb)
            except Exception:
                _log.exception("unhandled exception in an HttpFuture callback for %s", self._url)


#: Per-request options accepted by the verbs (they are forwarded to ``request``).
