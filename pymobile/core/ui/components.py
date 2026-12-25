"""Leaf UI components.

Each class is a small declarative node: it validates its own inputs, exposes
its state through plain attributes and serialises itself. Interaction is
reported through callbacks and, when the widget is mounted on a screen, through
the application event bus.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TypeVar, cast
from urllib.parse import unquote, urlparse

from ...deprecation import ALIASES_DEPRECATED_IN, ALIASES_REMOVED_IN, warn_deprecated
from ...log import get_logger
from .contract import WidgetNode
from .drawing import theme_color
from .style import Color
from .theme import _readable_on
from .widget import Container, Widget, callback_name, in_build_scope

_log = get_logger("ui.components")
_warned_missing_sources: set[str] = set()

__all__ = [
    "Label",
    "Button",
    "TextInput",
    "Image",
    "Switch",
    "ProgressBar",
    "Spacer",
    "Slider",
    "Checkbox",
    "RatingBar",
    "Dropdown",
    "Chip",
    "Badge",
    "Stepper",
    "SearchBar",
    "RadioButton",
    "RadioGroup",
    "SegmentedButtons",
    "ProgressText",
    "Link",
    "DataTable",
    "Avatar",
]

_WINDOWS_DRIVE_PATH = re.compile(r"^[A-Za-z]:[\\/]")


def _parse_options(options: Sequence[Any]) -> tuple[list[str], list[str]]:
    """Normalise selection-widget options into parallel ``(values, labels)``.

    ``Dropdown``/``SegmentedButtons``/``BottomNavigation`` previously
    treated every option as both value and label, which breaks i18n — a
    translated label sent back from the front end would not match any value
    after a language switch. Accepting ``(value, label)`` pairs keeps the
    internal value stable while showing a localised label. A plain string
    ``"x"`` is shorthand for ``("x", "x")``.
    """
    if isinstance(options, Mapping):
        # A whole mapping is the same shorthand as a list of single-item ones:
        # ``SegmentedButtons({"all": "All", "mine": "Mine"})``.
        options = list(options.items())
    if not options:
        raise ValueError(
            "options must not be empty; pass at least one option, "
            "e.g. options=['Item 1', 'Item 2'] or options=[('home', 'Home')]"
        )
    values: list[str] = []
    labels: list[str] = []
    for opt in options:
        if isinstance(opt, str):
            values.append(opt)
            labels.append(opt)
        elif isinstance(opt, Mapping) and len(opt) == 1:
            # ``{"all": "All"}`` — the shape ``MultiSelect`` and ``TabView``
            # already accept. SegmentedButtons used to read only the key, so a
            # localised label silently turned into its internal value.
            key, label = next(iter(opt.items()))
            if not isinstance(key, str) or not isinstance(label, str):
                raise ValueError(
                    f"options must be strings, (value, label) pairs or single-item "
                    f"{{value: label}} mappings of strings, got {opt!r}"
                )
            values.append(key)
            labels.append(label)
        elif (
            isinstance(opt, (tuple, list))
            and len(opt) == 2
            and isinstance(opt[0], str)
            and isinstance(opt[1], str)
        ):
            values.append(opt[0])
            labels.append(opt[1])
        else:
            raise ValueError(
                f"options must be strings or (value, label) pairs of strings, got {opt!r}"
            )
    return values, labels


_AliasT = TypeVar("_AliasT")


def _alias(
    kwargs: dict[str, Any],
    alias: str,
    name: str,
    value: _AliasT | None,
    default: _AliasT,
) -> _AliasT:
    """Resolve a deprecated shorthand keyword (``max=`` for ``maximum=``).

    ``value`` is ``None`` when the full name was not passed. Comparing with the
    default instead (``if maximum != 100``) let ``Slider(minimum=0, min=10)``
    through silently, because the explicit ``0`` looked like "not passed".

    The shorthand still works but warns: two spellings of one argument become
    permanent the day the API is frozen, so ``name`` is the canonical one.
    """
    if alias in kwargs:
        if value is not None:
            raise ValueError(f"pass either {name} or {alias}, not both")
        # Blame the application: _alias <- the widget's __init__ <- the caller.
        warn_deprecated(
            f"{alias}=",
            f"{name}=",
            since=ALIASES_DEPRECATED_IN,
            removal=ALIASES_REMOVED_IN,
            stacklevel=3,
        )
        return cast(_AliasT, kwargs.pop(alias))
    return default if value is None else value


def _deprecated_on_change(on_select: object, on_change: object, *, exclusive: bool = True) -> None:
    """``on_change=`` of a selection widget: an alias of ``on_select=``, deprecated.

    Widgets that pick one option of several (``Dropdown``, ``SegmentedButtons``,
    ``BottomNavigation``) say ``on_select``; ``on_change`` stays the canonical
    name for widgets that report a *value* (``TextInput``, ``Slider`` …).
    """
    if on_change is None:
        return
    if exclusive and on_select is not None:
        raise ValueError("pass either on_select or on_change, not both")
    # Blame the application: this <- the widget's __init__ <- the caller.
    warn_deprecated(
        "on_change=",
        "on_select=",
        since=ALIASES_DEPRECATED_IN,
        removal=ALIASES_REMOVED_IN,
        stacklevel=3,
    )


def _as_checked(value: object) -> bool:
    """Coerce a stored/JSON value into a toggle state.

    The serialised prop is always a real boolean, so the phone (``optBoolean``)
    and the previews cannot disagree about it. A string that names a state is
    honoured — ``"false"``, ``"no"``, ``"off"``, ``"0"`` are off — because a
    value read back from JSON or the store is commonly a string; anything else
    falls back to Python truthiness.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().casefold()
        if lowered in ("false", "0", "no", "off", ""):
            return False
        if lowered in ("true", "1", "yes", "on"):
            return True
    return bool(value)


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
KEYBOARD_TYPES = {
    "text": "text",
    "email": "email",
    "phone": "phone",
    "number": "number",
    "decimal": "decimal",
    "url": "url",
    "password": "password",
    "search": "search",
    "multiline": "multiline",
}

