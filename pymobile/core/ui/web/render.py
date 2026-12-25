"""The widget-tree to HTML renderers of the browser preview."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from html import escape
from typing import Any, NamedTuple

from ....log import get_logger
from ..contract import text_value
from ..extras_preview import render_extra_html
from ..registry import preview_renderer
from .css import (
    _SELECTED_CSS,
    _alignment,
    _button_css,
    _css_colour,
    _input_mode,
    _input_type,
    _js_value,
    _style_css,
    _tap_attributes,
)

_log = get_logger("ui.web")


class _RenderContext(NamedTuple):
    """Everything an ``_html_*`` helper reads about the node it draws."""

    node: dict[str, Any]
    kind: str
    props: dict[str, Any]
    style: dict[str, Any]
    css: str
    widget_id: str
    disabled: str
    children: Sequence[Any]
    inner: str


def _render_html_node(node: dict[str, Any]) -> str:
    """Render one serialised widget node (and its children) as HTML.

    The drawing itself lives in the ``_html_*`` helpers below, one per widget
    family; this function keeps the shared prologue, the custom-renderer hook
    and the ``_HTML_RENDERERS`` lookup.
    """
    if not node.get("visible", True):
        return ""

    kind = node.get("type", "Label")
    props = node.get("props", {})
    style = node.get("style", {})
    css = _style_css(style)
    widget_id = escape(str(node.get("id", "")), quote=True)
    disabled = "" if node.get("enabled", True) else " disabled"
    children = node.get("children", ())

    # A project can teach the browser preview how to draw its own widget type.
    custom = preview_renderer(kind, "web")
    if custom is not None:
        try:
            markup = custom(node)
        except Exception as error:  # pragma: no cover - depends on user code
            _log.warning(
                "the web preview renderer for %r failed: %s: %s",
                kind,
                type(error).__name__,
                error,
            )
            return (
                f'<div class="muted">&lt;{escape(kind)}: {escape(type(error).__name__)}&gt;</div>'
            )
        if not isinstance(markup, str):
            raise TypeError(
                f"a web preview renderer must return an HTML string, got {type(markup).__name__}"
            )
        return markup

    inner = "".join(render_html(child) for child in children)
    ctx = _RenderContext(node, kind, props, style, css, widget_id, disabled, children, inner)
    # A helper that draws several kinds keeps one guard per kind, so it returns
    # None for the kinds it did not draw; the table above sends it the right one.
    handler = _HTML_RENDERERS.get(kind)
    if handler is not None:
        markup = handler(ctx)
        if markup is not None:
            return markup

    return f'<div class="muted">&lt;{escape(kind)}&gt;</div>'


def _html_list(ctx: _RenderContext) -> str | None:
    """A List: numbered rows, pull-to-refresh and paging."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    children = ctx.children
    inner = ctx.inner
    if kind == "List":
        # Rows are numbered so List.scroll_to() can find its target, and the
        # pull gesture becomes a button (a mouse cannot pull).
        inner = "".join(
            f'<div class="col" data-row="{index}">{render_html(child)}</div>'
            for index, child in enumerate(children)
        )
        if props.get("refreshable"):
            if props.get("refreshing"):
                head = '<div class="muted refresh">⟳ Refreshing…</div>'
            else:
                head = (
                    f'<button class="w refresh" data-wid="{widget_id}"{disabled} '
                    f"onclick=\"send(this.dataset.wid,'refresh','')\">"
                    "↻ Pull to refresh</button>"
                )
            inner = head + inner

    if kind == "List" and props.get("has_more"):
        # The browser has no "last row became visible" hook wired up: a button
        # stands in for scrolling to the end.
        loaded = int(props.get("loaded", len(children)))
        total = int(props.get("item_count", loaded))
        inner += (
            f'<button class="w" data-wid="{widget_id}" data-seen="{loaded}" '
            f"onclick=\"send(this.dataset.wid,'load_more',this.dataset.seen)\">"
            f"Load more ({loaded} of {total})</button>"
        )

    if kind == "List":
        gap = props.get("spacing", 0)
        align = _alignment(props.get("cross_align"))
        serial = int(props.get("scroll_serial", 0) or 0)
        target = int(props.get("scroll_to", -1) if props.get("scroll_to") is not None else -1)
        extra = f"gap:{gap}px;align-items:{align};{css}"
        return (
            f'<div class="col" data-wid="{widget_id}" data-scroll-to="{target}" '
            f'data-scroll-serial="{serial}" style="{extra}">{inner}</div>'
        )
    return None


