"""Theme, font and colour helpers of the Tk preview."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from ._gui_helpers import (
    _PALETTE,
)
from ._gui_surface import _GuiSurface
from .contract import text_value

if TYPE_CHECKING:  # pragma: no cover - typing only
    import tkinter as tk


class _GuiPaintMixin(_GuiSurface):
    """Theme, font and colour helpers of the Tk preview."""

    @staticmethod
    def _paint_stars(frame: Any, rating: Any) -> None:
        """Show ``rating`` as filled and empty stars (rounded to whole stars)."""
        try:
            filled = round(float(rating or 0))
        except (TypeError, ValueError):
            filled = 0
        for index, star in enumerate(frame.stars):
            star.configure(text="★" if index < filled else "☆")

    def _show_placeholder(self, entry: tk.Entry, text: str) -> None:
        """Grey placeholder text that disappears on focus."""
        entry.insert(0, text)
        entry.configure(fg=self.palette["muted"])

        def on_focus_in(_event: object) -> None:
            if entry.get() == text:
                entry.delete(0, "end")
                entry.configure(fg=self.palette["text"])

        entry.bind("<FocusIn>", on_focus_in)

    # -- helpers -----------------------------------------------------------

    def _flex_of(self, node: dict[str, Any]) -> int:
        """The flex share a row child claims, or 0 for a fixed-size child."""
        if node.get("type") in ("Expanded", "Flexible"):
            return int(node.get("props", {}).get("flex", 1))
        weight = node.get("style", {}).get("weight")
        return int(weight) if weight else 0

    def _font(self, style: dict[str, Any]) -> tuple[Any, ...]:
        """The Tk font descriptor for a serialised Style.

        A named family has to be a *real* installed family: Tk silently keeps
        the previous font otherwise, and a mockup that quietly ignores
        ``font_family`` is worse than one that does not offer it. So the family
        is resolved through ``tkinter.font.families()`` and an unknown name
        falls back to the default — with the slant and underline flags Python
        always supported and the desktop window never applied.
        """
        size = int(style.get("font_size", 11))
        weight = "bold" if style.get("bold") else "normal"
        slant = "italic" if style.get("italic") else "roman"
        underline = bool(style.get("underline"))
        strike = bool(style.get("strikethrough"))
        family = self._family(style.get("font_family"))
        needs_options = slant != "roman" or underline or strike
        if needs_options:
            overstrike = 1 if strike else 0
            return (family, max(7, size), weight, slant, int(underline), overstrike)
        return (
            (family, max(7, size), weight)
            if family != "TkDefaultFont"
            else (
                "TkDefaultFont",
                max(7, size),
                weight,
            )
        )

    def _family(self, requested: Any) -> str:
        """Resolve ``Style(font_family=…)`` against the families Tk really has."""
        if not isinstance(requested, str) or not requested.strip():
            return "TkDefaultFont"
        from tkinter import font as tkfont

        try:
            available = {name.lower(): name for name in tkfont.families(self.root)}
        except Exception:  # pragma: no cover - a Tk without font support
            return "TkDefaultFont"
        for name in requested.split(","):
            wanted = name.strip().strip("'\"").lower()
            if not wanted:
                continue
            if wanted in available:
                return available[wanted]
            without_spaces = {name.replace(" ", "").lower(): name for name in available}
            if wanted.replace(" ", "") in without_spaces:
                return without_spaces[wanted.replace(" ", "")]
            # Tk reports family names with spaces ("DejaVu Serif"), so compare
            # without them: a lookup table of squashed names never matched.
            squashed = {name.replace(" ", "").lower(): name for name in available}
            alias = {
                "serif": ("dejavuserif", "times", "georgia", "liberationserif", "notoserif"),
                "monospace": ("dejavusansmono", "courier", "consolas", "liberationmono"),
                "sans-serif": ("dejavusans", "arial", "helvetica", "liberationsans"),
            }.get(wanted, ())
            for candidate in alias:
                if candidate in squashed:
                    return squashed[candidate]
            for candidate in alias:
                if candidate in available:
                    return available[candidate]
        return "TkDefaultFont"

    def _colour(self, value: Any, fallback: str) -> str:
        """Translate a framework colour into one Tk understands."""
        if not isinstance(value, str) or not value.startswith("#"):
            return fallback
        # Tk knows #RGB and #RRGGBB but not Android's #AARRGGBB.
        return f"#{value[3:]}" if len(value) == 9 else value

    def _background(self, style: dict[str, Any]) -> str:
        return self._colour(style.get("background"), self.palette["bg"])

    @property
    def palette(self) -> dict[str, str]:
        """The colours of the current preview theme."""
        return getattr(self, "_palette", _PALETTE)

    def _sync_theme(self) -> bool:
        from tkinter import ttk

        from .theme import Theme

        theme = getattr(self.app, "theme", Theme.light())
        names = {
            "bg": "BACKGROUND",
            "chrome": "SURFACE",
            "surface": "SURFACE",
            "text": "TEXT",
            "muted": "TEXT_MUTED",
            "line": "TEXT_MUTED",
            "primary": "PRIMARY",
            "on_primary": "ON_PRIMARY",
            "error": "ERROR",
        }
        palette = {
            key: self._colour(theme[name], _PALETTE.get(key, "#FFFFFF"))
            for key, name in names.items()
        }
        if getattr(self, "_palette", None) == palette:
            return False
        self._palette = palette
        self.root.configure(bg=palette["chrome"])
        self._header.configure(bg=palette["chrome"])
        self._canvas.configure(bg=palette["bg"])
        self._title.configure(bg=palette["chrome"], fg=palette["text"])
        self._status.configure(bg=palette["chrome"], fg=palette["muted"])
        self._back.configure(
            bg=palette["chrome"],
            fg=palette["text"],
            activebackground=palette["surface"],
            activeforeground=palette["text"],
        )
        for resource, colour in {
            "Background": palette["bg"],
            "Foreground": palette["text"],
            "activeBackground": palette["surface"],
            "activeForeground": palette["text"],
            "selectColor": palette["surface"],
            "insertBackground": palette["text"],
            "selectBackground": palette["primary"],
            "selectForeground": palette["on_primary"],
            "disabledForeground": palette["muted"],
            "troughColor": palette["surface"],
        }.items():
            self.root.option_add("*" + resource, colour)
        style = ttk.Style(self.root)
        if "clam" in style.theme_names():
            style.theme_use("clam")
        style.configure(
            "PyMobile.Horizontal.TProgressbar",
            background=palette["primary"],
            troughcolor=palette["surface"],
            bordercolor=palette["surface"],
        )
        return True

    def _button_colour(self, button: Any, node: dict[str, Any]) -> None:
        from .theme import _readable_on

        variant = node.get("props", {}).get("variant", "primary")
        bg, fg = self.palette["primary"], self.palette["on_primary"]
        if variant in ("text", "outlined", "tonal"):
            bg, fg = self.palette["surface"], self.palette["primary"]
        elif variant == "danger":
            bg = self.palette["error"]
            fg = _readable_on(bg)
        style = node.get("style", {})
        bg, fg = self._colour(style.get("background"), bg), self._colour(style.get("color"), fg)
        button.configure(bg=bg, fg=fg, activebackground=bg, activeforeground=fg)

    def _chip_colour(self, button: Any, node: dict[str, Any]) -> None:
        selected = node.get("props", {}).get("selected", False)
        style = node.get("style", {})
        bg = self._colour(
            style.get("background"), self.palette["primary" if selected else "surface"]
        )
        fg = self._colour(style.get("color"), self.palette["on_primary" if selected else "text"])
        button.configure(
            bg=bg,
            fg=fg,
            activebackground=bg,
            activeforeground=fg,
            relief="sunken" if selected else "raised",
        )

    def _selection(self, frame: Any, props: dict[str, Any], state: str) -> None:
        for button, value in zip(frame.buttons, props.get("options", ()), strict=False):
            selected = value == props.get("value")
            bg = self.palette["primary" if selected else "surface"]
            fg = self.palette["on_primary" if selected else "text"]
            button.configure(
                relief="sunken" if selected else "raised",
                bg=bg,
                fg=fg,
                activebackground=bg,
                activeforeground=fg,
                state=state,
            )

    @staticmethod
    def _tile_text(props: dict[str, Any]) -> str:
        title = text_value(props.get("title"))
        subtitle, trailing = text_value(props.get("subtitle")), text_value(props.get("trailing"))
        return (
            title + ("    " + trailing if trailing else "") + ("\n" + subtitle if subtitle else "")
        )

    def _paint_identity(self, canvas: Any, node: dict[str, Any]) -> None:
        from tkinter.font import Font

        props, style = node.get("props", {}), node.get("style", {})
        signature = (repr(props), repr(style))
        if getattr(canvas, "identity_signature", None) == signature:
            return
        canvas.identity_signature = signature
        avatar = node.get("type") == "Avatar"
        text = text_value(props.get("text"))
        if avatar:
            text = text[:2].upper()
        font = self._font(style)
        measured = Font(root=self.root, font=font)
        natural_w = props.get("size", 48) if avatar else measured.measure(text) + 12
        natural_h = props.get("size", 48) if avatar else measured.metrics("linespace") + 4
        width, height = style.get("width"), style.get("height")
        width = max(1, int(width if isinstance(width, (int, float)) else natural_w))
        height = max(1, int(height if isinstance(height, (int, float)) else natural_h))
        bg = self._colour(style.get("background", props.get("background")), self.palette["primary"])
        fg = self._colour(style.get("color", props.get("color")), self.palette["on_primary"])
        canvas.configure(width=width, height=height)
        canvas.delete("all")
        canvas.photo = None
        if avatar:
            canvas.create_oval(0, 0, width, height, fill=bg, outline="")
        else:
            radius = min(width, height) / 2
            canvas.create_oval(0, 0, radius * 2, height, fill=bg, outline="")
            canvas.create_oval(width - radius * 2, 0, width, height, fill=bg, outline="")
            canvas.create_rectangle(radius, 0, width - radius, height, fill=bg, outline="")
        canvas.create_text(width / 2, height / 2, text=text, fill=fg, font=font)
        source = text_value(props.get("source")) if avatar else ""
        if source:
            try:
                from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageTk

                path = Path(source)
                if not path.is_absolute():
                    path = self.assets / path
                with Image.open(path) as original:
                    photo = ImageOps.fit(original.convert("RGBA"), (width, height))
                mask = Image.new("L", (width, height))
                ImageDraw.Draw(mask).ellipse((0, 0, width - 1, height - 1), fill=255)
                photo.putalpha(ImageChops.multiply(mask, photo.getchannel("A")))
                canvas.photo = ImageTk.PhotoImage(photo, master=self.root)
                # Photo replaces initials, but retains the coloured circular fallback.
                canvas.delete("all")
                canvas.create_oval(0, 0, width, height, fill=bg, outline="")
                canvas.create_image(0, 0, anchor="nw", image=canvas.photo)
            except (ImportError, OSError, ValueError):
                pass  # Pillow is optional; missing/unsupported images keep initials.
