"""HTTP client built on the standard library.

Why not ``requests``? Every dependency bundled into an APK costs download size
and build time, and ``urllib`` already covers GET/POST/PUT/DELETE. The client
adds the parts that are genuinely missing: JSON handling, timeouts, retries
with backoff, a base URL and default headers.
"""

from __future__ import annotations

import functools
import http.client
import json as jsonlib
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ...errors import NetworkError
from ...log import get_logger
from ..api.storage import Storage
from .cache import HttpCache

if TYPE_CHECKING:  # pragma: no cover - typing only; `ssl` is imported lazily
    pass

from ._http_future import HttpFuture, Response
from ._http_security import SECRET_QUERY_PARAMS as SECRET_QUERY_PARAMS
from ._http_security import (
    HttpSecurityPolicy,
    _credential_variant,
    redact_url,
)
from ._http_transport import (
    ACCEPT_ENCODING,
    COMPRESS_THRESHOLD,
    _charset_from_headers,
    _ConnectionPool,
    _decompress,
    _encode_multipart,
    _gzip_bytes,
    _header_value,
    _http_worker_count,
    _RequestPool,
)

_log = get_logger("http")


DEFAULT_TIMEOUT = 15.0


_RETRY_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
#: Methods a 301/302/303 turn into a GET, as browsers do; 307/308 keep them.


_SEE_OTHER_STATUSES = frozenset({301, 302, 303})


Params = Mapping[str, str | int | float | bool | None]


_REQUEST_OPTIONS = frozenset(
    {"json", "data", "files", "compress", "headers", "timeout", "retry_safe", "stream"}
)
#: Options that exist, but on ``HttpClient(...)`` instead of on each request.


_CLIENT_OPTIONS = frozenset({"retries", "backoff", "cache", "security", "user_agent", "base_url"})


def _check_request_options(verb: str, kwargs: Mapping[str, Any]) -> None:
    """Fail with a message that names the real problem, not ``request()``."""
    for key in kwargs:
        if key in _REQUEST_OPTIONS:
            continue
        if key in _CLIENT_OPTIONS:
            raise TypeError(
                f"{verb}() got an unexpected keyword argument {key!r}: "
                f"{key} is set on HttpClient({key}=...), not per request"
            )
        raise TypeError(
            f"{verb}() got an unexpected keyword argument {key!r}; "
            f"accepted options are: {', '.join(sorted(_REQUEST_OPTIONS))}"
        )


