"""Widget foundation.

A widget is a declarative description of a piece of UI, not a native view.
Trees are serialised with :meth:`Widget.to_dict` and handed to the bridge,
which owns the native rendering. Keeping widgets pure data makes the UI layer
trivially testable and lets the native renderer evolve independently.

Mutating a widget that is on screen schedules a re-render by itself: every
setter funnels through :meth:`Widget.invalidate`, which walks up to the screen
and asks the application to redraw. Forgetting ``app.render()`` is therefore no
longer a class of bug — see :mod:`pymobile.core.app` for how the redraws are
coalesced.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from difflib import get_close_matches
from itertools import count
from typing import TYPE_CHECKING, Any, TypeVar, overload

from ...errors import (
    WidgetKeywordError,
    WidgetNotFoundError,
    WidgetParentError,
    WidgetTypeError,
)
from ...log import get_logger
from .contract import SerializedValue, WidgetNode, WidgetProps
from .registry import widget_types
from .style import Style

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .screen import Screen

__all__ = ["Widget", "Container", "auto_id", "reset_id_counter", "widget_scope"]

#: A concrete widget class, for the typed lookups (``find(id, Label) -> Label``).
W = TypeVar("W", bound="Widget")

_log = get_logger("ui.widget")


def _error_node(widget_id: str, type_name: str, exc: BaseException) -> WidgetNode:
    """A red placeholder standing in for a widget that failed to render."""
    return {
        "type": "Label",
        "id": widget_id or "error",
        "visible": True,
        "enabled": False,
        "props": {"text": f"⚠ {type_name}: {type(exc).__name__}: {exc}"},
        "style": {"color": "#F44336"},
    }


#: Fallback counter, used when no screen scope is active.
_ids = count(1)

#: ``(widget class, prop name)`` pairs already reported as unknown props, so a
#: typo is mentioned once instead of on every frame.
_warned_stray_props: set[tuple[str, str]] = set()

#: Per-screen counters, so ids do not shift when an unrelated screen changes.
#: A ContextVar keeps concurrent builds (threads, tests) from sharing state.
_scope: ContextVar[dict[str, count[int]] | None] = ContextVar("pymobile_widget_scope", default=None)


def reset_id_counter() -> None:
    """Restart the anonymous-widget counter (used by tests)."""
    global _ids
    _ids = count(1)


def auto_id(prefix: str) -> str:
    """Return a unique id of the form ``prefix-N``.

    Inside a :func:`widget_scope` the number is local to that screen and
    restarts per widget type, so adding a Label at the top of one screen no
    longer renumbers every widget in the application.
    """
    counters = _scope.get()
    if counters is None:
        # Outside build() (a widget made in Screen.__init__, a helper, a
        # test) the id gets its own namespace. It used to be ``label-1`` too,
        # colliding with the first Label built inside the screen: "duplicate
        # widget id 'label-1'".
        return f"{prefix}-g{next(_ids)}"
    counter = counters.get(prefix)
    if counter is None:
        counter = count(1)
        counters[prefix] = counter
    return f"{prefix}-{next(counter)}"


@contextmanager
def widget_scope(owner: object = None) -> Iterator[None]:
    """Number widgets built inside the block per screen instead of globally."""
    token = _scope.set({})
    try:
        yield
    finally:
        _scope.reset(token)


def _serialise_value(value: object) -> SerializedValue:
    """Validate extension props at the public renderer boundary.

    The returned value is always a **deep copy**: callers can mutate it
    without surprising the widget that produced it.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _serialise_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialise_value(item) for item in value]
    raise TypeError(
        f"widget extension props must contain only JSON-like values (got {type(value).__name__})"
    )


def _copy_props(props: Mapping[str, object]) -> WidgetProps:
    """Return a deep copy of the internal ``_props`` mapping.

    ``Widget.props()`` used to hand out a shallow ``dict(self._props)``,
    which leaked references to nested dict/list extension props. A native
    renderer that mutated them in place could corrupt widget state. Now the
    nested values are cloned so the renderer can do whatever it likes with
    the returned mapping.
    """
    return {key: _serialise_value(value) for key, value in props.items()}


_SETTERS: dict[type, frozenset[str]] = {}


def _setter_names(cls: type) -> frozenset[str]:
    """Names of properties on ``cls`` (they handle redraws themselves)."""
    names = _SETTERS.get(cls)
    if names is None:
        names = frozenset(
            name
            for klass in cls.__mro__
            for name, member in vars(klass).items()
            if isinstance(member, property)
        )
        _SETTERS[cls] = names
    return names


#: Effects ``animate_visibility`` can play (see ``Widget.visibility_animation``).
VISIBILITY_ANIMATIONS = ("fade_scale", "fade", "scale", "slide")

