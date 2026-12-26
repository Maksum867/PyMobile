"""Navigation and layout patterns: cards, tabs, panels and carousels."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ..components import Button, ButtonVariant, Label
from ..contract import WidgetNode
from ..controls import Icon, IconButton, PageView
from ..drawing import theme_color
from ..layout import Column, Expanded, Row, ScrollView, Wrap
from ..style import Style
from ..widget import Widget, in_build_scope
from ._base import (
    _bind,
    _Pattern,
)


class Card(_Pattern):
    """A themed surface with optional title and action widgets."""

    __slots__ = ("_theme_background",)

    def __init__(
        self,
        *children: Widget,
        title: str = "",
        actions: Sequence[Widget] = (),
        padding: int = 16,
        radius: int = 12,
        elevation: int = 2,
        style: Style | None = None,
        **kwargs: Any,
    ) -> None:
        for name, value in (("padding", padding), ("radius", radius), ("elevation", elevation)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative int")
        base = style or Style()
        self._theme_background = base.background is None
        resolved = base.merge(
            padding=base.padding if base.padding is not None else padding,
            corner_radius=base.corner_radius if base.corner_radius is not None else radius,
            elevation=base.elevation if base.elevation is not None else elevation,
        )
        contents: list[Widget] = list(children)
        if title:
            contents.insert(0, Label(title, style=Style(bold=True, font_size=18)))
        if actions:
            contents.append(Wrap(*actions, spacing=8, run_spacing=8))
        kwargs.setdefault("spacing", 12)
        super().__init__(*contents, style=resolved, **kwargs)

    def to_dict(self) -> WidgetNode:
        """The serialised card, with its title, actions and corner radius."""
        node = super().to_dict()
        if self._theme_background and self.style.background is None:
            node.setdefault("style", {})["background"] = theme_color(self, "SURFACE")
        return node


class TabView(_Pattern):
    """Top tabs with stable keys, label overrides and widget/builder contents.

    Tabs are not nested Screens: the owning Screen renders one active widget.
    A builder creates fresh content; keep its data outside the builder.
    """

    __slots__ = ("_tabs", "_labels", "_value", "_initial_value", "on_select")

    def __init__(
        self,
        tabs: Mapping[str, Widget | Callable[[], Widget]],
        *,
        labels: Mapping[str, str] | None = None,
        value: str | None = None,
        on_select: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if not isinstance(tabs, Mapping) or not tabs:
            raise ValueError("tabs must be a non-empty key/content mapping")
        if any(not isinstance(key, str) or not key.strip() for key in tabs):
            raise ValueError("tab keys must be non-empty strings")
        if any(not isinstance(page, Widget) and not callable(page) for page in tabs.values()):
            raise TypeError("tab contents must be widgets or builders")
        widget_pages = [page for page in tabs.values() if isinstance(page, Widget)]
        if len({id(page) for page in widget_pages}) != len(widget_pages):
            raise ValueError("one content widget cannot belong to two tabs")
        if any(page.parent is not None for page in widget_pages):
            raise ValueError("tab contents must be detached widgets")
        super().__init__(spacing=8, **kwargs)
        self._tabs = dict(tabs)
        self._labels = {key: key for key in tabs}
        if labels is not None:
            self._update_labels(labels)
        self._value = next(iter(tabs)) if value is None else value
        if self._value not in self._tabs:
            raise ValueError("selected tab is not a known key")
        self._initial_value = self._value
        self.on_select = on_select
        self._rebuild(notify=False)

    @property
    def value(self) -> str:
        """The key of the tab that is currently open."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The key of the tab that is currently open."""
        self.select(value)

    def _update_labels(self, labels: Mapping[str, str]) -> None:
        if set(labels) - set(self._tabs):
            raise ValueError("labels contains unknown tab keys")
        self._labels.update({key: str(label) for key, label in labels.items()})

    def set_labels(self, labels: Mapping[str, str]) -> None:
        """Rename the tabs; every key in ``labels`` must already be a tab."""
        self._update_labels(labels)
        self._rebuild()

    def _content(self, key: str) -> Widget:
        page = self._tabs[key]
        result = page() if callable(page) else page
        if not isinstance(result, Widget):
            raise TypeError("tab builder must return a Widget, not a Screen")
        return result

    def _rebuild(self, *, notify: bool = True, content: Widget | None = None) -> None:
        page = self._content(self.value) if content is None else content
        buttons = [
            Button(
                self._labels[key],
                id=f"{self.id}:tab:{key}",
                on_press=_bind("select_tab", self._ui_set_value, key),
                style=Style(
                    background=theme_color(self, "PRIMARY")
                    if key == self.value
                    else theme_color(self, "SURFACE"),
                    color=theme_color(self, "ON_PRIMARY")
                    if key == self.value
                    else theme_color(self, "TEXT"),
                ),
            )
            for key in self._tabs
        ]
        header = ScrollView(Row(*buttons, spacing=4), horizontal=True, id=f"{self.id}:tabs")
        self._replace((header, page), notify=notify)

    def select(self, key: str) -> None:
        """Open the tab called ``key`` and notify ``on_select``."""
        if key not in self._tabs:
            raise ValueError(f"unknown tab key {key!r}")
        if key == self._value:
            return
        page = self._content(key)
        if page.parent is not None and page.parent is not self:
            raise ValueError("tab content already belongs to another container")
        self._value = key
        self._rebuild(content=page)
        if self.on_select is not None and not in_build_scope():
            self.on_select(key)

    def set_value(self, value: str) -> None:
        """Open the tab called ``value`` (the bridge's name for :meth:`select`)."""
        self.select(value)

    def _ui_set_value(self, value: str) -> None:
        if self.enabled:
            self.select(value)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed active tab key across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore active tab silently without firing ``on_select``."""
        key = state.get("value")
        if isinstance(key, str) and key in self._tabs and key != self._value:
            page = self._content(key)
            if page.parent is not None and page.parent is not self:
                return
            self._value = key
            self._rebuild(content=page, notify=False)

    def to_dict(self) -> WidgetNode:
        # Recolor kept tab headers without recreating the content/state.
        """The serialised tab view: the label row, then the open page."""
        header = self.children[0]
        for button, key in zip(header.children[0].children, self._tabs, strict=True):
            object.__setattr__(
                button,
                "style",
                Style(
                    background=theme_color(self, "PRIMARY")
                    if key == self.value
                    else theme_color(self, "SURFACE"),
                    color=theme_color(self, "ON_PRIMARY")
                    if key == self.value
                    else theme_color(self, "TEXT"),
                ),
            )
        return super().to_dict()


Tabs = TabView


class ExpansionPanel(_Pattern):
    """An expandable section with an optional native fade/scale transition."""

    __slots__ = ("title", "_expanded", "_initial_expanded", "on_toggle", "_header", "_content")

    def __init__(
        self,
        title: str,
        *content: Widget,
        expanded: bool = False,
        animated: bool = True,
        animation_duration_ms: int = 220,
        on_toggle: Callable[[bool], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(spacing=8, **kwargs)
        self.title, self._expanded, self.on_toggle = str(title), bool(expanded), on_toggle
        self._initial_expanded = self._expanded
        if not isinstance(animated, bool):
            raise TypeError("animated must be a bool")
        self._header = Button("", on_press=self.toggle, id=f"{self.id}:header")
        self._content = Column(
            *content,
            spacing=8,
            id=f"{self.id}:content",
            visible=self._expanded,
            animate_visibility=animated,
            animation_duration_ms=animation_duration_ms,
        )
        self._sync()
        self._replace((self._header, self._content), notify=False)

    @property
    def expanded(self) -> bool:
        """Whether the panel is open."""
        return self._expanded

    @expanded.setter
    def expanded(self, value: bool) -> None:
        """Whether the panel is open."""
        self.set_expanded(value)

    def _sync(self) -> None:
        self._header._text = ("▾ " if self.expanded else "▸ ") + self.title
        self._content._visible = self.expanded

    def set_expanded(self, value: bool, *, notify: bool = True) -> None:
        """Open or close the panel, rebuilding it and notifying ``on_toggle``."""
        if not isinstance(value, bool):
            raise TypeError("expanded must be a bool")
        if value != self._expanded:
            self._expanded = value
            self._sync()
            self.invalidate()
            if notify and self.on_toggle is not None and not in_build_scope():
                self.on_toggle(value)

    def toggle(self) -> None:
        """Flip the panel between open and closed."""
        if self.enabled:
            self.set_expanded(not self.expanded)

    def capture_state(self) -> dict[str, Any]:
        """Carry expansion state changes across rebuilds."""
        if self._expanded == self._initial_expanded:
            return {}
        return {"expanded": self._expanded}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore expanded state silently without firing ``on_toggle``."""
        expanded = state.get("expanded")
        if isinstance(expanded, bool) and expanded != self._expanded:
            self._expanded = expanded
            self._sync()

    def to_dict(self) -> WidgetNode:
        """The serialised panel, with its title updated to the open state."""
        self._sync()
        return super().to_dict()


