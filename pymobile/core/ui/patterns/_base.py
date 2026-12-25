"""The pattern base class and the shared helpers of the composed widgets."""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from typing import Any

from ..contract import WidgetNode
from ..layout import Column
from ..theme import _readable_on
from ..widget import Widget


def _iso(value: str) -> _dt.date:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("date must have the ISO YYYY-MM-DD shape")
    try:
        parsed = _dt.date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{value!r} is not a valid ISO date") from None
    if parsed.isoformat() != value:
        raise ValueError("date must have the ISO YYYY-MM-DD shape")
    return parsed


def _bind(name: str, function: Callable[..., object], *args: object) -> Callable[[], object]:
    """A zero-argument press handler with a readable name in the serialised tree."""

    def handler() -> object:
        return function(*args)

    handler.__name__ = name
    return handler


class _Pattern(Column):
    __slots__ = ()
    _gates_events = True

    def _batch(self) -> Any:
        screen = self.screen
        return screen.app.batch() if screen is not None and screen.mounted else nullcontext()

    def _replace(self, children: Sequence[Widget], *, notify: bool = True) -> None:
        # Validate before changing the old tree and invalidate just once.
        if any(not isinstance(child, Widget) for child in children):
            raise TypeError("pattern children must be widgets")
        if len({id(child) for child in children}) != len(children):
            raise ValueError("a widget cannot be used twice in a pattern")
        for child in children:
            if child is self or (child.parent is not None and child.parent is not self):
                raise ValueError("child already belongs to a different container")
            ancestor = self.parent
            while ancestor is not None:
                if child is ancestor:
                    raise ValueError("a pattern cannot contain one of its ancestors")
                ancestor = ancestor.parent
        for old in self._children:
            old._parent = None
        self._children = list(children)
        self._repair()
        if notify:
            self.invalidate()

    def _repair(self) -> None:
        for node in self.walk():
            for child in node.children:
                child._parent = node

    def to_dict(self) -> WidgetNode:
        """The serialised node, after closing any holes left by a removed child."""
        self._repair()
        node = super().to_dict()
        if not self.enabled:
            stack = [node]
            while stack:
                child_node = stack.pop()
                child_node["enabled"] = False
                stack.extend(child_node.get("children", []))
        return node


_HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")

#: kind -> (background, text colour, icon name)


def _hex_color(value: object, name: str) -> str:
    """Return ``value`` as an upper-case ``#RRGGBB`` string or raise ValueError."""
    if not isinstance(value, str) or not _HEX_COLOR.fullmatch(value):
        raise ValueError(f"{name} must be a '#RRGGBB' hex string, got {value!r}")
    return value.upper()


def _readable_text(background: str) -> str:
    """Black or white, whichever has higher WCAG contrast on the background."""
    return _readable_on(background)
