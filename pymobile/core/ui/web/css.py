"""CSS and attribute helpers shared by the HTML renderers."""

from __future__ import annotations

from html import escape
from typing import Any

from ....log import get_logger
from ..style import GRADIENT_DIRECTIONS

_log = get_logger("ui.web")


def _input_type(keyboard: str, password: bool) -> str:
    """The ``<input type>`` a ``TextInput(keyboard=…)`` maps to."""
    if password or keyboard == "password":
        return "password"
    return {
        "email": "email",
        "phone": "tel",
        "url": "url",
        "number": "number",
        "decimal": "number",
        "search": "search",
    }.get(keyboard, "text")


def _input_mode(keyboard: str) -> str:
    """``inputmode`` gives a phone browser the right keys where ``type`` cannot."""
    return {
        "email": "email",
        "phone": "tel",
        "url": "url",
        "number": "numeric",
        "decimal": "decimal",
        "search": "search",
    }.get(keyboard, "text")


def _style_css(style: dict[str, Any]) -> str:
    """Translate a serialised Style into inline CSS."""
    parts: list[str] = []
    colour = style.get("color")
    if isinstance(colour, str):
        parts.append(f"color:{_css_colour(colour)}")
    background = style.get("background")
    if isinstance(background, str):
        parts.append(f"background:{_css_colour(background)}")
    if style.get("font_size"):
        parts.append(f"font-size:{style['font_size']}px")
    if style.get("bold"):
        parts.append("font-weight:700")
    if style.get("italic"):
        parts.append("font-style:italic")
    for name, prop in (("padding", "padding"), ("margin", "margin")):
        box = style.get(name)
        if isinstance(box, list) and len(box) == 4:
            left, top, right, bottom = box
            parts.append(f"{prop}:{top}px {right}px {bottom}px {left}px")
    if style.get("corner_radius"):
        parts.append(f"border-radius:{style['corner_radius']}px")
    for key, prop in (
        ("min_width", "min-width"),
        ("max_width", "max-width"),
        ("min_height", "min-height"),
        ("max_height", "max-height"),
    ):
        if style.get(key) is not None:
            parts.append(f"{prop}:{style[key]}px")
    if style.get("aspect_ratio"):
        parts.append(f"aspect-ratio:{style['aspect_ratio']:.4f}")
    for key, prop in (("width", "width"), ("height", "height")):
        value = style.get(key)
        if isinstance(value, int):
            parts.append(f"{prop}:{value}px")
        elif isinstance(value, str) and value in ("match", "fill", "match_parent"):
            parts.append(f"{prop}:100%")
    if style.get("elevation"):
        depth = int(style["elevation"])
        parts.append(f"box-shadow:0 {depth}px {depth * 2}px rgba(0,0,0,.2)")
    # -- surface ----------------------------------------------------------
    if style.get("opacity") is not None:
        parts.append(f"opacity:{float(style['opacity']):.3f}".rstrip("0").rstrip("."))
    gradient = style.get("gradient")
    if isinstance(gradient, dict) and gradient.get("stops"):
        parts.append(f"background:{_gradient_css(gradient)}")
    border = style.get("border")
    if isinstance(border, dict) and border.get("sides"):
        width = border.get("width", 1)
        colour = _css_colour(str(border.get("color", "#E0E0E0")))
        sides = border.get("sides") or []
        if len(sides) == 4:
            parts.append(f"border:{width}px solid {colour}")
        else:
            for side in sides:
                parts.append(f"border-{side}:{width}px solid {colour}")
    # -- type -------------------------------------------------------------
    if style.get("line_height") is not None:
        parts.append(f"line-height:{style['line_height']}px")
    if style.get("letter_spacing") is not None:
        parts.append(f"letter-spacing:{style['letter_spacing']}px")
    if style.get("font_family"):
        # A family list carries its own fallbacks (``Georgia, serif``), so it is
        # written as-is; names with a space are quoted the way CSS wants.
        families = []
        for name in str(style["font_family"]).split(","):
            name = name.strip()
            quoted = " " in name and not name.startswith(("'", '"'))
            families.append(f"'{name}'" if quoted else name)
        parts.append("font-family:" + ",".join(families))
    if style.get("text_transform"):
        parts.append(f"text-transform:{style['text_transform']}")
    if style.get("underline"):
        parts.append("text-decoration-line:underline")
    if style.get("strikethrough"):
        parts.append("text-decoration-line:line-through")
    if style.get("underline") and style.get("strikethrough"):
        parts[-1] = "text-decoration-line:underline line-through"
    if style.get("max_lines"):
        parts.append(f"-webkit-line-clamp:{int(style['max_lines'])}")
        parts.append("display:-webkit-box")
        parts.append("-webkit-box-orient:vertical")
        parts.append("overflow:hidden")
    elif style.get("text_overflow"):
        parts.append(f"text-overflow:{style['text_overflow']}")
        parts.append("white-space:nowrap")
        parts.append("overflow:hidden")
    return ";".join(parts)


