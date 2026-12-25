"""Static display components: labels, buttons, images, links and avatars."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from ....log import get_logger
from ..contract import WidgetNode
from ..drawing import theme_color
from ..style import Color
from ..theme import _readable_on
from ..widget import Widget, callback_name
from ._helpers import (
    _WINDOWS_DRIVE_PATH,
    _looks_like_image_source,
    _validated_url,
)

_log = get_logger("ui.components")
_warned_missing_sources: set[str] = set()


class Label(Widget):
    """Non-interactive text.

    ``label.text = "5"`` and ``label.set_text("5")`` are equivalent, and both
    redraw the screen on their own.
    """

    type_name = "Label"
    __slots__ = ("_text",)

    def __init__(self, text: str = "", **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._text = "" if text is None else str(text)

    @property
    def text(self) -> str:
        """The displayed text; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The label's text; assigning it re-renders the label."""
        value = "" if value is None else str(value)
        if value != self._text:
            self._text = value
            self.invalidate()

    def set_text(self, text: str) -> None:
        """Replace the displayed text."""
        self.text = text

    def props(self) -> dict[str, Any]:
        """The serialised props: the text after a transform or an overflow rule."""
        return {**super().props(), "text": self._text}


class ButtonVariant:
    """The five button styles every Android app needs.

    ``Button(..., variant=ButtonVariant.DANGER)`` draws a filled button in the
    theme's ``ERROR`` colour; ``TONAL`` a filled surface in ``PRIMARY``;
    ``OUTLINED`` a bordered transparent one; ``TEXT`` a bare label. Plain
    strings are accepted too (``variant="outlined"``), so a project can keep its
    variants in a variable or a config file.
    """

    PRIMARY = "primary"
    TONAL = "tonal"
    OUTLINED = "outlined"
    TEXT = "text"
    DANGER = "danger"

    ALL = (PRIMARY, TONAL, OUTLINED, TEXT, DANGER)


class Button(Widget):
    """A tappable button.

    ``on_press`` may return a value, so ``Button("Back", on_press=self.app.pop)``
    type-checks as is — no ``lambda: self.app.pop()`` wrapper needed.

    ``variant`` picks the visual role (:class:`ButtonVariant`): a primary
    action, a tonal one, an outlined or text button, or a destructive one. It
    used to be impossible to say — ``Style(background=…)`` on a button drew the
    platform's grey button on the phone, so every button looked the same.
    """

    type_name = "Button"
    __slots__ = ("_text", "on_press", "variant")

    def __init__(
        self,
        text: str = "",
        *,
        on_press: Callable[[], object] | None = None,
        variant: str = ButtonVariant.PRIMARY,
        **kwargs: Any,
    ) -> None:
        if not isinstance(variant, str) or variant not in ButtonVariant.ALL:
            raise ValueError(
                f"invalid variant {variant!r}; expected one of "
                f"{', '.join(ButtonVariant.ALL)} (use ButtonVariant.* constants)"
            )
        super().__init__(**kwargs)
        self._text = "" if text is None else str(text)
        self.on_press = on_press
        self.variant = variant

    @property
    def text(self) -> str:
        """The button's label; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The caption on the button; assigning it re-renders the button."""
        value = "" if value is None else str(value)
        if value != self._text:
            self._text = value
            self.invalidate()

    def set_text(self, text: str) -> None:
        """Replace the button's label, mirroring :meth:`Label.set_text`."""
        self.text = text

    def press(self) -> None:
        """Simulate a tap; ignored while the button is disabled."""
        if self.enabled and self.on_press is not None:
            self.on_press()

    def props(self) -> dict[str, Any]:
        """The serialised props: the caption, the variant and the press callback."""
        return {
            **super().props(),
            "text": self._text,
            "on_press": callback_name(self.on_press),
            "variant": self.variant,
        }


#: ``TextInput(keyboard=…)`` values, each mapped to an Android input type on the
#: device and to an ``<input type=…>``/``inputmode`` in the browser preview.


