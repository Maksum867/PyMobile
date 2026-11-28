"""Sentry-compatible crash reporting, offline crash queue, and ANR watchdog."""

from __future__ import annotations

import json
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..log import get_logger

__all__ = [
    "AnrReport",
    "AnrWatchdog",
    "Breadcrumb",
    "CrashEvent",
    "CrashReporter",
    "SentryDsn",
]

_log = get_logger("telemetry")

TransportFn = Callable[[str, dict[str, str], bytes], int]


@dataclass(frozen=True, slots=True)
class SentryDsn:
    """Parsed Sentry Data Source Name (DSN)."""

    raw: str
    scheme: str
    public_key: str
    host: str
    project_id: str
    path_prefix: str = ""

    @classmethod
    def parse(cls, dsn: str) -> SentryDsn:
        text = dsn.strip()
        if not text:
            raise ValueError("Sentry DSN must not be empty")
        parts = urlsplit(text)
        if parts.scheme not in ("http", "https"):
            raise ValueError(f"Sentry DSN scheme must be http or https, got {parts.scheme!r}")
        if not parts.username:
            raise ValueError("Sentry DSN is missing public key")
        if not parts.hostname:
            raise ValueError("Sentry DSN is missing host")
        segments = [seg for seg in parts.path.split("/") if seg]
        if not segments:
            raise ValueError("Sentry DSN is missing project id")
        project_id = segments[-1]
        prefix = "/" + "/".join(segments[:-1]) if len(segments) > 1 else ""
        host = f"{parts.hostname}:{parts.port}" if parts.port else parts.hostname
        return cls(
            raw=text,
            scheme=parts.scheme,
            public_key=parts.username,
            host=host,
            project_id=project_id,
            path_prefix=prefix,
        )

    @property
    def store_url(self) -> str:
        """Sentry ``/api/<project_id>/store/`` ingestion URL."""
        return f"{self.scheme}://{self.host}{self.path_prefix}/api/{self.project_id}/store/"

    def auth_header(self, *, timestamp: float | None = None) -> str:
        """Build the ``X-Sentry-Auth`` header value."""
        ts = int(timestamp if timestamp is not None else time.time())
        return (
            f"Sentry sentry_version=7, sentry_client=pymobile/0.15, "
            f"sentry_timestamp={ts}, sentry_key={self.public_key}"
        )


@dataclass(frozen=True, slots=True)
class Breadcrumb:
    """Contextual event leading up to a crash or ANR."""

    message: str
    category: str = "app"
    level: str = "info"
    data: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "category": self.category,
            "level": self.level,
            "message": self.message,
            "data": dict(self.data),
        }


@dataclass(frozen=True, slots=True)
class AnrReport:
    """Application Not Responding (UI thread stall) snapshot."""

    duration_ms: int
    main_thread_stack: list[dict[str, Any]]
    all_threads: list[dict[str, Any]]
    timestamp: float = field(default_factory=time.time)
    source: str = "python"


@dataclass(slots=True)
class CrashEvent:
    """Structured Sentry-compatible error/ANR event."""

    event_id: str
    timestamp: str
    platform: str
    level: str
    message: str
    exception_type: str = ""
    frames: list[dict[str, Any]] = field(default_factory=list)
    threads: list[dict[str, Any]] = field(default_factory=list)
    breadcrumbs: list[dict[str, Any]] = field(default_factory=list)
    release: str = ""
    environment: str = "production"
    tags: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    handled: bool = True

    def to_sentry_payload(self) -> dict[str, Any]:
        """Serialize to Sentry's Store Event JSON schema."""
        payload: dict[str, Any] = {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "platform": self.platform,
            "level": self.level,
            "environment": self.environment,
            "logger": "pymobile",
            "message": {"formatted": self.message},
            "tags": dict(self.tags),
            "extra": dict(self.extra),
        }
        if self.release:
            payload["release"] = self.release
        if self.breadcrumbs:
            payload["breadcrumbs"] = {"values": list(self.breadcrumbs)}
        if self.exception_type:
            payload["exception"] = {
                "values": [
                    {
                        "type": self.exception_type,
                        "value": self.message,
                        "mechanism": {"type": "generic", "handled": self.handled},
                        "stacktrace": {"frames": list(self.frames)},
                    }
                ]
            }
        if self.threads:
            payload["threads"] = {"values": list(self.threads)}
        return payload


