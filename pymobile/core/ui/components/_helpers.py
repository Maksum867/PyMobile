"""Shared validation and alias helpers for the leaf components."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, TypeVar, cast
from urllib.parse import urlparse

from ....deprecation import ALIASES_DEPRECATED_IN, ALIASES_REMOVED_IN, warn_deprecated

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
