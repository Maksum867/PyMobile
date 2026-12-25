"""Persistence, secrets and theme of the application."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ._app_support import DATA_CHANGED as DATA_CHANGED
from ._app_support import LIFECYCLE_EVENT as LIFECYCLE_EVENT
from ._app_support import WAKE_EVENT as WAKE_EVENT
from ._app_support import (
    _log,
)
from ._app_surface import _AppSurface
from .api.storage import Storage
from .platform import current_platform
from .ui.theme import Theme


class _AppStateMixin(_AppSurface):
    """Persistence, secrets and theme of the application."""

    @property
    def platform(self) -> str:
        """Name of the runtime platform (``"android"`` or ``"desktop"``)."""
        return str(current_platform())

    @property
    def theme(self) -> Theme:
        """The active application theme."""
        return self._theme

    @property
    def info(self) -> dict[str, str]:
        """Application metadata: name, version, package, platform."""
        return {
            "name": self.name,
            "version": self.version,
            "package": self.package,
            "platform": self.platform,
        }

    @property
    def system_is_dark(self) -> bool | None:
        """The system's light/dark choice, or ``None`` before Android says."""
        return self._system_dark

    @property
    def orientation(self) -> str | None:
        """Last reported window orientation (``"portrait"`` / ``"landscape"``), or ``None``."""
        return self._orientation

    def _apply_system_theme(self, dark: bool) -> None:
        """Follow the system palette, if the app asked to."""
        target = "dark" if dark else "light"
        if self._theme.name == target:
            return
        try:
            self.set_theme(target)
        except (KeyError, ValueError):
            # No counterpart registered: the app's own palette stays.
            _log.debug("no %s palette registered; keeping %s", target, self._theme.name)

    def set_theme(self, theme: str | Theme) -> None:
        """Switch to a registered light/dark palette or install a Theme and redraw.

        A light Theme is retained when switching to dark; unless a dark Theme
        was supplied explicitly, its dark counterpart is derived automatically.
        A Theme named ``dark`` registers an explicit dark counterpart.
        """
        if isinstance(theme, Theme):
            self._register_theme(theme)
        resolved = self._resolve_theme(theme)
        if resolved.name == self._theme.name and resolved._colors == self._theme._colors:
            return
        self._theme = resolved
        self.events.emit("app:theme", source=resolved.name)
        self._refresh_screens()

    def _register_theme(self, theme: Theme) -> None:
        if theme.is_dark:
            self._dark_theme = theme
            self._derive_dark_theme = False
        else:
            self._light_theme = theme
            if self._derive_dark_theme:
                # Preserve the built-in pair only for the built-in light
                # palette, including the absence of extra application colours.
                builtin = Theme.light()
                self._dark_theme = (
                    Theme.dark()
                    if theme.name == builtin.name and theme._colors == builtin._colors
                    else Theme.dark_from(theme)
                )

    def _resolve_theme(self, theme: str | Theme | None) -> Theme:
        """Turn a name/Theme/None into the app's selected palette."""
        if theme is None:
            return self._light_theme
        if isinstance(theme, Theme):
            return theme
        lowered = theme.strip().lower()
        if lowered in ("dark", "dark_mode"):
            return self._dark_theme
        if lowered in ("light", "light_mode", ""):
            return self._light_theme
        raise ValueError(f"unknown theme {theme!r}; use 'light', 'dark' or a Theme object")

    # -- lifecycle ---------------------------------------------------------

    def save_state(self) -> None:
        """Write the state that must survive the window being destroyed.

        Called automatically when the platform reports that the Activity is
        going away and the app stays in memory; call it in ``Screen.on_stop``
        for the application's own data. Two things happen:

        * every screen on the navigator stack gets ``on_stop()`` once, so a
          screen can pause a timer or stash a draft;
        * the widget state the framework tracks — a field's text, a switch's
          position, a dropdown's choice — is written to the app store under
          ``__ui_state__``, keyed by widget id.

        The write goes through :class:`~pymobile.core.api.storage.Storage`, so
        it is a normal, atomic store write, and it is a no-op when ``storage``
        was never touched and nothing is tracked.
        """
        self._persist_widget_state()
        for screen in self.navigator.stack:
            try:
                screen.on_stop()
            except Exception:
                _log.exception("Screen.on_stop failed for %r", screen)

    def _persist_widget_state(self) -> None:
        """Persist tracked widget state, or clear stale entries when emptied."""
        tracked = self._tracked_widget_state()
        if tracked:
            screen_types = {
                str(index): type(screen).__name__
                for index, screen in enumerate(self.navigator.stack)
                if str(index) in tracked
            }
            try:
                ui_store = self._ui_state_store()
                ui_store.set("state", tracked)
                ui_store.set("screens", screen_types)
            except Exception:  # a full disk must not take the window down
                _log.exception("could not save the widget state")
            return
        # Never create a store file when there is nothing to persist, but do
        # remove a previously saved snapshot if the user cleared all fields.
        if not Path(self.storage.path).exists():
            return
        try:
            ui_store = self._ui_state_store()
            if "state" in ui_store:
                ui_store.delete("state")
            if "screens" in ui_store:
                ui_store.delete("screens")
        except Exception:
            _log.exception("could not clear stale widget state")

    def _ui_state_store(self) -> Storage:
        """A namespaced view of the app store for the framework's own state.

        ``pymobile`` as the namespace keeps ``__ui_state__`` out of the app's
        own keys, so iterating ``app.storage`` never shows framework bookkeeping.
        """
        return Storage(self.storage.path, namespace="pymobile")

    def _tracked_widget_state(self) -> dict[str, Any]:
        """Widget values worth restoring, by the screen that holds them.

        The same snapshot a rebuild uses (:meth:`Screen._snapshot_state`), so
        a field keeps what the user typed across a window being destroyed for
        exactly the reasons it keeps it across ``Screen.rebuild()`` — one code
        path, one set of widget ``capture_state`` implementations.
        """
        state: dict[str, Any] = {}
        for index, screen in enumerate(self.navigator.stack):
            try:
                snapshot = screen._snapshot_state()
            except Exception:  # a screen that never built anything
                continue
            if snapshot:
                state[str(index)] = snapshot
        return state

    def _load_saved_state(self) -> bool:
        """Read saved widget state from disk into ``_restore_pending``."""
        if not Path(self.storage.path).exists():
            return False
        try:
            ui_store = self._ui_state_store()
            stored = ui_store.get("state", None)
            screen_types = ui_store.get("screens", None)
        except Exception:
            _log.exception("could not read the saved widget state")
            return False
        if not isinstance(stored, dict):
            return False
        self._restore_pending = dict(stored)
        self._restore_screen_types = (
            {str(k): str(v) for k, v in screen_types.items()}
            if isinstance(screen_types, dict)
            else {}
        )
        return bool(self._restore_pending)

    def restore_state(self) -> None:
        """Apply what :meth:`save_state` wrote, before the first frame.

        Widgets created with an id the store knows get their value back after
        the screen is built, so a relaunch after the window was destroyed
        shows the half-typed form rather than an empty one.
        """
        if not self._load_saved_state():
            return
        if self._apply_saved_state():
            self.schedule_render()

    def _apply_saved_state(self) -> bool:
        """Apply any pending snapshot entries matching currently stacked screens.

        Entries for deeper stack positions (``index >= len(stack)``) stay
        pending so pushing back into the saved flow after process restoration
        still restores those screens; branching to a different screen class at
        ``index >= 1`` discards stale entries at and above that depth.
        """
        pending = self._restore_pending
        if not pending:
            return False
        applied = False
        for index, screen in enumerate(self.navigator.stack):
            key = str(index)
            if key not in pending:
                continue
            expected_type = self._restore_screen_types.get(key)
            if index >= 1 and expected_type is not None and expected_type != type(screen).__name__:
                # User navigated down a different screen branch: drop stale
                # snapshots at this depth and deeper.
                for stale_key in [k for k in list(pending) if k.isdigit() and int(k) >= index]:
                    pending.pop(stale_key, None)
                    self._restore_screen_types.pop(stale_key, None)
                break
            snapshot = pending.pop(key, None)
            self._restore_screen_types.pop(key, None)
            if not isinstance(snapshot, dict) or not snapshot:
                continue
            try:
                if screen._root is None:
                    merged = dict(screen._pending_restore) if screen._pending_restore else {}
                    merged.update(snapshot)
                    screen._pending_restore = merged
                else:
                    screen._restore_state(snapshot)
                applied = True
            except Exception:
                _log.exception("could not restore the state of %r", screen)
        return applied

    def save_secret(self, name: str, value: str) -> bool:
        """Store ``value`` behind the platform keystore (Android) or in memory.

        A ``Storage`` file is plain JSON: an API token written there sits in the
        app's data directory in the clear, inside every backup. This keeps it
        encrypted with a key the Android keystore holds, so only this app on
        this device can read it back.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        if not isinstance(value, str):
            raise TypeError("secret value must be a string")
        return bool(self.bridge.store_secret(name, value))

    def load_secret(self, name: str) -> str | None:
        """The secret stored under ``name``, or ``None``."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        return self.bridge.load_secret(name)

    def delete_secret(self, name: str) -> bool:
        """Forget ``name``; ``False`` when it was not there."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("secret name must be a non-empty string")
        return bool(self.bridge.delete_secret(name))