#: Keywords every widget understands through :class:`Widget.__init__`.
_WIDGET_KEYWORDS = frozenset(
    {
        "id",
        "style",
        "color",
        "font_size",
        "visible",
        "enabled",
        "animate_visibility",
        "animation_duration_ms",
        "visibility_animation",
        "accessibility_label",
        "extra",
    }
)

#: ``type_name`` → accepted keywords (including ``kwargs``), filled lazily.
_KEYWORDS: dict[str, frozenset[str]] = {}


def accepted_keywords(cls: type) -> frozenset[str]:
    """Every keyword ``cls`` accepts, the base ones included.

    Used to name the valid arguments in :class:`~pymobile.errors.WidgetKeywordError`
    and by ``check-ui`` to flag a keyword a built-in would refuse.
    """
    names = _KEYWORDS.get(cls.type_name) if hasattr(cls, "type_name") else None
    if names is not None:
        return names
    taken = set(_WIDGET_KEYWORDS)
    for klass in cls.__mro__:
        if klass is object:
            continue
        try:
            # ``vars()`` reads the unbound function out of the class dict;
            # ``klass.__init__`` would trip mypy's "could be a subclass" rule.
            initialiser = vars(klass).get("__init__") or inspect.getattr_static(klass, "__init__")
            signature = inspect.signature(initialiser)
        except (TypeError, ValueError):  # pragma: no cover - C classes
            continue
        for name, parameter in signature.parameters.items():
            if name == "self" or parameter.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue
            taken.add(name)
    names = frozenset(taken)
    if hasattr(cls, "type_name"):
        _KEYWORDS[cls.type_name] = names
    return names


#: A typo is explained with the argument it most likely meant, plus a sentence
#: about where the value belongs when it is a real prop of a *different* widget.
def _keyword_hint(name: str, candidates: Sequence[str]) -> str | None:
    close = get_close_matches(name, candidates, n=1, cutoff=0.7)
    return f"Did you mean {close[0]!r}?" if close else None


#: Style attributes people pass as widget keywords by mistake.
_STYLE_WORDS = frozenset(
    {
        "background",
        "color",
        "colour",
        "bold",
        "italic",
        "font_size",
        "padding",
        "margin",
        "width",
        "height",
        "min_width",
        "max_width",
        "min_height",
        "max_height",
        "aspect_ratio",
        "align",
        "corner_radius",
        "elevation",
        "weight",
    }
)

#: Containers that really do take ``spacing`` themselves.
SPACING_CONTAINERS = (
    "Column",
    "Row",
    "Grid",
    "Wrap",
    "ScrollView",
    "Card",
    "Dialog",
    "Container",
    "Stack",
)


def _keyword_hint_for(name: str, keyword: str, valid: Collection[str]) -> str | None:
    """The sentence printed under "unexpected keyword argument" (C-1, C-2).

    Three cases carry most of the weight: a misspelling, ``spacing`` on a
    widget that has no children, and an ``on_*`` handler on something that is
    not interactive. Each one names the widget or prop to use instead, so the
    message answers "what do I write?" and not only "what is wrong?".
    """
    handlers = sorted(prop for prop in valid if prop.startswith("on_"))
    if keyword.startswith("on_"):
        typo = _keyword_hint(keyword, handlers)
        if typo is not None:
            return typo
        if not handlers:
            return (
                f"{name} is not interactive: {keyword!r} would never fire. Use a widget "
                "with that callback (Button, Chip, ListTile, Link, IconButton) or wrap "
                "the contents in a tappable Card/Container."
            )
        return f"{name} takes {', '.join(handlers)} — not {keyword!r}."
    # Keep an explanatory Style hint for a misspelt shortcut, rather than
    # suggesting only the shorthand and obscuring the existing Style API.
    shortcut = get_close_matches(keyword, ["color", "font_size"], n=1, cutoff=0.8)
    if shortcut:
        return (
            f"Did you mean Style({shortcut[0]}=…) or {name}(…, {shortcut[0]}=…)? "
            f"Style attributes can also be passed through style= on {name}."
        )
    hint = _keyword_hint(keyword, sorted(valid))
    if hint is not None:
        return hint
    # A misspelt Style attribute (colr=, fontsize=) still reads as one.
    close_style = get_close_matches(keyword, sorted(_STYLE_WORDS), n=1, cutoff=0.8)
    if close_style:
        return (
            f"Did you mean Style({close_style[0]}=…) or {name}(…, {close_style[0]}=…)? "
            f"Style attributes are passed through style= on {name}."
        )
    # Colour, size and spacing are *Style* attributes, not keywords: this is
    # the "colr='red' rendered a black label" case with an answer attached.
    style_field = keyword.split("_")[0] if keyword not in _STYLE_WORDS else keyword
    if style_field in _STYLE_WORDS or keyword in _STYLE_WORDS:
        attribute = keyword if keyword in _STYLE_WORDS else style_field
        return (
            f"{keyword!r} is a Style attribute, not a keyword of {name}: write "
            f"{name}(…, style=Style({attribute}=…)). Style holds the visual "
            "attributes; the widget keywords are layout and behaviour."
        )
    if keyword == "spacing" and name not in SPACING_CONTAINERS:
        return (
            "spacing is a prop of "
            + ", ".join(SPACING_CONTAINERS)
            + ": put the children in that container instead of adding spacing "
            "to a leaf widget."
        )
    return None


