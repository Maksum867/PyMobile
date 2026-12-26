"""Security policy, URL redaction and the redirect handler of the HTTP client."""

from __future__ import annotations

import hashlib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar

from ...errors import NetworkError
from ...log import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only; `ssl` is imported lazily
    pass

_log = get_logger("http")


@dataclass(frozen=True, slots=True)
class HttpSecurityPolicy:
    """Optional production constraints for outbound HTTP requests.

    Defaults preserve the framework's existing local-development behaviour.
    Set ``require_https=True`` in production; optionally restrict requests to
    an allow-list of hostnames.

    The policy is enforced on the initial URL **and on every redirect hop**,
    so a server (or an attacker controlling one) cannot bounce a request to a
    blocked host or downgrade it to plain HTTP.
    """

    require_https: bool = False
    allowed_hosts: frozenset[str] | None = None
    #: Extra header names (lower-case, e.g. ``"x-auth-token"``) treated as
    #: credentials: dropped on a cross-origin redirect and mixed into the
    #: cache key. The defaults (Authorization, Cookie, Proxy-Authorization,
    #: X-API-Key) are always included.
    credential_headers: frozenset[str] = frozenset()
    #: Hosts that may keep their credentials across a redirect *to another
    #: origin*. Empty by default: forwarding a key to a host the client did
    #: not address itself has to be an explicit, written-down decision.
    forward_credentials_hosts: frozenset[str] = frozenset()

    #: Ports used when a URL does not state one, by scheme.
    _DEFAULT_PORTS: ClassVar[Mapping[str, int]] = MappingProxyType({"http": 80, "https": 443})

    def __post_init__(self) -> None:
        # Hosts are compared case-insensitively; accept any iterable, so
        # allowed_hosts=["API.example.com"] works as written.
        if self.allowed_hosts is not None:
            if isinstance(self.allowed_hosts, str):
                raise TypeError("allowed_hosts must be a collection of host names, not a str")
            hosts = frozenset(h.strip().casefold() for h in self.allowed_hosts if h.strip())
            empty = not hosts
            object.__setattr__(self, "allowed_hosts", hosts)
            if empty:
                raise ValueError(
                    "allowed_hosts must not be empty; pass host names such as "
                    "['api.example.com'] or leave it as None to allow every host"
                )
        object.__setattr__(
            self,
            "credential_headers",
            _normalise_header_names(self.credential_headers),
        )
        object.__setattr__(
            self,
            "forward_credentials_hosts",
            frozenset(
                host.strip().casefold() for host in self.forward_credentials_hosts if host.strip()
            ),
        )

    @property
    def credential_header_names(self) -> frozenset[str]:
        """Every header name that must not cross an origin boundary."""
        return _DEFAULT_CREDENTIAL_HEADERS | self.credential_headers

    def validate(self, url: str) -> None:
        """Raise when ``url`` breaks the policy: scheme, host and redirect rules."""
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").casefold()
        if self.require_https and parsed.scheme != "https":
            raise NetworkError("Insecure HTTP is blocked by the security policy")
        if self.allowed_hosts is None:
            return
        if host in self.allowed_hosts:
            return
        # An entry may name a port ("api.example.com:8443"). The port used to be
        # compared as part of the string against a hostname that never carries
        # one, so such an entry blocked the very host it allowed.
        port = parsed.port
        if port is None:
            port = self._DEFAULT_PORTS.get(parsed.scheme, 0)
        candidates = {f"{host}:{port}", f"[{host}]:{port}"}
        if candidates & self.allowed_hosts:
            return
        raise NetworkError(
            f"Host {host!r} is blocked by the security policy",
            hint=(
                "allowed_hosts accepts a bare host or host:port; currently allowed: "
                + ", ".join(sorted(self.allowed_hosts))
            ),
        )


#: Request headers that carry credentials and must not follow a redirect to
#: another origin (urllib forwards every header by default). ``x-api-key``
#: belongs here: the cache already treated it as a credential when separating
#: entries, but the redirect handler *forwarded* it, so a key handed to one
#: host could be sent to another one the first host redirected to.