class Image(Widget):
    """An image loaded from a packaged resource, a file path or a URL.

    ``fit`` is contain (whole image), cover (centred crop), fill (stretch), or
    none (intrinsic size, centred and clipped). Constrain width/height to make
    the fitting box explicit. Source-loader support differs by renderer.
    """

    type_name = "Image"
    __slots__ = ("_source", "_fit", "decorative")

    FITS = ("contain", "cover", "fill", "none")

    def __init__(
        self,
        source: str,
        *,
        fit: str = "contain",
        decorative: bool = False,
        accessibility_label: str | None = None,
        **kwargs: Any,
    ) -> None:
        if not isinstance(decorative, bool):
            raise TypeError("decorative must be a bool")
        if decorative and accessibility_label:
            raise ValueError("a decorative image cannot also have an accessibility_label")
        super().__init__(accessibility_label=accessibility_label, **kwargs)
        self.decorative = decorative
        if not source:
            raise ValueError("image source must not be empty")
        if fit not in self.FITS:
            raise ValueError(f"fit must be one of {', '.join(self.FITS)}")

        self._validate_source(source)

        self._source = source
        self._fit = fit

    @property
    def source(self) -> str:
        """The image source URL/path; assigning to it schedules a redraw."""
        return self._source

    @source.setter
    def source(self, value: str) -> None:
        """The image address: ``asset://``, ``file://``, ``http(s)://`` or a data URI."""
        if not value:
            raise ValueError("image source must not be empty")
        self._validate_source(value)
        if value != self._source:
            self._source = value
            self.invalidate()

    @property
    def fit(self) -> str:
        """How the image fits its bounds; assigning schedules a redraw."""
        return self._fit

    @fit.setter
    def fit(self, value: str) -> None:
        """How the picture fills its box: cover, contain, fill, none or scale-down."""
        if value not in self.FITS:
            raise ValueError(f"fit must be one of {', '.join(self.FITS)}")
        if value != self._fit:
            self._fit = value
            self.invalidate()

    def _validate_source(self, source: str) -> None:
        """Validate local paths while allowing web, data and packaged assets.

        A ``file://`` URI is intentionally treated as a local path rather than
        blindly trusted: it remains subject to the same existence/type checks.
        Relative paths that do not exist on the desktop are allowed — they are
        typically assets that only appear inside the APK.
        """
        parsed = urlparse(source)
        if _WINDOWS_DRIVE_PATH.match(source):
            # A drive path is a filename, not a URI: ``urlparse`` split
            # ``C:\\photos\\me.png`` into scheme 'c' and path '\\photos\\me.png',
            # and the rejection below then made the most natural Windows form
            # unusable. Checked on every platform, because the parse is the same
            # everywhere and the result is still just a local path.
            path = Path(source)
        elif parsed.scheme in ("http", "https", "data"):
            return
        elif parsed.scheme == "file":
            if parsed.netloc not in ("", "localhost"):
                raise ValueError("file image URLs must refer to the local machine")
            path_text = unquote(parsed.path)
            # file:///C:/... is parsed as /C:/...; Windows paths must not
            # retain that URI-leading slash before being given to pathlib.
            if (
                os.name == "nt"
                and len(path_text) >= 3
                and path_text[0] == "/"
                and path_text[2] == ":"
            ):
                path_text = path_text[1:]
            path = Path(path_text)
        elif parsed.scheme:
            raise ValueError(f"unsupported image URL scheme: {parsed.scheme!r}")
        else:
            path = Path(source)

        if not path.exists():
            if not path.is_absolute() and parsed.scheme == "":
                if source not in _warned_missing_sources:
                    _warned_missing_sources.add(source)
                    _log.warning(
                        "image source %r was not found on this machine (checked %s); "
                        "assuming it is a packaged asset shipped in the APK",
                        source,
                        path,
                    )
                return
            raise FileNotFoundError(f"Image resource file does not exist: '{source}'")
        if not path.is_file():
            raise IsADirectoryError(
                f"Image resource path points to a directory, not a file: '{source}'"
            )

    def props(self) -> dict[str, Any]:
        """The serialised props: source, fit mode, caption and the decorative flag."""
        props = {**super().props(), "source": self.source, "fit": self.fit}
        if self.decorative:
            props["decorative"] = True
        return props