def check_keywords(cls: type[Widget], props: Mapping[str, Any]) -> None:
    """Raise :class:`~pymobile.errors.WidgetKeywordError` for an unknown keyword.

    Public because the previews and ``check-ui`` ask the same question the
    constructor does — "would this built-in widget accept this keyword?" — and
    the answer must come from one place. It is a no-op for types that are not
    built-ins: their keywords are their own business.
    """
    name = cls.__name__
    if getattr(cls, "type_name", None) not in widget_types():
        return
    if not cls.__module__.startswith("pymobile."):
        return
    valid = accepted_keywords(cls)
    for keyword in sorted(props):
        if keyword in valid:
            continue
        raise WidgetKeywordError(
            name,
            keyword,
            valid=sorted(valid - _WIDGET_KEYWORDS),
            hint=_keyword_hint_for(name, keyword, valid),
        )


def _is_builtin(widget: Widget) -> bool:
    """Whether ``widget`` is a framework component, not an application's own.

    A built-in is a serialised type the framework renders (``widget_types()``)
    *and* a class that ships with the framework — the module check keeps a
    project's ``class TrackRow(Card)`` from being policed as if it were ``Card``
    while still catching Card itself, which forwards its kwargs here. Anything
    else keeps ``**kwargs`` as extension props: that is the documented contract
    for custom widgets (see ``register_widget_type``).
    """
    cls = type(widget)
    if getattr(cls, "type_name", None) not in widget_types():
        return False
    # The framework's own components live in pymobile.core.ui.*; a project's
    # ``class TrackRow(Card)`` — or one of the framework's own tests — is a
    # custom widget whose kwargs are extension props by contract.
    return cls.__module__.startswith("pymobile.core.ui")


def _reject_unknown_keywords(widget: Widget, props: Mapping[str, Any]) -> None:
    """Refuse keywords a built-in widget has no prop for (C-1).

    ``Widget`` subclasses that are not built-ins — a project's own widget, a
    plugin's — keep ``**kwargs`` as extension props: that is how their Java or
    preview renderer receives data. Built-in types are in ``widget_types()``,
    and there an unknown keyword is a typo nine times out of ten; it used to be
    stored silently and ignored by every renderer.
    """
    name = type(widget).__name__
    if not _is_builtin(widget):
        return
    for keyword in sorted(props):
        valid = accepted_keywords(type(widget))
        if keyword in valid:
            continue
        raise WidgetKeywordError(
            name,
            keyword,
            valid=sorted(valid - _WIDGET_KEYWORDS),
            hint=_keyword_hint_for(name, keyword, valid),
        )


def _child_type_reason(parent: Widget, child: object) -> str | None:
    """Why ``child`` cannot go inside ``parent``, or ``None`` when it can.

    ``Column(Label("a"), "text")`` used to sail through ``extend()`` and fail
    three frames later with ``'str' object has no attribute '_parent'`` — a
    message about an attribute the developer never wrote. Two call sites want
    the reason in different sentences: :meth:`Container.add` names the offending
    type, and ``Container.__init__`` keeps the older "children must be Widget
    instances" wording for a bad sequence. Both get it here.
    """
    if isinstance(child, Widget):
        return None
    what = type(child).__name__
    if child is None:
        return (
            "got None. Every child must be a widget instance; check for a "
            "'widget if condition else None' that produced the other branch — or "
            "for a handler written with parentheses, on_press=self.tap(), whose "
            "result is None."
        )
    if isinstance(child, str):
        return (
            f"got {what}. Wrap the text in a widget, for example "
            f"{type(parent).__name__}(Label({child[:40]!r})); a string is not a "
            "child, every child must be a widget instance."
        )
    if callable(child):
        name = getattr(child, "__name__", "make_widget")
        return (
            f"got {what}. A function is not a widget: a factory you forgot to call "
            f"needs parentheses ({type(parent).__name__}({name}())), and a handler "
            f"belongs in a keyword (Button(on_press={name})), not in the children."
        )
    if isinstance(child, Sequence) and not isinstance(child, (str, bytes)):
        return (
            f"got {what}. A list inside a list is flattened only one level deep; "
            "unpack it or pass it flat."
        )
    return (
        f"got {child!r}. Every child must be a widget instance; check for a "
        "'widget if condition else None' that produced the other branch."
    )