def _default_transport(url: str, headers: dict[str, str], body: bytes) -> int:
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=5.0) as resp:
        return int(getattr(resp, "status", 200))


def _iso_utc(ts: float | None = None) -> str:
    dt = datetime.fromtimestamp(ts if ts is not None else time.time(), tz=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _extract_tb_frames(tb: Any) -> list[dict[str, Any]]:
    if tb is None:
        return []
    frames: list[dict[str, Any]] = []
    for summary in traceback.extract_tb(tb):
        frames.append(
            {
                "filename": summary.filename,
                "function": summary.name,
                "lineno": summary.lineno,
                "context_line": summary.line or "",
            }
        )
    return frames


def _capture_thread_dumps(crashed_tid: int | None = None) -> list[dict[str, Any]]:
    frames_by_id = sys._current_frames()
    names = {t.ident: t.name for t in threading.enumerate() if t.ident is not None}
    threads: list[dict[str, Any]] = []
    for tid, frame in frames_by_id.items():
        stack_frames = [
            {
                "filename": s.filename,
                "function": s.name,
                "lineno": s.lineno,
                "context_line": s.line or "",
            }
            for s in traceback.extract_stack(frame)
        ]
        threads.append(
            {
                "id": tid,
                "name": names.get(tid, f"Thread-{tid}"),
                "crashed": tid == crashed_tid,
                "current": tid == threading.get_ident(),
                "stacktrace": {"frames": stack_frames},
            }
        )
    return threads


class CrashReporter:
    """Sentry-compatible crash and ANR reporter with disk-backed offline queue."""

    def __init__(
        self,
        dsn: str | None = None,
        *,
        release: str = "",
        environment: str = "production",
        platform_name: str = "python",
        queue_dir: str | Path | None = None,
        max_breadcrumbs: int = 100,
        transport: TransportFn | None = None,
        default_tags: dict[str, str] | None = None,
    ) -> None:
        self.dsn: SentryDsn | None = SentryDsn.parse(dsn) if dsn else None
        self.release = release
        self.environment = environment
        self.platform_name = platform_name
        self.queue_dir = Path(queue_dir) if queue_dir else None
        self._breadcrumbs: deque[Breadcrumb] = deque(maxlen=max(1, int(max_breadcrumbs)))
        self._transport: TransportFn = transport or _default_transport
        self._tags: dict[str, str] = dict(default_tags or {})
        self._lock = threading.Lock()
        self._sent_events: list[dict[str, Any]] = []
        self._prev_excepthook: Any = None
        self._prev_thread_excepthook: Any = None
        self._hooks_installed = False

    def configure(
        self,
        dsn: str | None,
        *,
        release: str | None = None,
        environment: str | None = None,
        queue_dir: str | Path | None = None,
        transport: TransportFn | None = None,
    ) -> None:
        """Update DSN and metadata at runtime."""
        self.dsn = SentryDsn.parse(dsn) if dsn else None
        if release is not None:
            self.release = release
        if environment is not None:
            self.environment = environment
        if queue_dir is not None:
            self.queue_dir = Path(queue_dir)
        if transport is not None:
            self._transport = transport

    def set_tag(self, key: str, value: str) -> None:
        """Attach a default tag to all subsequent events."""
        self._tags[str(key)] = str(value)

    def add_breadcrumb(
        self,
        message: str,
        *,
        category: str = "app",
        level: str = "info",
        data: dict[str, Any] | None = None,
    ) -> Breadcrumb:
        """Record a breadcrumb in the bounded ring buffer."""
        crumb = Breadcrumb(
            message=message,
            category=category,
            level=level,
            data=dict(data or {}),
        )
        with self._lock:
            self._breadcrumbs.append(crumb)
        return crumb

    @property
    def breadcrumbs(self) -> list[Breadcrumb]:
        """Snapshot of recorded breadcrumbs."""
        with self._lock:
            return list(self._breadcrumbs)

    @property
    def sent_events(self) -> list[dict[str, Any]]:
        """Events successfully delivered in this session."""
        with self._lock:
            return list(self._sent_events)

    def pending_count(self) -> int:
        """Number of queued offline events waiting on disk."""
        if self.queue_dir is None or not self.queue_dir.is_dir():
            return 0
        return sum(1 for p in self.queue_dir.iterdir() if p.suffix == ".json")

    def capture_exception(
        self,
        exc: BaseException,
        *,
        level: str = "error",
        tags: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
        handled: bool = True,
    ) -> CrashEvent:
        """Build a Sentry event from ``exc`` and send or queue it."""
        merged_tags = {**self._tags, **(tags or {})}
        with self._lock:
            crumbs = [c.to_dict() for c in self._breadcrumbs]
        event = CrashEvent(
            event_id=uuid.uuid4().hex,
            timestamp=_iso_utc(),
            platform=self.platform_name,
            level=level,
            message=str(exc) or type(exc).__name__,
            exception_type=type(exc).__name__,
            frames=_extract_tb_frames(exc.__traceback__),
            threads=_capture_thread_dumps(threading.get_ident()),
            breadcrumbs=crumbs,
            release=self.release,
            environment=self.environment,
            tags=merged_tags,
            extra=dict(extra or {}),
            handled=handled,
        )
        self._dispatch(event.to_sentry_payload())
        return event

    def capture_message(
        self,
        message: str,
        *,
        level: str = "info",
        tags: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> CrashEvent:
        """Capture an informational or diagnostic message."""
        merged_tags = {**self._tags, **(tags or {})}
        with self._lock:
            crumbs = [c.to_dict() for c in self._breadcrumbs]
        event = CrashEvent(
            event_id=uuid.uuid4().hex,
            timestamp=_iso_utc(),
            platform=self.platform_name,
            level=level,
            message=message,
            breadcrumbs=crumbs,
            release=self.release,
            environment=self.environment,
            tags=merged_tags,
            extra=dict(extra or {}),
            handled=True,
        )
        self._dispatch(event.to_sentry_payload())
        return event

    def capture_anr(self, report: AnrReport) -> CrashEvent:
        """Capture an Application Not Responding stall report as a fatal/error Sentry event."""
        with self._lock:
            crumbs = [c.to_dict() for c in self._breadcrumbs]
        event = CrashEvent(
            event_id=uuid.uuid4().hex,
            timestamp=_iso_utc(report.timestamp),
            platform=self.platform_name,
            level="error",
            message=f"ANR: UI thread blocked for {report.duration_ms} ms ({report.source})",
            exception_type="ApplicationNotResponding",
            frames=list(report.main_thread_stack),
            threads=list(report.all_threads),
            breadcrumbs=crumbs,
            release=self.release,
            environment=self.environment,
            tags={**self._tags, "anr": "true", "anr_source": report.source},
            extra={"duration_ms": report.duration_ms},
            handled=False,
        )
        self._dispatch(event.to_sentry_payload())
        return event

    def _dispatch(self, payload: dict[str, Any]) -> bool:
        if self.dsn is None:
            self._enqueue(payload)
            return False
        if self._send_payload(payload):
            return True
        self._enqueue(payload)
        return False

    def _send_payload(self, payload: dict[str, Any]) -> bool:
        if self.dsn is None:
            return False
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "X-Sentry-Auth": self.dsn.auth_header(),
        }
        try:
            status = self._transport(self.dsn.store_url, headers, body)
        except Exception as exc:
            _log.warning("failed to upload Sentry event %s: %s", payload.get("event_id"), exc)
            return False
        if 200 <= int(status) < 300:
            with self._lock:
                self._sent_events.append(payload)
            return True
        _log.warning("Sentry returned HTTP %s for event %s", status, payload.get("event_id"))
        return False

    def _enqueue(self, payload: dict[str, Any]) -> None:
        if self.queue_dir is None:
            return
        try:
            self.queue_dir.mkdir(parents=True, exist_ok=True)
            out = self.queue_dir / f"{payload['event_id']}.json"
            out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            _log.exception("could not persist offline crash event")

    def flush(self) -> int:
        """Retry uploading queued offline events; returns number of events delivered."""
        if self.dsn is None or self.queue_dir is None or not self.queue_dir.is_dir():
            return 0
        delivered = 0
        for path in sorted(self.queue_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if self._send_payload(payload):
                delivered += 1
                path.unlink(missing_ok=True)
        return delivered

    def install_excepthook(self) -> None:
        """Install global ``sys.excepthook`` and ``threading.excepthook``."""
        if self._hooks_installed:
            return
        self._prev_excepthook = sys.excepthook
        self._prev_thread_excepthook = getattr(threading, "excepthook", None)

        def _sys_hook(exc_type: Any, exc_val: BaseException, exc_tb: Any) -> None:
            if not issubclass(exc_type, KeyboardInterrupt):
                self.capture_exception(exc_val, level="fatal", handled=False)
            if self._prev_excepthook is not None:
                self._prev_excepthook(exc_type, exc_val, exc_tb)

        def _thread_hook(args: Any) -> None:
            if args.exc_value is not None and not issubclass(args.exc_type, SystemExit):
                self.capture_exception(
                    args.exc_value,
                    level="error",
                    tags={"thread": getattr(args.thread, "name", "unknown")},
                    handled=False,
                )
            if self._prev_thread_excepthook is not None:
                self._prev_thread_excepthook(args)

        sys.excepthook = _sys_hook
        if hasattr(threading, "excepthook"):
            threading.excepthook = _thread_hook
        self._hooks_installed = True

    def uninstall_excepthook(self) -> None:
        """Restore previous exception hooks."""
        if not self._hooks_installed:
            return
        if self._prev_excepthook is not None:
            sys.excepthook = self._prev_excepthook
        if self._prev_thread_excepthook is not None and hasattr(threading, "excepthook"):
            threading.excepthook = self._prev_thread_excepthook
        self._hooks_installed = False


class AnrWatchdog:
    """Background watchdog detecting when the UI thread stops responding."""

    def __init__(
        self,
        ping_ui: Callable[[Callable[[], None]], None],
        *,
        threshold_s: float = 5.0,
        poll_interval_s: float = 0.5,
        reporter: CrashReporter | None = None,
        on_anr: Callable[[AnrReport], Any] | None = None,
    ) -> None:
        if float(threshold_s) <= 0:
            raise ValueError("threshold_s must be positive")
        if float(poll_interval_s) <= 0:
            raise ValueError("poll_interval_s must be positive")
        self._ping_ui = ping_ui
        self.threshold_s = float(threshold_s)
        self.poll_interval_s = float(poll_interval_s)
        self.reporter = reporter
        self.on_anr = on_anr
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._reports: list[AnrReport] = []

    @property
    def reports(self) -> list[AnrReport]:
        """ANR reports captured while this watchdog was running."""
        return list(self._reports)

    def start(self) -> None:
        """Start the background ANR watchdog thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="PyMobile-ANR-Watchdog", daemon=True)
        self._thread.start()

    def stop(self, timeout_s: float = 1.0) -> None:
        """Stop the ANR watchdog thread."""
        self._stop.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_s)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            ack = threading.Event()
            sent_at = time.monotonic()
            try:
                self._ping_ui(ack.set)
            except Exception:
                return
            if not ack.wait(timeout=self.threshold_s):
                if self._stop.is_set():
                    return
                duration_ms = int((time.monotonic() - sent_at) * 1000)
                threads = _capture_thread_dumps()
                main_stack = threads[0]["stacktrace"]["frames"] if threads else []
                report = AnrReport(
                    duration_ms=duration_ms,
                    main_thread_stack=main_stack,
                    all_threads=threads,
                    source="python-watchdog",
                )
                self._reports.append(report)
                if self.reporter is not None:
                    self.reporter.capture_anr(report)
                if self.on_anr is not None:
                    try:
                        self.on_anr(report)
                    except Exception:
                        _log.exception("on_anr callback failed")
                # Back off until UI responds or watchdog is stopped.
                while not self._stop.is_set() and not ack.wait(timeout=self.poll_interval_s):
                    pass
            self._stop.wait(timeout=self.poll_interval_s)
