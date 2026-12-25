"""The instance surface shared by the Tk preview mixins.

Declared once so each mixin type-checks against the window attributes and
against the helpers that live in a sibling mixin.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk

    from ..app import App


class _GuiSurface:
    """Attributes and cross-mixin helpers of the Tk preview."""

    app: App
    assets: Path
    _tk: Any
    root: Any
    _header: Any
    _title: Any
    _back: Any
    _canvas: Any
    _status: Any
    _snack: Any
    _snack_text: Any
    _snack_close: Any
    _snack_action: Any
    _snack_token: str
    _widgets: dict[str, Any]
    _variables: dict[str, Any]
    _extra_states: dict[str, Any]
    _skeleton: tuple[Any, ...] | None
    _patching: bool
    _closing: bool
    _revisions: dict[str, int]
    _palette: dict[str, str]

    def _build(self, parent: tk.Misc, node: dict[str, Any]) -> None:
        raise NotImplementedError

    def _button_colour(self, button: Any, node: dict[str, Any]) -> None:
        raise NotImplementedError

    def _chip_colour(self, button: Any, node: dict[str, Any]) -> None:
        raise NotImplementedError

    def _colour(self, value: Any, fallback: str) -> str:
        raise NotImplementedError

    def _dispatch(self, widget_id: str, kind: str, value: str) -> None:
        raise NotImplementedError

    def _flex_of(self, node: dict[str, Any]) -> int:
        raise NotImplementedError

    def _font(self, style: dict[str, Any]) -> tuple[Any, ...]:
        raise NotImplementedError

    def _paint_identity(self, canvas: Any, node: dict[str, Any]) -> None:
        raise NotImplementedError

    @staticmethod
    def _paint_stars(frame: Any, rating: Any) -> None:
        raise NotImplementedError

    def _selection(self, frame: Any, props: dict[str, Any], state: str) -> None:
        raise NotImplementedError

    def _show_placeholder(self, entry: tk.Entry, text: str) -> None:
        raise NotImplementedError

    @staticmethod
    def _tile_text(props: dict[str, Any]) -> str:
        raise NotImplementedError

    @property
    def palette(self) -> dict[str, str]:
        raise NotImplementedError
