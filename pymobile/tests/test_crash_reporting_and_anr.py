"""Tests for Sentry-compatible crash reporting, offline queue, and ANR watchdog."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from pymobile import (
    AnrReport,
    AnrWatchdog,
    App,
    CrashReporter,
    Label,
    Screen,
    SentryDsn,
    StubBridge,
)


class _SampleScreen(Screen):
    def build(self) -> Label:
        return Label("telemetry")


def test_sentry_dsn_parses_store_url_and_auth_header() -> None:
    dsn = SentryDsn.parse("https://publickey123@o450.ingest.sentry.io/98765")
    assert dsn.public_key == "publickey123"
    assert dsn.project_id == "98765"
    assert dsn.store_url == "https://o450.ingest.sentry.io/api/98765/store/"
    header = dsn.auth_header(timestamp=1700000000)
    assert "sentry_key=publickey123" in header
    assert "sentry_timestamp=1700000000" in header

    with pytest.raises(ValueError, match="scheme"):
        SentryDsn.parse("ftp://key@host/1")


def test_crash_reporter_builds_sentry_payload_with_breadcrumbs_and_stacktrace(
    tmp_path: Path,
) -> None:
    captured: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def _transport(url: str, headers: dict[str, str], body: bytes) -> int:
        captured.append((url, headers, json.loads(body.decode("utf-8"))))
        return 200

    reporter = CrashReporter(
        "https://abc@sentry.example.com/42",
        release="com.example.app@1.2.3",
        environment="staging",
        queue_dir=tmp_path / "queue",
        transport=_transport,
    )
    reporter.set_tag("abi", "arm64-v8a")
    reporter.add_breadcrumb("Opened checkout screen", category="navigation")

    try:
        raise RuntimeError("boom during payment")
    except RuntimeError as exc:
        event = reporter.capture_exception(exc, extra={"order_id": 77})

    assert len(captured) == 1
    url, headers, payload = captured[0]
    assert url == "https://sentry.example.com/api/42/store/"
    assert "X-Sentry-Auth" in headers
    assert payload["event_id"] == event.event_id
    assert payload["release"] == "com.example.app@1.2.3"
    assert payload["tags"]["abi"] == "arm64-v8a"
    assert payload["breadcrumbs"]["values"][0]["message"] == "Opened checkout screen"
    exc_entry = payload["exception"]["values"][0]
    assert exc_entry["type"] == "RuntimeError"
    assert exc_entry["value"] == "boom during payment"
    assert len(exc_entry["stacktrace"]["frames"]) >= 1


def test_crash_reporter_queues_offline_events_and_flushes_when_network_recovers(
    tmp_path: Path,
) -> None:
    online = False
    delivered: list[str] = []

    def _flaky_transport(url: str, headers: dict[str, str], body: bytes) -> int:
        if not online:
            return 503
        data = json.loads(body.decode("utf-8"))
        delivered.append(data["event_id"])
        return 200

    queue_dir = tmp_path / "crash_queue"
    reporter = CrashReporter(
        "https://abc@sentry.example.com/42",
        queue_dir=queue_dir,
        transport=_flaky_transport,
    )
    ev = reporter.capture_message("offline error", level="error")
    assert reporter.pending_count() == 1
    assert delivered == []

    online = True
    flushed = reporter.flush()
    assert flushed == 1
    assert reporter.pending_count() == 0
    assert delivered == [ev.event_id]


def test_anr_watchdog_detects_blocked_ui_thread_and_reports_to_sentry(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []

    def _transport(url: str, headers: dict[str, str], body: bytes) -> int:
        sent.append(json.loads(body.decode("utf-8")))
        return 200

    reporter = CrashReporter(
        "https://abc@sentry.example.com/42",
        queue_dir=tmp_path / "q",
        transport=_transport,
    )

    ui_blocked = threading.Event()
    ui_blocked.set()
    reports: list[AnrReport] = []

    def _ping_ui(ack: Any) -> None:
        if not ui_blocked.is_set():
            ack()

    watchdog = AnrWatchdog(
        _ping_ui,
        threshold_s=0.06,
        poll_interval_s=0.02,
        reporter=reporter,
        on_anr=reports.append,
    )
    watchdog.start()
    try:
        deadline = time.monotonic() + 2.0
        while not sent and time.monotonic() < deadline:
            time.sleep(0.02)
    finally:
        ui_blocked.clear()
        watchdog.stop()

    assert len(reports) >= 1
    assert len(sent) >= 1
    assert sent[0]["tags"]["anr"] == "true"
    assert sent[0]["exception"]["values"][0]["type"] == "ApplicationNotResponding"
    assert len(sent[0]["threads"]["values"]) >= 1


def test_app_handles_native_anr_and_crash_events_via_crash_reporter(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []

    def _transport(url: str, headers: dict[str, str], body: bytes) -> int:
        sent.append(json.loads(body.decode("utf-8")))
        return 200

    bridge = StubBridge(verbose=False)
    app = App("TelemetryApp", bridge=bridge, storage_path=str(tmp_path / "store.json"))
    app.enable_crash_reporting(
        "https://abc@sentry.example.com/42",
        enable_anr_watchdog=False,
        install_excepthook=False,
        transport=_transport,
    )
    app.run(_SampleScreen())

    app.handle_ui_event(
        "__telemetry__",
        "anr",
        json.dumps({"duration_ms": 5400, "source": "android-looper"}),
    )
    app.handle_ui_event(
        "__telemetry__",
        "native_crash",
        json.dumps({"thread": "RenderThread", "type": "NullPointerException", "message": "oops"}),
    )
    app.stop()

    assert len(sent) == 2
    assert sent[0]["tags"]["anr_source"] == "android-looper"
    assert sent[1]["level"] == "fatal"
    assert "NullPointerException: oops" in sent[1]["message"]["formatted"]
