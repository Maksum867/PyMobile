"""Threads, timers, jobs and the event plumbing."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from ..errors import PyMobileError
from ._app_support import DATA_CHANGED as DATA_CHANGED
from ._app_support import LIFECYCLE_EVENT as LIFECYCLE_EVENT
from ._app_support import WAKE_EVENT as WAKE_EVENT
from ._app_support import (
    _log,
)
from ._app_surface import _AppSurface
from .events import Event, Subscription
from .jobs import JobHandle
from .scheduler import TimerHandle
from .ui.screen import Screen


class _AppJobsMixin(_AppSurface):
    """Threads, timers, jobs and the event plumbing."""

    def _lifecycle(self, phase: str) -> None:
        """Handle ``__lifecycle__``: the window left, saved, or resumed."""
        if phase == "save_state":
            # Pre-API-28 onSaveInstanceState runs before onStop: persist
            # tracked widget values without stopping input or duplicating
            # Screen.on_stop().
            self._persist_widget_state()
            return
        if phase in ("stop", "destroy"):
            if self._window_stopped:
                # Duplicate stop (e.g. onStop followed by onDestroy): refresh
                # widget snapshot silently without firing on_stop() twice.
                self._persist_widget_state()
                return
            _log.info("window stopped; saving state (Python keeps running)")
            self.save_state()
            self._window_stopped = True
            return
        if phase == "resume":
            was_stopped = self._window_stopped
            _log.info("window resumed on the live interpreter")
            self._window_stopped = False
            self._apply_saved_state()
            if was_stopped:
                for screen in self.navigator.stack:
                    try:
                        screen.on_start()
                    except Exception:
                        _log.exception("Screen.on_start failed for %r", screen)
            # A visible window needs a frame: the tree may have been patched
            # while nothing was drawn, or a recreated Activity needs its first
            # frame painted.
            current = self.navigator.current
            if current is not None:
                try:
                    current.refresh()
                except Exception:
                    _log.exception("could not redraw after resume")

    def _event_loop(self) -> None:
        """Dispatch UI events until the platform asks us to stop.

        Widgets are looked up by id in the current screen, so a callback always
        acts on the widget the user actually touched.
        """
        next_event = self.bridge.next_event  # type: ignore[attr-defined]
        _log.info("entering the UI event loop")
        self._loop_thread = threading.get_ident()
        try:
            while self._running:
                event = next_event(-1)
                if event is None:
                    break
                widget_id, kind, value = event
                try:
                    if kind == WAKE_EVENT:
                        self._run_ui_calls()
                    elif kind == LIFECYCLE_EVENT:
                        self._lifecycle(value)
                    else:
                        self.handle_ui_event(widget_id, kind, value)
                except Exception:
                    _log.exception("error handling %s on %s", kind, widget_id)
        finally:
            self._loop_thread = None
            # The loop ends when the platform tears the activity down (or a
            # preview window closes). The app then *is* over: leaving
            # ``running`` True kept App.current() pointing at a dead app whose
            # screens were never unmounted and whose subscriptions never
            # released. Desktop bridges without next_event() never reach this
            # method, so previews are unaffected.
            if self._running:
                _log.info("event loop finished; shutting the application down")
                try:
                    self.stop()
                except Exception:
                    _log.exception("cleanup after the event loop failed")
        _log.info("event loop finished")

    # -- running code on the UI thread ------------------------------------

    def _call_on_ui(self, function: Callable[[], None]) -> None:
        """Run ``function`` where the UI state lives, from any thread.

        * device: on the event-loop thread — a background thread wakes the loop
          through the bridge and the call runs between two UI events;
        * Tk preview: on the Tk thread (``bridge.call_soon``);
        * anywhere else (tests, the browser preview, whose HTTP handlers run on
          several threads): right here, under the UI lock that event handlers
          and rendering also hold, so it never interleaves with them.
        """
        if self._loop_thread is not None:
            if threading.get_ident() == self._loop_thread:
                function()
                return
            wake = getattr(self.bridge, "wake", None)
            if callable(wake):
                with self._ui_calls_lock:
                    self._ui_calls.append(function)
                    first = not self._wake_pending
                    self._wake_pending = True
                if first:
                    wake()
                return
        call_soon = getattr(self.bridge, "call_soon", None)
        if callable(call_soon) and call_soon(lambda: self._locked(function)):
            return
        self._locked(function)

    def _locked(self, function: Callable[[], None]) -> None:
        with self._ui_lock:
            function()

    def _run_ui_calls(self) -> None:
        """Run the calls queued by background threads (device event loop)."""
        with self._ui_calls_lock:
            calls = self._ui_calls
            self._ui_calls = []
            self._wake_pending = False
        for call in calls:
            try:
                self._locked(call)
            except Exception:
                _log.exception("error in a call scheduled on the UI thread")

    def _flush_detach_queue(self) -> None:
        """Null out the ``_app`` reference of screens popped during dispatch.

        Runs at the end of :meth:`handle_ui_event` once the outermost handler
        has returned.
        """
        import contextlib

        if self._in_ui_dispatch:
            return  # a nested dispatch is still running
        while self._detach_queue:
            screen = self._detach_queue.pop()
            with contextlib.suppress(Exception):  # pragma: no cover - defensive
                screen._app = None  # type: ignore[attr-defined]

    def _finish_or_stop(self) -> None:
        """Handle the root hardware-back button.

        On device this asks the platform to finish the Activity — previously
        only the app stopped while the window stayed on screen, which looked
        like a freeze. Preview bridges keep stopping the app as before.
        """
        finish = getattr(self.bridge, "finish_app", None)
        if callable(finish):
            try:
                if finish():
                    return
            except Exception:
                _log.exception("finish_app failed")
        self.stop()

    # -- secrets -----------------------------------------------------------

    def dispatch(self, callback: Callable[..., None], *args: Any, **kwargs: Any) -> bool:
        """Hand a state update produced by background work to the UI.

        Use this instead of mutating widgets directly in a job, timer or HTTP
        completion callback::

            app.run_job(load).then(lambda cards: app.dispatch(show, cards))

        ``callback(*args, **kwargs)`` runs on the UI side — on a device, the
        event-loop thread; in the Tk preview, the Tk thread; elsewhere under the
        lock that event handlers and rendering hold — and one frame is drawn
        after it. Returns ``False`` once the app has stopped.
        """
        accepted = self.dispatcher.post(callback, *args, **kwargs)
        if accepted and self._running:
            self._call_on_ui(self._flush_dispatched)
        return accepted

    def _flush_dispatched(self) -> None:
        """Run queued dispatch callbacks (render drains them) and draw a frame."""
        if self.dispatcher.pending:
            self.render()

    # -- timers ------------------------------------------------------------

    def set_interval(
        self,
        interval_ms: int,
        callback: Callable[[], None],
        *,
        drift_correction: bool = True,
        background: bool = False,
    ) -> TimerHandle:
        """Run ``callback`` every ``interval_ms`` until the handle is cancelled.

        The callback runs on the UI side, like a button handler (see
        :meth:`dispatch`), so a clock can update a label directly and one frame
        is drawn per tick. Keep it short; for blocking work — a network poll —
        pass ``background=True`` and hand the result over with
        :meth:`dispatch`. All timers are cancelled automatically by :meth:`stop`.

        Ticks are aligned to a fixed timeline, so the time spent inside the
        callback does not accumulate into a visible lag — a one-second timer
        is still on the second after an hour. Pass ``drift_correction=False``
        to wait a fixed pause between runs instead.
        """
        return self._scheduler.set_interval(
            interval_ms,
            callback if background else self._on_ui(callback),
            drift_correction=drift_correction,
        )

    def set_timeout(
        self, delay_ms: int, callback: Callable[[], None], *, background: bool = False
    ) -> TimerHandle:
        """Run ``callback`` once after ``delay_ms`` milliseconds (UI side, see
        :meth:`set_interval`; ``background=True`` keeps it on the timer thread)."""
        return self._scheduler.set_timeout(
            delay_ms, callback if background else self._on_ui(callback)
        )

    def _deliver(self, callback: Callable[[], None]) -> None:
        """Run a job / HTTP completion callback on the UI side, as one frame."""
        self._on_ui(callback)()

    def _on_ui(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Wrap a timer callback so it runs where UI state lives, as one frame."""
        if not callable(callback):
            raise TypeError(f"callback must be callable, got {type(callback).__name__!r}")

        def run_batched() -> None:
            if self._stopped:
                return
            with self.batch():
                callback()

        def fire() -> None:
            if self._stopped:
                return
            if self._running:
                self._call_on_ui(run_batched)
            else:
                callback()  # not started yet: nothing to protect

        return fire

    # -- background jobs ---------------------------------------------------

    def run_job(self, fn: Callable[[], Any], *, name: str | None = None) -> JobHandle:
        """Run ``fn`` once on a background thread; returns a :class:`JobHandle`.

        The result/error is captured on the handle and delivered to ``then``
        callbacks, so the UI is never blocked and errors do not crash the app.
        """
        return self.jobs.enqueue(fn, name=name)

    def repeat_job(
        self, interval_ms: int, fn: Callable[[], Any], *, name: str | None = None
    ) -> JobHandle:
        """Run ``fn`` every ``interval_ms`` until cancelled; returns a handle."""
        return self.jobs.every(interval_ms, fn, name=name)

    def on(
        self,
        event: str,
        handler: Callable[[Any], None],
        *,
        screen: Screen | None = None,
    ) -> Subscription:
        """Subscribe to an application event.

        Pass ``screen=`` to tie the subscription to a screen's lifetime: it is
        cancelled when that screen unmounts, which prevents the handler of a
        popped screen from firing (and from keeping the screen alive). Inside
        a screen, ``self.on(...)`` does the same thing with less typing.
        """
        subscription = self.events.on(event, handler)
        if screen is not None:
            screen._subscriptions.append(subscription)
        return subscription

    def off(self, event: str, handler: Callable[[Any], None] | None = None) -> int:
        """Unsubscribe ``handler`` (or every handler) from an application event.

        Bound methods work: ``app.off("tick", self.on_tick)``. Returns how many
        handlers were removed. To drop one specific subscription, keep the
        :class:`Subscription` from :meth:`on` and call ``cancel()`` on it.
        """
        return self.events.off(event, handler)

    # -- internals ---------------------------------------------------------

    def _on_language_change(self, language: str) -> None:
        if self.navigator.current is None or not self._running:
            return
        self.events.emit("app:language", source=language)
        self._refresh_screens()

    def _refresh_screens(self) -> None:
        if not self._running:
            return
        for screen in self.navigator.stack:
            if self._window_stopped:
                screen.rebuild()
            else:
                screen.refresh()

    # -- data changes ------------------------------------------------------

    def notify_data_changed(
        self, *, rebuild_current: bool = False, source: str | None = None
    ) -> None:
        """Announce that the data screens render has changed.

        Screens **below** the visible one are marked stale: their tree is
        dropped and ``build()`` runs again the next time the screen is shown,
        which is what makes "save in a form, pop back to the list" show the
        new row instead of the tree the list built when it was first opened.

        The visible screen keeps its tree — a detail screen usually emits this
        right before popping itself, and rebuilding it would only draw work
        that is about to be discarded. Pass ``rebuild_current=True`` when the
        screen that changed is the one on display::

            def add_card(self) -> None:
                self.cards.append(Card(...))
                self.app.notify_data_changed(rebuild_current=True)

        Emits :data:`DATA_CHANGED` as well (``source=`` travels with it), so a
        project can listen for the same event::

            app.on("data:changed", lambda event: refresh_cache())

        Inside a screen, ``self.notify_data_changed()`` is the same call.
        """
        self.events.emit(
            DATA_CHANGED,
            source=source,
            rebuild_current=bool(rebuild_current),
        )

    def _on_data_changed(self, event: Event) -> None:
        """Mark every screen below the visible one for a rebuild."""
        current = self.navigator.current
        if current is None:
            return
        rebuild_current = bool(event.get("rebuild_current", False))
        for screen in self.navigator.stack:
            if screen is current:
                if not rebuild_current:
                    continue
                if self._rendering:
                    # Rebuilding the tree a frame is currently serialising
                    # would hand it half a tree; the rebuild happens as the
                    # follow-up frame instead.
                    screen._detach_tree(preserve_state=True)
                    with self._render_lock:
                        self._render_scheduled = True
                    continue
                screen.refresh()
                continue
            # A covered screen has no frame of its own: snapshotting state and
            # dropping the tree is enough — it is rebuilt when shown again.
            screen._detach_tree(preserve_state=True)

    def _on_screen_change(self, screen: Screen | None) -> None:
        """Re-render whenever the navigator changes the visible screen."""
        if screen is None:
            return
        # A different screen is on display: every id rendered before this
        # moment belongs to a retired frame and must not resolve in this one.
        self._generation += 1
        if not self._running:
            if self._ever_started:
                raise PyMobileError(
                    "The application has already been stopped",
                    hint=(
                        "Navigation is not available after app.stop(). Create a new App if "
                        "the application should run again."
                    ),
                )
            raise PyMobileError(
                "Navigation happened before App.run()",
                hint="Call app.run(FirstScreen()) to start the application.",
            )
        depth = self.navigator.depth
        previous = self._last_visible_screen
        stack = self.navigator.stack
        current_root = stack[0] if stack else None
        if previous is not None and previous is not screen:
            self._pending_navigation = {
                "type": self.transition,
                "duration_ms": self.transition_duration_ms,
                "reverse": depth < self._last_visible_depth,
            }
        if self._last_root_screen is not None and current_root is not self._last_root_screen:
            # Replaced or reset the root screen (from any depth): drop stale
            # snapshots left over from a previous session's stack.
            self._restore_pending.clear()
            self._restore_screen_types.clear()
        self._last_visible_screen = screen
        self._last_root_screen = current_root
        self._last_visible_depth = depth
        if self._restore_pending:
            self._apply_saved_state()
        self.events.emit("screen:change", source=screen.title)
        self.render()
