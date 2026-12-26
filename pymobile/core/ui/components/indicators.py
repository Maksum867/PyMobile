"""Progress indicators: bars and progress text."""

from __future__ import annotations

from typing import Any

from ....log import get_logger
from ..widget import Widget
from ._helpers import (
    _alias,
)

_log = get_logger("ui.components")


class ProgressBar(Widget):
    """Determinate or indeterminate progress indicator."""

    type_name = "ProgressBar"
    __slots__ = ("_value", "maximum", "indeterminate")

    def __init__(
        self,
        value: float = 0.0,
        *,
        maximum: float | None = None,
        indeterminate: bool = False,
        **kwargs: Any,
    ) -> None:
        # Alias: max -> maximum (common shorthand); default 100.
        maximum = _alias(kwargs, "max", "maximum", maximum, 100.0)
        super().__init__(**kwargs)
        if maximum <= 0:
            raise ValueError("maximum must be positive")
        self.maximum = maximum
        self.indeterminate = indeterminate
        self._value = 0.0
        self.set_value(value)

    @property
    def value(self) -> float:
        """Current progress; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: float) -> None:
        """How far the bar has filled; assigning it behaves like a progress update."""
        self.set_value(value)

    def set_value(self, value: float) -> None:
        """Set progress, clamped to ``0..maximum``."""
        clamped = max(0.0, min(float(value), self.maximum))
        if clamped != self._value:
            self._value = clamped
            self.invalidate()

    @property
    def fraction(self) -> float:
        """Progress as ``0.0..1.0``."""
        return self._value / self.maximum

    def props(self) -> dict[str, Any]:
        """The serialised props: value, maximum and the indeterminate flag."""
        return {
            **super().props(),
            "value": self._value,
            "maximum": self.maximum,
            "indeterminate": self.indeterminate,
        }


class ProgressText(Widget):
    """A determinate progress bar with a textual label (e.g. "Downloading 42%").

    Combines the value of a :class:`ProgressBar` with text that updates as the
    value changes. ``label`` is a prefix, not the entire displayed text. The
    default ``format`` appends the percentage: ``label="Downloading"`` gives
    ``"Downloading 42%"``, while an empty label gives ``"42%"``. Supplying a
    percentage as the label (for example ``"42%"``) duplicates it. Use
    ``format`` to customize the generated part; it accepts ``value``,
    ``maximum``, ``percent`` and ``fraction``.
    """

    type_name = "ProgressText"
    __slots__ = ("_value", "maximum", "format", "label")

    def __init__(
        self,
        value: float = 0.0,
        *,
        maximum: float | None = None,
        format: str | None = None,
        label: str = "",
        **kwargs: Any,
    ) -> None:
        maximum = _alias(kwargs, "max", "maximum", maximum, 100.0)
        super().__init__(**kwargs)
        if maximum <= 0:
            raise ValueError("maximum must be positive")
        self.maximum = maximum
        # {percent} and {value} are interpolated into the label.
        self.format = format or "{percent}%"
        self.label = label
        self._value = max(0.0, min(float(value), maximum))

    @property
    def value(self) -> float:
        """Current progress; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: float) -> None:
        """How far the bar has filled, clamped to the allowed range."""
        self.set_value(value)

    def set_value(self, value: float) -> None:
        """Move the bar to ``value``, clamped to ``minimum``..``maximum``, and re-render it."""
        clamped = max(0.0, min(float(value), self.maximum))
        if clamped != self._value:
            self._value = clamped
            self.invalidate()

    @property
    def fraction(self) -> float:
        """Progress as ``0.0..1.0``."""
        return self._value / self.maximum

    @property
    def percent(self) -> int:
        """Progress as a whole-number percentage."""
        return round(self.fraction * 100)

    @property
    def text(self) -> str:
        """The formatted label (e.g. ``"42%"`` or ``"Downloading 42%"``)."""
        shown = self._value
        if float(shown).is_integer():
            shown = int(shown)
        body = self.format.format(
            value=shown,
            percent=self.percent,
            maximum=self.maximum,
            fraction=self.fraction,
        )
        return f"{self.label} {body}".strip() if self.label else body

    def props(self) -> dict[str, Any]:
        """The serialised props: the value, the bounds, the format string and the caption."""
        return {
            **super().props(),
            "value": self._value,
            "maximum": self.maximum,
            "format": self.format,
            "label": self.label,
            "text": self.text,
        }


#: Schemes a Link may carry. Data from a server or a text field ends up in
#: ``url`` sooner or later, and everything outside this list — ``javascript:``,
#: ``file:``, ``intent:`` — is a way to run something instead of opening a page.