class Accordion(_Pattern):
    """A group of ExpansionPanels; by default only one may be open."""

    __slots__ = ("panels", "multiple", "on_change", "_changing")

    def __init__(
        self,
        *panels: ExpansionPanel,
        multiple: bool = False,
        on_change: Callable[[tuple[str, ...]], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if any(not isinstance(panel, ExpansionPanel) for panel in panels):
            raise TypeError("Accordion accepts ExpansionPanel children")
        kwargs.setdefault("spacing", 8)
        super().__init__(*panels, **kwargs)
        self.panels, self.multiple, self.on_change = tuple(panels), bool(multiple), on_change
        self._changing = False
        seen = False
        for panel in panels:
            if panel.expanded and not multiple:
                if seen:
                    panel._expanded = False
                    panel._sync()
                seen = True
            original = panel.on_toggle
            panel.on_toggle = lambda open_, panel=panel, original=original: self._panel_changed(
                panel, open_, original
            )

    @property
    def expanded(self) -> tuple[str, ...]:
        """The ids of the panels that are currently open."""
        return tuple(panel.id for panel in self.panels if panel.expanded)

    def _panel_changed(
        self, panel: ExpansionPanel, open_: bool, original: Callable[[bool], None] | None
    ) -> None:
        if self._changing:
            return
        self._changing = True
        try:
            with self._batch():
                if open_ and not self.multiple:
                    for other in self.panels:
                        if other is not panel:
                            other.set_expanded(False, notify=False)
                if original is not None:
                    original(open_)
                if self.on_change is not None and not in_build_scope():
                    self.on_change(self.expanded)
                self.invalidate()
        finally:
            self._changing = False


class Carousel(_Pattern):
    """Swipeable PageView with buttons and a page indicator, no autoplay timer."""

    __slots__ = ("pager", "on_select", "_indicator", "_previous", "_next")

    def __init__(
        self,
        *pages: Widget,
        item_count: int | None = None,
        builder: Callable[[int], Widget] | None = None,
        value: int = 0,
        loop: bool = False,
        height: int = 180,
        on_select: Callable[[int], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(spacing=8, **kwargs)
        self.on_select = on_select
        self.pager = PageView(
            *pages,
            item_count=item_count,
            builder=builder,
            value=value,
            loop=loop,
            height=height,
            on_select=self._selected,
            id=f"{self.id}:pages",
        )
        self._indicator = Label("", id=f"{self.id}:indicator")
        self._previous = IconButton(
            "back", label="Previous page", on_press=self.previous, id=f"{self.id}:previous"
        )
        self._next = IconButton(
            "forward", label="Next page", on_press=self.next, id=f"{self.id}:next"
        )
        self._sync()
        self._replace(
            (
                self.pager,
                Row(self._previous, self._indicator, self._next, align="center", spacing=12),
            ),
            notify=False,
        )

    @property
    def value(self) -> int:
        """The index of the slide on screen."""
        return self.pager.value

    @value.setter
    def value(self, value: int) -> None:
        """The index of the slide on screen."""
        self.pager.select(value)

    def set_value(self, value: int) -> None:
        """Show the slide at ``value``, clamped to the slides that exist."""
        self.value = value

    def _sync(self) -> None:
        self._indicator._text = f"{self.value + 1} / {self.pager.item_count}"
        self._previous._enabled = self.pager.loop or self.value > 0
        self._next._enabled = self.pager.loop or self.value < self.pager.item_count - 1

    def _selected(self, value: int) -> None:
        self._sync()
        self.invalidate()
        if self.on_select is not None and not in_build_scope():
            self.on_select(value)

    def next(self) -> None:
        """Move to the next slide, wrapping around at the end."""
        if self.enabled:
            self.pager.next()

    def previous(self) -> None:
        """Move to the previous slide, wrapping around at the start."""
        if self.enabled:
            self.pager.previous()

    def to_dict(self) -> WidgetNode:
        """The serialised carousel, showing the current slide."""
        self._sync()
        return super().to_dict()


# --------------------------------------------------------------------------
# Banner, Pagination, TreeView, ColorPicker — built from existing widgets.
# --------------------------------------------------------------------------


_BANNER_STYLES: dict[str, tuple[str, str, str]] = {
    "info": ("#E3F2FD", "#0D47A1", "info"),
    "success": ("#E8F5E9", "#1B5E20", "check"),
    "warning": ("#FFF3E0", "#8D4E00", "info"),
    "error": ("#FDECEA", "#B71C1C", "info"),
}


class Banner(_Pattern):
    """A message that stays on the screen until the user acts on it or closes it.

    ``kind`` picks the colours and icon: ``info``, ``success``, ``warning`` or
    ``error``. ``action_label`` adds a text button; ``dismissible=True`` adds a
    close button that hides the banner.
    """

    __slots__ = ("message", "kind", "on_action", "on_dismiss")

    def __init__(
        self,
        message: str,
        *,
        kind: str = "info",
        action_label: str = "",
        on_action: Callable[[], object] | None = None,
        dismissible: bool = False,
        on_dismiss: Callable[[], object] | None = None,
        **kwargs: Any,
    ) -> None:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("Banner message must be a non-empty string")
        if kind not in _BANNER_STYLES:
            raise ValueError(f"kind must be one of {', '.join(_BANNER_STYLES)}; got {kind!r}")
        background, foreground, icon = _BANNER_STYLES[kind]
        kwargs.setdefault("spacing", 0)
        super().__init__(**kwargs)
        self.message, self.kind = message, kind
        self.on_action, self.on_dismiss = on_action, on_dismiss
        parts: list[Widget] = [
            Icon(icon, size=20, color=foreground, label=kind, id=f"{self.id}:icon"),
            Expanded(Label(message, style=Style(color=foreground), id=f"{self.id}:text")),
        ]
        if action_label:
            parts.append(
                Button(
                    action_label,
                    variant=ButtonVariant.TEXT,
                    on_press=self._act,
                    enabled=on_action is not None,
                    style=Style(color=foreground),
                    id=f"{self.id}:action",
                )
            )
        if dismissible:
            parts.append(
                IconButton(
                    "close",
                    label="Dismiss",
                    color=foreground,
                    on_press=self.dismiss,
                    id=f"{self.id}:dismiss",
                )
            )
        row = Row(
            *parts,
            spacing=8,
            align="center",
            style=Style(background=background, corner_radius=8, padding=12),
            id=f"{self.id}:row",
        )
        self._replace((row,), notify=False)

    @property
    def dismissed(self) -> bool:
        """True while the banner is hidden, whether closed by the user or by code."""
        return not self.visible

    def _act(self) -> None:
        if self.enabled and self.on_action is not None and not in_build_scope():
            self.on_action()

    def show(self) -> None:
        """Show a dismissed banner again; it can be dismissed again afterwards."""
        self.visible = True

    def dismiss(self) -> None:
        """Hide the banner. Does nothing while it is already hidden."""
        if not self.visible:
            return
        self.visible = False
        if self.on_dismiss is not None and not in_build_scope():
            self.on_dismiss()


class Pagination(_Pattern):
    """Previous/next buttons and page numbers, with ``…`` for skipped pages.

    Pages are numbered from 1. ``on_change(page)`` runs whenever the current
    page changes, from a tap or from :meth:`select`.
    """

    __slots__ = ("total_pages", "current", "_initial_current", "siblings", "on_change")

    def __init__(
        self,
        *,
        total_pages: int,
        current: int = 1,
        siblings: int = 1,
        on_change: Callable[[int], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if isinstance(total_pages, bool) or not isinstance(total_pages, int) or total_pages < 1:
            raise ValueError("total_pages must be an integer of at least 1")
        if isinstance(siblings, bool) or not isinstance(siblings, int) or siblings < 0:
            raise ValueError("siblings must be a non-negative integer")
        if (
            isinstance(current, bool)
            or not isinstance(current, int)
            or not (1 <= current <= total_pages)
        ):
            raise ValueError(f"current must be between 1 and {total_pages}, got {current!r}")
        super().__init__(**kwargs)
        self.total_pages, self.current, self.siblings = total_pages, current, siblings
        self._initial_current = current
        self.on_change = on_change
        self._rebuild(notify=False)

    def _numbers(self) -> list[int | None]:
        """Page numbers to show; ``None`` marks a gap of two or more pages."""
        wanted = {1, self.total_pages}
        wanted.update(range(self.current - self.siblings, self.current + self.siblings + 1))
        pages = sorted(page for page in wanted if 1 <= page <= self.total_pages)
        items: list[int | None] = []
        last: int | None = None
        for page in pages:
            if last is not None:
                if page - last == 2:
                    items.append(last + 1)  # one hidden page: show it rather than "…"
                elif page - last > 2:
                    items.append(None)
            items.append(page)
            last = page
        return items

    def _rebuild(self, *, notify: bool = True) -> None:
        controls: list[Widget] = [
            IconButton(
                "back",
                label="Previous page",
                enabled=self.current > 1,
                on_press=self.previous,
                id=f"{self.id}:previous",
            )
        ]
        for item in self._numbers():
            if item is None:
                controls.append(Label("…", style=Style(min_height=48, padding=(4, 14, 4, 14))))
                continue
            current = item == self.current
            controls.append(
                Button(
                    str(item),
                    variant=ButtonVariant.PRIMARY if current else ButtonVariant.TEXT,
                    accessibility_label=f"Page {item}" + (", current" if current else ""),
                    on_press=_bind(f"page {item}", self.select, item),
                    id=f"{self.id}:page-{item}",
                    style=Style(min_width=40, min_height=48, padding=(10, 8, 10, 8)),
                )
            )
        controls.append(
            IconButton(
                "forward",
                label="Next page",
                enabled=self.current < self.total_pages,
                on_press=self.next,
                id=f"{self.id}:next",
            )
        )
        self._replace(
            (Wrap(*controls, spacing=4, run_spacing=4, align="center", id=f"{self.id}:pages"),),
            notify=notify,
        )

    def select(self, page: int) -> None:
        """Show ``page``. Raises ValueError when it is out of range."""
        if (
            isinstance(page, bool)
            or not isinstance(page, int)
            or not (1 <= page <= self.total_pages)
        ):
            raise ValueError(f"page must be between 1 and {self.total_pages}, got {page!r}")
        if page == self.current:
            return
        self.current = page
        self._rebuild()
        if self.on_change is not None and not in_build_scope():
            self.on_change(page)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed page number across rebuilds."""
        if self.current == self._initial_current:
            return {}
        return {"current": self.current}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore page number silently without firing ``on_change``."""
        page = state.get("current")
        if (
            isinstance(page, int)
            and not isinstance(page, bool)
            and 1 <= page <= self.total_pages
            and page != self.current
        ):
            self.current = page
            self._rebuild(notify=False)

    def next(self) -> None:
        """Go to the next page, if there is one."""
        if self.enabled and self.current < self.total_pages:
            self.select(self.current + 1)

    def previous(self) -> None:
        """Go to the previous page, if there is one."""
        if self.enabled and self.current > 1:
            self.select(self.current - 1)
