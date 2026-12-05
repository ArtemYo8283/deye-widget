"""Static layer of the widget (card, nodes, icons, flow lines) rendered with Pillow at 3x and
downsampled, so shapes are anti-aliased. Text and animated parts are drawn by Tk on top."""
import math
import os

from PIL import Image, ImageDraw, ImageFont

from .theme import C
from .winutil import FONTS

W = 340
NODE_HALF = 27


class Layout:
    """All coordinates in logical px (scaled by the app). With PV enabled the runtime block
    moves to its own row and the flow diagram shifts down, the PV node takes the top-left."""

    def __init__(self, pv: bool):
        self.pv = pv
        dy = 70 if pv else 0
        self.W, self.H = W, 356 + dy
        self.runtime = (16, 50) if not pv else (16, 46)
        self.runtime_wide = pv
        self.GRID = (284, 84 + dy)
        self.INV = (170, 168 + dy)
        self.BATT = (56, 240 + dy)
        self.LOAD = (284, 240 + dy)
        self.PV = (56, 84 + dy) if pv else None
        bat_in = 178 if pv else 168
        self.path_grid = [(257, 84 + dy), (232, 84 + dy), (232, 158 + dy), (200, 158 + dy)]
        self.path_load = [(257, 240 + dy), (232, 240 + dy), (232, 178 + dy), (200, 178 + dy)]
        self.path_batt = [(83, 240 + dy), (108, 240 + dy), (108, bat_in + dy), (140, bat_in + dy)]
        self.path_pv = [(83, 84 + dy), (108, 84 + dy), (108, 158 + dy), (140, 158 + dy)] if pv else None
        self.x_mark = (232, 121 + dy)
        self.footer1 = 320 + dy
        self.footer2 = 336 + dy


def soc_color(soc):
    return C.green if soc >= 50 else C.amber if soc >= 25 else C.red


class Renderer:
    SS = 3

    def __init__(self, k):
        self.k = k
        self.F = self.SS * k
        self.font_ups = ImageFont.truetype(os.path.join(FONTS, "segoeuib.ttf"), max(int(8 * self.F), 6))

    def P(self, x, y):
        return x * self.F, y * self.F

    def line(self, d, pts, fill, w=1.8):
        d.line([self.P(*p) for p in pts], fill=fill, width=max(int(w * self.F), 1), joint="curve")

    def rrect(self, d, x1, y1, x2, y2, r, fill=None, outline=None, w=1.0):
        d.rounded_rectangle([*self.P(x1, y1), *self.P(x2, y2)], radius=r * self.F, fill=fill,
                            outline=outline, width=max(int(w * self.F), 1) if outline else 0)

    def arrow(self, d, tip, frm, size=6):
        ang = math.atan2(tip[1] - frm[1], tip[0] - frm[0])
        a1, a2 = ang + math.radians(150), ang - math.radians(150)
        pts = [tip, (tip[0] + size * math.cos(a1), tip[1] + size * math.sin(a1)),
               (tip[0] + size * math.cos(a2), tip[1] + size * math.sin(a2))]
        d.polygon([self.P(*p) for p in pts], fill=C.arrow)

    def node_box(self, d, c, accent=False):
        x, y = c
        h = NODE_HALF + (3 if accent else 0)
        if accent:
            self.rrect(d, x - h - 3, y - h - 3, x + h + 3, y + h + 3, 15, fill=C.glow)
            self.rrect(d, x - h, y - h, x + h, y + h, 13, fill=C.node, outline=C.blue, w=2)
        else:
            self.rrect(d, x - h, y - h, x + h, y + h, 13, fill=C.node, outline=C.node_edge, w=1)

    # ------------------------------------------------------------ icons
    def tower(self, d, c):
        cx, cy = c
        top, bot = cy - 16, cy + 16

        def leg_x(y):
            return 4 + 7 * (y - top) / 32

        ic = C.icon
        self.line(d, [(cx - 4, top), (cx - 11, bot)], ic)
        self.line(d, [(cx + 4, top), (cx + 11, bot)], ic)
        self.line(d, [(cx - 4, top), (cx + 4, top)], ic)
        y1 = top + 7
        self.line(d, [(cx - 12, y1 + 3), (cx - 12, y1), (cx + 12, y1), (cx + 12, y1 + 3)], ic)
        y2 = top + 14
        self.line(d, [(cx - 9, y2), (cx + 9, y2)], ic)
        y3 = top + 26
        self.line(d, [(cx - leg_x(y2), y2), (cx + leg_x(y3), y3)], ic)
        self.line(d, [(cx + leg_x(y2), y2), (cx - leg_x(y3), y3)], ic)

    def battery(self, d, c, soc):
        cx, cy = c
        self.rrect(d, cx - 15, cy - 1, cx + 12, cy + 15, 3, outline=C.icon, w=1.8)
        self.rrect(d, cx + 13, cy + 4, cx + 16, cy + 10, 1, fill=C.icon)
        if soc > 0:
            self.rrect(d, cx - 12, cy + 2, cx - 12 + max(21 * soc / 100, 2), cy + 12, 1.5, fill=soc_color(soc))

    def ups(self, d, c):
        cx, cy = c
        self.rrect(d, cx - 15, cy - 14, cx + 15, cy + 8, 2.5, outline=C.icon, w=1.8)
        d.text(self.P(cx, cy - 3), "UPS", fill=C.icon, font=self.font_ups, anchor="mm")
        self.line(d, [(cx, cy + 8), (cx, cy + 14)], C.icon)
        self.line(d, [(cx - 8, cy + 15), (cx + 8, cy + 15)], C.icon)

    def inverter(self, d, c):
        cx, cy = c
        self.rrect(d, cx - 12, cy - 18, cx + 12, cy + 18, 3, outline=C.icon, w=1.8)
        r = 5.5
        d.ellipse([*self.P(cx - r, cy - 6 - r), *self.P(cx + r, cy - 6 + r)], outline=C.icon,
                  width=max(int(1.6 * self.F), 1))
        self.rrect(d, cx - 2.5, cy - 7.5, cx + 2.5, cy - 4.5, 0.5, fill=C.icon)
        self.line(d, [(cx - 12, cy + 6), (cx + 12, cy + 6)], C.icon)

    def solar(self, d, c):
        cx, cy = c
        ic = C.icon
        # sun
        sx, sy, r = cx + 4, cy - 10, 3.6
        d.ellipse([*self.P(sx - r, sy - r), *self.P(sx + r, sy + r)], outline=ic, width=max(int(1.5 * self.F), 1))
        for a in range(0, 360, 45):
            if 20 < a < 160:   # rays hidden behind the panel
                continue
            ca, sa = math.cos(math.radians(a)), math.sin(math.radians(a))
            self.line(d, [(sx + ca * 5.6, sy + sa * 5.6), (sx + ca * 8, sy + sa * 8)], ic, 1.4)
        # panel (trapezoid in perspective) with a 3x2 cell grid
        tl, tr, br, bl = (cx - 11, cy - 1), (cx + 11, cy - 1), (cx + 15, cy + 14), (cx - 15, cy + 14)
        self.line(d, [tl, tr, br, bl, tl], ic)
        for t in (1 / 3, 2 / 3):
            self.line(d, [(tl[0] + (tr[0] - tl[0]) * t, tl[1]), (bl[0] + (br[0] - bl[0]) * t, bl[1])], ic, 1.4)
        my = (tl[1] + bl[1]) / 2
        self.line(d, [(cx - 13, my), (cx + 13, my)], ic, 1.4)

    def x_mark(self, d, c):
        cx, cy = c
        d.ellipse([*self.P(cx - 8, cy - 8), *self.P(cx + 8, cy + 8)], fill=C.red)
        self.line(d, [(cx - 3.2, cy - 3.2), (cx + 3.2, cy + 3.2)], "#ffffff", 1.8)
        self.line(d, [(cx + 3.2, cy - 3.2), (cx - 3.2, cy + 3.2)], "#ffffff", 1.8)

    # ------------------------------------------------------------ whole layer
    def render(self, L: Layout, data, flows):
        img = Image.new("RGB", (int(L.W * self.F), int(L.H * self.F)), C.key)
        d = ImageDraw.Draw(img)
        self.rrect(d, 0, 0, L.W, L.H, 18, fill=C.card)
        if data is not None:
            paths = [(L.path_grid, flows["grid"]), (L.path_load, flows["load"]), (L.path_batt, flows["batt"])]
            if L.pv:
                paths.append((L.path_pv, flows["pv"]))
            for path, direction in paths:
                self.line(d, path, C.line, 2)
                if direction == 1:      # toward inverter
                    self.arrow(d, path[-1], path[-2])
                elif direction == -1:   # toward node
                    self.arrow(d, path[0], path[1])
            for node in (L.GRID, L.BATT, L.LOAD) + ((L.PV,) if L.pv else ()):
                self.node_box(d, node)
            self.node_box(d, L.INV, accent=True)
            self.tower(d, L.GRID)
            self.battery(d, L.BATT, data["soc"])
            self.ups(d, L.LOAD)
            self.inverter(d, L.INV)
            if L.pv:
                self.solar(d, L.PV)
            if not data["grid_on"]:
                self.x_mark(d, L.x_mark)
        return img.resize((int(L.W * self.k), int(L.H * self.k)), Image.LANCZOS)


