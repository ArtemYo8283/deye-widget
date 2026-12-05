"""Chart rendering with Pillow (supersampled). Returns the image plus geometry for hover overlays.

Mark specs: 2px lines with round joins, ~10% area wash, bars <= 24px with 4px rounded data-end
and square baseline, 2px surface gap between stacked segments, hairline recessive grid.
"""
import math
import os
from datetime import datetime, timedelta

from PIL import Image, ImageChops, ImageDraw, ImageFont

from .theme import C, mix
from .winutil import FONTS

SS = 2
PAD_L, PAD_R, PAD_T, PAD_B = 48, 14, 10, 24


def _font(px):
    return ImageFont.truetype(os.path.join(FONTS, "segoeui.ttf"), max(int(px), 6))


def nice_step(span, target=4):
    """A round tick step (1, 2, 2.5 or 5 x 10^n) giving about `target` intervals over `span`."""
    raw = max(span, 1e-9) / target
    exp = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * exp >= raw:
            return m * exp
    return 10 * exp


def nice_range(lo, hi, target=4):
    step = nice_step(hi - lo, target)
    return math.floor(lo / step) * step, math.ceil(hi / step) * step, step


def hatch(img, mask, color, step, width):
    """Paint 45-degree stripes of `color` where `mask` (L image) is set."""
    W, H = img.size
    stripes = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(stripes)
    for k in range(-H, W, step):
        d.line([(k, H), (k + H, 0)], fill=255, width=width)
    img.paste(Image.new("RGB", img.size, color), (0, 0), ImageChops.multiply(stripes, mask))


def nodata_color():
    return mix(C.card, C.muted, 0.22)


class Geom:
    def __init__(self, k, w, h, x0, x1, ymin, ymax, step=None):
        self.k = k
        self.step = step or (ymax - ymin) / 4
        self.px0, self.py0 = PAD_L * k, PAD_T * k
        self.px1, self.py1 = (w - PAD_R) * k, (h - PAD_B) * k
        self.x0, self.x1, self.ymin, self.ymax = x0, x1, ymin, ymax

    def X(self, v):
        return self.px0 + (v - self.x0) / (self.x1 - self.x0) * (self.px1 - self.px0)

    def Y(self, v):
        return self.py1 - (v - self.ymin) / (self.ymax - self.ymin) * (self.py1 - self.py0)

    def inv_x(self, px):
        return self.x0 + (px - self.px0) / (self.px1 - self.px0) * (self.x1 - self.x0)


def _axes(d, g, F, y_fmt):
    font = _font(10.5 * F)
    n = int(round((g.ymax - g.ymin) / g.step))
    for i in range(n + 1):
        v = g.ymin + g.step * i
        y = g.Y(v) * SS
        d.line([(g.px0 * SS, y), (g.px1 * SS, y)], fill=C.gridline, width=max(SS, 1))
        d.text((g.px0 * SS - 6 * F, y), y_fmt(v), fill=C.muted, font=font, anchor="rm")
    if g.ymin < 0 < g.ymax:   # zero baseline
        y = g.Y(0) * SS
        d.line([(g.px0 * SS, y), (g.px1 * SS, y)], fill=C.axis, width=max(SS, 1))
    else:
        d.line([(g.px0 * SS, g.py1 * SS), (g.px1 * SS, g.py1 * SS)], fill=C.axis, width=max(SS, 1))


