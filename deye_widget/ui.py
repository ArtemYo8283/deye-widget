"""Themed Tk building blocks shared by the settings and statistics windows.

Everything is drawn with plain Tk widgets plus a few Pillow-rendered images (toggle switches),
so it follows the active theme in `C` and scales with the screen DPI via `px()`.
"""
import math
import time
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from . import winutil
from .theme import C, mix

FONT = ("Segoe UI", 10)
state = {"k": 1.0, "anim": True}


def px(v):
    return int(round(v * state["k"]))


def ease_out(x):
    return 1 - (1 - x) ** 3


def pulse(period=1.6):
    """0..1..0 over `period` seconds, for skeleton placeholders."""
    return (math.sin(time.monotonic() * 2 * math.pi / period) + 1) / 2


def rrect(cv, x1, y1, x2, y2, r, **kw):
    """Rounded rectangle on a Tk canvas (smoothed polygon)."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, outline="", **kw)


def skeleton_colors(bg):
    """Two placeholder shades that read on the given surface."""
    return mix(bg, C.node_edge, 0.9), mix(bg, C.muted, 0.28)


# ---------------------------------------------------------------- window base

class ThemedWindow:
    """A Toplevel whose content can be rebuilt in place (theme / language change) without the
    window disappearing: the new content is built first and swapped in within one Tk idle cycle."""

    title_key = ""

    def __init__(self, app):
        self.app = app
        self.win = None
        self.content = None
        self._open(None)

    def _sync_state(self):
        state["k"] = self.app.dpi_k
        state["anim"] = bool(self.app.cfg.get("animations", True))

    def _open(self, pos):
        from .i18n import t
        self._sync_state()
        win = self.win = tk.Toplevel(self.app.root)
        win.withdraw()   # never show a half-built window
        win.title(t(self.title_key))
        win.configure(bg=C.card)
        win.resizable(False, False)
        self._build_content()
        win.update_idletasks()
        winutil.set_titlebar_dark(win, C.is_dark)
        if pos:
            win.geometry(f"+{pos[0]}+{pos[1]}")
        else:
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            win.geometry(f"+{(sw - win.winfo_reqwidth()) // 2}+{max((sh - win.winfo_reqheight()) // 3, 20)}")
        win.deiconify()
        win.lift()
        win.focus_force()

    def _build_content(self):
        old = self.content
        self.content = tk.Frame(self.win, bg=C.card)
        self.build(self.content)
        if old is not None:
            old.destroy()
        self.content.pack(fill="both", expand=True)

    def build(self, parent):
        raise NotImplementedError

    def alive(self):
        try:
            return bool(self.win and self.win.winfo_exists())
        except tk.TclError:
            return False

    def show(self):
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def rebuild(self):
        from .i18n import t
        self._sync_state()
        self.win.configure(bg=C.card)
        self.win.title(t(self.title_key))
        self._build_content()
        winutil.set_titlebar_dark(self.win, C.is_dark)
        winutil.redraw_frame(self.win)


# ---------------------------------------------------------------- simple helpers

def frame(parent, bg=None, **pack):
    f = tk.Frame(parent, bg=bg or C.card)
    f.pack(**({"anchor": "w", "fill": "x", "pady": 3} | pack))
    return f


def label(parent, text, muted=False, size=10, bold=False, wrap=0, bg=None, **pack):
    lb = tk.Label(parent, text=text, bg=bg or C.card, fg=C.muted if muted else C.fg, justify="left",
                  font=("Segoe UI Semibold" if bold else "Segoe UI", size), wraplength=wrap)
    if pack:
        lb.pack(**pack)
    return lb


def section(parent, text, pady=(16, 6)):
    tk.Label(parent, text=text.upper(), bg=C.card, fg=C.muted, font=("Segoe UI Semibold", 8)
             ).pack(anchor="w", pady=pady)


def entry(parent, value, width=14, bg=None):
    var = tk.StringVar(value="" if value is None else str(value))
    e = tk.Entry(parent, textvariable=var, width=width, bg=bg or C.node, fg=C.fg, insertbackground=C.fg,
                 relief="flat", font=FONT, highlightthickness=1, highlightbackground=C.node_edge,
                 highlightcolor=C.blue, disabledbackground=bg or C.node)
    return var, e


# ---------------------------------------------------------------- buttons

class Btn(tk.Label):
    """Flat button with hover and press states (a Label, so it looks the same everywhere)."""

    def __init__(self, parent, text, cmd, primary=False, padx=14, pady=5, size=10, base=None):
        super().__init__(parent, text=text, bd=0, cursor="hand2", highlightthickness=1,
                         font=("Segoe UI Semibold" if primary else "Segoe UI", size),
                         padx=px(padx), pady=px(pady))
        self.cmd, self.primary, self.base, self.enabled = cmd, primary, base, True
        self._hover = self._down = False
        self._paint()
        self.bind("<Enter>", lambda e: self._set(hover=True))
        self.bind("<Leave>", lambda e: self._set(hover=False, down=False))
        self.bind("<ButtonPress-1>", lambda e: self._set(down=True))
        self.bind("<ButtonRelease-1>", self._release)

    def _set(self, hover=None, down=None):
        if hover is not None:
            self._hover = hover
        if down is not None:
            self._down = down
        self._paint()

    def _release(self, e):
        fire = self._down and self.enabled and 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        self._set(down=False)
        if fire and self.cmd:
            self.cmd()

    def _paint(self):
        if self.primary:
            base, hover, down, fg = C.blue, C.accent_hover, mix(C.blue, C.card, 0.25), C.on_accent
            border = base
        else:
            base = self.base or C.node
            hover = mix(base, C.node_edge if C.is_dark else C.muted, 0.55 if C.is_dark else 0.12)
            down = mix(base, C.node_edge if C.is_dark else C.muted, 0.9 if C.is_dark else 0.22)
            fg, border = C.fg, C.node_edge
        if not self.enabled:
            bg, fg = (mix(C.blue, C.card, 0.55) if self.primary else base), (C.on_accent if self.primary else C.muted)
        else:
            bg = down if self._down else hover if self._hover else base
        self.configure(bg=bg, fg=fg, highlightbackground=border if not self.primary else bg,
                       highlightcolor=border if not self.primary else bg,
                       cursor="hand2" if self.enabled else "arrow")

    def set_enabled(self, on):
        self.enabled = bool(on)
        self._paint()

    def set_text(self, text):
        self.configure(text=text)


def button(parent, text, cmd, primary=False, padx=14, base=None):
    return Btn(parent, text, cmd, primary=primary, padx=padx, base=base)


class Segmented:
    """Pill group: a track with one highlighted option."""

    def __init__(self, parent, options, current, on_select, padx=10, track=None, size=9):
        self.track = track or C.node
        self.size = size
        self.on_select = on_select
        self.frame = tk.Frame(parent, bg=self.track, padx=px(2), pady=px(2),
                              highlightthickness=1, highlightbackground=C.node_edge)
        self.items = {}
        self.current = None
        self.hover = None
        for val, text in options:
            lb = tk.Label(self.frame, text=text, bd=0, cursor="hand2", font=("Segoe UI", size),
                          padx=px(padx), pady=px(3))
            lb.pack(side="left", padx=(0, px(1)))
            lb.bind("<Button-1>", lambda e, v=val: self._click(v))
            lb.bind("<Enter>", lambda e, v=val: self._hover(v))
            lb.bind("<Leave>", lambda e: self._hover(None))
            self.items[val] = lb
        self.set(current)

    def _click(self, v):
        if v == self.current:
            return
        self.set(v)
        self.on_select(v)

    def _hover(self, v):
        self.hover = v
        self._paint()

    def set(self, current):
        self.current = current
        self._paint()

    def _paint(self):
        hover_bg = mix(self.track, C.node_edge if C.is_dark else C.muted, 0.6 if C.is_dark else 0.12)
        for v, lb in self.items.items():
            on = v == self.current
            lb.configure(bg=C.blue if on else hover_bg if v == self.hover else self.track,
                         fg=C.on_accent if on else C.fg)


# ---------------------------------------------------------------- toggle switch

_toggle_cache = {}


def _toggle_image(pos, bg):
    key = (C.name, state["k"], bg, round(pos, 3))
    img = _toggle_cache.get(key)
    if img is None:
        S = 4
        w, h = px(40), px(22)
        W, H = w * S, h * S
        im = Image.new("RGB", (W, H), bg)
        d = ImageDraw.Draw(im)
        off_track = mix(bg, C.muted, 0.45 if C.is_dark else 0.38)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=H / 2, fill=mix(off_track, C.blue, pos))
        r = H / 2 - 3 * state["k"] * S
        cx = H / 2 + (W - H) * pos
        d.ellipse([cx - r, H / 2 - r, cx + r, H / 2 + r], fill="#ffffff")
        img = ImageTk.PhotoImage(im.resize((w, h), Image.LANCZOS))
        _toggle_cache[key] = img
    return img


class Toggle:
    """Animated on/off switch. cmd(bool) is called on user clicks only."""

    STEPS = 8

    def __init__(self, parent, value, cmd, bg=None):
        self.bg = bg or C.card
        self.value = bool(value)
        self.cmd = cmd
        self.pos = 1.0 if self.value else 0.0
        self._job = None
        self.widget = tk.Label(parent, bg=self.bg, bd=0, cursor="hand2", image=_toggle_image(self.pos, self.bg))
        self.widget.bind("<Button-1>", lambda e: self.toggle())

    def pack(self, **kw):
        self.widget.pack(**kw)
        return self

    def toggle(self):
        self.set(not self.value, animate=True)
        self.cmd(self.value)

    def set(self, value, animate=False):
        value = bool(value)
        if value == self.value and self._job is None:
            return
        self.value = value
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None
        if animate and state["anim"]:
            self._t0, self._from = time.monotonic(), self.pos
            self._step()
        else:
            self.pos = float(value)
            self.widget.configure(image=_toggle_image(self.pos, self.bg))

    def _step(self):
        f = min((time.monotonic() - self._t0) / 0.18, 1.0)
        target = float(self.value)
        pos = self._from + (target - self._from) * ease_out(f)
        self.pos = round(pos * self.STEPS) / self.STEPS if f < 1 else target
        try:
            self.widget.configure(image=_toggle_image(self.pos, self.bg))
        except tk.TclError:
            return
        self._job = self.widget.after(16, self._step) if f < 1 else None


# ---------------------------------------------------------------- icons

_icon_cache = {}


def wifi_icon(size, bg):
    """Anti-aliased logger badge: a tinted circle with a Wi-Fi glyph (round-capped arcs)."""
    key = (C.name, state["k"], size, bg)
    img = _icon_cache.get(key)
    if img is None:
        S = 4
        n = px(size)
        W = n * S
        im = Image.new("RGB", (W, W), bg)
        d = ImageDraw.Draw(im)
        d.ellipse([0, 0, W - 1, W - 1], fill=mix(bg, C.blue, 0.16))
        cx, cy = W / 2, W * 0.66
        lw = W * 0.075
        for r in (0.15, 0.27, 0.39):
            rr = W * r
            d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 225, 315, fill=C.blue, width=round(lw))
            for a in (225, 315):   # round caps
                x = cx + (rr - lw / 2) * math.cos(math.radians(a))
                y = cy + (rr - lw / 2) * math.sin(math.radians(a))
                d.ellipse([x - lw / 2, y - lw / 2, x + lw / 2, y + lw / 2], fill=C.blue)
        dot = W * 0.055
        d.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=C.blue)
        img = ImageTk.PhotoImage(im.resize((n, n), Image.LANCZOS))
        _icon_cache[key] = img
    return img


# ---------------------------------------------------------------- stepper

class Stepper:
    """− value + control; also reacts to the mouse wheel."""

    def __init__(self, parent, value, lo, hi, step, cmd, fmt=str, wrap=False, track=None, width=4):
        self.value, self.lo, self.hi, self.step, self.cmd, self.fmt, self.wrap = value, lo, hi, step, cmd, fmt, wrap
        self.track = track or C.card
        self.frame = tk.Frame(parent, bg=self.track, highlightthickness=1, highlightbackground=C.node_edge)
        self.minus = self._btn("−", -1)
        self.lbl = tk.Label(self.frame, text=fmt(value), bg=self.track, fg=C.fg, font=FONT, width=width)
        self.lbl.pack(side="left")
        self.plus = self._btn("+", 1)
        self.minus.pack(side="left", before=self.lbl)
        for w in (self.frame, self.lbl, self.minus, self.plus):
            w.bind("<MouseWheel>", lambda e: self._change(1 if e.delta > 0 else -1))

    def _btn(self, text, d):
        hover = mix(self.track, C.node_edge if C.is_dark else C.muted, 0.6 if C.is_dark else 0.12)
        b = tk.Label(self.frame, text=text, bg=self.track, fg=C.muted, font=("Segoe UI", 11), padx=px(8),
                     cursor="hand2")
        b.bind("<Button-1>", lambda e: self._change(d))
        b.bind("<Enter>", lambda e: b.configure(bg=hover, fg=C.fg))
        b.bind("<Leave>", lambda e: b.configure(bg=self.track, fg=C.muted))
        if d > 0:
            b.pack(side="left")
        return b

    def _change(self, d):
        v = self.value + d * self.step
        if self.wrap:
            span = self.hi - self.lo + self.step
            v = self.lo + (v - self.lo) % span
        else:
            v = max(self.lo, min(self.hi, v))
        if v != self.value:
            self.value = v
            self.lbl.configure(text=self.fmt(v))
            self.cmd(v)

    def pack(self, **kw):
        self.frame.pack(**kw)
        return self


# ---------------------------------------------------------------- cards with rows

class Card:
    """A bordered surface holding setting rows separated by hairlines."""

    def __init__(self, parent, pady=(0, 10)):
        self.bg = C.node
        self.frame = tk.Frame(parent, bg=self.bg, highlightthickness=1, highlightbackground=C.node_edge)
        self.frame.pack(fill="x", pady=pady)
        self.rows = 0

    def separator(self, parent=None):
        tk.Frame(parent or self.frame, bg=C.node_edge, height=1).pack(fill="x", padx=px(14))

    def row(self, title, desc=None, wrap=330):
        """Returns (row_frame, control_frame). Controls are packed into control_frame from the right."""
        if self.rows:
            self.separator()
        self.rows += 1
        r = tk.Frame(self.frame, bg=self.bg)
        r.pack(fill="x", padx=px(14), pady=px(9))
        ctl = tk.Frame(r, bg=self.bg)
        ctl.pack(side="right", padx=(px(12), 0))
        txt = tk.Frame(r, bg=self.bg)
        txt.pack(side="left", fill="x", expand=True)
        r.title = tk.Label(txt, text=title, bg=self.bg, fg=C.fg, font=FONT, anchor="w", justify="left",
                           wraplength=px(wrap))
        r.title.pack(anchor="w", fill="x")
        r.labels = [txt, r.title]
        if desc:
            d = tk.Label(txt, text=desc, bg=self.bg, fg=C.muted, font=("Segoe UI", 9), anchor="w", justify="left",
                         wraplength=px(wrap))
            d.pack(anchor="w", fill="x")
            r.labels.append(d)
        return r, ctl

    def toggle_row(self, title, desc, value, cmd):
        r, ctl = self.row(title, desc)
        tg = Toggle(ctl, value, cmd, bg=self.bg).pack(side="right")
        for w in [r] + r.labels:
            w.bind("<Button-1>", lambda e: tg.toggle())
            w.configure(cursor="hand2")
        return tg


# ---------------------------------------------------------------- legacy helper

def checkbox(parent, text, value, cmd):
    """Plain toggle line outside a card (kept for small dialogs)."""
    row = tk.Frame(parent, bg=C.card)
    row.pack(anchor="w", fill="x", pady=2)
    tg = Toggle(row, value, cmd, bg=C.card).pack(side="left")
    lb = tk.Label(row, text=text, bg=C.card, fg=C.fg, font=FONT, cursor="hand2")
    lb.pack(side="left", padx=px(8))
    lb.bind("<Button-1>", lambda e: tg.toggle())
    return tg
