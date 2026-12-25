"""Rendering, navigation and UI event handling."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, overload

from ._app_support import (
    _BACKGROUND_ALLOWED_EVENTS,
    _INTERACTIVE_EVENT_KINDS,
    _MAX_DEFERRED_FRAMES,
    _WIRE_ID,
    _log,
    _raised_by_user_code,
    _remote_image_sources,
)
from ._app_support import DATA_CHANGED as DATA_CHANGED
from ._app_support import LIFECYCLE_EVENT as LIFECYCLE_EVENT
from ._app_support import WAKE_EVENT as WAKE_EVENT
from ._app_surface import _AppSurface
from .telemetry import AnrReport
from .ui.registry import unknown_types
from .ui.screen import Screen, ScreenT
from .ui.snackbar import SNACKBAR_ID


class _AppRenderMixin(_AppSurface):
    """Rendering, navigation and UI event handling."""

    def handle_ui_event(self, widget_id: str, kind: str, value: str) -> None:
        """Apply one UI interaction and draw a single frame for it.

        Every front end — the device event loop, the Tk window, the browser
        preview — funnels through here, so the batching lives inside rather
        than being something each caller has to remember to wrap.
        """
        # Track UI-event depth so Navigator._discard can defer clearing
        # a popped screen's ``_app`` until the current handler returns. Then
        # code like ``self.app.pop(); self.app.theme`` still works.
        if self._stopped:
            _log.debug("ignoring %s on %s: the application has stopped", kind, widget_id)
            return
        if self._window_stopped and kind not in _BACKGROUND_ALLOWED_EVENTS:
            # The window is gone but the interpreter is not: a tap that arrives
            # behind the stop belongs to whatever the user is looking at now.
            # Dropping it here covers every front end; the device also refuses
            # to queue one, which is the cheaper of the two.
            _log.debug("ignoring %s on %s: the window is stopped", kind, widget_id)
            return
        self._in_ui_dispatch += 1
        try:
            with self._ui_lock, self.batch():
                self._handle_ui_event(widget_id, kind, value)
        finally:
            self._in_ui_dispatch -= 1
            self._flush_detach_queue()

    def _handle_ui_event(self, widget_id: str, kind: str, value: str) -> None:
        """Apply one UI event to the widget it belongs to."""
        resolved = self._resolve_wire_id(widget_id)
        if resolved is None:
            return
        widget_id = resolved
        if kind == "back":
            if self.navigator.depth > 1:
                self.pop()
            else:
                self._finish_or_stop()
            return
        if widget_id == SNACKBAR_ID:
            self._snackbar_event(kind, value)
            return
        if kind == "locale":
            # The system language changed while the app was running (the
            # activity is no longer recreated for it). Apps that follow the
            # device language react with: app.on("app:locale", ...).
            self.events.emit("app:locale", source=value)
            return
        if kind == "orientation":
            # Screen rotated / split-screen changed while the activity survived
            # (orientation|screenSize are in configChanges). Widget state stays
            # intact; apps with orientation-specific layouts listen on
            # "app:orientation".
            orient = str(value).strip().lower()
            if orient in ("portrait", "landscape") and orient != self._orientation:
                self._orientation = orient
                self.events.emit("app:orientation", source=orient)
            return
        if kind == "insets":
            # The keyboard opened or closed (the window handles the system bars
            # itself). Apps that want to react — scroll to the field being
            # typed into, hide a bottom bar — listen on "app:insets".
            try:
                height = int(str(value).strip() or "0")
            except ValueError:
                height = 0
            # ``source`` is typed as str on the bus; the height travels as a
            # string and listeners can int() it, or read ``event.value``.
            self.events.emit("app:insets", source=str(height))
            return
        if kind == "theme":
            # The system switched light/dark. ``uiMode`` is in configChanges, so
            # the activity survives and this event is the only thing that tells
            # Python; an app that picks its palette by hand listens on
            # "app:system-theme", one that set ``follow_system_theme`` switches
            # by itself.
            dark = str(value).strip().lower() == "dark"
            self._system_dark = dark
            if self.follow_system_theme:
                self._apply_system_theme(dark)
            self.events.emit("app:system-theme", source="dark" if dark else "light")
            return
        if kind == "fcm_token":
            token = self.push_notifications._deliver_token(value)
            self.events.emit("push:token", source=token)
            return
        if kind == "fcm_message":
            msg = self.push_notifications._deliver_message(value)
            self.events.emit("push:message", source=msg.message_id or msg.title)
            return
        if kind == "location":
            if value.strip():
                fix = self.location._deliver_update(value)
                self.events.emit("location:update", source=f"{fix.latitude},{fix.longitude}")
            return
        if kind == "ble_scan":
            if value.strip():
                dev = self.ble._deliver_scan_result(value)
                self.events.emit("ble:device", source=dev.address)
            return
        if kind == "nfc_tag":
            if value.strip():
                tag = self.nfc._deliver_tag(value)
                self.events.emit("nfc:tag", source=tag.tag_id)
            return
        if kind == "deep_link":
            if value.strip():
                link = self.deep_links._deliver_link(value)
                self.events.emit("app:deep_link", source=link.url)
            return
        if kind == "sensor":
            if value.strip():
                reading = self.sensors._deliver_reading(value)
                self.events.emit("sensor:reading", source=reading.sensor.value)
            return
        if kind == "connectivity":
            if value.strip():
                status = self.connectivity._deliver_change(value)
                self.events.emit("connectivity:change", source=status.connection_type.value)
            return
        if kind == "background_task":
            if value.strip():
                task_ev = self.background_tasks._deliver_event(value)
                self.events.emit("app:background_task", source=task_ev.task_id)
            return
        if kind == "anr":
            import json as _json

            try:
                data = _json.loads(value) if value.strip() else {}
            except ValueError:
                data = {}
            report = AnrReport(
                duration_ms=int(data.get("duration_ms") or 5000),
                main_thread_stack=[],
                all_threads=[],
                source=str(data.get("source") or "android-looper"),
            )
            self.crash_reporter.capture_anr(report)
            self.events.emit("app:anr", source=str(report.duration_ms))
            return
        if kind == "native_crash":
            import json as _json

            try:
                data = _json.loads(value) if value.strip() else {}
            except ValueError:
                data = {}
            crash_msg = f"{data.get('type', 'NativeCrash')}: {data.get('message', value)}"
            self.crash_reporter.capture_message(
                crash_msg,
                level="fatal",
                tags={"thread": str(data.get("thread") or "main"), "native": "true"},
            )
            self.events.emit("app:native_crash", source=crash_msg)
            return

        screen = self.navigator.current
        if screen is None:
            return
        widget = screen.find(widget_id)
        if widget is None:
            _log.debug("event for unknown widget %r", widget_id)
            return

        _log.debug(
            "ui event %s on %s (type=%s) value=%r", kind, widget_id, type(widget).__name__, value
        )

        if kind in _INTERACTIVE_EVENT_KINDS:
            # A disabled widget does not react — including to an event that was
            # queued while it was still enabled, and to a front end that does
            # not honour `enabled` itself (the browser preview). Programmatic
            # changes (widget.value = ...) stay allowed.
            if not getattr(widget, "enabled", True):
                _log.debug("ignoring %s for the disabled %s", kind, widget_id)
                return
            # Composite widgets (Form, TabView, Card ...) mark themselves with
            # ``_gates_events``: disabling them disables everything inside.
            ancestor = widget.parent
            while ancestor is not None:
                if getattr(ancestor, "_gates_events", False) and not ancestor.enabled:
                    return
                ancestor = ancestor.parent

        # A handler that raises must not take the application down with it, and
        # a malformed value from a front end (Stepper ← "abc") must not either.
        # Event-bus handlers and timer callbacks are already protected this way;
        # widget callbacks now match, so the contract holds everywhere.
        try:
            if kind == "press" and hasattr(widget, "press"):
                widget.press()
            elif kind == "long_press" and hasattr(widget, "long_press"):
                widget.long_press()
            elif kind == "select" and hasattr(widget, "_ui_select"):
                widget._ui_select(value)
            elif kind == "change" and hasattr(widget, "_ui_set_value"):
                widget._ui_set_value(value)
            elif kind == "change" and hasattr(widget, "set_value"):
                widget.set_value(value)
            elif kind == "dismiss" and hasattr(widget, "dismiss"):
                widget.dismiss()
            elif kind == "toggle" and hasattr(widget, "set_checked"):
                widget.set_checked(value == "true")
            elif kind == "increment" and hasattr(widget, "increment"):
                widget.increment()
            elif kind == "decrement" and hasattr(widget, "decrement"):
                widget.decrement()
            elif kind == "submit" and hasattr(widget, "submit"):
                # The keyboard's action key (Enter, "Go", "Done"). TextInput.submit
                # takes no value: the field already holds what was typed.
                widget.submit()
            elif kind == "search" and hasattr(widget, "submit"):
                widget.submit()
            elif kind == "load_more" and hasattr(widget, "_ui_load_more"):
                widget._ui_load_more(value)
            elif kind == "swipe" and hasattr(widget, "_ui_swipe"):
                widget._ui_swipe(value)
            elif kind == "refresh" and hasattr(widget, "_ui_refresh"):
                widget._ui_refresh(value)
        except (TypeError, ValueError) as exc:
            if _raised_by_user_code(exc):
                # A bug in the app's handler, not bad input: it used to be
                # reported as "value '' is not valid for a Button" without a
                # traceback, which sent people looking in the wrong place.
                _log.exception(
                    "the %s handler of %s (%s) raised", kind, widget_id, type(widget).__name__
                )
            else:
                _log.warning(
                    "ignoring %s event for %s: value %r is not valid for a %s (%s)",
                    kind,
                    widget_id,
                    value,
                    type(widget).__name__,
                    exc,
                )
        except Exception:
            _log.exception(
                "the %s handler of %s (%s) raised", kind, widget_id, type(widget).__name__
            )
        self.events.emit(f"ui:{kind}", source=widget_id, value=value)

    def render(self) -> dict[str, Any] | None:
        """Serialise the visible screen and hand it to the bridge.

        Calling this by hand is no longer required — widgets schedule their own
        redraws — but it stays available for the rare case that needs a frame
        pushed out right now.

        Rendering is not re-entrant. ``render()`` reached *while a frame is
        being built* — a shell that rebuilds itself from ``build()``, or from a
        lifecycle hook running during that frame — records the request and
        returns ``None``; the frame that is already in flight is drawn again
        when it finishes. Without that, ``build()`` ran inside itself until the
        interpreter raised ``RecursionError``.

        The returned frame is exactly what the bridge receives, widget ids
        included: they are qualified with the current frame generation
        (``"3:button-1"``) so that an event coming back from a front end can be
        matched to the screen it was captured on. Use :meth:`Screen.to_dict`
        for the tree with plain ids.
        """
        with self._ui_lock:
            if self._rendering:
                with self._render_lock:
                    self._render_scheduled = True
                _log.debug("render() re-entered while a frame was being built; deferring")
                return None
            self._rendering = True
            try:
                tree = self._render_locked()
                for _ in range(_MAX_DEFERRED_FRAMES):
                    with self._render_lock:
                        if not self._render_scheduled:
                            break
                    tree = self._render_locked()
                else:
                    # Something redraws on every frame: stop, rather than spin.
                    with self._render_lock:
                        self._render_scheduled = False
                    if not self._warned_render_loop:
                        self._warned_render_loop = True
                        _log.warning(
                            "widgets changed on every frame %d times in a row; stopping "
                            "the redraw loop — a callback probably rebuilds the tree "
                            "during build()",
                            _MAX_DEFERRED_FRAMES,
                        )
                return tree
            finally:
                self._rendering = False

    def _resolve_wire_id(self, widget_id: str) -> str | None:
        """Translate a front-end widget id; ``None`` when the event is stale.

        Ids the framework sends out are qualified with the current frame
        generation (``"3:button-1"``). An id that comes back carrying an older
        generation refers to a screen that is no longer displayed — acting on
        it is how a queued tap on the menu's Open button ended up pressing the
        dialog's Delete button, both ``button-1``. An id with no token at all
        (an old front end, a unit test calling ``handle_ui_event`` by hand) is
        trusted as current, which keeps the public API and the test driver
        working as before.
        """
        match = _WIRE_ID.match(widget_id or "")
        if match is None:
            return widget_id
        generation = int(match.group("generation"))
        if generation != self._generation:
            _log.debug(
                "dropping an event for %r: it belongs to frame %d, frame %d is on screen",
                match.group("widget"),
                generation,
                self._generation,
            )
            return None
        return match.group("widget")

    def _qualify_ids(self, node: dict[str, Any]) -> None:
        """Tag every widget id in a serialised frame with its generation (in place)."""
        prefix = f"{self._generation}:"
        stack = [node]
        while stack:
            current = stack.pop()
            identifier = current.get("id")
            if isinstance(identifier, str) and identifier:
                current["id"] = prefix + identifier
            children = current.get("children")
            if isinstance(children, list):
                stack.extend(child for child in children if isinstance(child, dict))

    def _render_locked(self) -> dict[str, Any] | None:
        # Drain updates queued by background work before serialising the tree.
        # Renderer bridges own the final platform-thread hand-off.
        self.dispatcher.drain()
        screen = self.navigator.current
        if screen is None:
            return None
        # Hold the lock for the full serialise-and-render so a second thread
        # observing ``_render_scheduled`` cannot decide to render concurrently.
        # The bridge call itself is fast (JSON serialisation + a function call),
        # so the critical section stays short.
        with self._render_lock:
            self._render_scheduled = False
            tree = screen.to_dict()
            bar = self._snackbar
            if bar is not None and bar.visible:
                tree["snackbar"] = bar.to_dict()
            native_navigation = (
                self._pending_navigation if getattr(self.bridge, "native_widgets", False) else None
            )
            self._check_widget_types(tree)
            # Qualify the ids the front end will echo back (see _resolve_wire_id).
            # Kept out of ``to_dict()``/``app:render``: those report the ids the
            # application wrote.
            self._qualify_ids(tree)
            tree["generation"] = self._generation
            payload = tree
            if getattr(self.bridge, "native_widgets", False):
                # Keep Android-only transport metadata out of screen.to_dict()
                # and app:render while still sending it to the native renderer.
                # The manifest label remains the build-time launcher fallback.
                payload = {**payload, "app_title": self.name}
                if native_navigation is not None:
                    # A marker forces Android to replace the screen even when
                    # the transition itself is explicitly disabled.
                    payload["navigation"] = dict(native_navigation)
            if getattr(self.bridge, "accepts_theme", False):
                # The device renderer paints its own defaults (text, surfaces,
                # selected tabs …) from the palette; theme-aware previews and
                # StubBridge also retain it for consistent PNG rendering.
                payload = {
                    **payload,
                    "theme": {**self._theme.as_dict(), "dark": self._theme.is_dark},
                }
            if getattr(self.bridge, "accepts_chrome", False):
                payload = {
                    **payload,
                    "chrome": {"title": screen.title, "can_go_back": self.navigator.depth > 1},
                }
            self.bridge.render(payload)
            if native_navigation is not None:
                self._pending_navigation = None
        self.events.emit("app:render", source=screen.title, tree=tree)
        return tree

    def _check_widget_types(self, tree: dict[str, Any]) -> None:
        """Warn once about widget types the native renderer cannot draw.

        ``ViewBuilder.java`` has one branch per built-in type; a custom
        ``type_name`` without one becomes an *empty view* on the phone — no
        exception, no placeholder — while the desktop previews print
        ``<BarChart>`` and look fine. The walk runs only for bridges that feed
        that renderer, so a preview never sees the warning, and each type is
        reported once per app rather than once per frame.
        """
        if not getattr(self.bridge, "native_widgets", False):
            return
        # A19: the Android renderer draws local files only. An http(s) or data
        # source is accepted by Image() and drawn by every desktop preview, so
        # the phone showed an empty box and the log line was the only clue.
        for source in _remote_image_sources(tree):
            if source in self._warned_remote_images:
                continue
            self._warned_remote_images.add(source)
            shown = source[:64] + ("…" if len(source) > 64 else "")
            _log.warning(
                "Image(source=%r) cannot be drawn on Android: the device renderer "
                "loads local files only. Download it to the app's files directory "
                "and pass that path, or keep it as a bundled asset.",
                shown,
            )
        for name in sorted(unknown_types(tree, renderer="android")):
            if name in self._warned_unknown_types:
                continue
            self._warned_unknown_types.add(name)
            _log.warning(
                "widget type %r has no branch in the native renderer (ViewBuilder.java): "
                "on the phone it draws as a placeholder, not as your widget. Add the case "
                "there (`pymobile widget-java %s` writes it) and declare it with "
                "register_widget_type(%r) so this warning stops — or compose the widget "
                "from existing ones (Row/Column/ProgressBar).",
                name,
                name,
                name,
            )

    def schedule_render(self) -> None:
        """Request a redraw of the visible screen, coalescing repeats.

        This is what a widget calls when it changes. Inside a
        :meth:`batch` block — and while a UI callback is running — the redraws
        pile up into a single frame, so a handler that updates six labels
        still renders once.
        """
        if not self.auto_render or not self._running or self._window_stopped:
            return
        with self._render_lock:
            if self._render_depth > 0:
                self._render_scheduled = True
                return
            # Re-check inside the lock: another thread may have already
            # started a render, in which case we piggy-back on its scheduled
            # follow-up instead of issuing a second concurrent render.
            if self._render_scheduled:
                return
            self._render_scheduled = True
        # Render is called outside the lock to avoid holding it across the
        # bridge call — but ``_render_scheduled`` is cleared inside ``render``
        # itself, under the same lock, so a concurrent caller will see the
        # in-flight render and queue exactly one follow-up frame.
        self.render()

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Group many widget updates into a single redraw.

        ::

            with app.batch():
                for label, value in zip(labels, values):
                    label.text = value
            # one render happens here

        Nesting is allowed; only the outermost block flushes.
        """
        with self._render_lock:
            self._render_depth += 1
        try:
            yield
        finally:
            with self._render_lock:
                self._render_depth -= 1
                flush = self._render_depth == 0 and self._render_scheduled
            if flush:
                self.render()

    @overload
    def push(self, screen: ScreenT) -> ScreenT: ...
    @overload
    def push(self, screen: type[ScreenT], *args: Any, **kwargs: Any) -> ScreenT: ...
    def push(self, screen: ScreenT | type[ScreenT], *args: Any, **kwargs: Any) -> ScreenT:
        """Navigate to an instance or construct a Screen class with arguments.

        Both ``app.push(Details(item_id=7))`` and
        ``app.push(Details, item_id=7)`` return the pushed Details instance.
        """
        if isinstance(screen, type) and issubclass(screen, Screen):
            screen = screen(*args, **kwargs)
        elif args or kwargs:
            raise TypeError("constructor arguments require a Screen class, not an instance")
        return self.navigator.push(screen)

    def pop(self) -> Screen | None:
        """Go back one screen; ``None`` when already at the root.

        Safe to call multiple times — extra pops on the root return ``None``.
        """
        return self.navigator.pop()

    def replace(self, screen: ScreenT) -> ScreenT:
        """Replace the top screen with ``screen`` (no back to previous).

        Example::

            app.replace(HomeScreen())  # after login, no back to login
        """
        return self.navigator.replace(screen)

    def reset(self, screen: ScreenT) -> ScreenT:
        """Clear stack and start from ``screen`` (e.g. on logout).

        Example::

            app.reset(LoginScreen())
        """
        return self.navigator.reset(screen)

    # -- UI dispatch -------------------------------------------------------
