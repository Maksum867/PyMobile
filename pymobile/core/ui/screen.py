"""Screens and navigation.

A :class:`Screen` builds a widget tree and receives lifecycle callbacks. The
:class:`Navigator` keeps a stack of screens and drives those callbacks, which
keeps navigation logic out of the app object.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, TypeVar, overload

from ...errors import PyMobileError
from ...log import get_logger
from ..events import Event, Subscription
from ..i18n import translations
from ..jobs import JobHandle
from .widget import W, Widget, widget_scope

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ..app import App

__all__ = ["Screen", "Navigator"]

_log = get_logger("ui.screen")

#: Navigation preserves the concrete screen type, so `app.push(Details())`
#: is still a Details for the type checker and for editor completion.
ScreenT = TypeVar("ScreenT", bound="Screen")


def _adopt(root: Widget) -> None:
    """Re-link the parent pointers of a built tree from its structure.

    :meth:`Screen.refresh` clears the parent chain of the retired tree (that is
    what lets a widget be attached again), and it also cleared it for every
    node of a subtree the application kept — ``self.box = Column(...)`` built in
    ``__init__`` and returned from ``build()``. The widgets were still in
    ``box.children``, but ``widget.screen`` walked up a chain that ended at
    ``None``, so ``counter.text = "new"`` after a refresh changed nothing on
    screen and said nothing about it. Rebuilding the links from the structure
    makes a retained subtree reactive again; a widget that is *not* part of the
    new tree keeps no link and stays inert, which is what detached means.
    """
    for node in root.walk():
        for child in node.children:
            child._parent = node


class Screen:
    """One full-window view.

    Subclasses override :meth:`build` to return the widget tree. Lifecycle
    hooks (:meth:`on_mount`, :meth:`on_show`, :meth:`on_hide`,
    :meth:`on_unmount`) are optional.

    **Titles and languages.** ``title`` is a plain string, fixed when the class
    is defined — too early for ``t()``, whose catalogue is loaded later and can
    change while the app runs. Name a catalogue key instead::

        class Settings(Screen):
            title = "Settings"                  # shown when the key is missing
            title_key = "settings.title"        # resolved before every build()

    The key is looked up again each time the tree is built, so switching the
    language (which rebuilds every screen on the stack) retitles them too. A
    title that depends on data can be assigned in ``build()`` itself
    (``self.title = t("user.title", name=self.user)``).
    """

    #: Title shown in the action bar; defaults to the class name.
    title: str = ""
    #: Catalogue key the title is translated from at every ``build()``; ``title``
    #: (or the class name) is the fallback when the catalogue lacks it.
    title_key: str | None = None

    def __init__(self, title: str | None = None, *, title_key: str | None = None) -> None:
        if title_key is not None:
            if not isinstance(title_key, str) or not title_key.strip():
                raise ValueError("title_key must be a non-empty catalogue key")
            self.title_key = title_key
        self._fallback_title = title or self.title or type(self).__name__
        self.title = self._fallback_title
        self._app: App | None = None
        #: True from just before ``on_show`` until just before ``on_hide``; kept
        #: by the navigator so a worker thread can read it without touching the
        #: stack (see :attr:`is_current`).
        self._is_current = False
        self._root: Widget | None = None
        #: True while ``build()`` runs; a rebuild requested from inside it
        #: cannot call ``build()`` again without recursing.
        self._building = False
        self._mounted = False
        # Set to True by Navigator._discard() once the screen has been
        # popped. The ``app`` property raises for *new* accesses after the
        # stack settles, but stays usable from code that is mid-handler
        # (where the pop itself happened) so ``self.app.pop(); do(self.app)``
        # works.
        self._detached = False
        #: Whether this screen was ever on a navigator stack. A screen that
        #: never was is not what app.render() serialises, which is what makes
        #: a refresh() on it a no-op worth reporting.
        self._ever_mounted = False
        self._warned_manual_render = False
        self._warned_offstage_refresh = False
        self._subscriptions: list[Subscription] = []
        self._jobs: list[JobHandle] = []
        self._job_generation = 0
        #: Saved interactive widget state waiting for the next ``build()``
        #: (populated when a screen is detached across ``pop()`` or
        #: ``data:changed``, or by ``App.restore_state()`` before first draw).
        self._pending_restore: dict[str, dict[str, Any]] | None = None

    @property
    def app(self) -> App:
        """The running application this screen is attached to.

        The navigator clears the link when the screen leaves the stack, so
        a callback that outlives the screen must grab the reference first::

            def leave(self):
                app = self.app   # still valid during the current dispatch
                app.pop()

        After ``pop()`` this raises :class:`~pymobile.errors.PyMobileError`
        instead of returning ``None`` — a stale callback reaching for the
        application of a screen that no longer exists is a bug that used to
        fail three lines later with a cryptic ``AttributeError`` on ``None``.
        """
        # During the UI dispatch that popped this screen we leave the
        # app reference intact so the handler can still use ``self.app``
        # after calling pop(). Once the dispatch finishes _app is nulled and
        # we raise again for any truly stale access.
        in_dispatch = bool(self._app is not None and getattr(self._app, "_in_ui_dispatch", 0) > 0)
        if self._app is None or (self._detached and not in_dispatch):
            raise PyMobileError(
                f"screen {self.title!r} is no longer on the stack",
                hint="grab app = self.app before calling pop()",
            )
        return self._app

    @property
    def is_current(self) -> bool:
        """Whether this screen is the one on display right now.

        ``True`` while the screen is on top of the navigator stack — from just
        before :meth:`on_show` until just before :meth:`on_hide` — and ``False``
        when it is covered by another screen, was popped, or was never pushed.
        It is the public spelling of ``app.screen is self``, and unlike
        :attr:`app` it never raises, so a callback that may outlive the screen
        (a timer, a job result) can simply ask::

            def on_data(self, rows):
                if self.is_current:
                    self.table.rows = rows

        Not to be confused with :attr:`mounted`, which stays ``True`` for a
        screen that is on the stack but covered.
        """
        return self._is_current

    # -- construction ------------------------------------------------------
    def __getattr__(self, name: str) -> Any:
        """Explain a missing initialiser instead of naming a private attribute.

        A screen whose ``__init__`` forgets ``super().__init__()`` reaches the
        framework with no state, and the first thing it touches is ``_root``:
        the developer saw ``'Home' object has no attribute '_root'``, a name
        they never wrote. The attribute stays missing (nothing is invented at
        access time), but the message names the real cause and the fix.
        """
        try:
            object.__getattribute__(self, "_root")
        except AttributeError:
            pass
        else:
            # The screen was set up; this is an ordinary missing attribute
            # (``self.titel``, a property that raised), not a missing super().
            # Checked through ``object.__getattribute__``: ``hasattr`` inside
            # ``__getattr__`` calls ``__getattr__`` again and recurses.
            raise AttributeError(name) from None
        raise AttributeError(
            f"{type(self).__name__}.__init__() did not call super().__init__(), so this "
            f"screen was never set up (the framework then looked for {name!r}, which it "
            "creates in its own initialiser). Add the call first:\n\n"
            f"    class {type(self).__name__}(Screen):\n"
            "        def __init__(self):\n"
            "            super().__init__()\n"
            '            self.title = "..."\n'
        ) from None

    def build(self) -> Widget:
        """Return the widget tree for this screen."""
        raise NotImplementedError(f"{type(self).__name__} must implement build()")

    @property
    def root(self) -> Widget:
        """The built widget tree, constructed on first access."""
        if self._root is None:
            if self._building:
                # build() → rebuild() is a request for the *next* frame: the
                # tree being assembled right now is the newest one available.
                raise PyMobileError(
                    f"{type(self).__name__}.build() asked for a rebuild while it was running",
                    hint=(
                        "A build() cannot rebuild itself. Move the call out of "
                        "build() (a button handler, on_show, on_mount) or emit "
                        "app.notify_data_changed() instead."
                    ),
                )
            self._resolve_title()
            self._building = True
            try:
                with widget_scope(self):
                    root = self.build()
            finally:
                self._building = False
            if root is None:
                raise PyMobileError(
                    f"{type(self).__name__}.build() returned None",
                    hint="build() must return a Widget, e.g. Label('Hello').",
                )
            if not isinstance(root, Widget):
                raise PyMobileError(
                    f"{type(self).__name__}.build() must return Widget, "
                    f"got {type(root).__name__!r}",
                    hint="Return a Widget from build(), e.g. Label, Column.",
                )
            # The screen link lives on the root only; Widget.screen walks up
            # to find it, so every widget in the tree can reach us.
            root._screen = self
            self._root = root
            _adopt(root)
            self._name_widgets()
            pending = self._pending_restore
            if pending:
                self._pending_restore = None
                self._restore_state(pending)
        return self._root

    def _resolve_title(self) -> None:
        """Translate ``title_key`` (when there is one) ahead of ``build()``.

        Done before the build so ``build()`` reads the translated title, and on
        every rebuild so a language change reaches it. A key missing from the
        catalogue leaves the fallback title, and is logged once by the catalogue.
        """
        key = self.title_key
        if key:
            self.title = translations.get(key, default=self._fallback_title)

    def _name_widgets(self) -> None:
        """Give widgets stored on ``self`` an id derived from the attribute.

        ``self.counter = Label("0")`` becomes ``counter`` instead of
        ``label-7``. Ids that shift whenever a widget is added above make
        logs, toasts and ``find()`` calls unreadable, and they are what the
        native side uses to patch views in place.

        Only attributes assigned during ``build()`` are considered, and an
        explicit ``id=`` always wins.
        """
        assert self._root is not None
        owned = {id(widget): widget for widget in self._root.walk()}
        for name, value in vars(self).items():
            if name.startswith("_") or not isinstance(value, Widget):
                continue
            if id(value) not in owned or value._explicit_id:
                continue
            value.id = name
        self._check_unique_ids()

    def _check_new_ids(self, child: Widget) -> None:
        """Reject a live ``add()`` whose ids clash with the screen's own.

        The eager check in :meth:`_name_widgets` only covers the initial build;
        ``rows.add(Label("x", id="duplicate"))`` on a mounted screen sailed
        through, and the native renderer patches views by id — two widgets with
        one id clobber each other on every redraw and events are routed by
        whichever one ``find()`` reaches first. A screen that promises to
        diagnose duplicates has to do it for the tree as it is now, not only
        for the tree as it was built.
        """
        clashes: list[str] = []
        for node in child.walk():
            if self.find(node.id) is not None and node.id not in clashes:
                clashes.append(node.id)
        if clashes:
            raise PyMobileError(
                f"duplicate widget id(s) in {type(self).__name__}: "
                + ", ".join(repr(wid) for wid in clashes),
                hint=(
                    "This widget was added to a screen that already has an id like "
                    "that. Give it a unique `id=`, or remove the old widget first."
                ),
            )

    def _check_unique_ids(self) -> None:
        """Verify every widget in the tree has a unique id.

        The native renderer patches views by id, so two widgets sharing the
        same id silently clobber each other on every redraw. Detecting the
        clash at build time turns a hard-to-debug visual glitch into a loud,
        actionable error.
        """
        assert self._root is not None
        seen: dict[str, Widget] = {}
        duplicates: list[str] = []
        for widget in self._root.walk():
            existing = seen.get(widget.id)
            if existing is None:
                seen[widget.id] = widget
            elif widget.id not in duplicates:
                duplicates.append(widget.id)
        if duplicates:
            raise PyMobileError(
                f"duplicate widget id(s) in {type(self).__name__}: "
                + ", ".join(repr(wid) for wid in duplicates),
                hint="Give each widget a unique `id=` (or assign conflicting "
                "widgets to different attributes so the auto-naming does not "
                "collide).",
            )

    def invalidate(self) -> None:
        """Ask the application to redraw this screen.

        Called automatically whenever a widget in the tree changes, so
        application code rarely needs it. Redraws are coalesced by the app: a
        loop that updates ten labels still results in a single render.
        """
        app = self._app
        if app is None or app.navigator.current is not self:
            return
        if app.auto_render:
            app.schedule_render()
            return
        # auto_render was switched off deliberately, so the redraw is the
        # application's job — but a silent no-op is exactly the trap this
        # release removes, so say so once per screen.
        if not self._warned_manual_render:
            self._warned_manual_render = True
            _log.warning(
                "%s changed while auto_render is off; call app.render() to show it",
                type(self).__name__,
            )

    @property
    def mounted(self) -> bool:
        """Whether the screen is currently attached to a navigator."""
        return self._mounted

    def _snapshot_state(self) -> dict[str, dict[str, Any]]:
        """Interactive state of the tree that is about to be retired.

        Keyed by widget id, because the new tree is made of new objects: the
        ids are what the two builds have in common. Only widgets that actually
        changed something are recorded, so a form with ten empty fields keeps
        no snapshot at all.
        """
        if self._root is None:
            return dict(self._pending_restore) if self._pending_restore else {}
        snapshot: dict[str, dict[str, Any]] = {}
        for node in self._root.walk():
            try:
                state = node.capture_state()
            except Exception:  # pragma: no cover - a user widget must not break a rebuild
                _log.exception("capturing the state of %s failed", node.id)
                continue
            if state:
                snapshot[node.id] = state
        return snapshot

    def _restore_state(self, snapshot: dict[str, dict[str, Any]]) -> None:
        """Replay a snapshot onto the widgets the new build produced."""
        if not snapshot or self._root is None:
            return
        for node in self._root.walk():
            state = snapshot.get(node.id)
            if not state:
                continue
            try:
                node.restore_state(state)
            except Exception:  # pragma: no cover - a user widget must not break a rebuild
                _log.exception("restoring the state of %s failed", node.id)

    def _stop_widget_work(self) -> None:
        """Stop widget-owned background work (e.g. Countdown timers) on unmount."""
        if self._root is None:
            return
        for node in self._root.walk():
            stop_hook = getattr(node, "_on_screen_unmount", None)
            if callable(stop_hook):
                try:
                    stop_hook()
                except Exception:  # pragma: no cover - defensive cleanup
                    _log.exception("unmount cleanup of %s failed", node.id)

    def _detach_tree(self, *, preserve_state: bool = False) -> None:
        """Release the built tree so ``build()`` can attach its widgets again.

        Every widget in the retired tree loses both its screen link and its
        parent link. This is the operation that makes a stateful widget kept on
        ``self`` (a ``List`` or a ``Column`` built in ``__init__``) attachable
        in the *next* ``build()``: without it ``Container.add()`` sees the old
        parent and raises :class:`~pymobile.errors.WidgetParentError`.

        When ``preserve_state=True``, interactive widget values are snapshotted
        into ``_pending_restore`` before detaching so the next ``build()``
        restores unsaved edits automatically (for example across ``pop()`` or
        ``notify_data_changed()``).
        """
        if self._root is None:
            return
        if preserve_state:
            snapshot = self._snapshot_state()
            if snapshot:
                merged = dict(self._pending_restore) if self._pending_restore else {}
                merged.update(snapshot)
                self._pending_restore = merged
        self._root._screen = None
        for node in self._root.walk():
            node._parent = None
        self._root = None

    def rebuild(self) -> None:
        """Rebuild the widget tree from ``build()``; draw nothing.

        :meth:`refresh` is this plus a repaint of the frame that contains the
        screen. ``rebuild()`` is the same operation for a screen that has no
        frame of its own — a tab or a panel embedded in a shell screen, which
        the shell renders. It detaches the retired tree first, so widgets the
        screen keeps on ``self`` can be returned from the new ``build()``::

            class DetailsTab:
                def __init__(self) -> None:
                    self.list = List([])          # state lives outside build()

                def build(self) -> Widget:
                    return Column(self.list, Button("Add", on_press=self.add))

                def add(self) -> None:
                    self.list.add(Label("new"))
                    self.rebuild()                # the tree is rebuilt, the
                                                  # shell draws it

        Unlike :meth:`refresh`, an off-stack screen is *not* warned about: no
        frame was expected in the first place.
        """
        if self._building:
            # Called from inside build(): the tree in flight is already the
            # newest one, and building it again here would recurse. Dropping
            # the retired tree is all that is left to do.
            self._detach_tree()
            return
        # Take the state of the old tree before letting go of it, and hand it
        # to the widgets that come back with the same id: text the user typed
        # survives a refresh, a theme switch and a language switch.
        snapshot = self._snapshot_state()
        self._pending_restore = snapshot or None
        self._detach_tree()
        self.root  # noqa: B018 - builds, validates, and restores pending state

    def refresh(self) -> None:
        """Rebuild the tree from ``build()`` and re-render immediately.

        Use it when the *structure* changed (a list grew, a section appeared).
        Changing the text or state of an existing widget needs no call at all:
        the widget schedules its own redraw.

        The frame goes out only when this screen is the one the navigator
        shows — ``app.render()`` serialises ``navigator.current`` and nothing
        else. A screen stacked *below* the current one keeps its rebuilt tree
        and displays it the next time it becomes current. A screen that is not
        on the stack at all (a tab, a panel embedded in another screen's tree)
        has no frame of its own to repaint: the screen that builds it is the
        one to rebuild — call :meth:`rebuild` there. That first case is
        reported, once, instead of quietly doing nothing.
        """
        in_build = self._building
        self.rebuild()
        app = self._app
        if app is None:
            if not self._ever_mounted:
                self._warn_offstage_refresh(
                    f"{type(self).__name__} is not on a navigator stack, so no frame "
                    "contains this tree. A screen embedded in another screen (tabs, "
                    "panels) is rendered by the one that builds it: call rebuild() on "
                    "it, or rebuild the shell — see 'Screens as tabs' in the README."
                )
            return
        if in_build:
            # The rebuild was requested by build() itself: the frame currently
            # being assembled already contains the newest data, so there is
            # nothing to repaint here. When a frame is already in flight, ask
            # for one more so the change cannot be lost between frames.
            if app._rendering:
                with app._render_lock:
                    app._render_scheduled = True
            return
        if app.navigator.current is self:
            app.render()

    def notify_data_changed(self, *, rebuild_current: bool = False) -> None:
        """Tell the app that the data screens display has changed.

        The screen on top is *not* rebuilt unless ``rebuild_current`` is true;
        every screen below it is. That is the form a detail screen uses before
        it pops back to a list::

            def save(self) -> None:
                self.app.storage.set("cards", cards)
                self.app.notify_data_changed()     # the list below is stale
                self.app.pop()                     # …and rebuilds on show

        Without this, a popped-to screen shows the tree it built when it was
        opened: the list under a form kept saying "2 items" after the third
        one was saved, with no error to explain it.
        """
        self.app.notify_data_changed(rebuild_current=rebuild_current, source=self.title)

    def _warn_offstage_refresh(self, message: str) -> None:
        """Explain a refresh() that cannot repaint anything — once per screen."""
        if self._warned_offstage_refresh:
            return
        self._warned_offstage_refresh = True
        _log.warning("refresh() rebuilt the tree but nothing displays it: %s", message)

    @overload
    def find(self, widget_id: str) -> Widget | None: ...

    @overload
    def find(self, widget_id: str, kind: type[W]) -> W | None: ...

    def find(self, widget_id: str, kind: type[Widget] | None = None) -> Widget | None:
        """Look up a widget by id inside this screen.

        ``self.find("title", Label)`` is typed ``Label | None``; see
        :meth:`Widget.find <pymobile.core.ui.widget.Widget.find>`.
        """
        return self.root.find(widget_id) if kind is None else self.root.find(widget_id, kind)

    @overload
    def get(self, widget_id: str) -> Widget: ...

    @overload
    def get(self, widget_id: str, kind: type[W]) -> W: ...

    def get(self, widget_id: str, kind: type[Widget] | None = None) -> Widget:
        """Look up a widget that must exist: ``self.get("title", Label).text = "Hi"``.

        Raises :class:`~pymobile.errors.WidgetNotFoundError` (with the closest
        existing ids) instead of returning ``None``.
        """
        return self.root.get(widget_id) if kind is None else self.root.get(widget_id, kind)

    def find_all(self, kind: type[W]) -> list[W]:
        """Every widget of this screen that is an instance of ``kind``."""
        return self.root.find_all(kind)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the screen (title + widget tree)."""
        # The tree first: building it is what translates ``title_key``, so the
        # title read afterwards is the one for the current language.
        tree = self.root.to_dict()
        return {"screen": self.title, **tree}

    # -- events ------------------------------------------------------------
    def on(self, event: str, handler: Callable[[Event], None]) -> Subscription:
        """Subscribe to an application event for as long as this screen lives.

        The subscription is cancelled automatically in :meth:`on_unmount`,
        which is the difference that matters::

            class TimerScreen(Screen):
                def on_mount(self):
                    self.on("pomodoro:tick", self.on_tick)

        With ``app.on()`` the handler of a popped screen stays registered, so
        pushing the screen a second time runs the callback twice and keeps the
        old instance alive. Here that cannot happen.

        The returned :class:`~pymobile.core.events.Subscription` can still be
        cancelled by hand for a one-shot listener.
        """
        if self._app is None:
            raise PyMobileError(
                f"{type(self).__name__}.on() needs a running app",
                hint="Subscribe from on_mount() or later, not from __init__().",
            )
        subscription = self._app.events.on(event, handler)
        self._subscriptions.append(subscription)
        return subscription

    def enqueue_job(self, fn: Callable[[], Any], *, name: str | None = None) -> JobHandle:
        """Run background work bound to this mount of the screen.

        Register success/error callbacks with ``.then(...)`` as usual. Both
        queued and late callbacks are suppressed after unmount, even if this
        same Screen instance is subsequently mounted again. Covered screens
        remain mounted and may receive results. Running Python work cannot be
        interrupted; only delivery and pending work are cancelled.
        """
        if not self.mounted:
            raise PyMobileError("enqueue_job() requires a mounted screen")
        generation = self._job_generation
        handle = self.app.jobs.enqueue(
            fn,
            name=name,
            callback_guard=lambda: self.mounted and self._job_generation == generation,
        )
        self._jobs = [job for job in self._jobs if not job.done]
        self._jobs.append(handle)
        return handle

    def _cancel_jobs(self) -> None:
        self._job_generation += 1
        for handle in self._jobs:
            handle.cancel()
        self._jobs.clear()

    def _cancel_subscriptions(self) -> None:
        """Drop every subscription made through :meth:`on`."""
        for subscription in self._subscriptions:
            subscription.cancel()
        self._subscriptions.clear()

    # -- lifecycle ---------------------------------------------------------
    def on_mount(self) -> None:
        """Called once when the screen is pushed onto the navigator."""

    def on_show(self) -> None:
        """Called every time the screen becomes visible."""

    def on_hide(self) -> None:
        """Called when another screen covers this one."""

    def on_start(self) -> None:
        """Called when a new window adopts a screen that stayed in memory.

        The counterpart of :meth:`on_stop`: the app was never restarted, so
        this is where a paused timer resumes and a restored draft is applied.
        """

    def on_unmount(self) -> None:
        """Called once when the screen is popped."""

    def on_stop(self) -> None:
        """Called when the window goes away but the app keeps running.

        An Activity that is destroyed and recreated — back on the root screen
        followed by a relaunch, a configuration change outside
        ``configChanges``, a low-memory process restart — no longer restarts
        the interpreter (Android 7.0+ keeps the process and PyMobile keeps
        Python alive in it). The screen instead gets this call before the
        window is torn down, and once more on ``on_start`` when a new window
        adopts it.

        Use it for what must survive the gap: a draft, a scroll position, a
        timer that should not keep running while nothing is visible. The
        framework already writes the widget state it tracks (a field's text, a
        switch's position) through :meth:`App.save_state`; override this method
        for the application's own data.
        """

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Screen {self.title!r}>"


class Navigator:
    """A stack of screens with lifecycle dispatch."""

    __slots__ = ("_stack", "_app", "_on_change")

    def __init__(
        self, app: App | None = None, on_change: Callable[[Screen | None], None] | None = None
    ) -> None:
        self._stack: list[Screen] = []
        self._app = app
        self._on_change = on_change

    @property
    def current(self) -> Screen | None:
        """The visible screen, or ``None`` when the stack is empty."""
        return self._stack[-1] if self._stack else None

    @property
    def stack(self) -> Sequence[Screen]:
        """Immutable view of the screen stack, bottom first."""
        return tuple(self._stack)

    @property
    def depth(self) -> int:
        """Number of screens on the stack."""
        return len(self._stack)

    def _prepare(self, screen: ScreenT) -> None:
        """Validate ``screen`` and build its widget tree without touching the stack.

        Every navigation builds the new screen *first*: if ``build()`` raises,
        the current screen is still mounted and visible and the stack is
        unchanged. (``replace()``/``reset()`` used to unmount the old screen
        before building the new one, leaving an empty stack on failure.)
        """
        if not isinstance(screen, Screen):
            raise TypeError(
                f"push() expects a Screen instance, got {type(screen).__name__!r}; "
                f"write app.push(MyScreen()) not app.push({screen!r})"
            )
        if screen in self._stack:
            raise PyMobileError(
                f"screen {screen.title!r} is already on the stack",
                hint="Create new instance: app.push(SettingsScreen())",
            )
        was_detached = screen._detached
        screen._detached = False
        screen._app = self._app
        # Build the widget tree BEFORE lifecycle hooks so on_mount/on_show
        # can safely access widgets created in build() (e.g. self.label).
        try:
            screen.root  # noqa: B018 - builds and validates the tree
        except BaseException:
            screen._app = None
            screen._detached = was_detached
            raise

    def _show_new(self, screen: ScreenT) -> ScreenT:
        """Put an already prepared screen on top and run its lifecycle hooks."""
        self._stack.append(screen)
        screen._is_current = True
        if not screen._mounted:
            screen._mounted = True
            screen._ever_mounted = True
            try:
                screen.on_mount()
            except BaseException:
                if self.current is screen:
                    self._stack.pop()
                    screen._is_current = False
                    screen._mounted = False
                    screen._detached = True
                    screen._cancel_jobs()
                    screen._cancel_subscriptions()
                    screen._stop_widget_work()
                    screen._detach_tree()
                    screen._app = None
                raise
        # on_mount() may have redirected (push/replace/pop/reset); do not run a
        # stale on_show() or emit a duplicate render for a screen that is no
        # longer on top.
        if self.current is not screen:
            return screen
        screen.on_show()
        if self.current is not screen:
            return screen
        _log.debug("show %s (depth=%d)", screen.title, self.depth)
        self._notify()
        return screen

    @staticmethod
    def _discard(screen: Screen) -> None:
        """Unmount a screen that has already been removed from the stack.

        Framework-owned cleanup runs in ``finally``: a raising ``on_unmount``
        hook used to skip :meth:`Screen._cancel_subscriptions` and the
        ``_app = None``, leaving the popped screen subscribed to the event bus
        and holding the whole app alive. The hook's error is not swallowed —
        it propagates to the caller, which logs it and carries on with the
        remaining screens.
        """
        screen._is_current = False
        screen._mounted = False
        screen._detached = True
        screen._cancel_jobs()
        screen._stop_widget_work()
        try:
            screen.on_unmount()
        finally:
            screen._pending_restore = None
            screen._cancel_subscriptions()
            screen._detach_tree()
            # Defer clearing ``screen._app`` until the currently
            # running UI event finishes. A button handler that calls
            # ``self.app.pop()`` and then reads ``self.app`` one more time
            # must not get ``PyMobileError("screen is no longer on the stack")``
            # while its own handler is still on the stack.
            app = screen._app
            if app is not None and getattr(app, "_in_ui_dispatch", 0) > 0:
                app._detach_queue.append(screen)
            else:
                screen._app = None

    def push(self, screen: ScreenT) -> ScreenT:
        """Show ``screen`` on top of the stack."""
        self._prepare(screen)
        previous = self.current
        if previous is not None:
            previous._is_current = False
            try:
                previous.on_hide()
            except BaseException:
                if self.current is previous:
                    previous._is_current = True
                screen._app = None
                screen._detach_tree()
                raise
        try:
            return self._show_new(screen)
        except BaseException:
            if previous is not None and self.current is previous:
                previous._is_current = True
            raise

    def pop(self) -> Screen | None:
        """Remove the top screen and reveal the one below it.

        The root screen is never popped — ``pop()`` returns ``None`` when
        already at the root. It is safe to call ``pop()`` multiple times:
        extra calls on the root are no-ops returning ``None``, not errors.

        Example::

            app.pop()  # goes back
            app.pop()  # safe even if already at root, returns None
        """
        if len(self._stack) <= 1:
            return None
        screen = self._stack.pop()
        screen._is_current = False
        try:
            screen.on_hide()
        except Exception:
            _log.exception("on_hide of %s raised; popping anyway", screen.title)
        # Run the user hook first: it is the documented place for farewell
        # work, and it must still see screen-owned subscriptions alive so
        # ``screen.on(...)`` callbacks fired from the hook are delivered.
        # Cancelling the subscriptions afterwards is safe because no later
        # hook will run on this screen — and _discard() does it even when the
        # hook itself raised.
        try:
            self._discard(screen)
        except Exception:
            _log.exception("on_unmount of %s raised; the screen was still released", screen.title)
        current = self.current
        if current is not None:
            # Data may have changed while a form covered this screen. Snapshot
            # unsaved widget values and drop the cached tree before on_show,
            # then let _notify render it once (preserving edits across pop).
            current._detach_tree(preserve_state=True)
            current._is_current = True
            current.on_show()
            if self.current is not current:
                return screen
        _log.debug("pop %s (depth=%d)", screen.title, self.depth)
        self._notify()
        return screen

    def replace(self, screen: ScreenT) -> ScreenT:
        """Swap the top screen for ``screen``.

        Unlike ``push()``, this does not keep the current screen in the stack —
        useful for login → home transitions where you don't want back to go to login.

        Example::

            # After login, replace login screen with home
            app.navigator.replace(HomeScreen())

            # Or via App shortcut
            app.replace(HomeScreen())
        """
        self._prepare(screen)
        if self._stack:
            top = self._stack.pop()
            top._is_current = False
            try:
                top.on_hide()
            except Exception:
                _log.exception("on_hide of %s raised; replacing anyway", top.title)
            try:
                self._discard(top)
            except Exception:
                _log.exception("on_unmount of %s raised; the screen was still released", top.title)
        return self._show_new(screen)

    def reset(self, screen: ScreenT) -> ScreenT:
        """Clear the stack and start again from ``screen``.

        Useful for logout or switching user accounts — all screens are unmounted
        and the stack starts fresh.

        Example::

            # On logout, reset to login screen
            app.navigator.reset(LoginScreen())
        """
        self._prepare(screen)
        self.dispose()
        return self._show_new(screen)

    def dispose(self) -> None:
        """Hide and unmount every screen, releasing lifecycle resources.

        The visible screen is hidden once, then the stack is unmounted from top
        to bottom. App shutdown uses the same path as reset so subscriptions
        and screen-owned resources cannot survive either operation.
        """
        current = self.current
        if current is not None:
            current._is_current = False
            try:
                current.on_hide()
            except Exception:
                _log.exception("on_hide of %s raised; disposing anyway", current.title)
        # Every screen is unmounted even when one hook raises: stopping the app
        # must not stop at the first broken on_unmount.
        while self._stack:
            screen = self._stack.pop()
            try:
                self._discard(screen)
            except Exception:
                _log.exception(
                    "on_unmount of %s raised; the remaining screens were still released",
                    screen.title,
                )

    def _notify(self) -> None:
        """Tell the app that the visible screen changed."""
        if self._on_change is not None:
            self._on_change(self.current)