def _html_layout(ctx: _RenderContext) -> str | None:
    """The plain containers: Stack and the column-like ones."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    inner = ctx.inner
    if kind == "Stack":
        tap = _tap_attributes(kind, props, widget_id, disabled)
        access = ' role="button" tabindex="0"' if tap else ""
        return f'<div class="stack" style="{css}"{access}{tap}>{inner}</div>'

    if kind in ("Column", "Container", "SafeArea", "RadioGroup"):
        gap = props.get("spacing", 0)
        align = _alignment(props.get("cross_align"))
        extra = f"gap:{gap}px;align-items:{align};{css}"
        tap = _tap_attributes(kind, props, widget_id, disabled)
        if tap:
            # C-3: a tappable container is one touch target. role=button keeps
            # it reachable by keyboard and screen readers, like the phone.
            extra += ";cursor:pointer"
            return f'<div class="col" role="button" tabindex="0" style="{extra}"{tap}>{inner}</div>'
        return f'<div class="col" style="{extra}">{inner}</div>'
    return None


def _html_flow(ctx: _RenderContext) -> str | None:
    """Layouts that flow their children: scroll, row, grid, wrap, flex."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    inner = ctx.inner
    if kind == "ScrollView":
        gap = props.get("spacing", 0)
        horizontal = props.get("horizontal")
        flow = "row" if horizontal else "column"
        overflow = "overflow-x:auto" if horizontal else "overflow-y:auto"
        return (
            f'<div class="col" style="flex-direction:{flow};gap:{gap}px;{overflow};{css}">'
            f"{inner}</div>"
        )

    if kind == "Row":
        gap = props.get("spacing", 0)
        justify = _alignment(props.get("align"))
        align = _alignment(props.get("cross_align")) if props.get("cross_align") else "center"
        tap = _tap_attributes(kind, props, widget_id, disabled)
        if tap:
            css = f"{css};cursor:pointer"
            return (
                f'<div class="row" role="button" tabindex="0" style="gap:{gap}px;'
                f'justify-content:{justify};align-items:{align};{css}"{tap}>{inner}</div>'
            )
        return (
            f'<div class="row" style="gap:{gap}px;justify-content:{justify};'
            f'align-items:{align};{css}">{inner}</div>'
        )

    if kind == "Grid":
        columns = max(1, int(props.get("columns", 2)))
        row_gap = props.get("row_spacing", 0)
        column_gap = props.get("column_spacing", 0)
        return (
            f'<div class="grid" style="grid-template-columns:repeat({columns},1fr);'
            f'row-gap:{row_gap}px;column-gap:{column_gap}px;{css}">{inner}</div>'
        )

    if kind == "Wrap":
        gap = props.get("spacing", 0)
        run_gap = props.get("run_spacing", gap)
        justify = _alignment(props.get("align"))
        return (
            f'<div class="wrap" style="display:flex;flex-wrap:wrap;gap:{run_gap}px {gap}px;'
            f'justify-content:{justify};align-items:flex-start;{css}">{inner}</div>'
        )

    if kind in ("Expanded", "Flexible"):
        flex = int(props.get("flex", 1))
        basis = "0" if props.get("fit", "tight") == "tight" else "auto"
        return f'<div style="flex:{flex} {flex} {basis};min-width:0;{css}">{inner}</div>'
    return None