# ---------------------------------------------------------------- icons outside the widget

TRAY_GREEN, TRAY_AMBER, TRAY_RED, TRAY_MUTED = "#3ddc84", "#ffb020", "#ff5a5a", "#8a93a3"


def tray_image(soc, grid_on, ok=True, light_taskbar=False):
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    txt = "--" if soc is None else str(soc)
    font = ImageFont.truetype(os.path.join(FONTS, "segoeuib.ttf"), 44 if len(txt) <= 2 else 31)
    if soc is None or not ok:
        col = TRAY_MUTED
    else:
        col = TRAY_GREEN if soc >= 50 else TRAY_AMBER if soc >= 25 else TRAY_RED
        if light_taskbar:   # darker steps stay readable on a light taskbar
            col = {"#3ddc84": "#16a34a", "#ffb020": "#c26a00", "#ff5a5a": "#d93036"}[col]
    d.text((size / 2, 27), txt, fill=col, font=font, anchor="mm")
    bar = TRAY_MUTED if grid_on is None or not ok else (TRAY_GREEN if grid_on else TRAY_RED)
    d.rounded_rectangle([6, 54, 58, 62], radius=4, fill=bar)
    return img


def app_icon(size=256):
    """Dark rounded square with a battery glyph (exe, window and notification icon)."""
    S = size * 4
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=S * 0.22, fill="#161a21")
    w = S * 0.045
    x1, y1, x2, y2 = S * 0.2, S * 0.33, S * 0.74, S * 0.67
    d.rounded_rectangle([x1, y1, x2, y2], radius=S * 0.06, outline="#d5dae3", width=int(w))
    d.rounded_rectangle([x2 + w * 0.6, S * 0.43, x2 + w * 2.2, S * 0.57], radius=S * 0.02, fill="#d5dae3")
    p = w * 1.8
    d.rounded_rectangle([x1 + p, y1 + p, x1 + p + (x2 - x1 - 2 * p) * 0.7, y2 - p], radius=S * 0.03, fill="#3ddc84")
    return img.resize((size, size), Image.LANCZOS)