#: What the keyboard's action key says; ``None`` keeps the platform default
#: (a newline for a multiline field, "Done" otherwise).
IME_ACTIONS = ("done", "go", "next", "search", "send", "previous", "none")


class TextInput(Widget):
    """Single- or multi-line text field.

    ``keyboard`` picks the soft keyboard the field asks for (``"email"``,
    ``"number"``, ``"phone"``, ``"url"``, ``"decimal"``, ``"search"``,
    ``"password"``), ``ime_action`` the label of its action key, and
    ``on_submit`` fires when that key is pressed — the Enter key on a desktop
    preview, the ⌨ action on a phone. ``submit()`` triggers it from code.
    """

    type_name = "TextInput"
    __slots__ = (
        "_value",
        "_initial_value",
        "placeholder",
        "multiline",
        "password",
        "max_length",
        "on_change",
        "on_submit",
        "keyboard",
        "ime_action",
        "_revision",
    )

    def __init__(
        self,
        value: str = "",
        *,
        placeholder: str = "",
        multiline: bool = False,
        password: bool = False,
        max_length: int | None = None,
        on_change: Callable[[str], None] | None = None,
        on_submit: Callable[[str], object] | None = None,
        keyboard: str | None = None,
        ime_action: str | None = None,
        **kwargs: Any,
    ) -> None:
        # Deprecated alias: maxlength (HTML style) -> max_length
        if "maxlength" in kwargs:
            if max_length is not None:
                raise ValueError("pass either max_length or maxlength, not both")
            warn_deprecated(
                "maxlength=",
                "max_length=",
                since=ALIASES_DEPRECATED_IN,
                removal=ALIASES_REMOVED_IN,
                stacklevel=2,
            )
            max_length = kwargs.pop("maxlength")
        super().__init__(**kwargs)
        if keyboard is not None:
            if not isinstance(keyboard, str) or keyboard.lower() not in KEYBOARD_TYPES:
                raise ValueError(
                    f"invalid keyboard {keyboard!r}; expected one of: " + ", ".join(KEYBOARD_TYPES)
                )
            keyboard = keyboard.lower()
            # ``password`` and ``multiline`` keep working as they always did; a
            # keyboard that contradicts them is a mistake worth naming rather
            # than silently preferring one of the two.
            if keyboard == "password" and multiline:
                raise ValueError("a multiline field cannot use the password keyboard")
            if keyboard != "password" and password:
                raise ValueError("password=True and keyboard=… disagree; pick one")
            if keyboard != "multiline" and multiline:
                raise ValueError("multiline=True and keyboard=… disagree; pick one")
            password = password or keyboard == "password"
            multiline = multiline or keyboard == "multiline"
        if ime_action is not None:
            if not isinstance(ime_action, str) or ime_action.lower() not in IME_ACTIONS:
                raise ValueError(
                    f"invalid ime_action {ime_action!r}; expected one of: " + ", ".join(IME_ACTIONS)
                )
            ime_action = ime_action.lower()
            if ime_action != "none" and on_submit is None:
                # The key would be relabelled and then do nothing, which reads
                # as a broken button rather than a missing callback.
                raise ValueError(
                    f"ime_action={ime_action!r} relabels the keyboard's action key; "
                    "pass on_submit=… so that key does something"
                )
        if max_length is not None and max_length <= 0:
            raise ValueError("max_length must be positive")
        # None means "empty field", not the four characters of str(None): the
        # device reads the prop with optString(…, "") and showed an empty box
        # while the previews displayed "None".
        initial = "" if value is None else str(value)
        # The limit applies to the initial value too (README: "extra
        # characters are trimmed automatically"); it used to be kept whole.
        self._value = initial if max_length is None else initial[:max_length]
        self._initial_value = self._value
        self.placeholder = placeholder
        self.multiline = multiline
        self.password = password
        self.max_length = max_length
        self.on_change = on_change
        self.on_submit = on_submit
        self.keyboard = keyboard
        self.ime_action = ime_action
        # Bumped whenever the value is changed by code rather than by typing,
        # so the device renderer knows to apply it even to a focused field.
        self._revision = 0

    @property
    def value(self) -> str:
        """The current text; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The text in the field; assigning it behaves like a user edit."""
        self.set_value(value)

    def set_value(self, value: str) -> None:
        """Update the text, truncating to ``max_length`` and notifying listeners."""
        self._apply(value, from_ui=False)

    def _ui_set_value(self, value: str) -> None:
        """Apply text typed on the device (an echo, not a programmatic change).

        A disabled field takes no input: the event may have been queued before
        the widget was disabled, or delivered by a front end that does not
        model ``enabled`` itself (the browser preview posts raw events). The
        public ``value`` setter still works — ``enabled`` gates the user, not
        the program.
        """
        if not self.enabled:
            return
        self._apply(value, from_ui=True)

    def _apply(self, value: str, *, from_ui: bool) -> None:
        value = "" if value is None else str(value)
        typed = value
        if self.max_length is not None:
            value = value[: self.max_length]
        if value == self._value:
            if from_ui and value != typed:
                # Truncated input: the field shows more than the value holds.
                self._revision += 1
                self.invalidate()
            return
        if not from_ui or value != typed:
            self._revision += 1
        self._value = value
        self.invalidate()
        if self.on_change is not None and not in_build_scope():
            self.on_change(value)

    def clear(self) -> None:
        """Empty the field (also while it has focus on the device)."""
        self.set_value("")

    def capture_state(self) -> dict[str, Any]:
        """Keep edits (including clearing a prefilled field) across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore saved text silently without firing ``on_change``."""
        value = state.get("value")
        if not isinstance(value, str):
            return
        if self.max_length is not None:
            value = value[: self.max_length]
        if value != self._value:
            self._value = value
            self._revision += 1

    def submit(self) -> None:
        """Run the submit handler as the keyboard's action key would.

        A disabled field does not submit: the key is not reachable from the
        device either, and a stale handler firing would be a surprise.
        """
        if not self.enabled or self.on_submit is None:
            return
        self.on_submit(self._value)

    def props(self) -> dict[str, Any]:
        """The serialised props: value, placeholder, keyboard, submit action and limits."""
        return {
            **super().props(),
            "value": self._value,
            "placeholder": self.placeholder,
            "multiline": self.multiline,
            "password": self.password,
            "max_length": self.max_length,
            "on_change": callback_name(self.on_change),
            "on_submit": callback_name(self.on_submit),
            "keyboard": self.keyboard or ("multiline" if self.multiline else "text"),
            "ime_action": self.ime_action,
            "revision": self._revision,
        }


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