def _html_ornament(ctx: _RenderContext) -> str | None:
    """Non-interactive decoration: a divider, a spacer, a badge."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "Divider":
        thickness = props.get("thickness", 1)
        inset = props.get("inset", 0)
        colour = text_value(props.get("color", ""))
        colour = "var(--line)" if colour in ("", "#1F000000") else _css_colour(colour)
        if props.get("vertical"):
            return (
                f'<div role="separator" aria-orientation="vertical" '
                f'style="width:{thickness}px;flex-shrink:0;align-self:stretch;'
                f'margin:{inset}px 0;background:{colour};{css}"></div>'
            )
        return (
            f'<hr class="w" style="border-top:{thickness}px solid {colour};'
            f'margin:8px {inset}px;width:calc(100% - {2 * inset}px);{css}">'
        )

    if kind == "Spacer":
        return f'<div style="height:{props.get("size", 8)}px;flex:0 0 auto"></div>'

    if kind == "Badge":
        label = escape(text_value(props.get("text", "")))
        bg = _css_colour(text_value(props.get("background", "var(--primary)")))
        fg = _css_colour(text_value(props.get("color", "#FFFFFF")))
        return (
            f'<span data-wid="{widget_id}" style="align-self:flex-start;'
            "display:inline-block;padding:2px 8px;"
            f'border-radius:999px;background:{bg};color:{fg};font-size:12px;{css}">'
            f"{label}</span>"
        )
    return None


def _html_label(ctx: _RenderContext) -> str | None:
    """A label: its text, transform and overflow."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    # The id is carried through so the browser inspector shows which
    # widget a node is — the same readable ids find() uses.
    text = escape(text_value(props.get("text", "")))
    return f'<div data-wid="{widget_id}" style="{css}">{text}</div>'


