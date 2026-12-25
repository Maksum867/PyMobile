"""Form patterns: fields, forms, multi-selects and colour pickers."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from ...validation import Validator
from ..components import Button, ButtonVariant, Chip, Label, TextInput
from ..contract import WidgetNode
from ..drawing import positive_int, theme_color
from ..layout import Wrap
from ..style import Style
from ..widget import Container, Widget, in_build_scope
from ._base import (
    _bind,
    _hex_color,
    _Pattern,
    _readable_text,
)


class FormField(_Pattern):
    """A text field with label, hint, validation error and dirty/touched state.

    ``rules`` uses the existing Validator's rule syntax. A Form can also supply
    one Validator for cross-field rules. The input is available as ``field.input``.
    """

    __slots__ = (
        "name",
        "label",
        "hint",
        "required",
        "rules",
        "input",
        "on_change",
        "_original_change",
        "_form_change",
        "_error",
        "_dirty",
        "_touched",
        "_label_widget",
        "_hint_widget",
        "_error_widget",
        "_initial",
    )

    def __init__(
        self,
        name: str,
        label: str = "",
        value: str = "",
        *,
        hint: str = "",
        required: bool = False,
        rules: Sequence[Any] = (),
        control: TextInput | None = None,
        password: bool = False,
        placeholder: str = "",
        on_change: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if name is None:
            raise TypeError(
                "FormField needs a field name as its first argument, e.g. "
                "FormField('email', label='Email'); label= is display text, not the form key."
            )
        if not isinstance(name, str) or not name.strip():
            raise ValueError("a form field needs a non-empty name")
        if isinstance(rules, (str, bytes)):
            raise TypeError("rules must be a sequence, e.g. ['required', 'email']")
        super().__init__(spacing=4, **kwargs)
        self.name, self.label, self.hint, self.required = (
            name,
            str(label or name),
            str(hint),
            bool(required),
        )
        own_rules = list(rules)
        if required and "required" not in own_rules:
            own_rules.insert(0, "required")
        Validator({name: own_rules})  # Fail fast on misspelled rules.
        self.rules = tuple(own_rules)
        self.input = (
            control
            if control is not None
            else TextInput(value, password=password, placeholder=placeholder, id=f"{self.id}:input")
        )
        if not isinstance(self.input, TextInput):
            raise TypeError("control must be a TextInput or AutoComplete")
        if not self.input.accessibility_label:
            self.input.accessibility_label = self.label
        self._initial = self.input.value
        self._original_change = self.input.on_change
        self.input.on_change = self._changed
        self.on_change = on_change
        self._form_change: Callable[[str, str], None] | None = None
        self._error, self._dirty, self._touched = "", False, False
        self._label_widget = Label("", id=f"{self.id}:label")
        self._hint_widget = Label("", id=f"{self.id}:hint", style=Style(font_size=12))
        self._error_widget = Label("", id=f"{self.id}:error", style=Style(font_size=12))
        self._sync()
        self._replace(
            (self._label_widget, self.input, self._hint_widget, self._error_widget), notify=False
        )

    @property
    def value(self) -> str:
        """The text the user has typed so far."""
        return self.input.value

    @value.setter
    def value(self, value: str) -> None:
        """The text the user has typed so far."""
        self.input.value = value

    def set_value(self, value: str) -> None:
        """Replace the field's text without running the change callbacks."""
        self.value = value

    @property
    def error(self) -> str:
        """The error message shown under the field, or an empty string."""
        return self._error

    @property
    def dirty(self) -> bool:
        """Whether the value differs from the one the field started with."""
        return self._dirty

    @property
    def touched(self) -> bool:
        """Whether the user has edited the field at least once."""
        return self._touched

    def _sync(self) -> None:
        # Updating descriptions during serialization must not schedule new frames.
        self._label_widget._text = self.label + (" *" if self.required else "")
        self._hint_widget._text = self.hint
        self._hint_widget._visible = bool(self.hint) and not bool(self.error)
        self._error_widget._text = self.error
        self._error_widget._visible = bool(self.error)

    def set_error(self, error: str | None) -> None:
        """Show ``error`` under the field, or clear it when it is ``None``."""
        text = "" if error is None else str(error)
        if text != self._error:
            self._error = text
            self._sync()
            self.invalidate()

    def _changed(self, value: str) -> None:
        self._dirty, self._touched = value != self._initial, True
        if self._form_change is not None:
            self._form_change(self.name, value)
        if self._original_change is not None:
            self._original_change(value)
        if self.on_change is not None:
            self.on_change(value)

    def validate(self) -> bool:
        """Mark the field touched, update :attr:`error`, and return valid/invalid.

        This returns a bool, not a list of messages. Read ``field.error`` for
        this field's message, or ``form.errors`` for a mapping of all invalid
        field names to their first message.
        """
        errors = Validator({self.name: self.rules}).validate({self.name: self.value})
        self._touched = True
        self.set_error(errors.get(self.name))
        return not errors

    def reset(self, value: str | None = None) -> None:
        """Return the field to ``value`` (or the value it started with) and clear its flags."""
        text = self._initial if value is None else str(value)
        if self.input.max_length is not None:
            text = text[: self.input.max_length]
        self.input._value = text
        self.input._revision += 1
        self._dirty, self._touched, self._error = False, False, ""
        self._sync()
        self.invalidate()

    def to_dict(self) -> WidgetNode:
        """The serialised field: its label, hint, control and current error."""
        self._sync()
        node = super().to_dict()
        for child in node.get("children", []):
            if child["id"] == self._error_widget.id:
                child.setdefault("style", {})["color"] = theme_color(self, "ERROR")
            elif child["id"] == self._hint_widget.id:
                child.setdefault("style", {})["color"] = theme_color(self, "TEXT_MUTED")
        return node


