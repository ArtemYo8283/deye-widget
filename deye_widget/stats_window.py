"""Statistics window: 24-hour power & charge charts, monthly grid energy, cost and outages.

The layout is built once. Both views live in one grid cell and are switched by raising a frame;
data refreshes only swap chart images and tile texts, so nothing flickers or resizes. The first
open shows skeleton placeholders, and charts draw in when a view appears.
"""
import bisect
import calendar
import math
import os
import time
import tkinter as tk
from datetime import date, datetime, timedelta

from PIL import ImageTk

from . import charts
from .history import month_energy
from .i18n import month_name, t
from .theme import C, mix
from .ui import Btn, Segmented, ThemedWindow, ease_out, label, pulse, px, rrect, skeleton_colors, state

CHART_W = 720
REVEAL_SEC = 0.9


def fmt_num(v, digits=1):
    return f"{v:,.{digits}f}".replace(",", " ")


class Chart:
    """Canvas holding a rendered chart image plus a hover layer (crosshair / tooltip)."""

    def __init__(self, parent, w, h, k):
        self.k, self.w, self.h = k, w, h
        self.cv = tk.Canvas(parent, width=int(w * k), height=int(h * k), bg=C.card, highlightthickness=0)
        self.cv.pack(anchor="w")
        self.hover = None
        self.loading = False
        self._job = None
        self.cv.bind("<Motion>", self._move)
        self.cv.bind("<Leave>", lambda e: self.cv.delete("hover"))

    # -- states
    def skeleton(self):
        self._stop()
        cv, k = self.cv, self.k
        cv.delete("all")
        self.hover = None
        self.loading = True
        x0, x1 = charts.PAD_L * k, (self.w - charts.PAD_R) * k
        y0, y1 = charts.PAD_T * k, (self.h - charts.PAD_B) * k
        for i in range(5):
            y = y0 + (y1 - y0) * i / 4
            cv.create_line(x0, y, x1, y, fill=C.gridline)
            cv.create_rectangle(x0 - 34 * k, y - 4 * k, x0 - 10 * k, y + 4 * k, outline="", tags="skel")
        pts = []
        for i in range(41):
            x = x0 + (x1 - x0) * i / 40
            pts += [x, y1 - (y1 - y0) * (0.35 + 0.18 * math.sin(i / 4.0) + 0.08 * math.sin(i / 1.7))]
        cv.create_line(*pts, width=max(2, int(3 * k)), smooth=True, tags="skel", capstyle="round")
        self.tick()

    def tick(self):
        if self.loading:
            a, b = skeleton_colors(C.card)
            col = mix(a, b, pulse())
            for it in self.cv.find_withtag("skel"):
                self.cv.itemconfig(it, fill=col)

    def set_image(self, img, hover, reveal=None):
        """reveal: None, "x" (draw in left to right) or "y" (grow from the baseline)."""
        self._stop()
        self.loading = False
        self._img = ImageTk.PhotoImage(img)
        self.cv.delete("all")
        self.cv.create_image(0, 0, image=self._img, anchor="nw")
        self.hover = hover
        if reveal and state["anim"]:
            k = self.k
            W, H = self.w * k, self.h * k
            x0, y1 = charts.PAD_L * k + 1, (self.h - charts.PAD_B) * k
            self.cv.create_rectangle(x0, 0, W, y1 - 1, fill=C.card, outline="", tags="cover")
            self._reveal = (reveal, time.monotonic(), x0, W, y1)
            self._step()

    def message(self, text):
        self._stop()
        self.loading = False
        self.cv.delete("all")
        self.hover = None
        self.cv.create_text(self.w * self.k / 2, self.h * self.k / 2, text=text, fill=C.muted,
                            font=("Segoe UI", 10))

    # -- reveal animation
    def _stop(self):
        if self._job:
            self.cv.after_cancel(self._job)
            self._job = None
        self.cv.delete("cover")

    def _step(self):
        kind, t0, x0, W, y1 = self._reveal
        f = min((time.monotonic() - t0) / REVEAL_SEC, 1.0)
        e = ease_out(f)
        if f >= 1:
            self.cv.delete("cover")
            self._job = None
            return
        if kind == "x":
            self.cv.coords("cover", x0 + (W - x0) * e, 0, W, y1 - 1)
        else:
            self.cv.coords("cover", x0, 0, W, (y1 - 1) * (1 - e))
        self.cv.tag_raise("cover")
        self._job = self.cv.after(16, self._step)

    # -- hover
    def _move(self, e):
        self.cv.delete("hover")
        if not self.hover:
            return
        res = self.hover(e.x)
        if not res:
            return
        x_line, dots, lines, band = res
        cv, k = self.cv, self.k
        top, bottom = charts.PAD_T * k, (self.h - charts.PAD_B) * k
        if band:   # highlighted bar slot
            cv.create_rectangle(band[0], top, band[1], bottom, fill="", outline=C.axis, width=1, tags="hover")
        if x_line is not None:
            cv.create_line(x_line, top, x_line, bottom, fill=C.axis, tags="hover")
        for y, color in dots:   # >= 8px markers with a 2px surface ring
            r = 5 * k
            cv.create_oval(x_line - r, y - r, x_line + r, y + r, fill=color, outline=C.card, width=2 * k, tags="hover")
        font = ("Segoe UI", 9)
        pad, lh = 8 * k, 17 * k
        width = max(len(txt) for _, txt in lines) * 6.6 * k + 2 * pad + 14 * k
        height = len(lines) * lh + pad * 1.4
        ax = x_line if x_line is not None else (band[0] + band[1]) / 2
        bx = ax + 14 * k if ax + 14 * k + width < self.w * k else ax - 14 * k - width
        by = top + 4 * k
        cv.create_rectangle(bx, by, bx + width, by + height, fill=C.node, outline=C.node_edge, tags="hover")
        for i, (color, txt) in enumerate(lines):
            y = by + pad * 0.7 + i * lh + lh / 2
            x = bx + pad
            if color:
                cv.create_rectangle(x, y - 4 * k, x + 8 * k, y + 4 * k, fill=color, outline="", tags="hover")
                x += 14 * k
            cv.create_text(x, y, text=txt, anchor="w", fill=C.fg if i else C.muted, font=font, tags="hover")
        cv.tag_raise("cover")