def _html_button(ctx: _RenderContext) -> str | None:
    """A button, styled by variant."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    label = escape(text_value(props.get("text", "")))
    look = _button_css(props.get("variant"))
    return (
        f'<button class="w" data-wid="{widget_id}"{disabled} style="{look}{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\">{label}</button>"
    )


def _html_text_field(ctx: _RenderContext) -> str | None:
    """Text entry: the text field and the search bar."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "TextInput":
        value = escape(text_value(props.get("value", "")), quote=True)
        placeholder = escape(text_value(props.get("placeholder", "")), quote=True)
        keyboard = text_value(props.get("keyboard", "text"))
        kind_attr = _input_type(keyboard, bool(props.get("password")))
        submit = ""
        if props.get("on_submit"):
            # The keyboard's action key is Enter in a browser: one submit event
            # per press, and the page does not reload.
            submit = (
                " onkeydown=\"if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();"
                "send(this.dataset.wid,'submit',this.value)}\""
            )
        if props.get("multiline") or keyboard == "multiline":
            body = escape(text_value(props.get("value", "")))
            return (
                f'<textarea class="w" data-wid="{widget_id}" placeholder="{placeholder}"'
                f'{disabled} style="{css}" '
                f"oninput=\"send(this.dataset.wid,'change',this.value)\">{body}</textarea>"
            )
        return (
            f'<input class="w" type="{kind_attr}" data-wid="{widget_id}" value="{value}" '
            f'placeholder="{placeholder}" inputmode="{_input_mode(keyboard)}"{disabled} '
            f'style="{css}"{submit} '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "SearchBar":
        value = escape(text_value(props.get("value", "")), quote=True)
        placeholder = escape(text_value(props.get("placeholder", "")), quote=True)
        return (
            f'<input class="w" type="search" data-wid="{widget_id}" value="{value}" '
            f'placeholder="{placeholder}"{disabled} style="{css}" '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\" "
            f"onkeydown=\"if(event.key==='Enter')send(this.dataset.wid,'search',this.value)\">"
        )
    return None


def _html_choice(ctx: _RenderContext) -> str | None:
    """On/off choices: a switch, a checkbox, a radio button."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Switch":
        checked = " checked" if props.get("checked") else ""
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="checkbox" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'toggle',this.checked?'true':'false')\">"
            f'<span class="muted">{"on" if props.get("checked") else "off"}</span></label>'
        )

    if kind == "Checkbox":
        checked = " checked" if props.get("checked") else ""
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="checkbox" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'toggle',this.checked?'true':'false')\">"
            f"{escape(text_value(props.get('text', '')))}</label>"
        )

    if kind == "RadioButton":
        checked = " checked" if props.get("selected") else ""
        label = escape(text_value(props.get("text", "")))
        return (
            f'<label style="display:flex;gap:8px;align-items:center;{css}">'
            f'<input type="radio" data-wid="{widget_id}"{checked}{disabled} '
            f"onchange=\"send(this.dataset.wid,'press','')\">"
            f"<span>{label}</span></label>"
        )
    return None


def _html_indicator(ctx: _RenderContext) -> str | None:
    """Progress, shown as a bar or as text."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "ProgressBar":
        if props.get("indeterminate"):
            return f'<progress class="w" style="{css}"></progress>'
        maximum = props.get("maximum", 100) or 100
        value = props.get("value", 0)
        return f'<progress class="w" max="{maximum}" value="{value}" style="{css}"></progress>'

    if kind == "ProgressText":
        text = escape(text_value(props.get("text", "")))
        maximum = props.get("maximum", 100) or 100
        value = props.get("value", 0)
        return (
            f'<div data-wid="{widget_id}" style="{css}">'
            f'<progress class="w" max="{maximum}" value="{value}"></progress>'
            f'<div class="muted">{text}</div></div>'
        )
    return None


def _html_media(ctx: _RenderContext) -> str | None:
    """A picture: an image and an avatar."""
    kind = ctx.kind
    props = ctx.props
    style = ctx.style
    css = ctx.css
    widget_id = ctx.widget_id
    if kind == "Image":
        source = escape(text_value(props.get("source", "")), quote=True)
        label = "" if props.get("decorative") else text_value(props.get("accessibility_label", ""))
        alt = escape(label, quote=True)
        hidden = ' aria-hidden="true"' if props.get("decorative") else ""
        # WebPreview embeds safe local assets; other sources use the normal
        # browser loader and retain this unavailable-image fallback.
        onerror = "this.replaceWith(document.createTextNode('[image unavailable]'))"
        fit = props.get("fit", "contain")
        fit = fit if fit in ("contain", "cover", "fill", "none") else "contain"
        height = "100%" if style.get("height") is not None or style.get("aspect_ratio") else "auto"
        return (
            f'<div style="{css}">'
            f'<img data-wid="{widget_id}" src="{source}" alt="{alt}"{hidden} '
            f'style="width:100%;height:{height};object-fit:{fit};display:block" '
            f'onerror="{onerror}">'
            f"</div>"
        )

    if kind == "Avatar":
        text = escape(text_value(props.get("text", "") or "?")[:2].upper())
        source = escape(text_value(props.get("source")), quote=True)
        photo = (
            f'<img src="{source}" alt="" style="position:absolute;inset:0;width:100%;'
            'height:100%;object-fit:cover;border-radius:50%" onerror="this.remove()">'
            if source
            else ""
        )
        size = int(props.get("size", 48) or 48)
        bg = _css_colour(text_value(props.get("background", "var(--primary)")))
        fg = _css_colour(text_value(props.get("color", "#FFFFFF")))
        return (
            f'<div class="avatar" data-wid="{widget_id}" '
            f'style="position:relative;overflow:hidden;flex-shrink:0;align-self:flex-start;'
            f'width:{size}px;height:{size}px;background:{bg};color:{fg};{css}">'
            f"{text}{photo}</div>"
        )
    return None


def _html_range(ctx: _RenderContext) -> str | None:
    """Numeric input along a scale: a slider and a rating bar."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Slider":
        minimum = props.get("minimum", 0)
        maximum = props.get("maximum", 100)
        value = props.get("value", 0)
        return (
            f'<input class="w" type="range" data-wid="{widget_id}" min="{minimum}" '
            f'max="{maximum}" value="{value}"{disabled} style="{css}" '
            f"oninput=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "RatingBar":
        rating = props.get("rating", 0)
        maximum = int(props.get("maximum", 5) or 5)
        stars = "".join(
            f'<button type="button" data-wid="{widget_id}"{disabled} '
            f"onclick=\"send(this.dataset.wid,'change','{i}')\">"
            f"{'★' if i <= float(rating or 0) else '☆'}</button>"
            for i in range(1, maximum + 1)
        )
        return f'<div style="display:flex;gap:2px;{css}">{stars}</div>'
    return None


def _html_options(ctx: _RenderContext) -> str | None:
    """A fixed list of options: a drop-down and segmented buttons."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "Dropdown":
        options = [str(o) for o in (props.get("options") or [])]
        labels = [str(lbl) for lbl in (props.get("labels") or options)]
        # Pad labels in case someone crafted the props by hand.
        while len(labels) < len(options):
            labels.append(options[len(labels)])
        selected = text_value(props.get("value", ""))
        items = "".join(
            f'<option value="{escape(val, quote=True)}"'
            f"{' selected' if val == selected else ''}>{escape(lbl)}</option>"
            for val, lbl in zip(options, labels, strict=False)
        )
        return (
            f'<select class="w" data-wid="{widget_id}"{disabled} style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">{items}</select>"
        )

    if kind == "SegmentedButtons":
        options = [str(o) for o in (props.get("options") or [])]
        labels = [str(lbl) for lbl in (props.get("labels") or options)]
        while len(labels) < len(options):
            labels.append(options[len(labels)])
        selected = text_value(props.get("value", ""))
        buttons = ""
        for val, lbl in zip(options, labels, strict=False):
            active = _SELECTED_CSS if val == selected else ""
            buttons += (
                f'<button class="w" data-wid="{widget_id}"{disabled} '
                f'style="{active}" '
                f"onclick=\"send(this.dataset.wid,'change','{_js_value(val)}')\">"
                f"{escape(lbl)}</button>"
            )
        classes = "seg wrap" if props.get("wrap") else "seg"
        return f'<div class="{classes}" style="{css}">{buttons}</div>'
    return None


def _html_chip(ctx: _RenderContext) -> str | None:
    """A chip, selected or not."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    label = escape(text_value(props.get("text", "")))
    selected = _SELECTED_CSS if props.get("selected") else ""
    return (
        f'<button class="w" data-wid="{widget_id}"{disabled} '
        f'style="border-radius:999px;{selected}{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\">{label}</button>"
    )


def _html_stepper(ctx: _RenderContext) -> str | None:
    """A stepper with its minus and plus buttons."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    value = escape(text_value(props.get("value", 0)))
    return (
        f'<div data-wid="{widget_id}" style="display:flex;gap:8px;align-items:center;{css}">'
        f'<button class="w" style="width:auto"{disabled} '
        f"onclick=\"send(this.parentElement.dataset.wid,'decrement','')\">-</button>"
        f"<span>{value}</span>"
        f'<button class="w" style="width:auto"{disabled} '
        f"onclick=\"send(this.parentElement.dataset.wid,'increment','')\">+</button>"
        f"</div>"
    )


def _html_link(ctx: _RenderContext) -> str | None:
    """A link, with the scheme it was validated for."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    label = escape(text_value(props.get("text", "")))
    url = escape(text_value(props.get("url", "")), quote=True)
    return (
        f'<a class="w" data-wid="{widget_id}" href="{url or "#"}" '
        f'style="{css}" '
        f"onclick=\"event.preventDefault();send(this.dataset.wid,'press','')\">{label}</a>"
    )


def _html_data_table(ctx: _RenderContext) -> str | None:
    """A data table: a header row and one row per record."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    headers = "".join(f"<th>{escape(str(h))}</th>" for h in (props.get("headers") or []))
    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(str(c))}</td>" for c in row) + "</tr>"
        for row in (props.get("rows") or [])
    )
    return (
        f'<table class="w" data-wid="{widget_id}" style="{css}">'
        f"<thead><tr>{headers}</tr></thead><tbody>{rows}</tbody></table>"
    )