class Form(_Pattern):
    """Collect and validate named FormFields. ``submit()`` returns success."""

    __slots__ = (
        "fields",
        "validator",
        "validate_on",
        "on_submit",
        "_errors",
        "_external_errors",
    )

    def __init__(
        self,
        *fields: FormField,
        validator: Validator | None = None,
        messages: Mapping[str, Any] | None = None,
        validate_on: str = "submit",
        on_submit: Callable[[dict[str, str]], object] | None = None,
        **kwargs: Any,
    ) -> None:
        if any(not isinstance(field, FormField) for field in fields):
            raise TypeError("Form accepts FormField children")
        if len({field.name for field in fields}) != len(fields):
            raise ValueError("form field names must be unique")
        if validate_on not in ("submit", "change"):
            raise ValueError("validate_on must be 'submit' or 'change'")
        if validator is not None and not isinstance(validator, Validator):
            raise TypeError("validator must be a Validator")
        kwargs.setdefault("spacing", 12)
        super().__init__(*fields, **kwargs)
        self.fields = tuple(fields)
        if validator is not None and messages is not None:
            raise ValueError("pass messages to your own Validator, not to the Form")
        self.validator = validator or Validator(
            {field.name: list(field.rules) for field in fields}, messages=messages
        )
        self.validate_on, self.on_submit = validate_on, on_submit
        self._errors: dict[str, str] = {}
        self._external_errors: dict[str, str] = {}
        for field in fields:
            field._form_change = self._field_changed

    @property
    def values(self) -> dict[str, str]:
        """The current value of every field, keyed by field name."""
        return {field.name: field.value for field in self.fields}

    @property
    def errors(self) -> dict[str, str]:
        """The current validation errors, keyed by field name."""
        return dict(self._errors)

    def set_errors(self, errors: Mapping[str, str]) -> None:
        """Show domain/server errors on the matching named fields.

        Replaces the current error mapping and clears messages for fields not
        present in ``errors``. Unknown names are rejected instead of silently
        losing an error because the domain model and the form drifted apart::

            try:
                service.save(values)
            except ValidationError as error:
                form.set_errors(error.errors)
        """
        if not isinstance(errors, Mapping):
            raise TypeError("errors must be a mapping of form field names to messages")
        if any(not isinstance(name, str) for name in errors):
            raise TypeError("form error keys must be strings")
        field_names = {field.name for field in self.fields}
        unknown = set(errors) - field_names
        if unknown:
            raise ValueError(f"errors refer to unknown form field(s): {', '.join(sorted(unknown))}")
        cleaned = {
            name: str(message)
            for name, message in errors.items()
            if message is not None and str(message).strip()
        }
        with self._batch():
            self._external_errors = cleaned
            self._errors = dict(cleaned)
            for field in self.fields:
                if field.name in cleaned:
                    field._touched = True
                field.set_error(cleaned.get(field.name))
            self.invalidate()

    def _field_changed(self, name: str, _value: str) -> None:
        had_external_error = name in self._external_errors
        self._external_errors.pop(name, None)
        if self.validate_on == "change" or self._errors or had_external_error:
            self.validate()

    def validate(self) -> bool:
        """Run every rule and the form validator, show the errors it found, and report validity."""
        local_errors = self.validator.validate(self.values)
        errors = {**local_errors, **self._external_errors}
        with self._batch():
            self._errors = errors
            for field in self.fields:
                field._touched = True
                field.set_error(errors.get(field.name))
            self.invalidate()
        return not errors

    def submit(self) -> bool:
        """Validate the form and, when it is valid, call ``on_submit`` with the values."""
        if not self.enabled or not self.validate():
            return False
        if self.on_submit is not None and not in_build_scope():
            self.on_submit(self.values)
        return True

    def reset(self, values: Mapping[str, str] | None = None) -> None:
        """Clear every field and error, optionally writing ``values`` first."""
        if values is not None and set(values) - {field.name for field in self.fields}:
            raise ValueError("reset contains unknown field names")
        with self._batch():
            self._errors = {}
            self._external_errors = {}
            for field in self.fields:
                field.reset(None if values is None else values.get(field.name, field._initial))
            self.invalidate()

    def to_dict(self) -> WidgetNode:
        # Re-evaluate existing messages when the language changes, without
        # changing touched state or firing callbacks during rendering.
        """The serialised form, including one child per field."""
        if self._errors or self._external_errors:
            local_errors = self.validator.validate(self.values)
            self._errors = {**local_errors, **self._external_errors}
            for field in self.fields:
                field._error = self._errors.get(field.name, "")
        return super().to_dict()


