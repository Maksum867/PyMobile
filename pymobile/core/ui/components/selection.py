"""Selection components: dropdowns, radio groups and segmented buttons."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ....log import get_logger
from ..widget import Container, Widget, callback_name, in_build_scope
from ._helpers import (
    _deprecated_on_change,
    _parse_options,
)

_log = get_logger("ui.components")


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
