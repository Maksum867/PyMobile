"""Widget builders of the Tk preview."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ._gui_helpers import (
    _VERTICAL,
    _BuildContext,
    place_flow,
)
from ._gui_surface import _GuiSurface
from .contract import text_value

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk


class _GuiBuildMixin(_GuiSurface):
    """Widget builders of the Tk preview."""

    def _build_scroll_view(self, ctx: _BuildContext) -> bool:
        """A scroll area, or a plain row when it scrolls sideways."""
        parent = ctx.parent
        node = ctx.node
        props = ctx.props
        background = ctx.background
        if props.get("horizontal"):
            # No horizontal scrolling in the preview; a plain row keeps the
            # arrangement honest, which is what the picture is for.
            self._build_row(parent, node, background)
        else:
            self._build_scroll(parent, node, background)
        return True
        return True

    def _build_layout(self, ctx: _BuildContext) -> bool:
        """The containers: Stack, the columns, a row, a grid and a wrap."""
        parent = ctx.parent
        node = ctx.node
        kind = ctx.kind
        props = ctx.props
        style = ctx.style
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        if kind == "Stack":
            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="x", pady=pad)
            cells = []
            for child in node.get("children", ()):
                if not child.get("visible", True):
                    continue
                cell = tk.Frame(frame, bg=background)
                self._build(cell, child)
                cell.place(x=0, y=0, relwidth=1)
                cells.append(cell)

            def size_stack(_event: object = None) -> None:
                height = style.get("height")
                height = (
                    int(height)
                    if isinstance(height, (int, float))
                    else max((cell.winfo_reqheight() for cell in cells), default=1)
                )
                if int(frame.cget("height")) != height:
                    frame.configure(height=height)

            frame.bind("<Configure>", size_stack)
            for cell in cells:
                cell.bind("<Configure>", size_stack)
            frame.after_idle(size_stack)
            self._widgets[widget_id] = frame
            self._bind_tap(frame, node, widget_id)
            return True
        if kind in _VERTICAL:
            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="both" if kind != "Column" else "x", expand=kind != "Column", pady=pad)
            self._build_children(frame, node, background)
            # C-3: a tappable container is clickable in the Tk window too, so
            # the preview shows the same interaction as the phone.
            self._bind_tap(frame, node, widget_id)
            return True
        if kind == "Row":
            self._build_row(parent, node, background)
            return True
        if kind == "Grid":
            self._build_grid(parent, node, props, background)
            return True
        if kind == "Wrap":
            self._build_wrap(parent, node, props, background)
            return True
        if kind == "RadioGroup":
            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="x", pady=pad)
            self._build_children(frame, node, background)
            return True
        return False

    def _build_ornament(self, ctx: _BuildContext) -> bool:
        """Non-interactive decoration: a divider and a spacer."""
        parent = ctx.parent
        kind = ctx.kind
        props = ctx.props
        background = ctx.background
        tk = ctx.tk
        if kind == "Divider":
            thickness = max(1, int(props.get("thickness", 1)))
            colour = self.palette["line"]
            tk.Frame(parent, height=thickness, bg=colour).pack(fill="x", pady=6)
            return True
        if kind == "Spacer":
            tk.Frame(parent, height=int(props.get("size", 8)), bg=background).pack()
            return True
        return False

    def _build_label(self, ctx: _BuildContext) -> bool:
        """A label."""
        parent = ctx.parent
        props = ctx.props
        style = ctx.style
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        label = tk.Label(
            parent,
            text=text_value(props.get("text", "")),
            bg=background,
            fg=self._colour(style.get("color"), self.palette["text"]),
            font=self._font(style),
            justify="left",
            anchor="w",
            wraplength=340,
        )
        label.pack(fill="x", pady=pad)
        self._widgets[widget_id] = label
        return True
        return True

    def _build_button(self, ctx: _BuildContext) -> bool:
        """A button."""
        parent = ctx.parent
        node = ctx.node
        props = ctx.props
        style = ctx.style
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        pad = ctx.pad
        tk = ctx.tk
        button = tk.Button(
            parent,
            text=text_value(props.get("text", "")),
            font=self._font(style),
            state="normal" if enabled else "disabled",
            command=lambda: self._dispatch(widget_id, "press", ""),
        )
        self._button_colour(button, node)
        button.pack(fill="x", pady=pad)
        self._widgets[widget_id] = button
        return True
        return True

    def _build_text_input(self, ctx: _BuildContext) -> bool:
        """Text entry: the text field, the search bar and the pickers."""
        parent = ctx.parent
        kind = ctx.kind
        props = ctx.props
        style = ctx.style
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        pad = ctx.pad
        tk = ctx.tk
        if kind == "TextInput":
            variable = tk.StringVar(master=self.root, value=text_value(props.get("value", "")))
            entry = tk.Entry(
                parent,
                textvariable=variable,
                font=self._font(style),
                show="•" if props.get("password") else "",
                state="normal" if enabled else "disabled",
            )
            entry.pack(fill="x", pady=pad)
            variable.trace_add(
                "write",
                lambda *_: self._dispatch(widget_id, "change", variable.get()),
            )
            self._widgets[widget_id] = entry
            self._variables[widget_id] = variable
            self._revisions[widget_id] = int(props.get("revision", 0))
            if props.get("placeholder") and not props.get("value"):
                self._show_placeholder(entry, str(props["placeholder"]))
            return True
        if kind == "SearchBar":
            variable = tk.StringVar(master=self.root, value=text_value(props.get("value", "")))
            entry = tk.Entry(
                parent, textvariable=variable, state="normal" if enabled else "disabled"
            )
            entry.pack(fill="x", pady=pad)
            variable.trace_add(
                "write", lambda *_: self._dispatch(widget_id, "change", variable.get())
            )
            self._widgets[widget_id] = entry
            self._variables[widget_id] = variable
            return True
        if kind in ("DatePicker", "TimePicker"):
            entry = tk.Entry(parent, width=14)
            entry.insert(0, text_value(props.get("value", "")))
            entry.bind(
                "<Return>",
                lambda _event, entry=entry: self._dispatch(widget_id, "change", entry.get()),
            )
            entry.pack(anchor="w", pady=pad)
            return True
        return False

    def _build_choice(self, ctx: _BuildContext) -> bool:
        """On/off choices: a switch, a checkbox and a radio button."""
        parent = ctx.parent
        kind = ctx.kind
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        if kind == "Switch":
            variable = tk.BooleanVar(master=self.root, value=bool(props.get("checked")))
            toggle = tk.Checkbutton(
                parent,
                variable=variable,
                text="on" if variable.get() else "off",
                bg=background,
                anchor="w",
                state="normal" if enabled else "disabled",
                command=lambda: self._dispatch(
                    widget_id, "toggle", "true" if variable.get() else "false"
                ),
            )
            toggle.pack(fill="x", pady=pad)
            self._widgets[widget_id] = toggle
            self._variables[widget_id] = variable
            return True
        if kind in ("Checkbox",):
            variable = tk.BooleanVar(master=self.root, value=bool(props.get("checked")))
            box = tk.Checkbutton(
                parent,
                variable=variable,
                text=text_value(props.get("text", "")),
                bg=background,
                state="normal" if enabled else "disabled",
                command=lambda: self._dispatch(
                    widget_id, "toggle", "true" if variable.get() else "false"
                ),
            )
            box.pack(fill="x", pady=pad)
            self._widgets[widget_id] = box
            self._variables[widget_id] = variable
            return True
        if kind == "RadioButton":
            variable = tk.IntVar(master=self.root, value=int(bool(props.get("selected"))))
            radio = tk.Radiobutton(
                parent,
                text=text_value(props.get("text")),
                variable=variable,
                value=1,
                bg=background,
                state="normal" if enabled else "disabled",
                command=lambda: self._dispatch(widget_id, "press", ""),
            )
            radio.pack(anchor="w")
            self._variables[widget_id] = variable
            self._widgets[widget_id] = radio
            return True
        return False

    def _build_indicator(self, ctx: _BuildContext) -> bool:
        """Progress, as a bar or as a bar with its text."""
        parent = ctx.parent
        kind = ctx.kind
        props = ctx.props
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        if kind == "ProgressBar":
            from tkinter import ttk

            maximum = float(props.get("maximum", 100)) or 100.0
            bar = ttk.Progressbar(
                parent,
                style="PyMobile.Horizontal.TProgressbar",
                maximum=maximum,
                value=float(props.get("value", 0)),
                mode="indeterminate" if props.get("indeterminate") else "determinate",
            )
            bar.pack(fill="x", pady=pad)
            if props.get("indeterminate"):
                bar.start(60)
            self._widgets[widget_id] = bar
            return True
        if kind == "ProgressText":
            from tkinter import ttk

            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="x", pady=pad)
            bar = ttk.Progressbar(
                frame,
                maximum=float(props.get("maximum", 100)) or 100,
                value=float(props.get("value", 0)),
                style="PyMobile.Horizontal.TProgressbar",
            )
            bar.pack(fill="x")
            label = tk.Label(frame, text=text_value(props.get("text")), bg=background, anchor="w")
            label.pack(fill="x")
            frame.bar = bar
            frame.label = label
            self._widgets[widget_id] = frame
            return True
        return False

    def _build_image(self, ctx: _BuildContext) -> bool:
        """A picture placeholder."""
        parent = ctx.parent
        props = ctx.props
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        image = tk.Label(
            parent,
            text=f"🖼 {props.get('source', '')}",
            fg=self.palette["muted"],
            bg=background,
            anchor="w",
        )
        image.pack(fill="x", pady=pad)
        self._widgets[widget_id] = image
        return True
        return True

    def _build_slider(self, ctx: _BuildContext) -> bool:
        """A slider."""
        parent = ctx.parent
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        pad = ctx.pad
        tk = ctx.tk
        variable = tk.DoubleVar(master=self.root, value=float(props.get("value", 0)))
        scale = tk.Scale(
            parent,
            from_=float(props.get("minimum", 0)),
            to=float(props.get("maximum", 100)),
            orient="horizontal",
            resolution=float(props.get("step") or -1),
            state="normal" if enabled else "disabled",
            variable=variable,
            command=lambda v: self._dispatch(widget_id, "change", str(v)),
        )
        scale.pack(fill="x", pady=pad)
        self._widgets[widget_id] = scale
        self._variables[widget_id] = variable
        return True
        return True

    def _build_rating(self, ctx: _BuildContext) -> bool:
        """A rating bar as a row of stars."""
        parent = ctx.parent
        node = ctx.node
        props = ctx.props
        style = ctx.style
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        maximum = max(1, int(props.get("maximum", 5) or 5))
        frame = tk.Frame(parent, bg=background)
        frame.pack(anchor="w", pady=pad)
        colour = self._colour(style.get("color"), self.palette["text"])
        stars: list[Any] = []
        for number in range(1, maximum + 1):
            star = tk.Label(frame, bg=background, fg=colour, font=("TkDefaultFont", 18))
            star.pack(side="left")
            if node.get("enabled", True):
                star.bind(
                    "<Button-1>",
                    lambda _event, n=number: self._dispatch(widget_id, "change", str(float(n))),
                )
            stars.append(star)
        frame.stars = stars  # type: ignore[attr-defined]
        self._paint_stars(frame, props.get("rating", 0))
        self._widgets[widget_id] = frame
        return True
        return True

    def _build_options(self, ctx: _BuildContext) -> bool:
        """A fixed list of options: a drop-down and segmented buttons."""
        parent = ctx.parent
        kind = ctx.kind
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        if kind == "Dropdown":
            # ``options`` is the list of values; ``labels`` is the parallel
            # list of visible strings (falls back to the value).
            option_values = [str(o) for o in (props.get("options") or [])]
            option_labels = [str(lbl) for lbl in (props.get("labels") or option_values)]
            while len(option_labels) < len(option_values):
                option_labels.append(option_values[len(option_labels)])
            default_val = option_values[0] if option_values else ""
            current_value = text_value(props.get("value", default_val))
            try:
                current_label = option_labels[option_values.index(current_value)]
            except ValueError:
                current_label = current_value
            variable = tk.StringVar(master=self.root, value=current_label)

            def _pick(
                lbl: str,
                v: list[str] = option_values,
                labels: list[str] = option_labels,
            ) -> None:
                try:
                    self._dispatch(widget_id, "change", v[labels.index(lbl)])
                except ValueError:
                    self._dispatch(widget_id, "change", lbl)

            menu = tk.OptionMenu(parent, variable, *(option_labels or [""]), command=_pick)
            menu.configure(state="normal" if enabled else "disabled")
            menu.pack(fill="x", pady=pad)
            self._widgets[widget_id] = menu
            self._variables[widget_id] = variable
            return True
        if kind == "SegmentedButtons":
            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="x", pady=pad)
            option_values = [str(o) for o in (props.get("options") or [])]
            option_labels = [str(lbl) for lbl in (props.get("labels") or option_values)]
            while len(option_labels) < len(option_values):
                option_labels.append(option_values[len(option_labels)])
            selected = text_value(props.get("value", ""))
            wrap = bool(props.get("wrap"))
            buttons = []
            for val, lbl in zip(option_values, option_labels, strict=False):
                button = tk.Button(
                    frame,
                    text=lbl,
                    relief="sunken" if val == selected else "raised",
                    command=lambda v=val: self._dispatch(widget_id, "change", v),
                )
                buttons.append(button)
                if not wrap:  # one row; Tk never squeezes a word into a column of letters
                    button.pack(side="left", expand=True, fill="x")
            frame.buttons = buttons
            self._selection(frame, props, "normal" if enabled else "disabled")
            self._widgets[widget_id] = frame
            if wrap:
                self._flow(frame, buttons, 0, 0, "start")
            return True
        return False

    def _build_chip(self, ctx: _BuildContext) -> bool:
        """A chip."""
        parent = ctx.parent
        node = ctx.node
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        pad = ctx.pad
        tk = ctx.tk
        button = tk.Button(
            parent,
            text=text_value(props.get("text")),
            state="normal" if enabled else "disabled",
            command=lambda: self._dispatch(widget_id, "press", ""),
        )
        self._chip_colour(button, node)
        button.pack(anchor="w", pady=pad)
        self._widgets[widget_id] = button
        return True
        return True

    def _build_identity(self, ctx: _BuildContext) -> bool:
        """A badge or an avatar, painted on a canvas."""
        parent = ctx.parent
        node = ctx.node
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        canvas = tk.Canvas(parent, bg=background, highlightthickness=0)
        canvas.pack(anchor="w", pady=pad)
        self._widgets[widget_id] = canvas
        self._paint_identity(canvas, node)
        return True
        return True

    def _build_stepper(self, ctx: _BuildContext) -> bool:
        """A stepper with its minus and plus buttons."""
        parent = ctx.parent
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        frame = tk.Frame(parent, bg=background)
        frame.pack(fill="x", pady=pad)
        minus = tk.Button(
            frame,
            text="-",
            state="normal" if enabled else "disabled",
            command=lambda: self._dispatch(widget_id, "decrement", ""),
        )
        minus.pack(side="left")
        label = tk.Label(frame, text=text_value(props.get("value", 0)), bg=background)
        label.pack(side="left", padx=8)
        plus = tk.Button(
            frame,
            text="+",
            state="normal" if enabled else "disabled",
            command=lambda: self._dispatch(widget_id, "increment", ""),
        )
        plus.pack(side="left")
        frame.label = label
        frame.buttons = [minus, plus]
        self._widgets[widget_id] = frame
        return True
        return True

    def _build_link(self, ctx: _BuildContext) -> bool:
        """A link."""
        parent = ctx.parent
        props = ctx.props
        widget_id = ctx.widget_id
        tk = ctx.tk
        tk.Button(
            parent,
            text=text_value(props.get("text", "")),
            fg="#3F51B5",
            relief="flat",
            command=lambda: self._dispatch(widget_id, "press", ""),
        ).pack(anchor="w")
        return True
        return True

    def _build_data_table(self, ctx: _BuildContext) -> bool:
        """A data table: a header line and one line per record."""
        parent = ctx.parent
        props = ctx.props
        background = ctx.background
        tk = ctx.tk
        headers = " | ".join(str(h) for h in (props.get("headers") or []))
        tk.Label(
            parent,
            text=headers,
            bg=background,
            anchor="w",
            font=("TkDefaultFont", 9, "bold"),
        ).pack(fill="x")
        for row in props.get("rows") or []:
            tk.Label(
                parent,
                text=" | ".join(str(c) for c in row),
                bg=background,
                anchor="w",
            ).pack(fill="x")
        return True
        return True

    def _build_list(self, ctx: _BuildContext) -> bool:
        """A list, and the list rows it is made of."""
        parent = ctx.parent
        node = ctx.node
        kind = ctx.kind
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        if kind == "List":
            frame = tk.Frame(parent, bg=background)
            frame.pack(fill="both", expand=True, pady=pad)
            if props.get("refreshable"):
                # A mouse cannot pull: the gesture becomes a button.
                refreshing = bool(props.get("refreshing"))
                tk.Button(
                    frame,
                    text="⟳ Refreshing…" if refreshing else "↻ Pull to refresh",
                    state="disabled" if refreshing else "normal",
                    command=lambda: self._dispatch(widget_id, "refresh", ""),
                ).pack(fill="x", pady=pad)
            self._build_children(frame, node, background)
            if props.get("has_more"):
                loaded = text_value(props.get("loaded", len(node.get("children", ()))))
                tk.Button(
                    frame,
                    text=f"Load more ({loaded} of {props.get('item_count', '?')})",
                    command=lambda: self._dispatch(widget_id, "load_more", loaded),
                ).pack(fill="x", pady=pad)
            return True
        holder = parent
        if props.get("swipe_left") or props.get("swipe_right"):
            holder = tk.Frame(parent, bg=background)
            holder.pack(fill="x", pady=pad)
            for direction, arrow in (("left", "⟵"), ("right", "⟶")):
                if props.get(f"swipe_{direction}"):
                    tk.Button(
                        holder,
                        text=arrow,
                        bg=self._colour(props.get(f"swipe_{direction}_color"), "#757575"),
                        fg="#FFFFFF",
                        command=lambda d=direction: self._dispatch(widget_id, "swipe", d),
                    ).pack(side="right")
        tile = tk.Button(
            holder,
            text=self._tile_text(props),
            state="normal" if enabled else "disabled",
            command=lambda: self._dispatch(widget_id, "press", ""),
            anchor="w",
        )
        self._widgets[widget_id] = tile
        if holder is parent:
            tile.pack(fill="x", pady=pad)
        else:
            tile.pack(side="left", fill="x", expand=True)
        if props.get("long_pressable"):
            # Right click stands in for touch-and-hold in the Tk window.
            tile.bind(
                "<Button-3>",
                lambda _event, wid=widget_id: self._dispatch(wid, "long_press", ""),
            )
        return True
        return True

    def _build_bottom_navigation(self, ctx: _BuildContext) -> bool:
        """The bottom navigation bar and its tabs."""
        parent = ctx.parent
        props = ctx.props
        enabled = ctx.enabled
        widget_id = ctx.widget_id
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        bar = tk.Frame(parent, bg=background)
        bar.pack(fill="x", pady=pad)
        option_values = [str(o) for o in (props.get("options") or [])]
        option_labels = [str(lbl) for lbl in (props.get("labels") or option_values)]
        while len(option_labels) < len(option_values):
            option_labels.append(option_values[len(option_labels)])
        buttons = []
        for val, lbl in zip(option_values, option_labels, strict=False):
            selected = val == props.get("value")
            button = tk.Button(
                bar,
                text=lbl,
                relief="sunken" if selected else "raised",
                command=lambda v=val: self._dispatch(widget_id, "change", v),
            )
            button.pack(side="left", expand=True, fill="x")
            buttons.append(button)
        bar.buttons = buttons
        self._selection(bar, props, "normal" if enabled else "disabled")
        self._widgets[widget_id] = bar
        return True
        return True

    def _build_dialog(self, ctx: _BuildContext) -> bool:
        """A dialog or a sheet, drawn as a framed box."""
        parent = ctx.parent
        node = ctx.node
        props = ctx.props
        background = ctx.background
        pad = ctx.pad
        tk = ctx.tk
        box = tk.LabelFrame(
            parent, text=text_value(props.get("title", "")), bg=background, padx=8, pady=8
        )
        box.pack(fill="x", pady=pad, side="bottom" if props.get("sheet") else "top")
        self._build_children(box, node, background)
        return True
        return True

    def _build_children(self, frame: tk.Misc, node: dict[str, Any], background: str) -> None:
        """Stack children vertically, honouring the container's spacing."""
        spacing = int(node.get("props", {}).get("spacing", 0))
        for index, child in enumerate(node.get("children", ())):
            if index and spacing:
                self._tk.Frame(frame, height=spacing, bg=background).pack()
            self._build(frame, child)

    def _bind_tap(self, widget: Any, node: dict[str, Any], widget_id: str) -> None:
        """Make a container with ``on_press``/``on_long_press`` tappable (C-3).

        Tk reports a press on the innermost widget, so the binding walks up to
        the container that has a handler; a Button inside a tappable Card keeps
        handling its own taps instead of firing both.
        """
        props = node.get("props", {})
        handlers = {
            "press": bool(props.get("on_press")),
            "long_press": bool(props.get("on_long_press")),
        }
        if not any(handlers.values()):
            return
        if not node.get("enabled", True):
            return
        widget.configure(cursor="hand2")
        if handlers["press"]:
            widget.bind(
                "<Button-1>",
                lambda _event, target=widget_id: self._dispatch(target, "press", ""),
            )
        if handlers["long_press"]:
            # The Tk window has no touch, so a right click stands in for a hold,
            # which is what the browser preview does as well.
            widget.bind(
                "<Button-3>",
                lambda _event, target=widget_id: self._dispatch(target, "long_press", ""),
            )

    def _build_row(self, parent: tk.Misc, node: dict[str, Any], background: str) -> None:
        """A horizontal band; Expanded/Flexible children share the leftovers."""
        tk = self._tk
        frame = tk.Frame(parent, bg=background)
        frame.pack(fill="x", pady=2)
        spacing = int(node.get("props", {}).get("spacing", 0))
        for index, child in enumerate(node.get("children", ())):
            flex = self._flex_of(child)
            cell = tk.Frame(frame, bg=background)
            cell.pack(
                side="left",
                expand=bool(flex),
                fill="both" if flex else "none",
                padx=(spacing if index else 0, 0),
            )
            self._build(cell, child)
        self._bind_tap(frame, node, node.get("id", ""))

    def _build_grid(
        self, parent: tk.Misc, node: dict[str, Any], props: dict[str, Any], background: str
    ) -> None:
        """Lay a Grid out with Tk's own grid geometry manager."""
        tk = self._tk
        columns = max(1, int(props.get("columns", 2)))
        row_spacing = int(props.get("row_spacing", 0))
        column_spacing = int(props.get("column_spacing", 0))

        frame = tk.Frame(parent, bg=background)
        frame.pack(fill="x", pady=2)
        for column in range(columns):
            # uniform= is what makes the columns genuinely equal in width.
            frame.columnconfigure(column, weight=1, uniform="pymobile-grid")

        for index, child in enumerate(node.get("children", ())):
            row, column = divmod(index, columns)
            cell = tk.Frame(frame, bg=background)
            cell.grid(
                row=row,
                column=column,
                sticky="nsew",
                padx=(0 if column == 0 else column_spacing, 0),
                pady=(0 if row == 0 else row_spacing, 0),
            )
            self._build(cell, child)

    def _flow(self, frame: tk.Misc, cells: list[Any], gap: int, run_gap: int, align: str) -> None:
        """Keep ``cells`` laid out as a flow inside ``frame`` whenever it is resized."""

        def layout(_event: object = None) -> None:
            place_flow(frame, cells, gap, run_gap, align)

        frame.bind("<Configure>", layout)
        frame.after_idle(layout)

    def _build_wrap(
        self, parent: tk.Misc, node: dict[str, Any], props: dict[str, Any], background: str
    ) -> None:
        """A Wrap: children side by side, a new line when the row is full."""
        tk = self._tk
        gap = int(props.get("spacing", 0) or 0)
        run_value = props.get("run_spacing")
        run_gap = gap if run_value is None else int(run_value or 0)
        frame = tk.Frame(parent, bg=background, height=1)
        frame.pack(fill="x", pady=2)
        cells = []
        for child in node.get("children", ()):
            if not child.get("visible", True):
                continue  # hidden takes no place, not even a gap
            cell = tk.Frame(frame, bg=background)
            self._build(cell, child)
            cells.append(cell)
        self._flow(frame, cells, gap, run_gap, text_value(props.get("align") or "start"))

    def _build_scroll(self, parent: tk.Misc, node: dict[str, Any], background: str) -> None:
        """A scrollable region: a Canvas holding a Frame, plus a scrollbar."""
        tk = self._tk
        holder = tk.Frame(parent, bg=background)
        holder.pack(fill="both", expand=True)

        canvas = tk.Canvas(holder, bg=background, highlightthickness=0)
        scrollbar = tk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        content = tk.Frame(canvas, bg=background)

        window = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        content.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        # Keep the inner frame as wide as the viewport, or children packed with
        # fill="x" would collapse to their natural width.
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))

        self._build_children(content, node, background)