@dataclass(slots=True)
class HttpClient:
    """A small HTTP client with both synchronous and async (background) verbs.

    ``retries`` applies only to idempotent requests (GET, HEAD, OPTIONS):
    connection errors and retryable status codes (408/425/429 and 5xx) are
    retried with exponential backoff. POST/PUT/DELETE are never replayed
    automatically — a retry could perform a side effect twice — pass
    ``retry_safe=True`` to opt in. The synchronous ``get``/
    ``post``/``put``/``delete`` return a :class:`Response` directly; the
    ``*_async`` variants run on a background thread and return an
    :class:`HttpFuture` so the UI thread is never blocked.
    """

    base_url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    timeout: float = DEFAULT_TIMEOUT
    retries: int = 0
    backoff: float = 0.5
    #: A deadline for the whole call -- every retry and every backoff sleep
    #: included. ``timeout`` bounds one attempt: with ``timeout=2, retries=3``
    #: a single ``get()`` used to take 8.4 s. ``None`` keeps the old behaviour.
    timeout_budget: float | None = None
    #: Redirect hops followed before the response is returned as-is.
    max_redirects: int = 10
    #: Worker threads for the ``*_async`` verbs (default: twice the CPU count).
    max_workers: int | None = None
    user_agent: str = f"PyMobile/{__import__('pymobile').__version__}"
    cache: HttpCache | None = field(default=None, repr=False)
    security: HttpSecurityPolicy = field(default_factory=HttpSecurityPolicy)
    #: Runs ``HttpFuture`` callbacks. ``app.http`` gets one that runs them on
    #: the UI side; None (the default) runs them on the request thread.
    deliver: Callable[[Callable[[], None]], None] | None = field(
        default=None, repr=False, compare=False
    )
    #: Idle keep-alive sockets, one per scheme/host/port (see _ConnectionPool).
    _pool: _ConnectionPool = field(
        default_factory=lambda: _ConnectionPool(), repr=False, compare=False, init=False
    )
    _budget_started: float = field(default=0.0, repr=False, compare=False, init=False)
    _workers: _RequestPool = field(
        default_factory=lambda: _RequestPool(32), repr=False, compare=False, init=False
    )

    def __post_init__(self) -> None:
        # Validation for the common mistakes + the options that used to slip through
        if not isinstance(self.timeout, (int, float)):
            raise TypeError(f"timeout must be a number, got {type(self.timeout).__name__!r}")
        if self.timeout <= 0:
            raise ValueError(
                f"timeout must be positive, got {self.timeout}; "
                "pass e.g. timeout=15.0 for 15 seconds"
            )
        if not isinstance(self.retries, int) or isinstance(self.retries, bool):
            raise TypeError(
                f"retries must be an int, got {type(self.retries).__name__!r}; "
                f"pass e.g. retries=0 or retries=2"
            )
        if self.retries < 0:
            raise ValueError(
                f"retries must be >= 0, got {self.retries}; "
                "pass 0 for no retries, 2 for two retries"
            )
        if self.timeout_budget is not None:
            if not isinstance(self.timeout_budget, (int, float)) or isinstance(
                self.timeout_budget, bool
            ):
                raise TypeError(
                    f"timeout_budget must be a number or None, got "
                    f"{type(self.timeout_budget).__name__!r}"
                )
            if self.timeout_budget <= 0:
                raise ValueError(f"timeout_budget must be positive, got {self.timeout_budget}")
        if isinstance(self.max_redirects, bool) or not isinstance(self.max_redirects, int):
            raise TypeError("max_redirects must be an int")
        if self.max_redirects < 0:
            raise ValueError("max_redirects must be >= 0")
        if not isinstance(self.backoff, (int, float)):
            raise TypeError(f"backoff must be a number, got {type(self.backoff).__name__!r}")
        if self.backoff < 0:
            raise ValueError(f"backoff must be >= 0, got {self.backoff}")
        if self.base_url is not None and not isinstance(self.base_url, str):
            raise TypeError(f"base_url must be a string, got {type(self.base_url).__name__!r}")
        if isinstance(self.base_url, str) and self.base_url.strip() == "" and self.base_url != "":
            raise ValueError(
                "base_url must not be only whitespace; "
                'pass "" for no base URL or a URL like https://api.example.com'
            )
        # Docs historically showed ``HttpClient(cache=app.storage)``. A
        # ``Storage`` is adopted **as the same instance** (see HttpCache): the
        # old code built a second Storage on the same file, and both owners
        # kept their own snapshot, so the next persist of either one wiped the
        # other's keys ("settings change loses the cache, cache write loses
        # the settings"). Anything else with a ``path`` is a location, not an
        # owner, and gets its own file-backed cache.
        self._workers = _RequestPool(_http_worker_count(self.max_workers))
        cache = self.cache
        if cache is None or isinstance(cache, HttpCache):
            return
        if isinstance(cache, Storage):
            self.cache = HttpCache(storage=cache)
            return
        path = getattr(cache, "path", cache)
        self.cache = HttpCache(path)

    # -- synchronous verbs -------------------------------------------------
    def get(self, url: str, *, params: Params | None = None, **kwargs: Any) -> Response:
        """Perform a GET request."""
        _check_request_options("get", kwargs)
        return self.request("GET", url, params=params, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Response:
        """Perform a POST request."""
        _check_request_options("post", kwargs)
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> Response:
        """Perform a PUT request."""
        _check_request_options("put", kwargs)
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> Response:
        """Perform a DELETE request."""
        _check_request_options("delete", kwargs)
        return self.request("DELETE", url, **kwargs)

    # -- asynchronous verbs ------------------------------------------------
    def get_async(self, url: str, *, params: Params | None = None, **kwargs: Any) -> HttpFuture:
        """Start a GET request on a background thread; returns an :class:`HttpFuture`."""
        _check_request_options("get_async", kwargs)
        kwargs.setdefault("params", params)
        return self._async("GET", url, kwargs)

    def post_async(self, url: str, **kwargs: Any) -> HttpFuture:
        """Start a POST request on a background thread; returns an :class:`HttpFuture`."""
        return self._async("POST", url, kwargs)

    def put_async(self, url: str, **kwargs: Any) -> HttpFuture:
        """Start a PUT request on a background thread; returns an :class:`HttpFuture`."""
        return self._async("PUT", url, kwargs)

    def delete_async(self, url: str, **kwargs: Any) -> HttpFuture:
        """Start a DELETE request on a background thread; returns an :class:`HttpFuture`."""
        return self._async("DELETE", url, kwargs)

    def _async(self, method: str, url: str, kwargs: dict[str, Any]) -> HttpFuture:
        future = HttpFuture(self, method, url, dict(kwargs))

        def run() -> None:
            try:
                result = self.request(method, url, **kwargs)
            except BaseException as error:
                future._complete(None, error)
            else:
                future._complete(result, None)

        self._workers.submit(run)
        return future

    # -- cached GET --------------------------------------------------------
    def get_cached(
        self,
        url: str,
        *,
        ttl: float = 300.0,
        params: Params | None = None,
        **kwargs: Any,
    ) -> Response:
        """Perform a GET, serving a cached copy when fresh and storing on success.

        Returns a fresh cached response without hitting the network when one is
        available and newer than ``ttl`` seconds. Otherwise performs the request
        and stores the successful (2xx) result in the cache. On a network
        failure, a stale cached response (any age) is returned so the app can
        keep working offline; if there is no cache at all the ``NetworkError``
        propagates.

        Requires ``self.cache``; raises ``ValueError`` when it is unset.
        """
        if self.cache is None:
            raise ValueError("get_cached() needs a cache; pass HttpClient(cache=HttpCache())")
        _check_request_options("get_cached", kwargs)
        final_url = self._build_url(url, params)
        # Responses fetched with different credentials are different entries:
        # otherwise one account's data would be served to the next.
        variant = _credential_variant(
            self._merge_headers(kwargs.get("headers"), None),
            self.security.credential_headers,
        )
        if self.cache.is_fresh(final_url, ttl, variant=variant):
            entry = self.cache.get(final_url, variant=variant)
            if entry is not None:
                return _entry_to_response(entry, final_url, from_cache=True)
        try:
            response = self.get(final_url, **kwargs)
        except NetworkError:
            stale = self.cache.get_stale(final_url, ttl, variant=variant)
            if stale is not None:
                return _entry_to_response(stale, final_url, from_cache=True)
            raise
        if response.ok and self.cache is not None:
            self.cache.set(
                final_url,
                response.status,
                response.headers,
                response.content,
                variant=variant,
                charset=response.encoding,
            )
        return response

    # -- core --------------------------------------------------------------
    def request(
        self,
        method: str,
        url: str,
        *,
        params: Params | None = None,
        json: Any = None,
        data: bytes | str | Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
        compress: bool = False,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
        retry_safe: bool | None = None,
        stream: bool = False,
    ) -> Response:
        (
            """Send a request and return a :class:`Response`.

        Raises :class:`~pymobile.errors.NetworkError` on transport failures;
        HTTP error statuses are returned, not raised (use
        :meth:`Response.raise_for_status`).

        ``retry_safe=True`` permits retries for non-idempotent verbs; the
        default retries only GET/HEAD/OPTIONS.

        ``stream=True`` returns as soon as the headers are in, with the body
        left on the socket: read it with ``response.iter_content()``, which
        also releases the connection.
        """
            ""
        )
        if json is not None and data is not None:
            raise ValueError("pass either json= or data=, not both")
        if files is not None and json is not None:
            raise ValueError("pass files= with data=, not with json=")

        final_url = self._build_url(url, params)
        body: bytes | None
        content_type: str | None
        if files is not None:
            body, content_type = _encode_multipart(
                data if isinstance(data, Mapping) else None, files
            )
        else:
            body, content_type = self._encode_body(json, data)
        request_headers = self._merge_headers(headers, content_type)
        if compress and body is not None and len(body) >= COMPRESS_THRESHOLD:
            # gzip the *request*: a 30 MB JSON payload on a phone uplink is
            # mostly repetition. Skipped for tiny bodies, where the header and
            # the gzip framing cost more than they save.
            body = _gzip_bytes(body)
            request_headers["Content-Encoding"] = "gzip"
        attempts = max(0, self.retries) + 1
        # Never replay a non-idempotent verb implicitly: a retried POST could
        # perform its side effect twice. Callers opt in per request.
        if retry_safe is not None:
            allowed = retry_safe
        elif method.upper() in ("GET", "HEAD", "OPTIONS"):
            allowed = True
        else:
            allowed = False
        if not allowed:
            attempts = 1
        last_error: Exception | None = None
        self._budget_started = time.monotonic()

        for attempt in range(1, attempts + 1):
            started = time.monotonic()
            try:
                response = self._send(
                    method.upper(), final_url, body, request_headers, timeout, stream=stream
                )
            except NetworkError as exc:
                last_error = exc
                if attempt >= attempts:
                    raise
                self._sleep(attempt)
                _log.debug("retrying %s %s (%s)", method, redact_url(final_url), exc)
                continue

            elapsed = time.monotonic() - started
            response = Response(
                status=response.status,
                headers=response.headers,
                content=response.content,
                url=response.url,
                elapsed=elapsed,
                encoding=response.encoding,
                stream=response.stream,
                _reader=response._reader,
                _closer=response._closer,
            )
            if response.status in _RETRY_STATUSES and attempt < attempts:
                self._sleep(attempt)
                _log.debug(
                    "retrying %s %s after HTTP %s",
                    method,
                    redact_url(final_url),
                    response.status,
                )
                continue
            _log.debug(
                "%s %s -> %s in %.0f ms",
                method,
                redact_url(final_url),
                response.status,
                elapsed * 1000,
            )
            return response

        raise NetworkError(str(last_error) if last_error else "Request failed")

    def _send(
        self,
        method: str,
        url: str,
        body: bytes | None,
        headers: dict[str, str],
        timeout: float | None,
        *,
        stream: bool = False,
    ) -> Response:
        """One transport attempt, on a pooled keep-alive connection.

        ``timeout`` is a **deadline for the whole attempt**, not for each read:
        a server that dribbles one byte a second used to keep a request alive
        far past the timeout the caller asked for. It is enforced on the
        socket and, for the body, by checking the elapsed time while reading.
        """
        if self.timeout_budget is not None:
            remaining_budget = self.timeout_budget - (time.monotonic() - self._budget_started)
            if remaining_budget <= 0:
                raise NetworkError(
                    f"Request to {url} ran past the {self.timeout_budget:g}s budget "
                    f"({self.retries} retr{'y' if self.retries == 1 else 'ies'} included)",
                    hint=(
                        "Raise HttpClient(timeout_budget=...) or lower `retries`; "
                        "the budget covers retries and backoff, `timeout` covers one attempt."
                    ),
                )
            effective = remaining_budget if timeout is None else min(timeout, remaining_budget)
        else:
            effective = timeout if timeout is not None else self.timeout
        deadline = time.monotonic() + effective

        parsed = urllib.parse.urlsplit(url)
        scheme = parsed.scheme
        host = parsed.hostname or ""
        port = parsed.port
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        pool_key = (scheme, host, port)
        connection = self._pool.acquire(scheme, host, port, effective)
        request_headers = dict(headers)
        request_headers.setdefault("Host", parsed.netloc)
        request_headers.setdefault("Accept-Encoding", ACCEPT_ENCODING)
        try:
            connection.request(method, target, body=body, headers=request_headers)
            raw = connection.getresponse()
            status = raw.status
            response_headers = {key: value for key, value in raw.getheaders()}
            # A redirect we are about to follow: its body is not part of the
            # answer, and an unframed one (``HTTP/1.1`` without
            # ``Content-Length``) would block the read until the server closes.
            # Dropping the socket is what lets the hop happen at all.
            following = (
                status in _REDIRECT_STATUSES
                and bool(_header_value(response_headers, "location"))
                and self.max_redirects > 0
            )
            if following:
                payload = b""
                # Close the response before the socket: the file object holds
                # its own reference, and a socket closed while the file is open
                # leaves the server waiting on a connection we think is gone.
                raw.close()
                self._pool.discard(connection)
            elif stream:
                # Leave the body on the socket; iter_content() reads it and
                # hands the connection back. Nothing may return early here.
                payload = b""
                reader = raw.read
                closer = functools.partial(self._release_stream, pool_key, connection, raw)
            else:
                payload = raw.read()
                if time.monotonic() > deadline:
                    raise TimeoutError(f"body not received within {effective:g}s")
                if raw.will_close:
                    self._pool.discard(connection)
                else:
                    self._pool.release(*pool_key, connection)
            final_url = url
        except TimeoutError as exc:
            self._pool.discard(connection)
            raise NetworkError(
                f"Request to {url} timed out after {effective:g}s",
                hint=(
                    "Raise HttpClient(timeout=...) for slow servers; "
                    "the timeout covers the whole request."
                ),
            ) from exc
        except http.client.IncompleteRead as exc:
            # The socket worked and the body stopped early: reporting "could
            # not reach" there was misleading, and leaking IncompleteRead made
            # the failure impossible for an app to handle.
            self._pool.discard(connection)
            raise NetworkError(f"Could not read {url}: {exc}") from exc
        except (http.client.HTTPException, OSError) as exc:
            self._pool.discard(connection)
            raise NetworkError(
                f"Could not reach {url}: {exc}",
                hint="Check connectivity and the INTERNET permission in your project config.",
            ) from exc

        redirects = 0
        while (
            status in _REDIRECT_STATUSES
            and (location := _header_value(response_headers, "location"))
            and redirects < self.max_redirects
        ):
            final_url = urllib.parse.urljoin(final_url, location)
            self._check_redirect(final_url, url)
            redirects += 1
            if status in _SEE_OTHER_STATUSES:
                # A browser turns a 301/302/303 into a GET and drops the body;
                # replaying a POST to the new location would post twice.
                method, body = "GET", None
                request_headers.pop("Content-Type", None)
            response_headers, status, payload = self._follow(
                method,
                final_url,
                body,
                request_headers,
                deadline,
                effective,
                hop=redirects,
                max_redirects=self.max_redirects,
            )

        lowered = {key.lower(): value for key, value in response_headers.items()}
        if stream and not following:
            # A compressed stream would have to be inflated chunk by chunk to be
            # useful, and a truncated one is not detectable here; ask for the
            # plain body instead and hand back what the socket delivered.
            return Response(
                status=status,
                headers=lowered,
                content=b"",
                url=final_url,
                encoding=_charset_from_headers(lowered) or "utf-8",
                stream=True,
                _reader=reader,
                _closer=closer,
            )
        encoding = _header_value(response_headers, "content-encoding")
        if encoding:
            payload = _decompress(payload, encoding)
            # The bytes are no longer in that encoding: leaving the header in
            # place would make a caller that re-serves the body wrong, and
            # ``Content-Length`` no longer describes what we hold.
            lowered.pop("content-encoding", None)
            lowered.pop("content-length", None)
        charset = _charset_from_headers(lowered) or "utf-8"
        return Response(
            status=status, headers=lowered, content=payload, url=final_url, encoding=charset
        )

    def _follow(
        self,
        method: str,
        url: str,
        body: bytes | None,
        headers: Mapping[str, str],
        deadline: float,
        effective: float,
        hop: int = 0,
        max_redirects: int = 0,
    ) -> tuple[dict[str, str], int, bytes]:
        """Send one redirect hop, keeping the method and body for 307/308."""
        parsed = urllib.parse.urlsplit(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise NetworkError(f"Request to {url} timed out after {effective:g}s")
        connection = self._pool.acquire(
            parsed.scheme, parsed.hostname or "", parsed.port, remaining
        )
        hop_headers = dict(headers)
        hop_headers["Host"] = parsed.netloc
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"
        # No ``Connection`` header: a 302 whose body is omitted (so the socket
        # stays usable) and one that closes the socket are both legal, and the
        # server decides. ``will_close`` below records which one happened.
        hop_headers.pop("Connection", None)
        try:
            connection.request(method, target, body=body, headers=hop_headers)
            raw = connection.getresponse()
            status = raw.status
            response_headers = {key: value for key, value in raw.getheaders()}
            following = (
                status in _REDIRECT_STATUSES
                and bool(_header_value(response_headers, "location"))
                and hop < max_redirects
            )
            if following:
                payload = b""
                raw.close()
                self._pool.discard(connection)
                return response_headers, status, payload
            payload = raw.read()
        except (http.client.HTTPException, OSError, TimeoutError) as exc:
            self._pool.discard(connection)
            raise NetworkError(f"Could not follow redirect to {url}: {exc}") from exc
        if raw.will_close:
            self._pool.discard(connection)
        else:
            self._pool.release(parsed.scheme, parsed.hostname or "", parsed.port, connection)
        return response_headers, status, payload

    def _release_stream(
        self,
        pool_key: tuple[str, str, int | None],
        connection: http.client.HTTPConnection,
        raw: http.client.HTTPResponse,
    ) -> None:
        """Close a streamed response and return or drop its connection."""
        try:
            raw.close()
        finally:
            self._pool.release(*pool_key, connection)

    def _check_redirect(self, target: str, source: str) -> None:
        """Re-check the security policy on every hop and drop credentials cross-origin.

        Ported from the ``urllib`` redirect handler: a server (or whoever
        controls it) must not be able to bounce a request to a blocked host,
        downgrade it to plain HTTP, or carry its credentials to another origin.
        """
        scheme = urllib.parse.urlsplit(target).scheme
        if scheme not in ("http", "https"):
            raise NetworkError(f"Redirect to unsupported URL scheme blocked: {target!r}")
        try:
            self.security.validate(target)
        except NetworkError as exc:
            raise NetworkError(
                f"Redirect from {source} to {target} blocked: {exc}",
                hint="Add the target host to HttpSecurityPolicy.allowed_hosts if it is trusted.",
            ) from exc

    @staticmethod
    def _to_response(url: str, status: int, headers: Mapping[str, str], content: bytes) -> Response:
        """Build a Response, honouring the charset from ``Content-Type``."""
        normalized = {key.lower(): value for key, value in headers.items()}
        encoding = _charset_from_headers(normalized) or "utf-8"
        return Response(
            status=status, headers=normalized, content=content, url=url, encoding=encoding
        )

    def close(self) -> None:
        """Close idle sockets and stop the async workers."""
        self._pool.close()
        self._workers.shutdown()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- helpers -----------------------------------------------------------
    def _build_url(self, url: str, params: Params | None) -> str:
        """Join the base URL and append the query string."""
        full = url
        if self.base_url and not urllib.parse.urlparse(url).scheme:
            full = f"{self.base_url.rstrip('/')}/{url.lstrip('/')}"
        scheme = urllib.parse.urlparse(full).scheme
        if scheme not in ("http", "https"):
            raise NetworkError(
                f"Unsupported URL scheme in {full!r}",
                hint="Only http:// and https:// URLs are allowed.",
            )
        if params:
            filtered = {k: str(v) for k, v in params.items() if v is not None}
            if filtered:
                # A fragment is client-side only. Query parameters must be
                # inserted before ``#fragment`` or servers never receive them.
                parsed = urllib.parse.urlsplit(full)
                query = parsed.query
                encoded = urllib.parse.urlencode(filtered)
                query = f"{query}&{encoded}" if query else encoded
                full = urllib.parse.urlunsplit(
                    (parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment)
                )
        self.security.validate(full)
        return full

    @staticmethod
    def _encode_body(
        json: Any, data: bytes | str | Mapping[str, Any] | None
    ) -> tuple[bytes | None, str | None]:
        """Serialise the request body and infer its content type."""
        if json is not None:
            return jsonlib.dumps(json).encode("utf-8"), "application/json"
        if data is None:
            return None, None
        if isinstance(data, bytes):
            return data, None
        if isinstance(data, str):
            return data.encode("utf-8"), "text/plain; charset=utf-8"
        return (
            urllib.parse.urlencode(dict(data)).encode("utf-8"),
            "application/x-www-form-urlencoded",
        )

    def _merge_headers(
        self, headers: Mapping[str, str] | None, content_type: str | None
    ) -> dict[str, str]:
        """Combine defaults, per-request headers and the inferred content type."""
        merged = {"User-Agent": self.user_agent, "Accept": "*/*"}
        merged.update(self.headers)
        if content_type:
            merged["Content-Type"] = content_type
        if headers:
            merged.update(headers)
        return merged

    def _sleep(self, attempt: int) -> None:
        """Exponential backoff between retries."""
        if self.backoff > 0:
            time.sleep(self.backoff * (2 ** (attempt - 1)))


def _decode_cached_body(raw: Any) -> bytes:
    """Accept base64 (current) and the legacy JSON-array-of-bytes format."""
    import base64

    if raw is None:
        return b""
    if isinstance(raw, bytes):
        return raw
    if isinstance(raw, str):
        try:
            return base64.b64decode(raw)
        except (ValueError, TypeError):
            return raw.encode("utf-8")
    if isinstance(raw, list):
        return bytes(raw)
    return bytes(raw)


def _entry_to_response(entry: dict[str, Any], url: str, *, from_cache: bool = True) -> Response:
    """Rebuild a :class:`Response` from a cached entry, marking it as cached.

    The charset is read from the entry's ``charset`` field and falls back to
    the stored ``Content-Type`` header. It used to fall back to UTF-8 (while
    ``encoding`` held the *payload* format, ``"base64"``), so a cached
    ``iso-8859-1`` body decoded as ``caf\ufffd`` while the freshly fetched one
    read ``café``.
    """
    content = _decode_cached_body(entry.get("content", b""))
    headers = dict(entry.get("headers", {}))
    encoding = str(entry.get("charset") or "") or _charset_from_headers(headers)
    if not encoding:
        # Entry written by an older version: ``encoding`` was the payload
        # format, never the HTTP charset.
        legacy = entry.get("encoding", "")
        encoding = legacy if legacy and legacy != "base64" else "utf-8"
    return Response(
        status=int(entry.get("status", 0)),
        headers=headers,
        content=content,
        url=url,
        encoding=encoding,
        from_cache=from_cache,
    )


__all__ = [
    "HttpClient",
    "HttpSecurityPolicy",
    "Response",
    "HttpFuture",
    "DEFAULT_TIMEOUT",
    "redact_url",
]