class Switch(Widget):
    """A binary on/off toggle."""

    type_name = "Switch"
    __slots__ = ("_checked", "_initial_checked", "on_toggle")

    def __init__(
        self,
        checked: bool = False,
        *,
        on_toggle: Callable[[bool], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._checked = _as_checked(checked)
        self._initial_checked = self._checked
        self.on_toggle = on_toggle

    def toggle(self) -> bool:
        """Flip the state and return the new value (a disabled switch is left alone)."""
        if not self.enabled:
            return self._checked
        self.set_checked(not self.checked)
        return self.checked

    def capture_state(self) -> dict[str, Any]:
        """Carry user toggle changes (both on and off) across rebuilds."""
        if self._checked == self._initial_checked:
            return {}
        return {"checked": self._checked}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore a saved toggle state silently without firing ``on_toggle``."""
        checked = state.get("checked")
        if isinstance(checked, bool):
            self._checked = checked

    @property
    def checked(self) -> bool:
        """Whether the switch is on; assigning to it schedules a redraw."""
        return self._checked

    @checked.setter
    def checked(self, value: bool) -> None:
        """Whether the switch is on; assigning it behaves like a user toggle."""
        self.set_checked(value)

    def set_checked(self, checked: bool) -> None:
        """Set the state, notifying listeners only on a real change.

        The value is normalised by :func:`_as_checked`, so the serialised prop
        is a real boolean: a ``"false"`` string (a value read back from JSON or
        the store) is truthy in Python but ``optBoolean`` on the device reads it
        as *false*, so the switch looked on in the previews and off on the
        phone. ``"false"``/``"no"``/``"off"``/``"0"`` now mean off on both.
        """
        checked = _as_checked(checked)
        if checked != self._checked:
            self._checked = checked
            self.invalidate()
            if self.on_toggle is not None and not in_build_scope():
                self.on_toggle(checked)

    def props(self) -> dict[str, Any]:
        """The serialised props: the on/off state and the toggle callback."""
        return {
            **super().props(),
            "checked": self._checked,
            "on_toggle": callback_name(self.on_toggle),
        }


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


class Slider(Widget):
    """A draggable numeric input (Android SeekBar).

    ``slider.value`` ranges between ``minimum`` and ``maximum`` (both inclusive)
    and is snapped to ``step`` when one is given. ``on_change`` fires on every
    genuine value change.
    """

    type_name = "Slider"
    __slots__ = ("_value", "_initial_value", "minimum", "maximum", "step", "on_change")

    def __init__(
        self,
        value: float = 0.0,
        *,
        minimum: float | None = None,
        maximum: float | None = None,
        step: float | None = None,
        on_change: Callable[[float], None] | None = None,
        **kwargs: Any,
    ) -> None:
        # Aliases: min -> minimum (default 0), max -> maximum (default 100)
        minimum = _alias(kwargs, "min", "minimum", minimum, 0.0)
        maximum = _alias(kwargs, "max", "maximum", maximum, 100.0)
        super().__init__(**kwargs)
        if maximum <= minimum:
            raise ValueError(
                f"maximum ({maximum}) must be greater than minimum ({minimum}); did you swap them?"
            )
        if step is not None and step <= 0:
            raise ValueError("step must be positive")
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.on_change = on_change
        # Set the initial value directly so the constructor never fires the
        # on_change callback (a listener should observe user edits, not setup).
        self._value = self._normalise(value)
        self._initial_value = self._value

    def _normalise(self, value: float) -> float:
        """Clamp ``value`` to the range and snap to ``step`` (no side effects).

        Both endpoints are inclusive: ``maximum`` stays reachable even when it
        does not lie on the step grid (``Slider(0, maximum=10, step=3)`` can be
        set to 10, not just 9) — the same rule RangeSlider and the native
        renderer already follow.
        """
        clamped = max(self.minimum, min(float(value), self.maximum))
        if self.step is None:
            return clamped
        if clamped == self.maximum:
            return clamped
        steps = round((clamped - self.minimum) / self.step)
        clamped = self.minimum + steps * self.step
        return max(self.minimum, min(clamped, self.maximum))

    @property
    def value(self) -> float:
        """The current value; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: float) -> None:
        """The position of the handle; assigning it behaves like a drag."""
        self.set_value(value)

    @property
    def fraction(self) -> float:
        """Value as ``0.0..1.0`` across the range."""
        return (self._value - self.minimum) / (self.maximum - self.minimum)

    def set_value(self, value: float) -> None:
        """Clamp ``value`` to the range, snap to ``step`` and notify listeners."""
        clamped = self._normalise(value)
        if clamped != self._value:
            self._value = clamped
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(clamped)

    def capture_state(self) -> dict[str, Any]:
        """Carry the thumb position across a rebuild when changed."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore thumb position silently without firing ``on_change``."""
        value = state.get("value")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            self._value = self._normalise(float(value))

    def props(self) -> dict[str, Any]:
        """The serialised props: value plus the bounds, step and change callback."""
        return {
            **super().props(),
            "value": self._value,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "step": self.step,
            "on_change": callback_name(self.on_change),
        }


class Checkbox(Widget):
    """A simple on/off check box (distinct from Switch by look).

    Behaves like :class:`Switch` — ``checked``/``set_checked``/``toggle`` and an
    ``on_toggle`` callback that fires only on a genuine change.
    """

    type_name = "Checkbox"
    __slots__ = ("_checked", "_initial_checked", "on_toggle", "_text")

    def __init__(
        self,
        checked: bool = False,
        *,
        text: str = "",
        on_toggle: Callable[[bool], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._checked = _as_checked(checked)
        self._initial_checked = self._checked
        self.on_toggle = on_toggle
        self._text = str(text)

    @property
    def text(self) -> str:
        """The clickable label; assignment schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The caption beside the box."""
        value = str(value)
        if self._text != value:
            self._text = value
            self.invalidate()

    def capture_state(self) -> dict[str, Any]:
        """Carry user tick changes (both checked and unchecked) across rebuilds."""
        if self._checked == self._initial_checked:
            return {}
        return {"checked": self._checked}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore checkbox state silently without firing ``on_toggle``."""
        checked = state.get("checked")
        if isinstance(checked, bool):
            self._checked = checked

    @property
    def checked(self) -> bool:
        """Whether the box is ticked; assigning to it schedules a redraw."""
        return self._checked

    @checked.setter
    def checked(self, value: bool) -> None:
        """Whether the box is ticked; assigning it behaves like a click."""
        self.set_checked(value)

    def set_checked(self, checked: bool) -> None:
        """Set the state, notifying listeners only on a real change.

        Normalised like :meth:`Switch.set_checked`: the prop is always a real
        boolean, and ``"false"`` means off.
        """
        checked = _as_checked(checked)
        if checked != self._checked:
            self._checked = checked
            self.invalidate()
            if self.on_toggle is not None and not in_build_scope():
                self.on_toggle(checked)

    def toggle(self) -> bool:
        """Flip the state and return the new value (a disabled box is left alone)."""
        if not self.enabled:
            return self._checked
        self.set_checked(not self._checked)
        return self._checked

    def props(self) -> dict[str, Any]:
        """The serialised props: the caption, the ticked state and the toggle callback."""
        return {
            **super().props(),
            "checked": self._checked,
            "text": self._text,
            "on_toggle": callback_name(self.on_toggle),
        }


class RatingBar(Widget):
    """A star-based rating input (Android RatingBar).

    ``rating`` is a number of stars (may be fractional); ``maximum`` is the
    total number of stars shown. ``on_change`` fires on a genuine change.
    """

    type_name = "RatingBar"
    __slots__ = ("_rating", "_initial_rating", "maximum", "on_change")

    def __init__(
        self,
        rating: float | None = None,
        *,
        value: float | None = None,
        maximum: int | None = None,
        on_change: Callable[[float], None] | None = None,
        **kwargs: Any,
    ) -> None:
        maximum = _alias(kwargs, "max", "maximum", maximum, 5)
        super().__init__(**kwargs)
        if rating is not None and value is not None:
            raise ValueError("pass either rating or value, not both")
        if maximum < 1:
            raise ValueError("maximum must be >= 1")
        self.maximum = maximum
        self.on_change = on_change
        initial: float = rating if rating is not None else (value if value is not None else 0.0)
        self._rating = max(0.0, min(float(initial), float(maximum)))
        self._initial_rating = self._rating

    @property
    def rating(self) -> float:
        """The current rating; assigning to it schedules a redraw."""
        return self._rating

    @rating.setter
    def rating(self, value: float) -> None:
        """How many stars are filled; assigning it behaves like a rating change."""
        self.set_value(value)

    @property
    def value(self) -> float:
        """Alias of :attr:`rating`; assigning to it schedules a redraw."""
        return self._rating

    @value.setter
    def value(self, value: float) -> None:
        """How many stars are filled (the bridge's name for :attr:`rating`)."""
        self.set_value(value)

    def set_value(self, value: float) -> None:
        """Clamp ``value`` to ``0..maximum`` and notify listeners."""
        clamped = max(0.0, min(float(value), float(self.maximum)))
        if clamped != self._rating:
            self._rating = clamped
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(clamped)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed star rating across rebuilds."""
        if self._rating == self._initial_rating:
            return {}
        return {"rating": self._rating}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore star rating silently without firing ``on_change``."""
        rating = state.get("rating")
        if isinstance(rating, (int, float)) and not isinstance(rating, bool):
            self._rating = max(0.0, min(float(rating), float(self.maximum)))

    def props(self) -> dict[str, Any]:
        """The serialised props: the rating, the star count and the change callback."""
        return {
            **super().props(),
            "rating": self._rating,
            "maximum": self.maximum,
            "on_change": callback_name(self.on_change),
        }


class Dropdown(Widget):
    """A select-one drop-down list (Android Spinner).

    ``options`` is the ordered list of choices; ``value`` is the currently
    selected one. ``on_select`` fires when the selection changes.

    Each option may be a plain string (used as both value and visible label)
    or a ``(value, label)`` pair — the stable machine-readable value is what
    :attr:`value` carries (and what ``on_select`` receives), while ``label``
    is the text rendered. This keeps localised labels from leaking into
    program logic.
    """

    type_name = "Dropdown"
    __slots__ = ("options", "_labels", "_value", "_initial_value", "on_select")

    def __init__(
        self,
        options: Sequence[Any],
        *,
        value: str | None = None,
        on_select: Callable[[str], None] | None = None,
        on_change: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        _deprecated_on_change(on_select, on_change)
        values, labels = _parse_options(options)
        self.options = values
        self._labels = labels
        self.on_select = on_select or on_change
        if value is not None and value not in self.options:
            raise ValueError(f"value {value!r} is not one of the options {self.options!r}")
        self._value = value if value is not None else self.options[0]
        self._initial_value = self._value

    @property
    def value(self) -> str:
        """The selected option's *value* (not its visible label); assigning schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The value of the chosen option; assigning it behaves like picking it."""
        self.select(value)

    def select(self, value: str) -> None:
        """Choose ``value``, notifying listeners only on a real change."""
        if value not in self.options:
            raise ValueError(f"{value!r} is not one of the options; available: {self.options!r}")
        if value != self._value:
            self._value = value
            self.invalidate()
            if self.on_select is not None and not in_build_scope():
                self.on_select(value)

    def set_value(self, value: str) -> None:
        """Generic setter used by the app's ``change`` event handler."""
        self.select(value)

    def capture_state(self) -> dict[str, Any]:
        """Carry the choice across a rebuild when changed."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Re-select a saved dropdown option silently without firing ``on_select``."""
        value = state.get("value")
        if isinstance(value, str) and value in self.options:
            self._value = value

    def props(self) -> dict[str, Any]:
        """The serialised props: the option values, their labels and the select callback."""
        return {
            **super().props(),
            # ``options`` stays the list of *values* (backwards compatible),
            # ``labels`` is the matching list of visible, possibly localised
            # labels — renderers fall back to the value when no label is given
            # (a plain string option means value == label).
            "options": list(self.options),
            "labels": list(self._labels),
            "value": self._value,
            "on_select": callback_name(self.on_select),
        }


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


class Stepper(Widget):
    """A value with increment/decrement controls (programmatic interaction).

    ``increment()`` / ``decrement()`` move the value by ``step`` within
    ``[minimum, maximum]``; ``on_change`` fires on a genuine change.
    """

    type_name = "Stepper"
    __slots__ = ("_value", "_initial_value", "minimum", "maximum", "step", "on_change")

    def __init__(
        self,
        value: int = 0,
        *,
        minimum: int | None = None,
        maximum: int | None = None,
        step: int = 1,
        on_change: Callable[[int], None] | None = None,
        **kwargs: Any,
    ) -> None:
        minimum = _alias(kwargs, "min", "minimum", minimum, 0)
        maximum = _alias(kwargs, "max", "maximum", maximum, 100)
        super().__init__(**kwargs)
        if maximum < minimum:
            raise ValueError("maximum must be >= minimum")
        if step <= 0:
            raise ValueError("step must be positive")
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.on_change = on_change
        self._value = max(minimum, min(int(value), maximum))
        self._initial_value = self._value

    @property
    def value(self) -> int:
        """The current value; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: int) -> None:
        """The number in the stepper; assigning it behaves like pressing plus or minus."""
        self.set_value(value)

    def set_value(self, value: int) -> None:
        """Clamp ``value`` to the range and notify listeners."""
        clamped = max(self.minimum, min(int(value), self.maximum))
        if clamped != self._value:
            self._value = clamped
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(clamped)

    def increment(self) -> int:
        """Step up and return the new value."""
        self.set_value(self._value + self.step)
        return self._value

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed stepper count across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore stepper value silently without firing ``on_change``."""
        value = state.get("value")
        if isinstance(value, int) and not isinstance(value, bool):
            self._value = max(self.minimum, min(value, self.maximum))

    def decrement(self) -> int:
        """Step down and return the new value."""
        self.set_value(self._value - self.step)
        return self._value

    def props(self) -> dict[str, Any]:
        """The serialised props: the number plus the bounds, step and change callback."""
        return {
            **super().props(),
            "value": self._value,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "step": self.step,
            "on_change": callback_name(self.on_change),
        }


class SearchBar(Widget):
    """A text field styled for search with an optional submit callback.

    Thin convenience wrapper over a :class:`TextInput`-like value:
    ``value``/``set_value`` plus ``on_change`` and ``on_search``.
    """

    type_name = "SearchBar"
    __slots__ = ("_value", "_initial_value", "placeholder", "on_change", "on_search", "_revision")

    def __init__(
        self,
        value: str = "",
        *,
        placeholder: str = "Search…",
        on_change: Callable[[str], None] | None = None,
        on_search: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self._value = value
        self._initial_value = value
        self.placeholder = placeholder
        self.on_change = on_change
        self.on_search = on_search
        self._revision = 0  # see TextInput._revision

    @property
    def value(self) -> str:
        """The current query; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The text in the search field; assigning it updates the field."""
        self.set_value(value)

    def set_value(self, value: str) -> None:
        """Put ``value`` in the field, raising the change event but not the search one."""
        self._apply(value, from_ui=False)

    def _ui_set_value(self, value: str) -> None:
        """Apply text typed on the device (an echo, not a programmatic change).

        Disabled input is refused, like :meth:`TextInput._ui_set_value`.
        """
        if not self.enabled:
            return
        self._apply(value, from_ui=True)

    def _apply(self, value: str, *, from_ui: bool) -> None:
        if value != self._value:
            if not from_ui:
                self._revision += 1
            self._value = value
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(value)

    def submit(self) -> None:
        """Fire the search action with the current query."""
        if self.enabled and self.on_search is not None:
            self.on_search(self._value)

    def clear(self) -> None:
        """Empty the field."""
        self.set_value("")

    def capture_state(self) -> dict[str, Any]:
        """Keep search query edits across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore search query silently without firing ``on_change``."""
        value = state.get("value")
        if isinstance(value, str) and value != self._value:
            self._value = value
            self._revision += 1

    def props(self) -> dict[str, Any]:
        """The serialised props: the query, the placeholder, the revision and the two callbacks."""
        return {
            **super().props(),
            "value": self._value,
            "placeholder": self.placeholder,
            "revision": self._revision,
            "on_change": callback_name(self.on_change),
            "on_search": callback_name(self.on_search),
        }


class RadioButton(Widget):
    """A single selectable option (usually inside a :class:`RadioGroup`)."""

    type_name = "RadioButton"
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
        """The radio's label; assigning to it schedules a redraw."""
        return self._text

    @text.setter
    def text(self, value: str) -> None:
        """The caption beside the radio button."""
        if value != self._text:
            self._text = value
            self.invalidate()

    @property
    def selected(self) -> bool:
        """Whether this radio is chosen; assigning schedules a redraw."""
        return self._selected

    @selected.setter
    def selected(self, value: bool) -> None:
        """Whether this radio button is the chosen one."""
        self.set_selected(value)

    def set_selected(self, value: bool) -> None:
        """Mark the radio button as chosen or not, and re-render it."""
        if value != self._selected:
            self._selected = value
            self.invalidate()

    def press(self) -> None:
        """Simulate a tap; ignored while disabled.

        When this radio lives inside a :class:`RadioGroup`, the group is
        updated first so Python-layer tests and the web preview actually
        change the selected value.
        """
        if not self.enabled:
            return
        parent = self.parent
        if isinstance(parent, RadioGroup):
            parent._choose(self)
        if self.on_press is not None:
            self.on_press()

    def capture_state(self) -> dict[str, Any]:
        """Carry radio selection changes across rebuilds."""
        if self._selected == self._initial_selected:
            return {}
        return {"selected": self._selected}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore radio selection silently."""
        selected = state.get("selected")
        if isinstance(selected, bool):
            self._selected = selected

    def props(self) -> dict[str, Any]:
        """The serialised props: the caption, the chosen state and the press callback."""
        return {
            **super().props(),
            "text": self._text,
            "selected": self._selected,
            "on_press": callback_name(self.on_press),
        }


class RadioGroup(Container):
    """A group of :class:`RadioButton`\\ s where at most one is selected.

    Selecting a radio in the group unselects the others. ``value`` is the text
    of the selected radio (or ``None``) and ``selected_index`` its position.
    ``on_select`` fires on a change.

    The selection belongs to a radio, not to a label: two options may share
    the same text (e.g. "Other" in two sections) — the group used to key its
    radios by text, so the second one replaced the first.
    """

    type_name = "RadioGroup"
    __slots__ = ("_selected", "_initial_value", "on_select")

    def __init__(
        self,
        *children: RadioButton,
        value: str | None = None,
        on_select: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        self._selected: RadioButton | None = None
        super().__init__(*children, **kwargs)
        self.on_select = on_select
        # Set the initial selection WITHOUT firing on_select — a constructor
        # should observe user edits, not report setup.
        if value is not None:
            self._select_silent(self._radio_for(value))
        else:
            for radio in self._radios:
                if radio.selected:
                    self._select_silent(radio)
                    break
        self._initial_value = self._selected.text if self._selected is not None else None

    @property
    def _radios(self) -> list[RadioButton]:
        return [child for child in self.children if isinstance(child, RadioButton)]

    def _radio_for(self, text: str) -> RadioButton:
        for radio in self._radios:
            if radio.text == text:
                return radio
        raise ValueError(
            f"{text!r} is not a radio in this group; "
            f"available: {[radio.text for radio in self._radios]!r}"
        )

    def _select_silent(self, chosen: RadioButton) -> None:
        """Set the selected radio and update visuals without calling on_select."""
        self._selected = chosen
        for radio in self._radios:
            radio.set_selected(radio is chosen)

    def _choose(self, chosen: RadioButton) -> None:
        if chosen is self._selected:
            return
        self._select_silent(chosen)
        self.invalidate()
        # A selection made while the tree is being built (build()) stays
        # silent, like every other set_value() in this module.
        if self.on_select is not None and not in_build_scope():
            self.on_select(chosen.text)

    @property
    def value(self) -> str | None:
        """The currently selected radio's text, or ``None``."""
        return self._selected.text if self._selected is not None else None

    @property
    def selected_index(self) -> int | None:
        """Position of the selected radio among the group's radios, or ``None``."""
        if self._selected is None:
            return None
        for index, radio in enumerate(self._radios):
            if radio is self._selected:
                return index
        return None

    def select(self, text: str) -> None:
        """Choose the (first) radio labelled ``text``, unselecting the others."""
        self._choose(self._radio_for(text))

    def select_index(self, index: int) -> None:
        """Choose the radio at ``index`` — unambiguous when labels repeat."""
        radios = self._radios
        if not 0 <= index < len(radios):
            raise IndexError(f"radio index {index} out of range (0..{len(radios) - 1})")
        self._choose(radios[index])

    def set_value(self, value: str) -> None:
        """Generic setter used by the app's ``change`` event handler."""
        self.select(value)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed radio-group selection across rebuilds."""
        current = self.value
        if current == self._initial_value:
            return {}
        return {"value": current}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore radio-group selection silently without firing ``on_select``."""
        value = state.get("value")
        if isinstance(value, str):
            for radio in self._radios:
                if radio.text == value:
                    self._selected = radio
                    for other in self._radios:
                        other._selected = other is radio
                    break

    def add(self, child: Widget) -> Widget:
        """Add a radio button to the group; anything else is rejected."""
        if not isinstance(child, RadioButton):
            raise ValueError("RadioGroup children must be RadioButton instances")
        return super().add(child)

    def props(self) -> dict[str, Any]:
        """The serialised props: the chosen index and value of the group."""
        return {**super().props(), "value": self.value, "selected_index": self.selected_index}


class SegmentedButtons(Widget):
    """A horizontal bar of mutually exclusive options (like a tab bar / filter).

    ``options`` is the ordered list of choices; ``value`` is the selected one.
    ``on_select`` fires when the selection changes (``on_change`` is a
    deprecated alias of it). Options support ``(value, label)`` pairs for
    stable values with localised labels.

    **Long labels.** The options share one line, each as wide as its text. When
    they do not fit — five translated labels on a 360 dp phone — the bar scrolls
    sideways instead of squeezing the words into letter-by-letter columns. Pass
    ``wrap=True`` to let the options flow onto more lines instead, when every
    option should be visible at once.
    """

    type_name = "SegmentedButtons"
    __slots__ = ("options", "_labels", "_value", "_initial_value", "on_select", "wrap")

    def __init__(
        self,
        options: Sequence[Any],
        *,
        value: str | None = None,
        on_select: Callable[[str], None] | None = None,
        on_change: Callable[[str], None] | None = None,
        wrap: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        _deprecated_on_change(on_select, on_change)
        values, labels = _parse_options(options)
        self.options = values
        self._labels = labels
        self.on_select = on_select or on_change
        self.wrap = bool(wrap)
        if value is not None and value not in self.options:
            raise ValueError(f"value {value!r} is not one of the options {self.options!r}")
        self._value = value if value is not None else self.options[0]
        self._initial_value = self._value

    @property
    def value(self) -> str:
        """The selected option's value; assigning to it schedules a redraw."""
        return self._value

    @value.setter
    def value(self, value: str) -> None:
        """The value of the chosen segment; assigning it behaves like picking it."""
        self.select(value)

    def select(self, value: str) -> None:
        """Choose ``value``, notifying listeners only on a real change."""
        if value not in self.options:
            raise ValueError(f"{value!r} is not one of the options; available: {self.options!r}")
        if value != self._value:
            self._value = value
            self.invalidate()
            if self.on_select is not None and not in_build_scope():
                self.on_select(value)

    def set_value(self, value: str) -> None:
        """Choose the segment called ``value`` (the bridge's name for :meth:`select`)."""
        self.select(value)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed segment choice across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Re-select a saved segment silently without firing ``on_select``."""
        value = state.get("value")
        if isinstance(value, str) and value in self.options:
            self._value = value

    def props(self) -> dict[str, Any]:
        """The serialised props: the segments, their labels and the select callback."""
        return {
            **super().props(),
            "options": list(self.options),
            "labels": list(self._labels),
            "value": self._value,
            "on_select": callback_name(self.on_select),
            "wrap": self.wrap,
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
LINK_SCHEMES = frozenset({"http", "https", "mailto", "tel", "sms", "geo"})


def _validated_url(url: str) -> str:
    """Return ``url`` if its scheme is allowed, else raise ``ValueError``.

    A URL with no scheme is a relative path (``/help``, ``docs/index.html``)
    and stays allowed: apps use those against the packaged assets. Anything
    with a scheme has to be one of :data:`LINK_SCHEMES`.
    """
    text = str(url).strip()
    if not text:
        return ""
    scheme, separator, _ = text.partition(":")
    if not separator:
        return text
    # A Windows path (``C:\notes``) and a relative path are not schemes.
    normalised = scheme.strip().lower()
    if normalised in LINK_SCHEMES:
        return text
    if len(normalised) == 1 and normalised.isalpha():  # a drive letter
        return text
    raise ValueError(
        f"refusing to open {text!r}: a Link may use "
        + ", ".join(sorted(scheme + ":" for scheme in LINK_SCHEMES))
        + " or a relative path. Pass the value through your own check if the "
        "scheme really is intended, and open it with app.bridge.open_url()."
    )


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
                from ..bridge import get_bridge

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


def _looks_like_image_source(value: str) -> bool:
    """Whether ``value`` is a path, URL or filename rather than initials."""
    if not value:
        return False
    parsed = urlparse(value)
    if parsed.scheme in ("http", "https", "data", "file"):
        return True
    if "/" in value or "\\" in value:
        return True
    lower = value.lower()
    return lower.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".ico"))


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


def widget_names() -> Sequence[str]:
    """Names of the built-in components (used by docs and tests)."""
    return tuple(__all__)