class MultiSelect(_Pattern):
    """Filter chips with stable keys and an optional selection limit."""

    __slots__ = ("_options", "_value", "_initial_value", "maximum_selected", "on_change", "_chips")

    def __init__(
        self,
        options: Mapping[str, str] | Sequence[str],
        value: Sequence[str] = (),
        *,
        maximum_selected: int | None = None,
        on_change: Callable[[tuple[str, ...]], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if isinstance(options, (str, bytes)):
            raise TypeError("options must be a sequence or a key/label mapping")
        values = (
            dict(options)
            if isinstance(options, Mapping)
            else {str(key): str(key) for key in options}
        )
        if any(not isinstance(key, str) or not key for key in values):
            raise ValueError("option keys must be non-empty strings")
        if maximum_selected is not None:
            positive_int(maximum_selected, "maximum_selected")
        super().__init__(**kwargs)
        self._options = {key: str(label) for key, label in values.items()}
        self.maximum_selected, self.on_change = maximum_selected, on_change
        self._value = self._normalise(value)
        self._initial_value = self._value
        self._chips = {
            key: Chip(
                label,
                selected=key in self._value,
                id=f"{self.id}:option:{key}",
                on_press=_bind("toggle_option", self.toggle, key),
            )
            for key, label in self._options.items()
        }
        self._replace((Wrap(*self._chips.values(), spacing=8, run_spacing=8),), notify=False)

    def _normalise(self, value: Sequence[str]) -> tuple[str, ...]:
        if isinstance(value, (str, bytes)) or any(not isinstance(key, str) for key in value):
            raise TypeError("selected values must be a sequence of string keys")
        selected = set(value)
        if selected - set(self._options):
            raise ValueError("selection contains unknown option keys")
        if self.maximum_selected is not None and len(selected) > self.maximum_selected:
            raise ValueError("selection exceeds maximum_selected")
        return tuple(key for key in self._options if key in selected)

    @property
    def value(self) -> tuple[str, ...]:
        """The keys of the options that are selected, in selection order."""
        return self._value

    @value.setter
    def value(self, value: Sequence[str]) -> None:
        """The keys of the options that are selected, in selection order."""
        self.set_value(value)

    def set_value(self, value: Sequence[str]) -> None:
        """Select the options named in ``value`` and notify ``on_change``."""
        new = self._normalise(value)
        if new != self._value:
            self._value = new
            for key, chip in self._chips.items():
                chip._selected = key in new
            self.invalidate()
            if self.on_change is not None and not in_build_scope():
                self.on_change(new)

    def capture_state(self) -> dict[str, Any]:
        """Carry selected chip keys across rebuilds when changed."""
        if self._value == self._initial_value:
            return {}
        return {"value": list(self._value)}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore selected chip keys silently without firing ``on_change``."""
        raw = state.get("value")
        if isinstance(raw, list) and all(isinstance(k, str) for k in raw):
            try:
                valid = [k for k in raw if k in self._options]
                if self.maximum_selected is not None:
                    valid = valid[: self.maximum_selected]
                new = self._normalise(valid)
            except (TypeError, ValueError):
                return
            self._value = new
            for key, chip in self._chips.items():
                chip._selected = key in new

    def toggle(self, key: str) -> None:
        """Select the option ``key`` if it is not selected, otherwise deselect it."""
        if not self.enabled:
            return
        if key not in self._options:
            raise ValueError("unknown option key")
        selected = set(self.value)
        if key in selected:
            selected.remove(key)
        else:
            if self.maximum_selected is not None and len(selected) >= self.maximum_selected:
                return
            selected.add(key)
        self.set_value(tuple(selected))

    def clear_selection(self) -> None:
        """Deselect every option."""
        self.set_value(())

    def set_labels(self, labels: Mapping[str, str]) -> None:
        """Rename the options; every key in ``labels`` must already be an option."""
        if set(labels) - set(self._options):
            raise ValueError("labels contains unknown option keys")
        with self._batch():
            for key, label in labels.items():
                self._options[key] = str(label)
                self._chips[key].text = str(label)
            self.invalidate()

    def _ui_set_value(self, value: str) -> None:
        if self.enabled:
            decoded = json.loads(value)
            if not isinstance(decoded, list):
                raise ValueError("multiselect UI values must be a JSON array")
            self.set_value(decoded)


class ColorPicker(_Pattern):
    """A grid of colour swatches; the chosen one shows a tick.

    ``colors`` are ``#RRGGBB`` strings. ``value`` is the initially chosen colour
    (or none). ``on_change(color)`` runs when the user picks a colour, or when
    :meth:`select` changes it. Colours are returned in upper case.
    """

    __slots__ = ("colors", "on_change", "_value", "_initial_value", "_swatch_size")

    def __init__(
        self,
        colors: Sequence[str],
        *,
        value: str | None = None,
        swatch_size: int = 48,
        on_change: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        if isinstance(colors, str) or not colors:
            raise ValueError("ColorPicker needs a sequence of at least one colour")
        names = tuple(_hex_color(color, "color") for color in colors)
        if len(set(names)) != len(names):
            raise ValueError("ColorPicker colours must be unique")
        if isinstance(swatch_size, bool) or not isinstance(swatch_size, int) or swatch_size < 48:
            raise ValueError("swatch_size must be an integer of at least 48 dp (touch target)")
        chosen = None if value is None else _hex_color(value, "value")
        if chosen is not None and chosen not in names:
            raise ValueError(f"value {value!r} is not one of the picker's colours")
        super().__init__(**kwargs)
        self.colors, self.on_change, self._swatch_size = names, on_change, swatch_size
        self._value = chosen
        self._initial_value = chosen
        self._rebuild(notify=False)

    @property
    def value(self) -> str | None:
        """The chosen colour in upper case, or ``None``."""
        return self._value

    def _rebuild(self, *, notify: bool = True) -> None:
        swatches: list[Widget] = []
        for color in self.colors:
            selected = color == self._value
            label = f"Color {color}" + (", selected" if selected else "")
            swatches.append(
                Container(
                    Button(
                        "✓" if selected else "",
                        variant=ButtonVariant.TEXT,
                        accessibility_label=label,
                        on_press=_bind(f"pick {color}", self.select, color),
                        style=Style(
                            background=color,
                            color=_readable_text(color),
                            width=self._swatch_size,
                            height=self._swatch_size,
                            corner_radius=self._swatch_size // 2,
                        ),
                        id=f"{self.id}:{color[1:]}",
                    ),
                    style=Style(
                        background=theme_color(self, "TEXT_MUTED"),
                        padding=1,
                        width=self._swatch_size + 2,
                        height=self._swatch_size + 2,
                        corner_radius=self._swatch_size // 2 + 1,
                    ),
                    id=f"{self.id}:ring-{color[1:]}",
                )
            )
        self._replace(
            (Wrap(*swatches, spacing=8, run_spacing=8, id=f"{self.id}:swatches"),),
            notify=notify,
        )

    def select(self, color: str) -> None:
        """Choose ``color``. It must be one of the picker's colours."""
        name = _hex_color(color, "color")
        if name not in self.colors:
            raise ValueError(f"{color!r} is not one of this picker's colours")
        if name == self._value:
            return
        self._value = name
        self._rebuild()
        if self.on_change is not None and not in_build_scope():
            self.on_change(name)

    def capture_state(self) -> dict[str, Any]:
        """Carry a changed colour swatch selection across rebuilds."""
        if self._value == self._initial_value:
            return {}
        return {"value": self._value}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Restore selected colour silently without firing ``on_change``."""
        raw = state.get("value")
        if isinstance(raw, str):
            try:
                name = _hex_color(raw, "color")
            except ValueError:
                return
            if name in self.colors and name != self._value:
                self._value = name
                self._rebuild(notify=False)