def line_chart(w, h, k, t0, t1, series, outages=(), y_fmt=str, y_min=None, y_max=None, area=False, nodata=()):
    """series: [(color, [(ts, value), ...])]. Gaps > 3 min break the line.
    nodata: [(start, end)] periods without readings, drawn hatched."""
    F = k * SS
    vals = [v for _, pts in series for _, v in pts]
    lo = min(vals + [0]) if y_min is None else y_min
    hi = max(vals + [1]) if y_max is None else y_max
    if y_min is None or y_max is None:
        lo, hi, step = nice_range(lo, hi)
    else:
        step = nice_step(hi - lo)
    g = Geom(k, w, h, t0, t1, lo, hi, step)
    img = Image.new("RGB", (int(w * F), int(h * F)), C.card)
    d = ImageDraw.Draw(img)

    for s, e in outages:   # outage bands behind everything
        xa, xb = g.X(max(s, t0)) * SS, g.X(min(e or t1, t1)) * SS
        if xb > xa:
            d.rectangle([xa, g.py0 * SS, xb, g.py1 * SS], fill=C.outage)
    if nodata:
        mask = Image.new("L", img.size, 0)
        md = ImageDraw.Draw(mask)
        for s_, e in nodata:
            xa, xb = g.X(max(s_, t0)) * SS, g.X(min(e, t1)) * SS
            if xb > xa:
                md.rectangle([xa, g.py0 * SS, xb, g.py1 * SS], fill=255)
        hatch(img, mask, nodata_color(), max(int(7 * F), 4), max(int(1.2 * F), 1))

    _axes(d, g, F, y_fmt)

    # x ticks: every 3 hours on the clock
    font = _font(10.5 * F)
    t = datetime.fromtimestamp(t0).replace(minute=0, second=0, microsecond=0)
    while t.timestamp() <= t1:
        if t.timestamp() >= t0 and t.hour % 3 == 0:
            x = g.X(t.timestamp()) * SS
            d.text((x, g.py1 * SS + 6 * F), t.strftime("%H:%M"), fill=C.muted, font=font, anchor="mt")
        t += timedelta(hours=1)

    lw = max(int(2 * F), 1)
    for color, pts in series:
        segs, cur, prev = [], [], None
        for ts, v in pts:
            if prev is not None and ts - prev > 180:
                segs.append(cur)
                cur = []
            cur.append((g.X(ts) * SS, g.Y(v) * SS))
            prev = ts
        if cur:
            segs.append(cur)
        for seg in segs:
            if area and len(seg) > 1:
                base = g.Y(max(lo, 0)) * SS
                d.polygon(seg + [(seg[-1][0], base), (seg[0][0], base)], fill=mix(C.card, color, 0.12))
            if len(seg) > 1:
                d.line(seg, fill=color, width=lw, joint="curve")
            else:
                x, y = seg[0]
                d.ellipse([x - lw, y - lw, x + lw, y + lw], fill=color)
    return img.resize((int(w * k), int(h * k)), Image.LANCZOS), g


def bar_chart(w, h, k, days, colors, y_fmt=str, today_idx=None, estimated=()):
    """days: [[v_segment0, v_segment1, ...], ...] stacked bottom-up with `colors`.
    estimated: indexes of bars that contain estimated energy (drawn lighter with stripes).
    Returns (image, geom, bars) where bars[i] = (x_left, x_right, y_top) in display px."""
    F = k * SS
    totals = [sum(v) for v in days]
    _, top, step = nice_range(0, max(totals + [0.1]))
    g = Geom(k, w, h, 0, len(days), 0, top, step)
    img = Image.new("RGB", (int(w * F), int(h * F)), C.card)
    d = ImageDraw.Draw(img)
    _axes(d, g, F, y_fmt)

    slot = (g.px1 - g.px0) / max(len(days), 1)
    bw = min(24 * k, slot * 0.62)
    gap = 2 * k
    font = _font(10.5 * F)
    bars = []
    est_mask = Image.new("L", img.size, 0) if estimated else None
    em = ImageDraw.Draw(est_mask) if estimated else None
    for i, segs in enumerate(days):
        est = i in estimated
        cx = g.px0 + slot * (i + 0.5)
        xl, xr = cx - bw / 2, cx + bw / 2
        y = g.Y(0)
        drawn = [(v, c) for v, c in zip(segs, colors) if v > 0]
        for j, (v, c) in enumerate(drawn):
            top = g.Y(sum(x for x, _ in drawn[:j + 1]))
            bottom = y - (gap if j else 0)
            if bottom - top < 0.5:
                continue
            last = j == len(drawn) - 1
            box = [xl * SS, top * SS, xr * SS, bottom * SS]
            radius = min(4 * F, (box[3] - box[1]) / 2, (box[2] - box[0]) / 2) if last else 0
            fill = mix(c, C.card, 0.3) if est else c
            for dd, f in ((d, fill), (em, 255)) if est else ((d, fill),):
                if radius >= 1:
                    dd.rounded_rectangle(box, radius=radius, fill=f, corners=(True, True, False, False))
                else:
                    dd.rectangle(box, fill=f)
            y = top
        bars.append((xl, xr, g.Y(totals[i])))
        day_no = i + 1
        if day_no in (1, 5, 10, 15, 20, 25) or day_no == len(days) or i == today_idx:
            d.text((cx * SS, g.py1 * SS + 6 * F), str(day_no), fill=C.fg if i == today_idx else C.muted,
                   font=font, anchor="mt")
    if estimated:
        hatch(img, est_mask, C.card, max(int(6 * F), 4), max(int(1.5 * F), 1))
    return img.resize((int(w * k), int(h * k)), Image.LANCZOS), g, bars
