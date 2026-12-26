"""Input components: text fields, toggles, sliders and ratings."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ....deprecation import ALIASES_DEPRECATED_IN, ALIASES_REMOVED_IN, warn_deprecated
from ....log import get_logger
from ..widget import Widget, callback_name, in_build_scope
from ._helpers import (
    _alias,
    _as_checked,
)

_log = get_logger("ui.components")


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
