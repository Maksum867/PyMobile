"""An interactive desktop preview built on Tkinter.

The ASCII preview answers "does the layout look right"; this one answers
"does the app *work*". It renders the serialised widget tree into real Tk
widgets, so buttons can be clicked, switches flipped and text typed — and the
Python callbacks behind them run exactly as they would on a phone, including
navigation between screens.

Like the Android renderer, a new tree is patched into the existing widgets
whenever the structure is unchanged. Rebuilding wholesale would destroy the
focused Entry on every keystroke, which is precisely the bug the device
renderer already learned to avoid.

Tkinter needs no third-party Python package; Avatar photos optionally use Pillow.
This is a developer
tool: no attempt is made to look like Material Design, only to be faithful
about structure, state and interaction.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._gui_build import _GuiBuildMixin
from ._gui_helpers import _EXTRA_GUI_KINDS as _EXTRA_GUI_KINDS
from ._gui_helpers import _WINDOW as _WINDOW
from ._gui_helpers import _BuildContext as _BuildContext
from ._gui_helpers import _log as _log
from ._gui_helpers import place_flow as place_flow
from ._gui_helpers import skeleton as skeleton
from ._gui_helpers import tkinter_available
from ._gui_paint import _GuiPaintMixin
from .contract import text_value
from .extras_preview import build_extra_gui, patch_extra_gui
from .registry import preview_renderer

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk

    from ..app import App


__all__ = ["GuiPreview", "run_gui", "tkinter_available", "skeleton"]


class GuiPreview(_GuiBuildMixin, _GuiPaintMixin):
    """Renders an :class:`~pymobile.core.app.App` into a Tk window.

    The app keeps driving itself: this class only supplies a bridge that
    turns rendered trees into Tk widgets and feeds interactions back in.
    """

    def __init__(
        self, app: App, *, title: str = "", scale: float = 1.0, assets: str | Path | None = None
    ) -> None:
        import tkinter as tk

        self.app = app
        self.assets = Path(assets) if assets is not None else Path.cwd()
        self._tk = tk
        self.root = tk.Tk()
        self.root.title(title or app.name)
        width, height = (int(value * scale) for value in _WINDOW)
        self.root.geometry(f"{width}x{height}")
        self.root.configure(bg=self.palette["chrome"])
        self.root.protocol("WM_DELETE_WINDOW", self._close)

        header = tk.Frame(self.root, bg=self.palette["chrome"])
        header.pack(fill="x")
        self._header = header
        self._title = tk.Label(
            header,
            text=app.name,
            bg=self.palette["chrome"],
            fg=self.palette["text"],
            font=("TkDefaultFont", 10, "bold"),
            anchor="w",
            padx=12,
            pady=6,
        )
        self._title.pack(side="left")
        self._back = tk.Button(header, text="← back", command=self.back, relief="flat")
        # Packed and forgotten dynamically, so it only shows when it works.

        self._canvas = tk.Frame(self.root, bg=self.palette["bg"])
        self._canvas.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self._status = tk.Label(
            self.root,
            text="",
            bg=self.palette["chrome"],
            fg=self.palette["muted"],
            font=("TkDefaultFont", 9),
            anchor="w",
            padx=12,
            pady=4,
        )
        self._status.pack(fill="x")

        # The snackbar strip sits between the screen and the status line and
        # is only packed while App.snackbar() has one on screen.
        self._snack = tk.Frame(self.root, bg="#323232")
        self._snack_text = tk.Label(
            self._snack, text="", bg="#323232", fg="#FFFFFF", anchor="w", padx=12, pady=8
        )
        self._snack_text.pack(side="left", fill="x", expand=True)
        self._snack_close = tk.Button(
            self._snack,
            text="✕",
            relief="flat",
            bg="#323232",
            fg="#BDBDBD",
            bd=0,
            highlightthickness=0,
            activebackground="#424242",
            command=lambda: self._dispatch("__snackbar__", "dismiss", self._snack_token),
        )
        self._snack_close.pack(side="right")
        self._snack_action = tk.Button(
            self._snack,
            text="",
            relief="flat",
            bg="#323232",
            fg="#8C9EFF",
            bd=0,
            highlightthickness=0,
            activebackground="#424242",
            command=lambda: self._dispatch("__snackbar__", "press", self._snack_token),
        )
        self._snack_token = ""

        #: Leaf widgets by widget id, used to patch instead of rebuild.
        self._widgets: dict[str, Any] = {}
        self._variables: dict[str, Any] = {}
        self._extra_states: dict[str, Any] = {}
        self._skeleton: tuple[Any, ...] | None = None
        self._patching = False
        self._closing = False
        self._revisions: dict[str, int] = {}
        self._sync_theme()

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        """Tear the window down."""
        self._close()

    def _close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.app.stop()
        finally:
            self.root.quit()
            self.root.destroy()

    def run(self) -> None:
        """Enter the Tk main loop until the window is closed."""
        try:
            self.root.mainloop()
        except KeyboardInterrupt:  # pragma: no cover - interactive
            self._close()

    # -- rendering ---------------------------------------------------------

    def render(self, tree: dict[str, Any]) -> None:
        """Show a freshly rendered tree.

        Timers fire on scheduler threads, and Tk may only be touched from the
        thread owning the window, so the work is handed to the event loop.
        """
        if self._closing:
            return
        self.root.after(0, lambda: self._apply(tree))

    def _apply(self, tree: dict[str, Any]) -> None:
        if self._closing:
            return
        if self._sync_theme():
            self._skeleton = None
        depth = self.app.navigator.depth
        self._title.configure(text=str(tree.get("screen") or self.app.name))
        if depth > 1:
            self._back.pack(side="right", padx=8)
        else:
            self._back.pack_forget()

        self._sync_snackbar(tree.get("snackbar"))
        shape = skeleton(tree)
        try:
            if shape == self._skeleton:
                self._patch(tree)
            else:
                self._rebuild(tree)
                self._skeleton = shape
        except Exception as error:  # pragma: no cover - defensive
            _log.exception("preview render failed")
            self._status.configure(text=f"⚠ render error: {error}")

    def _rebuild(self, tree: dict[str, Any]) -> None:
        """Throw the view away and build it again from scratch."""
        for child in self._canvas.winfo_children():
            child.destroy()
        self._widgets.clear()
        self._variables.clear()
        self._extra_states.clear()
        self._revisions.clear()
        self._patching = True
        try:
            self._build(self._canvas, tree)
        finally:
            self._patching = False

    def _patch(self, node: dict[str, Any]) -> None:
        """Update the values of existing widgets in place."""
        self._patching = True
        try:
            self._patch_node(node)
        finally:
            self._patching = False

    def _patch_node(self, node: dict[str, Any]) -> None:
        widget = self._widgets.get(str(node.get("id", "")))
        props = node.get("props", {})
        kind = node.get("type")

        if kind in (
            "Icon",
            "IconButton",
            "AutoComplete",
            "RangeSlider",
            "PageView",
            "Chart",
            "Canvas",
        ):
            patch_extra_gui(self, node)
        elif kind == "RatingBar" and widget is not None:
            self._paint_stars(widget, props.get("rating", 0))
        elif widget is not None:
            state = "normal" if node.get("enabled", True) else "disabled"
            if kind in (
                "Button",
                "TextInput",
                "SearchBar",
                "Switch",
                "Checkbox",
                "Chip",
                "RadioButton",
                "Dropdown",
                "Slider",
            ):
                widget.configure(state=state)
            if kind in ("Label", "Button"):
                widget.configure(text=text_value(props.get("text", "")))
            elif kind in ("ProgressBar", "ProgressText"):
                bar = widget if kind == "ProgressBar" else widget.bar
                mode = "indeterminate" if props.get("indeterminate") else "determinate"
                changed = str(bar.cget("mode")) != mode
                if changed:
                    bar.stop()
                bar.configure(
                    maximum=float(props.get("maximum", 100)) or 100,
                    value=float(props.get("value", 0)),
                    mode=mode,
                )
                if changed and mode == "indeterminate":
                    bar.start(60)
                if kind == "ProgressText":
                    widget.label.configure(text=text_value(props.get("text")))
            elif kind == "Slider":
                widget.configure(
                    from_=float(props.get("minimum", 0)),
                    to=float(props.get("maximum", 100)),
                    resolution=float(props.get("step") or -1),
                )
                variable = self._variables[node["id"]]
                if variable.get() != float(props.get("value", 0)):
                    variable.set(float(props.get("value", 0)))
            elif kind == "Dropdown":
                values = props.get("options") or []
                labels = props.get("labels") or values
                value = props.get("value", "")
                index = values.index(value) if value in values else -1
                self._variables[node["id"]].set(
                    labels[index] if 0 <= index < len(labels) else value
                )
            elif kind == "Stepper":
                widget.label.configure(text=text_value(props.get("value", 0)))
                for button in widget.buttons:
                    button.configure(state=state)
            elif kind in ("SegmentedButtons", "BottomNavigation"):
                self._selection(widget, props, state)
            elif kind == "Chip":
                widget.configure(text=text_value(props.get("text")))
                self._chip_colour(widget, node)
            elif kind == "RadioButton":
                widget.configure(text=text_value(props.get("text")))
                self._variables[node["id"]].set(int(bool(props.get("selected"))))
            elif kind in ("Avatar", "Badge"):
                self._paint_identity(widget, node)
            elif kind == "ListTile":
                widget.configure(text=self._tile_text(props), state=state)
            elif kind in ("Switch", "Checkbox"):
                variable = self._variables.get(node["id"])
                checked = bool(props.get("checked"))
                if variable is not None and variable.get() != checked:
                    variable.set(checked)
                widget.configure(
                    text=text_value(props.get("text", ""))
                    if kind == "Checkbox"
                    else ("on" if checked else "off")
                )
            elif kind in ("TextInput", "SearchBar"):
                variable = self._variables.get(node["id"])
                value = text_value(props.get("value", ""))
                # Never write into the field being typed in: it would move the
                # caret to the end after every keystroke.
                focused = self.root.focus_get() is widget
                revision = int(props.get("revision", 0))
                forced = kind == "SearchBar" or revision != self._revisions.get(node["id"], 0)
                if variable is not None and (not focused or forced) and variable.get() != value:
                    caret = widget.index("insert")
                    variable.set(value)
                    widget.icursor(min(caret, len(value)))
                self._revisions[node["id"]] = revision

        for child in node.get("children", ()):
            self._patch_node(child)

    def _sync_snackbar(self, data: dict[str, Any] | None) -> None:
        if not data:
            self._snack.pack_forget()
            return
        self._snack_token = str(data.get("token", ""))
        self._snack_text.configure(text=str(data.get("message", "")))
        action = str(data.get("action", ""))
        if action:
            self._snack_action.configure(text=action)
            # Packed after ✕ with side="right", so it sits just left of it.
            self._snack_action.pack(side="right")
        else:
            self._snack_action.pack_forget()
        if not self._snack.winfo_ismapped():
            self._snack.pack(fill="x", before=self._status, padx=8, pady=(0, 6))

    def toast(self, message: str) -> None:
        """Show a transient message in the status strip."""
        if self._closing:
            return
        self.root.after(0, lambda: self._status.configure(text=f"🔔 {message}"))
        self.root.after(2500, self._clear_toast)

    def _clear_toast(self) -> None:
        if not self._closing:
            self._status.configure(text="")

    # -- widget construction ----------------------------------------------

    def _build(self, parent: tk.Misc, node: dict[str, Any]) -> None:
        """Create the Tk widget for ``node`` and pack it into ``parent``.

        The drawing lives in the ``_build_*`` methods below, one per widget
        family; this method keeps the prologue, the custom-renderer hook and
        the ``_TK_BUILDERS`` lookup.
        """
        if not node.get("visible", True):
            return

        tk = self._tk
        kind = node.get("type", "Label")
        props = node.get("props", {})
        style = node.get("style", {})
        enabled = node.get("enabled", True)
        widget_id = str(node.get("id", ""))
        background = self._colour(style.get("background"), str(parent.cget("bg")))
        pad = 2

        custom = preview_renderer(kind, "gui")
        if custom is not None:
            try:
                custom(self, parent, node, background)
            except Exception as error:  # pragma: no cover - depends on user code
                _log.warning(
                    "the gui preview renderer for %r failed: %s: %s",
                    kind,
                    type(error).__name__,
                    error,
                )
                tk.Label(
                    parent,
                    text=f"<{kind}: {type(error).__name__}>",
                    fg=self.palette["muted"],
                    bg=background,
                ).pack(anchor="w")
            return
        ctx = _BuildContext(
            parent, node, kind, props, style, enabled, widget_id, background, pad, tk
        )
        if kind in _EXTRA_GUI_KINDS:
            build_extra_gui(self, parent, node, background)
            return

        builder = _TK_BUILDERS.get(kind)
        if builder is not None and builder(self, ctx):
            return

        tk.Label(parent, text=f"<{kind}>", fg=self.palette["muted"], bg=background).pack(anchor="w")

    @property
    def tk(self) -> Any:
        """The tkinter module, for project-registered preview renderers.

        A custom widget's ``gui`` renderer receives the preview, the parent
        frame and the node; importing tkinter itself would tie application
        code (which also runs on the phone) to a desktop-only dependency.
        """
        return self._tk

    def dispatch(self, widget_id: str, kind: str, value: str) -> None:
        """Send an event from a project-registered preview renderer.

        The counterpart of ``on_press=…`` on a built-in widget: a custom Tk
        control calls this to run the application handler exactly as a tap
        on the phone would.
        """
        self._dispatch(widget_id, kind, value)

    def _dispatch(self, widget_id: str, kind: str, value: str) -> None:
        """Feed an interaction back into the application."""
        # Writing a value during a patch must not look like user input.
        if self._closing or self._patching or not widget_id:
            return
        try:
            self.app.handle_ui_event(widget_id, kind, value)
        except Exception as error:  # pragma: no cover - user callback failed
            _log.exception("handler for %s failed", widget_id)
            self._status.configure(text=f"⚠ {type(error).__name__}: {error}")

    def back(self) -> None:
        """Emulate the hardware back button."""
        self._dispatch("system", "back", "")


def run_gui(
    app: App,
    *,
    title: str = "",
    scale: float = 1.0,
    on_ready: Callable[[GuiPreview], None] | None = None,
) -> GuiPreview:
    """Show ``app`` in an interactive window and block until it is closed."""
    preview = GuiPreview(app, title=title, scale=scale)
    if on_ready is not None:
        on_ready(preview)
    preview.run()
    return preview


#: Which ``_build_*`` method draws which widget type. A method that draws
#: several kinds keeps one guard per kind and returns False for the rest.
_TK_BUILDERS: dict[str, Callable[[GuiPreview, _BuildContext], bool]] = {
    "ScrollView": GuiPreview._build_scroll_view,
    "Stack": GuiPreview._build_layout,
    "Column": GuiPreview._build_layout,
    "Container": GuiPreview._build_layout,
    "SafeArea": GuiPreview._build_layout,
    "Expanded": GuiPreview._build_layout,
    "Flexible": GuiPreview._build_layout,
    "Row": GuiPreview._build_layout,
    "Grid": GuiPreview._build_layout,
    "Wrap": GuiPreview._build_layout,
    "RadioGroup": GuiPreview._build_layout,
    "Divider": GuiPreview._build_ornament,
    "Spacer": GuiPreview._build_ornament,
    "Label": GuiPreview._build_label,
    "Button": GuiPreview._build_button,
    "TextInput": GuiPreview._build_text_input,
    "SearchBar": GuiPreview._build_text_input,
    "DatePicker": GuiPreview._build_text_input,
    "TimePicker": GuiPreview._build_text_input,
    "Switch": GuiPreview._build_choice,
    "Checkbox": GuiPreview._build_choice,
    "RadioButton": GuiPreview._build_choice,
    "ProgressBar": GuiPreview._build_indicator,
    "ProgressText": GuiPreview._build_indicator,
    "Image": GuiPreview._build_image,
    "Slider": GuiPreview._build_slider,
    "RatingBar": GuiPreview._build_rating,
    "Dropdown": GuiPreview._build_options,
    "SegmentedButtons": GuiPreview._build_options,
    "Chip": GuiPreview._build_chip,
    "Badge": GuiPreview._build_identity,
    "Avatar": GuiPreview._build_identity,
    "Stepper": GuiPreview._build_stepper,
    "Link": GuiPreview._build_link,
    "DataTable": GuiPreview._build_data_table,
    "List": GuiPreview._build_list,
    "ListTile": GuiPreview._build_list,
    "BottomNavigation": GuiPreview._build_bottom_navigation,
    "Dialog": GuiPreview._build_dialog,
}
