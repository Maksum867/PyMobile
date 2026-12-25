"""Module-level constants and helpers of the Tk preview."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from ...log import get_logger
from .flow import flow_lines, line_offset

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk


_log = get_logger("ui.gui")

#: Roughly a phone in portrait, in points.
_WINDOW = (400, 760)

_PALETTE = {
    "bg": "#FFFFFF",
    "chrome": "#F1F3F5",
    "text": "#212121",
    "muted": "#757575",
    "line": "#DFE3E8",
    "surface": "#F5F5F5",
    "primary": "#3F51B5",
    "on_primary": "#FFFFFF",
    "error": "#C62828",
}

#: Containers that simply stack their children vertically in the preview.
#: Widget types the Tk preview draws through the shared extras renderer.
_EXTRA_GUI_KINDS = (
    "Icon",
    "IconButton",
    "AutoComplete",
    "RangeSlider",
    "PageView",
    "Chart",
    "Canvas",
)

_VERTICAL = ("Column", "Container", "SafeArea", "Expanded", "Flexible")


def tkinter_available() -> bool:
    """Whether Tkinter can be imported (a display is a separate question)."""
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return True


def place_flow(frame: Any, cells: list[Any], gap: int, run_gap: int, align: str = "start") -> None:
    """Lay ``cells`` out inside ``frame`` in lines, like the device's ``FlowLayout``.

    Tk has no flow geometry manager, so the cells are ``place()``d by hand from
    their requested sizes and the frame is given the height that results. It runs
    whenever the frame is resized; the height is only written when it changed,
    which is what stops the resulting ``<Configure>`` from calling it forever.
    Any failure is logged and leaves the cells where they were — a preview must
    not die of a layout detail.
    """
    try:
        width = int(frame.winfo_width())
        if width <= 1 or not cells:  # not mapped yet, or nothing to place
            return
        widths = [int(cell.winfo_reqwidth()) for cell in cells]
        heights = [int(cell.winfo_reqheight()) for cell in cells]
        y = 0
        for line in flow_lines(widths, width, gap):
            used = sum(widths[i] for i in line) + gap * (len(line) - 1)
            x = int(line_offset(align, width, used))
            for index in line:
                cells[index].place(x=x, y=y)
                x += widths[index] + gap
            y += max(heights[i] for i in line) + run_gap
        total = max(1, y - run_gap)
        if int(frame.cget("height")) != total:
            frame.configure(height=total)
    except Exception:  # pragma: no cover - defensive, see the docstring
        _log.exception("could not lay out a Wrap")


def skeleton(node: dict[str, Any]) -> tuple[Any, ...]:
    """Structural fingerprint, excluding values supported by in-place patches.

    Two trees with the same skeleton can be patched into one another; anything
    else needs a rebuild. Styles and rebuild-required properties are included.
    """
    props = node.get("props", {})
    # Props that change which Tk widgets exist (a refresh button, swipe
    # buttons) are structure too.
    extra: tuple[Any, ...] = tuple(
        bool(props.get(name))
        for name in ("refreshable", "refreshing", "swipe_left", "swipe_right")
        if name in props
    )
    if node.get("type") == "PageView":
        # Another page is another subtree: it cannot be patched into this one.
        extra += (props.get("value"), props.get("item_count"), props.get("loop"))
    mutable = {
        "Label": {"text"},
        "Button": {"text"},
        "TextInput": {"value", "revision"},
        "SearchBar": {"value"},
        "Switch": {"checked"},
        "Checkbox": {"checked", "text"},
        "Slider": {"value", "minimum", "maximum", "step"},
        "Stepper": {"value"},
        "Dropdown": {"value"},
        "SegmentedButtons": {"value"},
        "BottomNavigation": {"value"},
        "Chip": {"selected", "text"},
        "RadioButton": {"selected", "text"},
        "ProgressBar": {"value", "maximum", "indeterminate"},
        "ProgressText": {"value", "maximum", "text", "fraction", "percent"},
        "Badge": {"text"},
        "Avatar": {"text", "source"},
        "RatingBar": {"rating"},
        "ListTile": {"title", "subtitle", "trailing"},
        "Icon": {"drawing"},
        "IconButton": {"drawing"},
        "Canvas": {"drawing", "background"},
        "Chart": {"drawing", "background", "values"},
        "AutoComplete": {"value", "revision", "options"},
        "RangeSlider": {"low", "high"},
    }.get(node.get("type", ""), set())
    extra += (
        repr(node.get("style", {})),
        tuple((key, repr(value)) for key, value in sorted(props.items()) if key not in mutable),
    )
    return (
        node.get("type"),
        node.get("id"),
        node.get("visible", True),
        extra,
        tuple(skeleton(child) for child in node.get("children", ())),
    )


class _BuildContext(NamedTuple):
    """What a ``_build_*`` method reads about the node it draws."""

    parent: tk.Misc
    node: dict[str, Any]
    kind: str
    props: dict[str, Any]
    style: dict[str, Any]
    enabled: bool
    widget_id: str
    background: str
    pad: int
    tk: Any
