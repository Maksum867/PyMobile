"""A tiny cross-platform scheduler.

Both desktop previews and on-device apps get identical behaviour: callbacks
fire on background daemon threads, so the UI thread is never blocked, and the
app does not need to import :mod:`threading` itself. Every scheduled job
returns a :class:`TimerHandle` that cancels it; :class:`App` cancels them all
when it stops.

Example::

    handle = app.set_interval(1000, tick)   # every second
    app.set_timeout(250, splash.dismiss)    # once, after 250 ms
    handle.cancel()                         # stop early
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from ..log import get_logger

__all__ = ["TimerHandle", "Scheduler"]

_log = get_logger("scheduler")


class TimerHandle:
    """A cancellable scheduled job.

    Cancellation is idempotent and thread-safe: the underlying
    :class:`threading.Timer` is swapped on every reschedule of an interval,
    so ``cancel`` always reaches whichever timer is currently armed.
    """

    __slots__ = ("_timer", "_cancelled", "_lock", "_on_cancel")

    def __init__(self, on_cancel: Callable[[TimerHandle], None] | None = None) -> None:
        self._timer: threading.Timer | None = None
        self._cancelled = False
        self._lock = threading.Lock()
        self._on_cancel = on_cancel

    @property
    def cancelled(self) -> bool:
        """Whether :meth:`cancel` has been called."""
        return self._cancelled

    def _set_timer(self, timer: threading.Timer) -> None:
        """Point the handle at the newest armed timer (internal)."""
        with self._lock:
            self._timer = timer

    def _clear_timer(self) -> None:
        """Release the finished timer reference (internal)."""
        with self._lock:
            self._timer = None
            self._on_cancel = None

    def cancel(self) -> None:
        """Stop the job; further callbacks are suppressed."""
        with self._lock:
            self._cancelled = True
            timer = self._timer
            self._timer = None
            on_cancel = self._on_cancel
            self._on_cancel = None
        if timer is not None:
            timer.cancel()
        if on_cancel is not None:
            on_cancel(self)


class Scheduler:
    """Owns the one-shot and repeating timers for an application."""

    def __init__(self) -> None:
        self._handles: set[TimerHandle] = set()
        self._lock = threading.Lock()

    # -- public API --------------------------------------------------------
    def set_timeout(self, delay_ms: int, callback: Callable[[], None]) -> TimerHandle:
        """Run ``callback`` once after ``delay_ms`` milliseconds."""
        if not isinstance(delay_ms, (int, float)) or isinstance(delay_ms, bool):
            raise TypeError(f"delay_ms must be a number, got {type(delay_ms).__name__!r}")
        if delay_ms < 0:
            raise ValueError("delay_ms must be >= 0")
        handle = TimerHandle(on_cancel=self._forget)

        def run() -> None:
            handle._clear_timer()
            self._forget(handle)
            if handle.cancelled:
                return
            self._fire(callback)

        self._track(handle)
        self._arm(handle, delay_ms, run)
        return handle

    def set_interval(
        self,
        interval_ms: int,
        callback: Callable[[], None],
        *,
        drift_correction: bool = True,
    ) -> TimerHandle:
        """Run ``callback`` every ``interval_ms`` milliseconds until cancelled.

        Ticks are scheduled against a fixed timeline — the deadline for tick
        *n* is ``start + n * interval`` — so the time each callback takes does
        not accumulate. Sleeping until the next deadline instead of "interval
        milliseconds from now" is the difference between a clock that is a
        second or two slow after an hour and one that is not.

        Missed deadlines (the device slept, a callback ran long) are skipped
        rather than fired back to back, which keeps a metronome in phase
        instead of stuttering to catch up.

        Pass ``drift_correction=False`` for the old behaviour: a fixed pause
        *between* runs, which is what a poller that must not overlap wants.
        """
        if not isinstance(interval_ms, (int, float)) or isinstance(interval_ms, bool):
            raise TypeError(f"interval_ms must be a number, got {type(interval_ms).__name__!r}")
        if interval_ms <= 0:
            raise ValueError(
                f"interval_ms must be > 0, got {interval_ms}; "
                "use set_timeout(0, ...) for immediate execution, "
                "interval must be at least 1ms to avoid tight loop"
            )
        handle = TimerHandle(on_cancel=self._forget)
        interval = interval_ms / 1000.0

        if not drift_correction:

            def repeat() -> None:
                if handle.cancelled:
                    handle._clear_timer()
                    self._forget(handle)
                    return
                self._fire(callback)
                if handle.cancelled:
                    handle._clear_timer()
                    self._forget(handle)
                    return
                self._arm(handle, interval_ms, repeat)

            self._track(handle)
            self._arm(handle, interval_ms, repeat)
            return handle

        started = time.monotonic()
        tick = 0

        def repeat_corrected() -> None:
            nonlocal tick
            if handle.cancelled:
                handle._clear_timer()
                self._forget(handle)
                return
            self._fire(callback)
            if handle.cancelled:
                handle._clear_timer()
                self._forget(handle)
                return
            tick += 1
            deadline = started + tick * interval
            delay = deadline - time.monotonic()
            if delay < 0:
                # Fell behind: jump forward to the next deadline still ahead
                # of us so the phase is preserved and no burst of catch-up
                # callbacks is fired.
                missed = int(-delay / interval) + 1
                tick += missed
                delay = started + tick * interval - time.monotonic()
            self._arm_seconds(handle, max(0.0, delay), repeat_corrected)

        self._track(handle)
        self._arm(handle, interval_ms, repeat_corrected)
        return handle

    def cancel_all(self) -> None:
        """Cancel every pending timer; called by :meth:`App.stop`."""
        with self._lock:
            handles = list(self._handles)
            self._handles.clear()
        for handle in handles:
            handle.cancel()

    # -- internals ---------------------------------------------------------
    def _arm(self, handle: TimerHandle, delay_ms: int, target: Callable[[], None]) -> None:
        self._arm_seconds(handle, delay_ms / 1000.0, target)

    def _arm_seconds(self, handle: TimerHandle, delay: float, target: Callable[[], None]) -> None:
        timer = threading.Timer(delay, target)
        timer.daemon = True
        handle._set_timer(timer)
        timer.start()
        # A cancel() landing between the callback's cancellation check and
        # this re-arm would otherwise leave a "shadow tick" armed; disarm it
        # so a cancelled interval never fires one extra callback.
        if handle.cancelled:
            timer.cancel()

    def _fire(self, callback: Callable[[], None]) -> None:
        """Invoke ``callback``; an error is logged, never propagated."""
        try:
            callback()
        except Exception:
            _log.exception("error in scheduled callback")

    def _track(self, handle: TimerHandle) -> TimerHandle:
        with self._lock:
            self._handles.add(handle)
        return handle

    def _forget(self, handle: TimerHandle) -> None:
        with self._lock:
            self._handles.discard(handle)