def _check_child_type(parent: Widget, child: object) -> None:
    """Reject a non-widget child with the error that names the real mistake.

    The companion of :func:`_child_type_reason` for :meth:`Container.add`, where
    the offending type belongs in the first sentence.
    """
    reason = _child_type_reason(parent, child)
    if reason is None:
        return
    # WidgetTypeError is about find()/get() and takes (id, expected, actual);
    # this is a plain TypeError so `except TypeError` keeps working.
    what = type(child).__name__
    raise TypeError(f"{type(parent).__name__} cannot contain {what}. {reason}") from None


def _extra_props(extra: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate the explicit ``extra={...}`` escape hatch."""
    if extra is None:
        return {}
    if not isinstance(extra, Mapping):
        raise TypeError(
            "extra must be a mapping of extension props, "
            f"got {type(extra).__name__}; write Widget(extra={{'key': value}})"
        )
    for key in extra:
        if not isinstance(key, str):
            raise TypeError(f"extension prop names must be strings, got {key!r}")
        if not key or not key.isidentifier() or key.startswith("_"):
            raise ValueError("widget extension prop names must be public identifiers")
    return dict(extra)


class Widget:
    """Base class for every UI component."""

    #: Type name used in the serialised tree; defaults to the class name.
    type_name: str = "Widget"

    __slots__ = (
        "__weakref__",
        "id",
        "style",
        "_visible",
        "_enabled",
        "_parent",
        "_props",
        "_screen",
        "_explicit_id",
        "_animate_visibility",
        "_animation_duration_ms",
        "_visibility_animation",
        "_accessibility_label",
    )

    def __init__(
        self,
        *,
        id: str | None = None,
        style: Style | None = None,
        visible: bool = True,
        enabled: bool = True,
        animate_visibility: bool = False,
        animation_duration_ms: int = 220,
        visibility_animation: str = "fade_scale",
        accessibility_label: str | None = None,
        extra: Mapping[str, Any] | None = None,
        **props: Any,
    ) -> None:
        if accessibility_label is not None and not isinstance(accessibility_label, str):
            raise TypeError("accessibility_label must be a string or None")
        # Built-ins previously rejected these keywords; custom widgets keep
        # their existing extension-prop semantics. Explicit component-specific
        # parameters (e.g. Icon.color) are consumed by their constructors.
        if _is_builtin(self):
            shortcuts = {key: props.pop(key) for key in ("color", "font_size") if key in props}
            if shortcuts:
                if style is not None:
                    for key in shortcuts:
                        if getattr(style, key) is not None:
                            raise ValueError(f"{key} was provided both directly and in style")
                style = (style or Style()).merge(**shortcuts)
        extension = _extra_props(extra)
        for name in props:
            if name in extension:
                raise TypeError(
                    f"{name!r} was passed both as a keyword argument and in extra=; "
                    "keep the explicit keyword form."
                )
        extension.update(props)
        self._explicit_id = id is not None
        self.id = id or auto_id(type(self).__name__.lower())
        self.style = style or Style()
        if not isinstance(animate_visibility, bool):
            raise TypeError("animate_visibility must be a bool")
        if (
            isinstance(animation_duration_ms, bool)
            or not isinstance(animation_duration_ms, int)
            or not 0 <= animation_duration_ms <= 5000
        ):
            raise ValueError("animation_duration_ms must be an int from 0 to 5000")
        self._visible = visible
        self._enabled = enabled
        if not isinstance(visibility_animation, str) or (
            visibility_animation.lower() not in VISIBILITY_ANIMATIONS
        ):
            raise ValueError(
                f"invalid visibility_animation {visibility_animation!r}; expected one of: "
                + ", ".join(VISIBILITY_ANIMATIONS)
            )
        self._animate_visibility = animate_visibility
        self._animation_duration_ms = animation_duration_ms
        self._visibility_animation = visibility_animation.lower()
        self._accessibility_label = accessibility_label
        self._parent: Widget | None = None
        self._screen: Screen | None = None
        self._props: WidgetProps = {}
        _reject_unknown_keywords(self, props)
        for name, value in extension.items():
            self.set_prop(name, value, invalidate=False)

    def __setattr__(self, name: str, value: Any) -> None:
        """Redraw when a public attribute changes.

        Stateful values with their own property setter (``text``, ``value``,
        ``visible`` …) already schedule a redraw. Plain attributes —
        ``placeholder``, ``ListTile.subtitle``, ``Badge.color``, a new ``style``
        object, ``ProgressText.label`` … — used to change silently until
        something else triggered a render. Mutating a mutable value in place
        (``widget.style.bold = True``) still needs :meth:`invalidate`.
        """
        if name[0] == "_" or name in _setter_names(type(self)):
            object.__setattr__(self, name, value)
            return
        try:
            old = object.__getattribute__(self, name)
        except AttributeError:  # first assignment, from __init__
            object.__setattr__(self, name, value)
            return
        object.__setattr__(self, name, value)
        if old is value:
            return
        try:
            changed = bool(old != value)
        except Exception:  # exotic __eq__: assume it changed
            changed = True
        if changed:
            self.invalidate()

    # -- tree --------------------------------------------------------------
    @property
    def parent(self) -> Widget | None:
        """The widget this one is attached to, if any."""
        return self._parent

    def detach(self) -> None:
        """Remove this widget from its parent, so it can be attached again.

        The explicit spelling of what :meth:`Screen.rebuild` does to a whole
        tree. Needed when one widget is deliberately moved — a stateful
        ``List`` or ``Form`` kept on ``self`` and returned from a second
        ``build()`` that does not go through the owning screen's rebuild::

            self.list.detach()          # it still remembers the old parent
            return Column(self.list)    # …so it can be added here

        Detaching a widget that has no parent is a no-op.
        """
        parent = self._parent
        if parent is None:
            return
        remove = getattr(parent, "remove", None)
        if callable(remove):
            remove(self)
        else:  # pragma: no cover - every framework container has remove()
            self._parent = None

    @property
    def children(self) -> Sequence[Widget]:
        """Child widgets; leaf widgets return an empty tuple."""
        return ()

    def capture_state(self) -> dict[str, Any]:
        """The state this widget owns, for a rebuild to carry over.

        A widget created inside ``build()`` is a new object on every rebuild,
        so whatever the user typed into it went away with the old tree — the
        screen said ``self.search = TextInput(...)`` and the text vanished on
        the next ``refresh()``. The framework now snapshots the interactive
        state of the retiring tree and replays it onto widgets that come back
        with the same id (see :meth:`Screen.rebuild`).

        Leaf widgets return nothing by default; the stateful ones override this
        and :meth:`restore_state`.
        """
        return {}

    def restore_state(self, state: Mapping[str, Any]) -> None:
        """Apply a snapshot taken by :meth:`capture_state` from an earlier build.

        The default does nothing, so a widget that owns no state needs no code
        here. An override applies only what it recognises, which keeps a
        snapshot from an older version of the widget harmless.
        """
        return None

    def walk(self) -> Iterator[Widget]:
        """Depth-first iteration over this widget and its descendants."""
        yield self
        for child in self.children:
            yield from child.walk()

    @overload
    def find(self, widget_id: str) -> Widget | None: ...

    @overload
    def find(self, widget_id: str, kind: type[W]) -> W | None: ...

    def find(self, widget_id: str, kind: type[Widget] | None = None) -> Widget | None:
        """Find a descendant (or self) by id; ``None`` when there is none.

        Pass the widget class as ``kind`` and the result is typed as that
        class, so editors and type checkers know its methods without a cast::

            title = self.find("title", Label)     # Label | None
            if title is not None:
                title.text = "Hi"

        A widget with that id but another type raises
        :class:`~pymobile.errors.WidgetTypeError` instead of handing back the
        wrong object.
        """
        widget = next((node for node in self.walk() if node.id == widget_id), None)
        if widget is not None and kind is not None:
            _check_kind(widget, widget_id, kind)
        return widget

    @overload
    def get(self, widget_id: str) -> Widget: ...

    @overload
    def get(self, widget_id: str, kind: type[W]) -> W: ...

    def get(self, widget_id: str, kind: type[Widget] | None = None) -> Widget:
        """Like :meth:`find`, but the widget must exist — never ``None``.

        ``self.get("title", Label).text = "Hi"`` needs no ``None`` check. A
        missing id raises :class:`~pymobile.errors.WidgetNotFoundError` naming
        the closest ids that do exist (a typo is the usual cause).
        """
        widget = self.find(widget_id) if kind is None else self.find(widget_id, kind)
        if widget is None:
            raise WidgetNotFoundError(widget_id, hint=_not_found_hint(self, widget_id))
        return widget

    def find_all(self, kind: type[W]) -> list[W]:
        """Every descendant (and self) that is an instance of ``kind``, in tree order.

        ``self.find_all(TextInput)`` — all inputs of a form, typed as such.
        """
        return [node for node in self.walk() if isinstance(node, kind)]

    # -- reactivity --------------------------------------------------------
    @property
    def screen(self) -> Screen | None:
        """The screen this widget belongs to, if it is attached to one.

        The link is stored on the root widget only, so this walks up the
        parent chain — a handful of pointer hops on trees of realistic depth.
        """
        node: Widget = self
        while node._parent is not None:
            node = node._parent
        return node._screen

    def invalidate(self) -> None:
        """Mark this widget as changed and schedule a redraw.

        Safe to call at any time: while the widget is detached, during
        ``build()``, or before the app is running. In those cases there is
        nothing on screen yet and the call does nothing.
        """
        try:
            screen = self.screen
        except AttributeError:  # still inside __init__
            return
        if screen is not None:
            screen.invalidate()

    # -- properties --------------------------------------------------------
    @property
    def visible(self) -> bool:
        """Whether the widget is drawn; hidden widgets keep their place free."""
        return self._visible

    @visible.setter
    def visible(self, value: bool) -> None:
        """Show or hide the widget, re-rendering only when the value changes."""
        if value != self._visible:
            self._visible = value
            self.invalidate()

    @property
    def animate_visibility(self) -> bool:
        """Whether visibility changes fade/scale on Android (default: false)."""
        return self._animate_visibility

    @animate_visibility.setter
    def animate_visibility(self, value: bool) -> None:
        """Choose whether hiding and showing is animated on Android; must be a bool."""
        if not isinstance(value, bool):
            raise TypeError("animate_visibility must be a bool")
        if value != self._animate_visibility:
            self._animate_visibility = value
            self.invalidate()

    @property
    def visibility_animation(self) -> str:
        """Which effect ``animate_visibility`` plays.

        ``fade_scale`` (the default) fades and shrinks slightly, ``fade`` only
        changes opacity, ``slide`` moves the widget in from the start edge and
        ``scale`` grows it from 92 %. Ignored unless ``animate_visibility`` is
        true.
        """
        return self._visibility_animation

    @visibility_animation.setter
    def visibility_animation(self, value: str) -> None:
        """Pick the effect by name; anything outside the list raises ``ValueError``."""
        if not isinstance(value, str) or value.lower() not in VISIBILITY_ANIMATIONS:
            raise ValueError(
                f"invalid visibility_animation {value!r}; expected one of: "
                + ", ".join(VISIBILITY_ANIMATIONS)
            )
        if value.lower() != self._visibility_animation:
            self._visibility_animation = value.lower()
            self.invalidate()

    @property
    def animation_duration_ms(self) -> int:
        """Duration of this widget's visibility animation, from 0 to 5000 ms."""
        return self._animation_duration_ms

    @animation_duration_ms.setter
    def animation_duration_ms(self, value: int) -> None:
        """Set the animation length in milliseconds, from 0 to 5000."""
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 5000:
            raise ValueError("animation_duration_ms must be an int from 0 to 5000")
        if value != self._animation_duration_ms:
            self._animation_duration_ms = value
            self.invalidate()

    @property
    def enabled(self) -> bool:
        """Whether the widget reacts to input."""
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        """Enable or disable the widget, re-rendering only when the value changes."""
        if value != self._enabled:
            self._enabled = value
            self.invalidate()

    @property
    def accessibility_label(self) -> str | None:
        """A concise screen-reader name for this widget, when its text is not enough."""
        return self._accessibility_label

    @accessibility_label.setter
    def accessibility_label(self, value: str | None) -> None:
        """Set the screen-reader name, or ``None`` to fall back to the widget's own text."""
        if value is not None and not isinstance(value, str):
            raise TypeError("accessibility_label must be a string or None")
        if value != self._accessibility_label:
            self._accessibility_label = value
            self.invalidate()

    def set_prop(self, name: str, value: object, *, invalidate: bool = True) -> None:
        """Set a validated extension prop for a custom widget/renderer.

        Extension props are deliberately JSON-like, so every renderer receives
        the same portable data rather than a Python callback or host object.
        """
        if not name or not name.isidentifier() or name.startswith("_"):
            raise ValueError("widget extension prop names must be public identifiers")
        try:
            serialised = _serialise_value(value)
        except TypeError as error:
            # The usual cause is a misspelled argument (`Button("b",
            # on_pres=…)`): the key is not a widget prop, so it is stored as an
            # extension prop, and a function is not one.
            raise TypeError(
                f"{error}. {name!r} is not a prop of {type(self).__name__}: extra keyword "
                "arguments become extension props and must be JSON-like — check the "
                "spelling of the argument name."
            ) from error
        if self._props.get(name) != serialised:
            self._props[name] = serialised
            if invalidate:
                self.invalidate()

    def props(self) -> WidgetProps:
        """Serialisable properties of this widget; subclasses extend this.

        The returned mapping is a deep copy so renderers can mutate nested
        dict/list extension props without leaking back into the widget.
        """
        result = _copy_props(self._props)
        if self._accessibility_label is not None:
            result["accessibility_label"] = self._accessibility_label
        return result

    def to_dict(self) -> WidgetNode:
        """Serialise the widget subtree into the public renderer contract.

        A widget that raises while serialising is replaced by red error text
        naming the failure, and its siblings keep rendering. The device
        renderer already behaves this way; doing it here means the desktop
        preview, the browser preview and the snapshot tests agree with the
        phone instead of losing the whole screen to one broken widget.
        """
        try:
            props = self.props()
        except Exception as exc:
            _log.exception("widget %s (%s) failed to serialise", self.id, self.type_name)
            return _error_node(self.id, self.type_name, exc)
        self._warn_stray_props(props)
        node: WidgetNode = {
            "type": self.type_name,
            "id": self.id,
            "visible": self._visible,
            "enabled": self._enabled,
            "props": props,
        }
        try:
            style = self.style.to_dict()
        except Exception:  # pragma: no cover - defensive
            style = {}
        if style:
            node["style"] = style
        if self._animate_visibility:
            node["animation"] = {
                "visibility": self._visibility_animation,
                "duration_ms": self._animation_duration_ms,
            }
        children = []
        for child in self.children:
            try:
                children.append(child.to_dict())
            except Exception as exc:  # a child that cannot even report its own failure
                _log.exception("child of %s failed to serialise", self.id)
                children.append(_error_node(getattr(child, "id", "?"), "Widget", exc))
        if children:
            node["children"] = children
        return node

    def _warn_stray_props(self, rendered: Mapping[str, object]) -> None:
        """Name keyword arguments this built-in widget does not have.

        Extra keywords are stored as *extension props* for custom renderers, so
        they are accepted silently — but on a built-in widget they are almost
        always a typo: ``Label("hi", colr="red")`` rendered a black label and
        said nothing, because the renderer had no idea what ``colr`` was. Custom
        widget types are exempt: extension props are their mechanism.
        """
        if not self._props or self.type_name not in widget_types():
            return
        native = set(rendered) - set(self._props)
        try:
            parameters = set(inspect.signature(type(self).__init__).parameters)
        except (TypeError, ValueError):  # pragma: no cover - builtins / C classes
            parameters = set()
        candidates = sorted(native | parameters)
        for name in sorted(self._props):
            marker = (type(self).__name__, name)
            if marker in _warned_stray_props:
                continue
            _warned_stray_props.add(marker)
            close = get_close_matches(name, candidates, n=1, cutoff=0.7)
            hint = f" Did you mean {close[0]!r}?" if close else ""
            _log.warning(
                "%s has no prop %r: it was stored as an extension prop, which the "
                "renderers ignore.%s",
                type(self).__name__,
                name,
                hint,
            )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<{type(self).__name__} id={self.id!r}>"


class Container(Widget):
    """A widget that owns and lays out children.

    A container can be tappable: ``on_press`` (and ``on_long_press``) turn the
    whole surface into one target, so a card-shaped row of labels and buttons
    no longer has to be rebuilt as a ``ListTile`` with the real content hidden
    in a ``Button`` just to become a tap. Those keywords are part of the
    container itself, not extension props, so they are not the "did you mean"
    of a misspelling — the handler runs when the surface (and not one of the
    interactive children) is tapped::

        Card(Label(song.title), Label(song.artist), on_press=lambda: open(song))

    ``press()``/``long_press()`` are public, so tests and ``Driver.press()``
    reach a tappable container the same way they reach a Button.
    """

    type_name = "Container"

    __slots__ = ("_children", "on_press", "on_long_press", "spacing")

    def __init__(
        self,
        *children: Widget | Sequence[Widget],
        spacing: int | None = None,
        on_press: Callable[[], object] | None = None,
        on_long_press: Callable[[], object] | None = None,
        **kwargs: Any,
    ) -> None:
        if spacing is not None and (
            isinstance(spacing, bool) or not isinstance(spacing, int) or spacing < 0
        ):
            raise ValueError("spacing must be a non-negative int")
        super().__init__(**kwargs)
        # A subclass that lays its children out itself (Column/Row/Grid/Wrap)
        # has already set ``spacing`` before calling up; only a bare Container
        # or Stack takes it from here, and the default must not overwrite the
        # value the subclass computed.
        if spacing is not None or not hasattr(self, "spacing"):
            self.spacing = 0 if spacing is None else spacing
        self.on_press = on_press
        self.on_long_press = on_long_press
        self._children: list[Widget] = []
        flattened: list[Widget] = []
        for child in children:
            if isinstance(child, Sequence) and not isinstance(child, (str, bytes, Widget)):
                # Validate sequences before attaching any of their contents.
                for item in child:
                    if isinstance(item, Widget):
                        continue
                    # The class of the whole expression is reported, as it was
                    # before, but with the child that is actually wrong named.
                    reason = _child_type_reason(self, item)
                    raise TypeError(
                        f"{type(self).__name__} children must be Widget instances: {reason}"
                    ) from None
                flattened.extend(child)
            else:
                # Keep scalar validation with add(): specialized containers
                # such as RadioGroup have their own error type and rules.
                flattened.append(child)
        self.extend(flattened)

    @property
    def pressable(self) -> bool:
        """Whether the container has a tap handler (and draws a touch target)."""
        return self.on_press is not None or self.on_long_press is not None

    def press(self) -> None:
        """Simulate a tap on the surface; ignored while disabled."""
        if self.enabled and self.on_press is not None:
            self.on_press()

    def long_press(self) -> None:
        """Simulate a long press on the surface; ignored while disabled."""
        if self.enabled and self.on_long_press is not None:
            self.on_long_press()

    def props(self) -> WidgetProps:
        """The serialised props: spacing and the two press callbacks, when set."""
        result = super().props()
        if self.spacing:
            result["spacing"] = self.spacing
        if self.on_press is not None:
            result["on_press"] = callback_name(self.on_press)
        if self.on_long_press is not None:
            result["on_long_press"] = callback_name(self.on_long_press)
        return result

    @property
    def children(self) -> Sequence[Widget]:
        """Immutable view over the child list."""
        return tuple(self._children)

    def add(self, child: Widget) -> Widget:
        """Append a child and return it (so calls can be chained/assigned)."""
        _check_child_type(self, child)
        if child is None:
            raise TypeError(
                f"{type(self).__name__} received None as a child; "
                "every child must be a Widget instance. "
                "Check for conditional expressions like "
                "'Label('x') if condition else None' \u2014 use 'visible' instead. "
                "A handler written with parentheses, Button(on_press=self.tap()), "
                "returns None too and belongs in the keyword, not in the children."
            )
        if child is self:
            raise ValueError("a container cannot contain itself")
        # Reject attaching an ancestor below its own descendant. Without this,
        # ``root.add(child); child.add(root)`` forms a cycle and recursion in
        # walk()/to_dict() never terminates.
        ancestor: Widget | None = self
        while ancestor is not None:
            if ancestor is child:
                raise ValueError("a container cannot contain one of its ancestors")
            ancestor = ancestor._parent
        if child._parent is not None:
            # A widget arriving in the tree twice is almost always a side
            # effect of how the framework owns the tree (Screen.build() /
            # Screen.refresh() attaching widgets you also stashed on ``self``),
            # so the error carries a hint. It is also a ValueError, like every
            # other rejection in this method, so existing ``except ValueError``
            # clauses keep working.
            raise WidgetParentError(
                child.id,
                hint=(
                    "A widget can only live in one place. Build the tree from scratch in "
                    "Screen.build(); widgets stored on the screen are detached for you by "
                    "Screen.rebuild() (and Screen.refresh()). Use parent.remove(child) "
                    "or child.detach() to detach one by hand, and note that a second "
                    "build() that is not a rebuild of the owning screen still shares "
                    "the previous tree's parents."
                ),
            )
        # A live add() is checked against the screen's current ids: the
        # initial-build check cannot see widgets added later, and duplicates
        # silently clobber each other in the native renderer. Nothing is
        # attached when the check fails, so a rejected add() leaves the tree
        # exactly as it was.
        screen = self.screen
        if screen is not None:
            screen._check_new_ids(child)
        child._parent = self
        self._children.append(child)
        self.invalidate()
        return child

    def extend(self, children: Sequence[Widget]) -> None:
        """Append several children."""
        for child in children:
            self.add(child)

    def remove(self, child: Widget) -> None:
        """Detach a child (no error if it is not present)."""
        if child in self._children:
            self._children.remove(child)
            child._parent = None
            self.invalidate()

    def clear(self) -> None:
        """Detach every child."""
        if not self._children:
            return
        for child in self._children:
            child._parent = None
        self._children.clear()
        self.invalidate()

    def __len__(self) -> int:
        return len(self._children)

    def __iter__(self) -> Iterator[Widget]:
        return iter(self._children)


def _check_kind(widget: Widget, widget_id: str, kind: type[Widget]) -> None:
    if not isinstance(kind, type):
        raise TypeError(f"kind must be a widget class, got {kind!r}")
    if not isinstance(widget, kind):
        raise WidgetTypeError(widget_id, kind, type(widget))


def _not_found_hint(root: Widget, widget_id: str) -> str:
    """Suggest the ids closest to a missing one."""
    ids = [node.id for node in root.walk()]
    close = get_close_matches(widget_id, ids, n=3, cutoff=0.5)
    if close:
        return "Did you mean " + ", ".join(repr(name) for name in close) + "?"
    return (
        "Give the widget an explicit id (Label('…', id=\"title\")); anonymous "
        "widgets get generated ids such as 'label-1'."
    )


def in_build_scope() -> bool:
    """Whether we are currently inside a Screen.build() call.

    Used to suppress on_change/on_select callbacks during build():
    firing them while the tree is still being constructed would let a handler
    access widgets that haven't been created yet.
    Outside build() (standalone widgets, tests, user interactions) callbacks
    fire normally.
    """
    return _scope.get() is not None


def callback_name(handler: Callable[..., Any] | None) -> str | None:
    """Stable identifier for a callback, used when serialising handlers."""
    if handler is None:
        return None
    return getattr(handler, "__name__", repr(handler))