class Tile:
    """KPI tile: title, big value, optional sub line. Shows pulsing blocks while loading."""

    def __init__(self, parent):
        bg = C.node
        self.frame = tk.Frame(parent, bg=bg, highlightthickness=1, highlightbackground=C.node_edge)
        self.title = tk.Label(self.frame, bg=bg, fg=C.muted, font=("Segoe UI", 9))
        self.title.pack(anchor="w", padx=px(12), pady=(px(10), px(2)))
        self.value = tk.Label(self.frame, bg=bg, fg=C.fg, font=("Segoe UI Semibold", 17))
        self.value.pack(anchor="w", padx=px(12))
        self.sub = tk.Label(self.frame, bg=bg, fg=C.muted, font=("Segoe UI", 9))
        self.sub.pack(anchor="w", padx=px(12), pady=(0, px(10)))
        self.loading = False
        self._job = None

    def skeleton(self):
        """Keep the real labels (so the tile has its final height) but hide them under a canvas
        with thin rounded placeholder bars."""
        self.loading = True
        bg = C.node
        self.title.configure(text=" ", fg=bg)
        self.value.configure(text=" ", fg=bg)
        self.sub.configure(text=" ", fg=bg)
        if getattr(self, "overlay", None) is None:
            self.overlay = tk.Canvas(self.frame, bg=bg, highlightthickness=0)
            self.overlay.place(x=0, y=0, relwidth=1, relheight=1)
            x = px(12)
            self._bars = [rrect(self.overlay, x, px(13), x + px(110), px(22), px(4)),
                          rrect(self.overlay, x, px(36), x + px(84), px(56), px(6))]
        self.tick()

    def tick(self):
        if self.loading and getattr(self, "overlay", None) is not None:
            a, b = skeleton_colors(C.node)
            col = mix(a, b, pulse())
            for it in self._bars:
                self.overlay.itemconfig(it, fill=col)

    def set(self, title, value, sub="", fade=False):
        changed = self.loading or (title, value, sub) != (self.title.cget("text"), self.value.cget("text"),
                                                            self.sub.cget("text"))
        self.loading = False
        if getattr(self, "overlay", None) is not None:
            self.overlay.destroy()
            self.overlay = None
        bg = C.node
        self.title.configure(text=title, bg=bg, fg=C.muted)
        self.value.configure(text=value, bg=bg, fg=C.fg)
        self.sub.configure(text=sub or " ", bg=bg, fg=C.muted)
        if fade and changed and state["anim"]:
            self._t0 = time.monotonic()
            self._fade()

    def _fade(self):
        f = min((time.monotonic() - self._t0) / 0.45, 1.0)
        e = ease_out(f)
        try:
            self.title.configure(fg=mix(C.node, C.muted, e))
            self.value.configure(fg=mix(C.node, C.fg, e))
            self.sub.configure(fg=mix(C.node, C.muted, e))
        except tk.TclError:
            return
        if f < 1:
            self._job = self.frame.after(16, self._fade)