def _html_list_tile(ctx: _RenderContext) -> str | None:
    """A list row: leading, title, trailing and its action."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    title = escape(text_value(props.get("title", "")))
    subtitle = escape(text_value(props.get("subtitle", "")))
    trailing = escape(text_value(props.get("trailing", "")))
    # A long press has no mouse equivalent, so the browser preview maps it
    # to the context menu (right click / touch-and-hold), which is what a
    # desktop tester reaches for anyway.
    long_press = (
        " oncontextmenu=\"send(this.dataset.wid,'long_press','');return false\""
        if props.get("long_pressable")
        else ""
    )
    tile = (
        f'<button class="w" data-wid="{widget_id}"{disabled} style="text-align:left;{css}" '
        f"onclick=\"send(this.dataset.wid,'press','')\"{long_press}>"
        f"<div>{title}</div>"
        f'<div class="muted">{subtitle}</div>'
        f'<div class="muted">{trailing}</div></button>'
    )
    if not (props.get("swipe_left") or props.get("swipe_right")):
        return tile
    # No finger to drag with: each swipe direction becomes a button.
    buttons = ""
    for direction, arrow in (("right", "⟶"), ("left", "⟵")):
        if props.get(f"swipe_{direction}"):
            colour = _css_colour(text_value(props.get(f"swipe_{direction}_color", "#757575")))
            buttons += (
                f'<button class="w swipe" data-wid="{widget_id}"{disabled} '
                f'title="swipe {direction}" style="background:{colour}" '
                f"onclick=\"send(this.dataset.wid,'swipe','{direction}')\">{arrow}</button>"
            )
    return f'<div class="row" style="gap:4px;align-items:stretch">{tile}{buttons}</div>'


def _html_bottom_navigation(ctx: _RenderContext) -> str | None:
    """The bottom navigation bar and its tabs."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    options = [str(o) for o in (props.get("options") or [])]
    labels = [str(lbl) for lbl in (props.get("labels") or options)]
    while len(labels) < len(options):
        labels.append(options[len(labels)])
    tabs = []
    for val, lbl in zip(options, labels, strict=False):
        active = val == props.get("value")
        look = _SELECTED_CSS if active else ""
        tabs.append(
            f'<button class="w" data-wid="{widget_id}"{disabled} '
            f'style="flex:1;border-radius:0;{look}" '
            f"onclick=\"send(this.dataset.wid,'change','{_js_value(val)}')\">"
            f"{escape(lbl)}</button>"
        )
    return f'<nav class="row" style="gap:0;{css}">{"".join(tabs)}</nav>'