def _gradient_css(gradient: dict[str, Any]) -> str:
    """A ``linear-gradient`` aimed the way the serializer recorded it.

    CSS measures the angle from "to top" clockwise, so the direction table of
    :data:`~pymobile.core.ui.style.GRADIENT_DIRECTIONS` is turned into a vector
    and then into that angle — the same arithmetic the Pillow and Java
    renderers do, which is what keeps the preview honest.
    """
    from math import atan2, degrees

    start_x, start_y, end_x, end_y = GRADIENT_DIRECTIONS.get(
        str(gradient.get("direction", "to_bottom")), GRADIENT_DIRECTIONS["to_bottom"]
    )
    angle = (degrees(atan2(end_x - start_x, start_y - end_y)) + 360) % 360
    stops = ", ".join(
        f"{_css_colour(str(colour))} {float(offset) * 100:.4g}%"
        for offset, colour in gradient["stops"]
    )
    return f"linear-gradient({angle:.4g}deg, {stops})"


def _css_colour(value: str) -> str:
    """#AARRGGBB is an Android convention; CSS wants #RRGGBBAA."""
    if len(value) == 9 and value.startswith("#"):
        return f"#{value[3:]}{value[1:3]}"
    return value


def _alignment(value: str | None) -> str:
    return {
        "center": "center",
        "end": "flex-end",
        "space_between": "space-between",
        "stretch": "stretch",
        "start": "flex-start",
    }.get(value or "", "flex-start")


def _js_value(value: str) -> str:
    """Escape ``value`` for embedding inside a single-quoted JS string.

    Inline handlers are plain attributes: the browser decodes HTML entities
    before evaluating the JavaScript, so HTML-escaping alone was never enough
    and an option label like ``O'Reilly`` could close the JS string. This
    escapes the characters that matter inside a ''-quoted JS string first,
    then HTML-escapes the whole thing so the attribute stays well-formed.
    """
    return escape(
        str(value)
        .replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace("\r", "\\r")
        .replace("\n", "\\n"),
        quote=True,
    )


_SELECTED_CSS = (
    "font-weight:700;background:var(--primary);color:var(--on-primary);border-color:var(--primary);"
)

#: Colours of the five ButtonVariant roles in the browser preview.


_BUTTON_VARIANTS = {
    "primary": (
        "background:var(--primary);color:var(--on-primary);border:1px solid var(--primary);"
        "box-shadow:0 1px 3px rgba(0,0,0,.24);"
    ),
    "tonal": (
        "background:var(--bar-bg);"
        "background:color-mix(in srgb,var(--primary) 18%,var(--bar-bg));"
        "color:var(--text);border:1px solid var(--primary);"
    ),
    "outlined": "background:transparent;color:var(--primary);border:1px solid var(--primary);",
    "text": "background:transparent;color:var(--primary);border:1px solid transparent;",
    "danger": (
        "background:#C62828;color:#fff;border:1px solid #C62828;"
        "box-shadow:0 1px 3px rgba(0,0,0,.24);"
    ),
}


def _button_css(variant: object) -> str:
    """The preview look of a button variant (P1: every button was the same grey)."""
    name = str(variant or "primary").lower()
    return _BUTTON_VARIANTS.get(name, _BUTTON_VARIANTS["primary"]) + "border-radius:10px;"


def _tap_attributes(kind: str, props: dict[str, Any], widget_id: str, disabled: str) -> str:
    """``onclick``/``oncontextmenu`` for a container that has a tap handler (C-3).

    Empty when the container is not tappable, so a plain layout stays inert.
    The event is sent for the container's own id, which is how ``press()`` —
    and therefore a long press, a test and the device — finds the handler.
    """
    if not (props.get("on_press") or props.get("on_long_press")):
        return ""
    parts = []
    if props.get("on_press"):
        parts.append("onclick=\"send(this.dataset.wid,'press','')\"")
    if props.get("on_long_press"):
        parts.append("oncontextmenu=\"send(this.dataset.wid,'long_press','');return false\"")
    if disabled:
        parts.append('aria-disabled="true"')
    return f' data-wid="{widget_id}"' + (" " + " ".join(parts) if parts else "")