_DEFAULT_CREDENTIAL_HEADERS: frozenset[str] = frozenset(
    {"authorization", "cookie", "proxy-authorization", "x-api-key"}
)


#: Request bodies at least this large are worth compressing when asked to.


SECRET_QUERY_PARAMS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "auth",
        "code",
        "id_token",
        "key",
        "password",
        "refresh_token",
        "secret",
        "session",
        "sig",
        "signature",
        "token",
    }
)


def redact_url(url: str) -> str:
    """``url`` with credential-looking query values replaced by ``***``.

    Kept as a small function of its own so a caller can log the same
    redaction, and so the behaviour is obvious in a test.
    """
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:  # pragma: no cover - impossible for a str we built
        return url
    if not parts.query:
        return url
    pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    if not any(name.casefold() in SECRET_QUERY_PARAMS for name, _ in pairs):
        return url
    masked = [
        (name, "***" if name.casefold() in SECRET_QUERY_PARAMS else value) for name, value in pairs
    ]
    # ``safe="*"`` keeps the mask readable in the log instead of %2A%2A%2A.
    query = urllib.parse.urlencode(masked, safe="*")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))


def _normalise_header_names(names: frozenset[str] | tuple[str, ...] | list[str]) -> frozenset[str]:
    """Lower-case header names, rejecting a bare string ("x-api-key" is iterable)."""
    if isinstance(names, str):
        raise TypeError("credential_headers must be a collection of header names, not a str")
    return frozenset(str(name).strip().casefold() for name in names if str(name).strip())


#: Encodings the client understands, in the order it advertises them. A server
#: that honours ``Accept-Encoding`` gets a smaller body on the wire; one that
#: compresses without being asked is still decoded (see :func:`_decompress`).


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    return (parsed.scheme, (parsed.hostname or "").casefold(), parsed.port)


class _PolicyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-check the security policy on every hop and drop credentials cross-origin."""

    def __init__(self, policy: HttpSecurityPolicy) -> None:
        super().__init__()
        self._policy = policy

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Follow a redirect only when the policy allows the destination."""
        scheme = urllib.parse.urlsplit(newurl).scheme
        if scheme not in ("http", "https"):
            raise NetworkError(f"Redirect to unsupported URL scheme blocked: {newurl!r}")
        try:
            self._policy.validate(newurl)
        except NetworkError as exc:
            raise NetworkError(
                f"Redirect from {req.full_url} to {newurl} blocked: {exc}",
                hint="Add the target host to HttpSecurityPolicy.allowed_hosts if it is trusted.",
            ) from exc
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is None or _origin(newurl) == _origin(req.full_url):
            return new
        host = (urllib.parse.urlsplit(newurl).hostname or "").casefold()
        if host in self._policy.forward_credentials_hosts:
            # Explicitly trusted: the request may keep its credentials even
            # though the origin changed. Written down on purpose.
            _log.debug("forwarding credentials to allow-listed host %s", host)
            return new
        names = self._policy.credential_header_names
        dropped: list[str] = []
        for store in (new.headers, new.unredirected_hdrs):
            for name in list(store):
                if name.casefold() in names:
                    del store[name]
                    dropped.append(name)
        if dropped:
            _log.debug(
                "dropped credential headers %s on a cross-origin redirect to %s",
                ", ".join(sorted(dropped)),
                host,
            )
        return new


def _credential_variant(headers: Mapping[str, str], extra: frozenset[str] = frozenset()) -> str:
    """Fingerprint of the credentials a request carries ('' when it has none).

    ``extra`` are the policy's additional credential header names, so the
    cache splits (and the redirect handler strips) exactly the same set.
    """
    names = _DEFAULT_CREDENTIAL_HEADERS | extra
    parts = sorted(
        f"{key.lower()}:{value}" for key, value in headers.items() if key.lower() in names
    )
    if not parts:
        return ""
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:32]