def _html_dialog(ctx: _RenderContext) -> str | None:
    """A dialog or a sheet rendered as an overlay."""
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    inner = ctx.inner
    title = escape(text_value(props.get("title", "")))
    accessible = escape(text_value(props.get("title") or "Dialog"), quote=True)
    sheet = bool(props.get("sheet"))
    radius = "16px 16px 0 0" if sheet else "12px"
    head = f'<h4 style="margin:0 0 8px">{title}</h4>' if title else ""
    gap = props.get("spacing", 0)
    body = f'<div class="col" style="gap:{gap}px">{inner}</div>'
    classes = "modal-overlay sheet" if sheet else "modal-overlay"
    return (
        f'<div class="{classes}" data-dialog-id="{widget_id}" '
        f"onclick=\"if(event.target===this)send(this.dataset.dialogId,'dismiss','')\">"
        f'<section class="modal-surface" role="dialog" aria-modal="true" '
        f'aria-label="{accessible}" tabindex="-1" style="border-radius:{radius};{css}">'
        f"{head}{body}</section></div>"
    )


def _html_picker(ctx: _RenderContext) -> str | None:
    """The date and the time picker."""
    kind = ctx.kind
    props = ctx.props
    css = ctx.css
    widget_id = ctx.widget_id
    disabled = ctx.disabled
    if kind == "DatePicker":
        value = escape(text_value(props.get("value", "")), quote=True)
        return (
            f'<input type="date" class="w" data-wid="{widget_id}"{disabled} '
            f'value="{value}" style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">"
        )

    if kind == "TimePicker":
        value = escape(text_value(props.get("value", "")), quote=True)
        return (
            f'<input type="time" class="w" data-wid="{widget_id}"{disabled} '
            f'value="{value}" style="{css}" '
            f"onchange=\"send(this.dataset.wid,'change',this.value)\">"
        )
    return None