class StatsWindow(ThemedWindow):
    title_key = "st_title"

    def __init__(self, app):
        self.view = "day"
        today = date.today()
        self.month = (today.year, today.month)
        self._job = None
        self._pulse_job = None
        super().__init__(app)

    def build(self, root):
        k = self.k = self.app.dpi_k
        for job in (self._job, self._pulse_job):
            if job:
                self.win.after_cancel(job)
        root.configure(padx=px(20), pady=px(16))

        top = tk.Frame(root, bg=C.card)
        top.pack(fill="x")
        self.seg = Segmented(top, [("day", t("st_day")), ("month", t("st_month"))], self.view, self._set_view,
                             padx=12, size=10)
        self.seg.frame.pack(side="left")
        self.nav = tk.Frame(top, bg=C.card)
        self.prev_btn = Btn(self.nav, "‹", lambda: self._shift_month(-1), padx=9)
        self.prev_btn.pack(side="left")
        self.month_lbl = tk.Label(self.nav, text="", bg=C.card, fg=C.fg, font=("Segoe UI Semibold", 10), width=15)
        self.month_lbl.pack(side="left")
        self.next_btn = Btn(self.nav, "›", lambda: self._shift_month(1), padx=9)
        self.next_btn.pack(side="left")
        Btn(top, t("st_export"), self._export).pack(side="right")

        self.tiles_row = tk.Frame(root, bg=C.card)
        self.tiles_row.pack(fill="x", pady=(px(14), px(4)))
        self.tiles = [Tile(self.tiles_row) for _ in range(4)]

        self.area = tk.Frame(root, bg=C.card)
        self.area.pack(fill="both")
        self.day_f = tk.Frame(self.area, bg=C.card)
        self.month_f = tk.Frame(self.area, bg=C.card)
        for f in (self.day_f, self.month_f):
            f.grid(row=0, column=0, sticky="nsew")
        self.lg_power = self._legend_row(self.day_f)
        self.power = Chart(self.day_f, CHART_W, 230, k)
        self.lg_soc = self._legend_row(self.day_f)
        self.soc = Chart(self.day_f, CHART_W, 140, k)
        self.lg_month = self._legend_row(self.month_f)
        self.bars = Chart(self.month_f, CHART_W, 280, k)
        self.note = tk.Label(root, text="", bg=C.card, fg=C.muted, font=("Segoe UI", 9), justify="left",
                             anchor="nw", height=2, wraplength=int(CHART_W * k))
        self.note.pack(fill="x", pady=(px(6), 0))

        # skeleton first; real data right after the window is on screen
        self._show_frame()
        self._show_tiles(4 if self.view == "month" else (4 if self.app.cfg["show_pv"] else 3))
        for tl in self.tiles:
            tl.skeleton()
        for ch in self._view_charts():
            ch.skeleton()
        self._pulse()
        root.update_idletasks()
        self.area.grid_rowconfigure(0, minsize=max(self.day_f.winfo_reqheight(), self.month_f.winfo_reqheight()))
        self.win.after(60, lambda: self.refresh_data(reveal=True))

    # ------------------------------------------------------------ view plumbing
    def _view_charts(self):
        return [self.power, self.soc] if self.view == "day" else [self.bars]

    @property
    def charts(self):
        return self._view_charts()

    def _show_frame(self):
        (self.day_f if self.view == "day" else self.month_f).tkraise()
        if self.view == "month":
            self.nav.pack(side="left", padx=px(16))
        else:
            self.nav.pack_forget()

    def _show_tiles(self, n):
        for i, tl in enumerate(self.tiles):
            visible = tl.frame.winfo_manager() == "pack"
            if i < n and not visible:
                tl.frame.pack(side="left", padx=(0, px(10)) if i < 3 else 0, fill="both", expand=True)
            elif i >= n and visible:
                tl.frame.pack_forget()

    def _pulse(self):
        if not self.alive():
            return
        busy = False
        for x in self.tiles + [self.power, self.soc, self.bars]:
            if x.loading:
                x.tick()
                busy = True
        self._pulse_job = self.win.after(40, self._pulse) if busy else None

    def _set_view(self, v):
        self.view = v
        self._show_frame()
        self.refresh_data(reveal=True)

    def _shift_month(self, delta):
        y, m = self.month
        m += delta
        y, m = (y + (m - 1) // 12, (m - 1) % 12 + 1)
        today = date.today()
        if (y, m) > (today.year, today.month):
            return
        self.month = (y, m)
        self.refresh_data(reveal=True)

    def _legend_row(self, parent):
        row = tk.Frame(parent, bg=C.card)
        row.pack(fill="x", pady=(px(14), px(4)))
        return row

    def _legend(self, row, items, title):
        for w in row.winfo_children():
            w.destroy()
        tk.Label(row, text=title, bg=C.card, fg=C.fg, font=("Segoe UI Semibold", 10)).pack(side="left")
        for color, text, kind in reversed(items):
            tk.Label(row, text=text, bg=C.card, fg=C.muted, font=("Segoe UI", 9)).pack(side="right", padx=(4, 12))
            sw = tk.Canvas(row, width=int(14 * self.k), height=int(10 * self.k), bg=C.card, highlightthickness=0)
            if kind == "line":
                sw.create_line(0, 5 * self.k, 14 * self.k, 5 * self.k, fill=color, width=2 * self.k)
            elif kind == "hatch":   # the canvas clips the stripes to its own bounds
                k = self.k
                for x in range(-10, 14, 4):
                    sw.create_line(x * k, 10 * k, (x + 10) * k, 0, fill=color, width=max(1, round(k)))
                sw.create_rectangle(0, 0, 13 * k, 9 * k, outline=color)
            else:
                sw.create_rectangle(1, 1, 13 * self.k, 9 * self.k, fill=color, outline="")
            sw.pack(side="right")

    # ------------------------------------------------------------ refresh
    def refresh_data(self, reveal=False):
        if not self.alive():
            return
        if self._job:
            self.win.after_cancel(self._job)
        hist = self.app.history
        if hist is None:
            for ch in self._view_charts():
                ch.message(t("st_no_data"))
            for tl in self.tiles:
                if tl.loading:
                    tl.set(" ", "—")
        elif self.view == "day":
            self._day(hist, reveal)
        else:
            self._month(hist, reveal)
        self._job = self.win.after(60000, self.refresh_data)

    def _set_tiles(self, specs, fade):
        self._show_tiles(len(specs))
        for tl, spec in zip(self.tiles, specs):
            tl.set(*spec, fade=fade)

    # ------------------------------------------------------------ 24 hours
    def _day(self, hist, reveal):
        app, k = self.app, self.k
        tariff = app.tariff
        now = time.time()
        t0, t1 = now - 86400, now
        rows = hist.minutes(t0, t1)
        outs = hist.outages(t0, t1)
        gaps = hist.gaps(t0, t1)
        self.note.configure(text=t("st_est_note") if gaps else "")
        today = date.today()
        tr = month_energy(hist, today, today + timedelta(days=1), tariff)[0]
        d = app.data
        load_today = d["day_load"] if d else tr["load"]
        grid_today = d["day_grid_in"] if d else tr["grid_in"]
        pv_today = d.get("day_pv", 0) if d else tr["pv"]
        kwh = t("kwh")
        from .app import fmt_dur
        specs = [(t("tl_load_today"), f"{fmt_num(load_today)} {kwh}", ""),
                 (t("tl_grid_today"), f"{fmt_num(grid_today)} {kwh}",
                  t("tl_cost_today", c=tariff.money(tariff.cost(*self._zone_split(tr, grid_today)))))]
        show_pv = app.cfg["show_pv"]
        if show_pv:
            specs.append((t("tl_pv_today"), f"{fmt_num(pv_today)} {kwh}", ""))
        specs.append((t("tl_outage_today"), fmt_dur(tr["outage_h"]) or "0", ""))
        self._set_tiles(specs, fade=reveal)

        series = [("lg_load", C.s_load, 1), ("lg_grid", C.s_grid, 2)] + ([("lg_pv", C.s_pv, 3)] if show_pv else [])
        legend = [(c, t(key), "line") for key, c, _ in series] + [(C.outage, t("lg_outage"), "rect")]
        if gaps:
            legend.append((C.muted, t("lg_nodata"), "hatch"))
        self._legend(self.lg_power, legend, t("st_power"))
        self._legend(self.lg_soc, [(C.muted, t("lg_nodata"), "hatch")] if gaps else [], t("st_soc"))
        if not rows:
            self.power.message(t("st_no_data"))
            self.soc.message(t("st_no_data"))
            return
        ts = [r[0] for r in rows]
        data = [(c, [(r[0], r[i]) for r in rows]) for _, c, i in series]
        img, g = charts.line_chart(CHART_W, 230, k, t0, t1, data, outs, y_fmt=lambda v: f"{v:,.0f}".replace(",", " "),
                                   nodata=gaps)
        unit = t("w")

        def in_gap(geom, x):
            tx = geom.inv_x(x)
            if t0 <= tx <= t1 and any(a <= tx <= b for a, b in gaps):
                return (x, [], [(None, datetime.fromtimestamp(tx).strftime("%H:%M")),
                                (C.muted, t("tip_nodata"))], None)
            return None

        def hover_power(x):
            gap = in_gap(g, x)
            if gap:
                return gap
            i = self._nearest(ts, g.inv_x(x))
            if i is None:
                return None
            r = rows[i]
            lines = [(None, datetime.fromtimestamp(r[0]).strftime("%H:%M"))]
            dots = []
            for key, c, idx in series:
                lines.append((c, f"{t(key)}: {r[idx]:,.0f} {unit}".replace(",", " ")))
                dots.append((g.Y(r[idx]), c))
            if not r[6]:
                lines.append((C.red, t("lg_outage")))
            return g.X(r[0]), dots, lines, None

        self.power.set_image(img, hover_power, reveal="x" if reveal else None)
        soc_pts = [(r[0], r[5]) for r in rows]
        img2, g2 = charts.line_chart(CHART_W, 140, k, t0, t1, [(C.s_soc, soc_pts)], outs,
                                     y_fmt=lambda v: f"{v:.0f}%", y_min=0, y_max=100, area=True, nodata=gaps)

        def hover_soc(x):
            gap = in_gap(g2, x)
            if gap:
                return gap
            i = self._nearest(ts, g2.inv_x(x))
            if i is None:
                return None
            r = rows[i]
            return (g2.X(r[0]), [(g2.Y(r[5]), C.s_soc)],
                    [(None, datetime.fromtimestamp(r[0]).strftime("%H:%M")), (C.s_soc, f"{t('lg_soc')}: {r[5]:.0f}%")],
                    None)

        self.soc.set_image(img2, hover_soc, reveal="x" if reveal else None)

    @staticmethod
    def _nearest(ts, x):
        if not ts:
            return None
        i = bisect.bisect_left(ts, x)
        cand = [j for j in (i - 1, i) if 0 <= j < len(ts)]
        j = min(cand, key=lambda j: abs(ts[j] - x))
        return j if abs(ts[j] - x) <= 300 else None

    @staticmethod
    def _zone_split(row, total):
        """Split a live total into (day, night) using the day's measured night share."""
        z = row["day_kwh"] + row["night_kwh"]
        share = row["night_kwh"] / z if z > 0 else 0.0
        return total * (1 - share), total * share

    # ------------------------------------------------------------ month
    def _month(self, hist, reveal):
        app, k, tariff = self.app, self.k, self.app.tariff
        y, m = self.month
        today = date.today()
        current = (y, m) == (today.year, today.month)
        self.month_lbl.configure(text=f"{month_name(m)} {y}")
        self.next_btn.set_enabled(not current)

        d0 = date(y, m, 1)
        ndays = calendar.monthrange(y, m)[1]
        d1 = d0 + timedelta(days=ndays)
        rows = month_energy(hist, d0, d1, tariff)
        if current and app.data:   # live counters for today
            r = rows[today.day - 1]
            dk, nk = self._zone_split(r, app.data["day_grid_in"])
            r.update(grid_in=app.data["day_grid_in"], day_kwh=dk, night_kwh=nk, cost=tariff.cost(dk, nk),
                     has_data=True)
        grid = sum(r["grid_in"] for r in rows)
        dsum = sum(r["day_kwh"] for r in rows)
        nsum = sum(r["night_kwh"] for r in rows)
        cost = sum(r["cost"] for r in rows)
        kwh = t("kwh")
        t0 = datetime.combine(d0, datetime.min.time()).timestamp()
        t1 = datetime.combine(d1, datetime.min.time()).timestamp()
        outs = hist.outages(t0, t1)
        oh = sum(r["outage_h"] for r in rows)
        if current:
            days_done = max(today.day - 1 + datetime.now().hour / 24, 0.5)
            forecast = tariff.money(cost / days_done * ndays)
        else:
            forecast = "—"
        self._set_tiles([
            (t("tl_grid_month"), f"{fmt_num(grid)} {kwh}", ""),
            (t("tl_cost_month"), tariff.money(cost),
             t("tl_cost_split", d=fmt_num(dsum), n=fmt_num(nsum)) if tariff.two_zone else ""),
            (t("tl_forecast"), forecast, ""),
            (t("tl_outages"), t("tl_outages_val", n=len(outs), h=fmt_num(oh)), ""),
        ], fade=reveal)

        if tariff.two_zone:
            colors = [C.s_day, C.s_night]
            legend = [(C.s_day, t("lg_day"), "rect"), (C.s_night, t("lg_night"), "rect")]
            values = [[r["day_kwh"], r["night_kwh"]] for r in rows]
        else:
            colors = [C.s_grid]
            legend = []   # one series: the title names it
            values = [[r["grid_in"]] for r in rows]
        estimated = {i for i, r in enumerate(rows) if r["estimated"]}
        if estimated:
            legend = legend + [(C.muted, t("lg_est"), "hatch")]
        self._legend(self.lg_month, legend, t("st_grid_month"))
        self.note.configure(text=t("st_est_note") if estimated else "")
        if not any(r["has_data"] for r in rows):
            self.bars.message(t("st_no_data"))
            return
        img, g, bars = charts.bar_chart(CHART_W, 280, k, values, colors, y_fmt=lambda v: f"{v:g}",
                                        today_idx=today.day - 1 if current else None, estimated=estimated)

        def hover(x):
            slot = (g.px1 - g.px0) / len(rows)
            i = int((x - g.px0) // slot)
            if not 0 <= i < len(rows):
                return None
            r = rows[i]
            lines = [(None, date.fromisoformat(r["day"]).strftime("%d.%m.%Y"))]
            if tariff.two_zone:
                lines += [(C.s_day, f"{t('lg_day')}: {fmt_num(r['day_kwh'], 2)} {kwh}"),
                          (C.s_night, f"{t('lg_night')}: {fmt_num(r['night_kwh'], 2)} {kwh}")]
            else:
                lines.append((C.s_grid, f"{t('lg_grid_in')}: {fmt_num(r['grid_in'], 2)} {kwh}"))
            lines.append((None, f"{t('lg_cost')}: {tariff.money(r['cost'])}"))
            if r["outage_h"] > 0.01:
                lines.append((C.red, f"{t('lg_outage')}: {fmt_num(r['outage_h'])} {t('h')}"))
            if r["estimated"]:
                lines.append((C.muted, t("tip_est", h=fmt_num(r["nodata_h"]))))
            return None, [], lines, (g.px0 + slot * i + 1, g.px0 + slot * (i + 1) - 1)

        self.bars.set_image(img, hover, reveal="y" if reveal else None)

    # ------------------------------------------------------------ export
    def _export(self):
        from tkinter import filedialog
        y, m = self.month if self.view == "month" else (date.today().year, date.today().month)
        d0 = date(y, m, 1)
        d1 = d0 + timedelta(days=calendar.monthrange(y, m)[1])
        path = filedialog.asksaveasfilename(parent=self.win, defaultextension=".csv",
                                            initialfile=f"deye-{y}-{m:02d}.csv",
                                            filetypes=[("CSV", "*.csv")])
        if not path:
            return
        self.app.history.export_csv(path, d0, d1, self.app.tariff)
        self.note.config(text=t("st_exported", p=os.path.basename(path)))
