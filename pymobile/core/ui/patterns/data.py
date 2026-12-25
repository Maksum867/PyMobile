"""Data display patterns: calendars, trees and empty states."""

from __future__ import annotations

import calendar as _calendar
import datetime as _dt
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ...formatting import format_date
from ..components import Button, ButtonVariant, Label
from ..contract import WidgetNode
from ..controls import Icon, IconButton
from ..drawing import positive_int, theme_color
from ..layout import Column, Expanded, Grid, Row
from ..style import Style
from ..widget import Widget, in_build_scope
from ._base import (
    _bind,
    _iso,
    _Pattern,
)
from .navigation import ExpansionPanel


class Calendar(_Pattern):
    """Inline month calendar with locale-aware names and selectable ISO dates.

    ``disabled_date`` receives a datetime.date. Weekday names, if supplied,
    must be Monday..Sunday; ``first_weekday`` rotates the displayed week.
    """

    __slots__ = (
        "_value",
        "_month",
        "minimum",
        "maximum",
        "first_weekday",
        "disabled_date",
        "on_change",
        "on_select",
        "weekday_names",
        "month_names",
        "_range",
    )

    def __init__(
        self,
        value: str = "",
        *,
        month: str | None = None,
        minimum: str | None = None,
        maximum: str | None = None,
        first_weekday: int = 0,
        disabled_date: Callable[[_dt.date], bool] | None = None,
        weekday_names: Sequence[str] | None = None,
        month_names: Sequence[str] | None = None,
        on_change: Callable[[str], None] | None = None,
        on_select: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if (
            isinstance(first_weekday, bool)
            or not isinstance(first_weekday, int)
            or not 0 <= first_weekday <= 6
        ):
            raise ValueError("first_weekday must be an int from 0 (Monday) to 6 (Sunday)")
        if weekday_names is not None and (
            isinstance(weekday_names, str) or len(weekday_names) != 7
        ):
            raise ValueError("weekday_names needs seven Monday..Sunday names")
        if month_names is not None and (isinstance(month_names, str) or len(month_names) != 12):
            raise ValueError("month_names needs twelve month names")
        self.minimum = _iso(minimum) if minimum else None
        self.maximum = _iso(maximum) if maximum else None
        if self.minimum and self.maximum and self.minimum > self.maximum:
            raise ValueError("minimum must not be after maximum")
        self.first_weekday, self.disabled_date, self.on_change = (
            first_weekday,
            disabled_date,
            on_change,
        )
        self.on_select = on_select
        self.weekday_names = tuple(weekday_names) if weekday_names is not None else None
        self.month_names = tuple(month_names) if month_names is not None else None
        self._value = ""
        self._range: tuple[str, str] | None = None
        if value:
            if self.is_disabled(_iso(value)):
                raise ValueError("initial date is disabled or out of bounds")
            self._value = value
        initial = _iso(value) if value else _dt.date.today()
        if self.minimum and initial < self.minimum:
            initial = self.minimum
        if self.maximum and initial > self.maximum:
            initial = self.maximum
        self._month = _iso(month + "-01") if month is not None else initial.replace(day=1)
        kwargs.setdefault("spacing", 8)
        super().__init__(**kwargs)
        self._rebuild(notify=False)

    @property
    def value(self) -> str:
        """The selected date as ``YYYY-MM-DD``, or an empty string."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The selected date as ``YYYY-MM-DD``, or an empty string."""
        self.set_value(value)

    @property
    def month(self) -> str:
        """The month on screen as ``YYYY-MM``."""
        return self._month.isoformat()[:7]

    def is_disabled(self, date: _dt.date) -> bool:
        """Whether ``date`` falls on a disabled day or outside the allowed range."""
        return bool(
            (self.minimum and date < self.minimum)
            or (self.maximum and date > self.maximum)
            or (self.disabled_date is not None and self.disabled_date(date))
        )

    def set_value(self, value: str) -> None:
        """Select an ISO date, refresh the grid and notify ``on_change``."""
        if value:
            parsed = _iso(value)
            if self.is_disabled(parsed):
                raise ValueError("date is disabled or out of bounds")
        if value != self._value:
            self._value = value
            if value:
                self._month = _iso(value).replace(day=1)
            self._rebuild()
            if self.on_change is not None and not in_build_scope():
                self.on_change(value)

    def _choose(self, value: str) -> None:
        if self.enabled:
            self.set_value(value)
            if self.on_select is not None and not in_build_scope():
                self.on_select(value)

    def show_month(self, year: int, month: int) -> None:
        """Scroll the grid to the given month without changing the selection."""
        if isinstance(year, bool) or isinstance(month, bool):
            raise TypeError("year and month must be ints")
        new = _dt.date(year, month, 1)
        if new != self._month:
            self._month = new
            self._rebuild()

    def _shift(self, delta: int) -> None:
        if not self.enabled:
            return
        index = (self._month.year - 1) * 12 + self._month.month - 1 + delta
        if 0 <= index < 9999 * 12:
            year, month = divmod(index, 12)
            self.show_month(year + 1, month + 1)

    def _rebuild(self, *, notify: bool = True) -> None:
        year, month = self._month.year, self._month.month
        title = (
            f"{self.month_names[month - 1]} {year}"
            if self.month_names
            else format_date(self._month, pattern="LLLL y")
        )
        prev = self._month > _dt.date(1, 1, 1) and (
            self.minimum is None or self._month > self.minimum.replace(day=1)
        )
        following = self._month < _dt.date(9999, 12, 1) and (
            self.maximum is None or self._month < self.maximum.replace(day=1)
        )
        header = Row(
            IconButton(
                "back",
                label="Previous month",
                on_press=lambda: self._shift(-1),
                enabled=prev,
                id=f"{self.id}:previous",
            ),
            Expanded(Label(title, style=Style(bold=True), id=f"{self.id}:month")),
            IconButton(
                "forward",
                label="Next month",
                on_press=lambda: self._shift(1),
                enabled=following,
                id=f"{self.id}:next",
            ),
        )
        monday = _dt.date(2026, 9, 28)
        names = self.weekday_names or tuple(
            format_date(monday + _dt.timedelta(days=i), pattern="EEEE")[:2] for i in range(7)
        )
        cells: list[Widget] = [
            Label(
                names[(self.first_weekday + i) % 7],
                style=Style(font_size=12, align="center"),
                id=f"{self.id}:weekday:{i}",
            )
            for i in range(7)
        ]
        weeks = _calendar.Calendar(self.first_weekday).monthdayscalendar(year, month)
        for row_index, week in enumerate(weeks):
            for column, day in enumerate(week):
                if not day:
                    cells.append(Label(" ", id=f"{self.id}:blank:{row_index}:{column}"))
                    continue
                date = _dt.date(year, month, day)
                iso = date.isoformat()
                selected = iso == self.value or (
                    self._range is not None and self._range[0] <= iso <= self._range[1]
                )
                cells.append(
                    Button(
                        str(day),
                        id=f"{self.id}:day:{iso}",
                        enabled=not self.is_disabled(date),
                        on_press=_bind("choose_date", self._choose, iso),
                        style=Style(
                            background=theme_color(self, "PRIMARY")
                            if selected
                            else theme_color(self, "SURFACE"),
                            color=theme_color(self, "ON_PRIMARY")
                            if selected
                            else theme_color(self, "TEXT"),
                            padding=2,
                            min_width=0,
                            min_height=48,
                            font_size=12,
                        ),
                    )
                )
        grid = Grid(*cells, columns=7, row_spacing=2, column_spacing=2, id=f"{self.id}:days")
        self._replace((header, grid), notify=notify)

    def to_dict(self) -> WidgetNode:
        # Fresh locale/theme descriptions, stable explicit ids and unchanged state.
        """The serialised calendar, rebuilt for the month on screen."""
        self._rebuild(notify=False)
        return super().to_dict()


class DateRangePicker(_Pattern):
    """Inline calendar: first tap starts a range, second tap completes it.

    ``value`` is ``(start, end)`` in ISO format; an incomplete range has an
    empty end. ``on_change`` fires for both start and completion. A new tap on
    a completed range starts another one. Reversed programmatic ranges fail.
    """

    __slots__ = (
        "calendar",
        "_value",
        "_initial_value",
        "on_change",
        "_summary",
        "empty_text",
        "clear_label",
    )

    def __init__(
        self,
        start: str = "",
        end: str = "",
        *,
        on_change: Callable[[tuple[str, str]], None] | None = None,
        empty_text: str = "Select a date range",
        clear_label: str = "Clear",
        minimum: str | None = None,
        maximum: str | None = None,
        disabled_date: Callable[[_dt.date], bool] | None = None,
        first_weekday: int = 0,
        month: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(spacing=8, **kwargs)
        self.on_change, self.empty_text, self.clear_label = (
            on_change,
            str(empty_text),
            str(clear_label),
        )
        self.calendar = Calendar(
            minimum=minimum,
            maximum=maximum,
            disabled_date=disabled_date,
            first_weekday=first_weekday,
            month=month,
            on_select=self._date_chosen,
            id=f"{self.id}:calendar",
        )
        self._value = self._normalise((start, end))
        self._initial_value = self._value
        self._summary = Label("", id=f"{self.id}:summary")
        self._sync()
        self._replace(
            (
                self._summary,
                self.calendar,
                Button(clear_label, on_press=self.clear_selection, id=f"{self.id}:clear"),
            ),
            notify=False,
        )

    def _normalise(self, value: Sequence[str]) -> tuple[str, str]:
        if isinstance(value, (str, bytes)) or len(value) != 2:
            raise ValueError("date range needs exactly start and end")
        start, end = value
        if not isinstance(start, str) or not isinstance(end, str):
            raise TypeError("range dates must be ISO strings")
        if end and not start:
            raise ValueError("an end date needs a start date")
        begin = _iso(start) if start else None
        finish = _iso(end) if end else None
        if begin is not None and self.calendar.is_disabled(begin):
            raise ValueError("start date is disabled or out of bounds")
        if finish is not None and self.calendar.is_disabled(finish):
            raise ValueError("end date is disabled or out of bounds")
        if begin and finish:
            if begin > finish:
                raise ValueError("start must not be after end")
            if self.calendar.disabled_date is not None:
                day = begin
                while day < finish:
                    if self.calendar.is_disabled(day):
                        raise ValueError("range includes a disabled date")
                    day += _dt.timedelta(days=1)
        return start, end

    @property
    def value(self) -> tuple[str, str]:
        """The chosen range: one ISO date, or two when both ends are picked."""
        return self._value

    @value.setter
    def value(self, value: Sequence[str]) -> None:
        """The chosen range: one ISO date, or two when both ends are picked."""
        self.set_value(value)

    @property
    def complete(self) -> bool:
        """Whether both ends of the range have been chosen."""
        return bool(self._value[0] and self._value[1])

    def _sync(self) -> None:
        start, end = self.value
        self._summary._text = f"{start} — {end or '…'}" if start else self.empty_text
        self.calendar._value = end or start
        self.calendar._range = (start, end or start) if start else None
        if start:
            self.calendar._month = _iso(end or start).replace(day=1)
        self.calendar._rebuild(notify=False)

    def set_value(self, value: Sequence[str]) -> None:
        """Set the range, refresh the calendar and notify ``on_change``."""
        new = self._normalise(value)
        if new != self._value:
            self._value = new
            self._sync()
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(new)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed date range across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": [self._value[0], self._value[1]]}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore date range silently without firing ``on_change``."""
        raw = state.get("value")
        if (
            isinstance(raw, (list, tuple))
            and len(raw) == 2
            and all(isinstance(item, str) for item in raw)
        ):
            try:
                new = self._normalise(raw)
            except (TypeError, ValueError):
                return
            if new != self._value:
                self._value = new
                self._sync()

    def select_date(self, value: str) -> None:
        """Add an ISO date to the range, which closes it once it has two ends."""
        if not self.enabled:
            return
        _iso(value)
        start, end = self.value
        new = (value, "") if not start or end else (min(start, value), max(start, value))
        self.set_value(new)

    def _date_chosen(self, value: str) -> None:
        try:
            self.select_date(value)
        except (TypeError, ValueError):
            self._sync()
            raise

    def clear_selection(self) -> None:
        """Forget both ends of the range."""
        self.set_value(("", ""))

    def to_dict(self) -> WidgetNode:
        """The serialised picker, with the chosen ends marked in the grid."""
        self._summary._text = (
            f"{self.value[0]} — {self.value[1] or '…'}" if self.value[0] else self.empty_text
        )
        return super().to_dict()


class TreeNode:
    """One entry of a :class:`TreeView`: a label, optional children, open state."""

    __slots__ = ("label", "children", "expanded")

    def __init__(self, label: str, *children: TreeNode, expanded: bool = False) -> None:
        if not isinstance(label, str) or not label.strip():
            raise ValueError("TreeNode label must be a non-empty string")
        if any(not isinstance(child, TreeNode) for child in children):
            raise TypeError("TreeNode children must be TreeNode objects")
        self.label = label
        self.children = children
        self.expanded = bool(expanded)

    def __repr__(self) -> str:
        return f"TreeNode({self.label!r}, children={len(self.children)}, expanded={self.expanded})"


class TreeView(_Pattern):
    """A nested list where nodes with children open and close.

    ``on_select(node)`` runs when the user taps a node without children. Tapping
    a node with children only opens or closes it. ``node.expanded`` tracks the
    current state.
    """

    __slots__ = ("nodes", "on_select")

    def __init__(
        self,
        *nodes: TreeNode,
        on_select: Callable[[TreeNode], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if any(not isinstance(node, TreeNode) for node in nodes):
            raise TypeError("TreeView accepts TreeNode objects")
        kwargs.setdefault("spacing", 4)
        super().__init__(**kwargs)
        self.nodes, self.on_select = tuple(nodes), on_select
        self._replace([self._row(node) for node in nodes], notify=False)

    def _row(self, node: TreeNode) -> Widget:
        if not node.children:
            return Button(
                f"• {node.label}",
                variant=ButtonVariant.TEXT,
                on_press=_bind(f"open {node.label}", self._open, node),
            )
        children = Column(
            *(self._row(child) for child in node.children),
            spacing=4,
            style=Style(margin=(16, 0, 0, 0)),
        )

        def remember(open_: bool, node: TreeNode = node) -> None:
            node.expanded = open_

        return ExpansionPanel(node.label, children, expanded=node.expanded, on_toggle=remember)

    def _open(self, node: TreeNode) -> None:
        if self.enabled and self.on_select is not None and not in_build_scope():
            self.on_select(node)


class EmptyState(_Pattern):
    """A reusable empty/error state with an optional action."""

    __slots__ = ()

    def __init__(
        self,
        title: str = "Nothing here yet",
        *,
        description: str = "",
        icon: str | None = "info",
        action_label: str = "",
        on_action: Callable[[], object] | None = None,
        **kwargs: Any,
    ) -> None:
        children: list[Widget] = []
        if icon:
            children.append(Icon(icon, size=40))
        children.append(Label(title, style=Style(bold=True, font_size=18)))
        if description:
            children.append(Label(description))
        if action_label:
            children.append(Button(action_label, on_press=on_action, enabled=on_action is not None))
        kwargs.setdefault("spacing", 8)
        kwargs.setdefault("cross_align", "center")
        super().__init__(*children, **kwargs)


class Skeleton(_Pattern):
    """Static loading placeholders, with no timers or per-frame bridge traffic."""

    __slots__ = ()

    def __init__(
        self, lines: int = 3, *, line_height: int = 16, width: int | None = None, **kwargs: Any
    ) -> None:
        positive_int(lines, "lines")
        positive_int(line_height, "line_height")
        if width is not None:
            positive_int(width, "width")
        children = []
        for index in range(lines):
            w = width if width is None or index < lines - 1 else max(1, width * 2 // 3)
            children.append(Label(" ", style=Style(width=w, height=line_height, corner_radius=4)))
        kwargs.setdefault("spacing", 8)
        super().__init__(*children, **kwargs)

    def to_dict(self) -> WidgetNode:
        """The serialised placeholder, with one bar per line."""
        node = super().to_dict()
        screen = self.screen
        dark = screen is not None and screen.mounted and screen.app.theme.is_dark
        for child in node.get("children", []):
            child.setdefault("style", {})["background"] = "#33FFFFFF" if dark else "#1F000000"
        return node