def _html_extras(ctx: _RenderContext) -> str | None:
    """Widget types the browser preview cannot draw itself."""
    return render_extra_html(ctx.node, render_html, ctx.css)


#: Which helper draws which widget type.


_HTML_RENDERERS: dict[str, Callable[[_RenderContext], str | None]] = {
    "List": _html_list,
    "Stack": _html_layout,
    "Column": _html_layout,
    "Container": _html_layout,
    "SafeArea": _html_layout,
    "RadioGroup": _html_layout,
    "ScrollView": _html_flow,
    "Row": _html_flow,
    "Grid": _html_flow,
    "Wrap": _html_flow,
    "Expanded": _html_flow,
    "Flexible": _html_flow,
    "Divider": _html_ornament,
    "Spacer": _html_ornament,
    "Badge": _html_ornament,
    "Label": _html_label,
    "Button": _html_button,
    "TextInput": _html_text_field,
    "SearchBar": _html_text_field,
    "Switch": _html_choice,
    "Checkbox": _html_choice,
    "RadioButton": _html_choice,
    "ProgressBar": _html_indicator,
    "ProgressText": _html_indicator,
    "Image": _html_media,
    "Avatar": _html_media,
    "Slider": _html_range,
    "RatingBar": _html_range,
    "Dropdown": _html_options,
    "SegmentedButtons": _html_options,
    "Chip": _html_chip,
    "Stepper": _html_stepper,
    "Link": _html_link,
    "DataTable": _html_data_table,
    "ListTile": _html_list_tile,
    "BottomNavigation": _html_bottom_navigation,
    "Dialog": _html_dialog,
    "DatePicker": _html_picker,
    "TimePicker": _html_picker,
    "Icon": _html_extras,
    "IconButton": _html_extras,
    "AutoComplete": _html_extras,
    "RangeSlider": _html_extras,
    "PageView": _html_extras,
    "Chart": _html_extras,
    "Canvas": _html_extras,
}


def render_html(node: dict[str, Any]) -> str:
    """Render a widget node and preserve an explicit screen-reader label."""
    markup = _render_html_node(node)
    props = node.get("props", {})
    label = props.get("accessibility_label") if isinstance(props, dict) else None
    if not isinstance(label, str) or not label.strip() or not markup or node.get("type") == "Image":
        return markup

    aria_label = escape(label.strip(), quote=True)
    kind = node.get("type")
    direct_controls = {
        "Button",
        "IconButton",
        "TextInput",
        "AutoComplete",
        "Switch",
        "Checkbox",
        "Slider",
        "Dropdown",
        "SearchBar",
        "RadioButton",
        "Link",
        "Chip",
    }
    if kind in direct_controls:
        for tag in ("input", "textarea", "button", "select", "a"):
            start = markup.find(f"<{tag} ")
            if start >= 0:
                end = markup.find(">", start)
                if end >= 0:
                    opening = markup[start:end]
                    if "aria-label=" not in opening:
                        return markup[:end] + f' aria-label="{aria_label}"' + markup[end:]
                    return markup
    widget_id = escape(str(node.get("id", "")), quote=True)
    return (
        f'<span role="group" aria-label="{aria_label}" data-wid="{widget_id}" '
        f'style="display:contents">{markup}</span>'
    )