class Spacer(Widget):
    """Empty flexible space between widgets."""

    type_name = "Spacer"
    __slots__ = ("size",)

    def __init__(self, size: int = 8, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        if size < 0:
            raise ValueError("size must not be negative")
        self.size = size

    def props(self) -> dict[str, Any]:
        """The serialised props: the space the spacer takes."""
        return {**super().props(), "size": self.size}


class Chip(Widget):
    """A small tappable filter/tag (a compact button with a selected state)."""

    type_name = "Chip"
    __slots__ = ("_text", "_selected", "_initial_selected", "on_press")

    def __init__(
        self,
        text: str = "",
        *,
        selected: bool = False,
        on_press: Callable[[], object] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._text = text
        self._selected = selected
        self._initial_selected = selected
        self.on_press = on_press

    @property
    def text(self) -> str:
        """The chip's label; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The caption inside the chip."""
        if value != self._text:
            self._text = value
            self.invalidate()

    @property
    def selected(self) -> bool:
        """Whether the chip is toggled on; assigning schedules a redraw."""
        return self._selected

    @selected.setter
    def selected(self, value: bool) -> None:
        """Whether the chip is in its selected look."""
        self.set_selected(value)

    def set_selected(self, value: bool) -> None:
        """Select or deselect the chip and re-render it."""
        if value != self._selected:
            self._selected = value
            self.invalidate()

    def capture_state(self) -> dict[str, Any]:
        """Carry chip selection changes across rebuilds."""
        if self._selected == self._initial_selected:
            return {}
        return {"selected": self._selected}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore chip selection silently."""
        selected = state.get("selected")
        if isinstance(selected, bool):
            self._selected = selected

    def press(self) -> None:
        """Simulate a tap; ignored while disabled."""
        if self.enabled and self.on_press is not None:
            self.on_press()

    def props(self) -> dict[str, Any]:
        """The serialised props: the caption, the selected state and the press callback."""
        return {
            **super().props(),
            "text": self._text,
            "selected": self._selected,
            "on_press": callback_name(self.on_press),
        }


class Badge(Widget):
    """A small numeric/status pill shown over content (e.g. an unread count)."""

    type_name = "Badge"
    __slots__ = ("_text", "color", "background")

    def __init__(
        self,
        text: str | int = "",
        *,
        color: str | None = None,
        background: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._text = str(text)
        self.color = Color.validate(color) if color is not None else None
        self.background = Color.validate(background) if background is not None else None

    @property
    def text(self) -> str:
        """The badge content; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str | int) -> None:
        """The short text or number on the badge."""
        value = str(value)
        if value != self._text:
            self._text = value
            self.invalidate()

    def to_dict(self) -> WidgetNode:
        """The serialised badge, sized around its text."""
        node = super().to_dict()
        node["style"] = {**{"width": "wrap", "corner_radius": 999}, **node.get("style", {})}
        return node

    def props(self) -> dict[str, Any]:
        """The serialised props: text and the two colours, corrected for contrast."""
        return {
            **super().props(),
            "text": self._text,
            "color": self.color
            or (
                theme_color(self, "ON_PRIMARY")
                if self.background is None
                else _readable_on(self.background, theme_color(self, "SURFACE"))
            ),
            "background": self.background or theme_color(self, "PRIMARY"),
        }


class Link(Widget):
    """A tappable text styled as a hyperlink.

    ``url`` accepts ``http``/``https``/``mailto``/``tel``/``sms``/``geo`` and
    relative paths. Any other scheme is refused when the widget is built: a URL
    that came from a server or a text field should not be able to decide that
    the "link" runs ``javascript:`` — the preview wrote it into ``href`` and a
    tap opened ``intent:`` URLs on the device.
    """

    type_name = "Link"
    __slots__ = ("_text", "url", "on_press")

    def __init__(
        self,
        text: str = "",
        *,
        url: str = "",
        on_press: Callable[[], object] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._text = text
        self.url = _validated_url(url)
        self.on_press = on_press

    @property
    def text(self) -> str:
        """The link's label; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The caption the user sees and taps."""
        if value != self._text:
            self._text = value
            self.invalidate()

    def press(self) -> None:
        """Simulate a tap; ignored while disabled.

        Opens ``url`` through the active platform bridge when one is set.
        """
        if not self.enabled:
            return
        if self.url:
            # This used to import ``pymobile.bridge``, which does not exist,
            # so every Link with a url raised ModuleNotFoundError off-device.
            screen = self.screen
            # _app: the public property raises once the screen is off the stack;
            # a Link tapped on a detached tree must fall through to the bridge.
            app = screen._app if screen is not None else None
            if app is not None:
                app.bridge.open_url(self.url)
            else:
                from ...bridge import get_bridge

                get_bridge().open_url(self.url)
        if self.on_press is not None:
            self.on_press()

    def props(self) -> dict[str, Any]:
        """The serialised props: the caption, the validated URL and the press callback."""
        return {
            **super().props(),
            "text": self._text,
            "url": self.url,
            "on_press": callback_name(self.on_press),
        }


class DataTable(Widget):
    """A simple read-only table of ``headers`` and ``rows``.

    ``rows`` is a list of lists (or tuples) of values. Useful for stats,
    schedules and reference data without pulling in a heavy widget.
    """

    type_name = "DataTable"
    __slots__ = ("headers", "rows")

    def __init__(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[Any]] = (),
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if not headers:
            raise ValueError("headers must not be empty")
        self.headers = [str(h) for h in headers]
        # Both paths fit a row the same way: the constructor used to accept a
        # row with more cells than columns while add_row rejected the very same
        # row, so a table could be built in a state its own method refused to
        # produce (the extra cells render outside the header).
        self.rows: list[list[str]] = [self._fit_row(row) for row in rows]

    def _fit_row(self, row: Sequence[Any]) -> list[str]:
        """Stringify and pad a row to the column count.

        Missing cells become empty strings; a row with more cells than columns
        is a data error and raises, so a misaligned table fails where it is
        built instead of on the phone.
        """
        values = ["" if cell is None else str(cell) for cell in row]
        if len(values) > len(self.headers):
            raise ValueError(
                f"row has {len(values)} cells but the table has {len(self.headers)} "
                "column(s); pass one value per header — missing ones become empty"
            )
        values += [""] * (len(self.headers) - len(values))
        return values

    def add_row(self, row: Sequence[Any]) -> None:
        """Append a row (missing cells become empty strings)."""
        values = self._fit_row(row)
        self.rows.append(values)
        self.invalidate()

    def props(self) -> dict[str, Any]:
        """The serialised props: the header cells and the rows."""
        return {
            **super().props(),
            "headers": list(self.headers),
            "rows": [list(r) for r in self.rows],
        }


class Avatar(Widget):
    """A round image or initial-avatar (e.g. a user's picture or initials).

    The positional argument is *either* initials *or* an image source, and
    ``Avatar`` guesses: a URL, anything with a path separator or an image
    extension is an image, everything else (``"MK"``) is initials. The guess is
    only a convenience — every reading can be stated outright:

    ==============================  ====================================
    ``Avatar("MK")``                initials (guessed)
    ``Avatar("assets/me.png")``     image (guessed)
    ``Avatar(text="A/B")``          initials, whatever the text looks like
    ``Avatar(image="photo")``       image, whatever the path looks like
    ``Avatar("A/B", is_image=False)``  the positional is initials
    ``Avatar("photo", is_image=True)`` the positional is an image source
    ==============================  ====================================

    ``is_image`` is three-valued: ``None`` (the default) guesses, ``True`` and
    ``False`` decide. ``Avatar("MK", image="me.png")`` is a photo that shows
    ``MK`` until it loads; when the positional there looks like a path, pass
    ``is_image=False`` so it is read as those initials.
    """

    type_name = "Avatar"
    __slots__ = ("source", "text", "size", "color", "background")

    def __init__(
        self,
        source: str = "",
        *,
        text: str = "",
        image: str | None = None,
        is_image: bool | None = None,
        size: int = 48,
        color: str | None = None,
        background: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        if size <= 0:
            raise ValueError("size must be positive")
        if is_image is not None and not isinstance(is_image, bool):
            raise TypeError(f"is_image must be True, False or None, got {is_image!r}")
        # Docs: Avatar("MK") is initials. Avatar("MK", image=...) is a photo
        # with a fallback glyph. ``is_image`` settles what the positional is:
        # None guesses from its shape, True/False decide (so "photo" can be a
        # path and "foo/bar" can be initials).
        positional_is_image = _looks_like_image_source(source) if is_image is None else is_image
        if is_image is False and source and text:
            raise ValueError(
                "the positional argument is initials (is_image=False), so text= "
                "cannot be given as well; pass one of them"
            )
        if image is not None:
            if source and positional_is_image:
                raise ValueError("pass either source or image, not both")
            if source and not text:
                text = source
            source = image
        elif source and not text and not positional_is_image:
            text = source
            source = ""
        if not source and not text:
            raise ValueError("Avatar needs a source or a text")
        self.source = source
        self.text = text
        self.size = size
        self.color = Color.validate(color) if color is not None else None
        self.background = Color.validate(background) if background is not None else None

    def to_dict(self) -> WidgetNode:
        """The serialised avatar, sized by its diameter."""
        node = super().to_dict()
        node["style"] = {
            **{"width": self.size, "height": self.size, "corner_radius": self.size / 2},
            **node.get("style", {}),
        }
        return node

    def props(self) -> dict[str, Any]:
        """The serialised props: the photo, the initials, the size and the colours."""
        return {
            **super().props(),
            "source": self.source,
            "text": self.text,
            "size": self.size,
            "color": self.color
            or (
                theme_color(self, "ON_PRIMARY")
                if self.background is None
                else _readable_on(self.background, theme_color(self, "SURFACE"))
            ),
            "background": self.background or theme_color(self, "PRIMARY"),
        }
