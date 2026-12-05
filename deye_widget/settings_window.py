"""Settings window: a pill tab bar over pages of setting cards.

All pages are built once and stacked in one grid cell; switching tabs only raises a page, so
there is no rebuild, no resize and no flicker. External changes (Ctrl+wheel resize, tray menu)
update the existing controls through refresh().
"""
import math
import time
import tkinter as tk

from . import __version__, i18n, winutil
from .i18n import t
from .theme import C, THEME_CHOICES, mix
from .ui import (Btn, Card, Segmented, Stepper, ThemedWindow, entry, label, pulse, px, rrect, section,
                 skeleton_colors, state, wifi_icon)

TABS = ("general", "look", "notif", "tariff", "conn")
WIDTH = 540


class SettingsWindow(ThemedWindow):
    title_key = "s_title"

    def __init__(self, app, tab=None):
        self.tab = tab if tab in TABS else "general"
        self._poll_job = None
        self.ctl = {}
        super().__init__(app)

    # ------------------------------------------------------------ frame
    def build(self, root):
        if self._poll_job:
            self.win.after_cancel(self._poll_job)
            self._poll_job = None
        self.ctl = {}
        root.configure(padx=px(20), pady=px(16))
        self.tabs = Segmented(root, [(k, t(f"tab_{k}")) for k in TABS], self.tab, self._switch, padx=12, size=10)
        self.tabs.frame.pack(anchor="w")

        self.body = tk.Frame(root, bg=C.card)
        self.body.pack(fill="both", expand=True, pady=(px(12), 0))
        self.body.grid_columnconfigure(0, minsize=px(WIDTH))
        self.pages = {}
        for k in TABS:
            page = tk.Frame(self.body, bg=C.card)
            page.grid(row=0, column=0, sticky="nsew")
            getattr(self, f"_tab_{k}")(page)
            self.pages[k] = page
        self.pages[self.tab].tkraise()

        bottom = tk.Frame(root, bg=C.card)
        bottom.pack(fill="x", pady=(px(12), 0))
        Btn(bottom, t("s_close"), self.win.destroy).pack(side="right")

        # reserve the tallest page's height so the window never jumps when switching
        root.update_idletasks()
        self.body.grid_rowconfigure(0, minsize=max(p.winfo_reqheight() for p in self.pages.values()))
        self._apply_mode_rows()   # measured with all tariff rows shown, now hide the unused ones
        self._poll_disc()

    def show(self, tab=None):
        super().show()
        if tab and tab != self.tab:
            self.tabs.set(tab)
            self._switch(tab)

    def _switch(self, tab):
        self.tab = tab
        self.pages[tab].tkraise()

    def refresh(self):
        """Something changed outside the window: sync the controls, don't rebuild."""
        if not self.alive():
            return
        cfg = self.app.cfg
        c = self.ctl
        if "scale" in c:
            from .app import SCALES
            c["scale"].set(min(SCALES, key=lambda v: abs(v - float(cfg["scale"]))))
        if "on_top" in c:
            c["on_top"].set(bool(cfg["on_top"]))
        if "visible" in c:
            c["visible"].set(bool(cfg["visible"]))
        if "autostart" in c:
            c["autostart"].set(winutil.autostart_enabled(self.app.script_path))

    # ------------------------------------------------------------ pages
    def _tab_general(self, p):
        app, cfg = self.app, self.app.cfg
        card = Card(p)
        _, ctl = card.row(t("s_lang"))
        Segmented(ctl, list(i18n.LANGUAGES.items()), i18n.get_lang(), app.set_language, track=C.card
                  ).frame.pack(side="right")
        self.ctl["autostart"] = card.toggle_row(t("s_autostart"), t("s_autostart_d"),
                                                winutil.autostart_enabled(app.script_path),
                                                lambda v: winutil.set_autostart(v, app.script_path))
        self.ctl["visible"] = card.toggle_row(t("s_show"), None, cfg["visible"], app.set_visible)
        _, ctl = card.row(t("s_layer"), t("s_layer_d"), wrap=230)
        self.ctl["on_top"] = Segmented(ctl, [(False, t("layer_desktop")), (True, t("layer_top"))],
                                       bool(cfg["on_top"]), app.set_on_top, track=C.card)
        self.ctl["on_top"].frame.pack(side="right")

        section(p, t("s_updates"), pady=(px(6), px(6)))
        card = Card(p)
        r, ctl = card.row(t("upd_version", v=__version__), " ", wrap=260)
        self.upd_desc = r.labels[-1]
        self.upd_btn = Btn(ctl, t("upd_check"), self._upd_click)
        self.upd_btn.pack(side="right")
        self.upd_notes = Btn(ctl, t("upd_whats_new"), self._upd_notes, base=C.node)
        self._upd_view = None

        def setter(key):
            def f(v):
                cfg[key] = v
                self._save()
            return f

        card.toggle_row(t("upd_auto_check"), t("upd_auto_check_d"), cfg.get("update_check", True),
                        setter("update_check"))
        card.toggle_row(t("upd_auto_install"), t("upd_auto_install_d"), cfg.get("update_auto", True),
                        setter("update_auto"))

    def _tab_look(self, p):
        app, cfg = self.app, self.app.cfg
        from .app import SCALES
        card = Card(p)
        _, ctl = card.row(t("s_theme"))
        Segmented(ctl, [(k, t(f"theme_{k}")) for k in THEME_CHOICES], cfg["theme"], app.set_theme,
                  track=C.card).frame.pack(side="right")
        _, ctl = card.row(t("s_size"), t("s_size_hint"), wrap=200)
        self.ctl["scale"] = Segmented(ctl, [(s, f"{round(s * 100)}%") for s in SCALES],
                                      min(SCALES, key=lambda v: abs(v - float(cfg["scale"]))), app.set_scale,
                                      padx=6, track=C.card)
        self.ctl["scale"].frame.pack(side="right")
        _, ctl = card.row(t("s_opacity"))
        Segmented(ctl, [(v / 100, f"{v}%") for v in (100, 90, 80, 70, 60)], round(float(cfg["opacity"]), 2),
                  app.set_opacity, padx=6, track=C.card).frame.pack(side="right")

        card = Card(p)
        card.toggle_row(t("s_pv"), t("s_pv_d"), cfg["show_pv"], app.set_pv)

        def set_anim(v):
            app.set_animations(v)
            state["anim"] = bool(v)

        card.toggle_row(t("s_anim"), t("s_anim_d"), cfg["animations"], set_anim)

    def _tab_notif(self, p):
        app, cfg = self.app, self.app.cfg

        def setter(key):
            def f(v):
                cfg[key] = v
                self._save()
            return f

        card = Card(p)
        card.toggle_row(t("s_n_off"), None, cfg["notify_grid_off"], setter("notify_grid_off"))
        card.toggle_row(t("s_n_on"), None, cfg["notify_grid_on"], setter("notify_grid_on"))
        tg = card.toggle_row(t("s_n_low"), t("s_lowbatt_d"), cfg["notify_low_batt"], setter("notify_low_batt"))
        Stepper(tg.widget.master, int(cfg["low_batt_soc"]), 10, 90, 5, setter("low_batt_soc"),
                fmt=lambda v: f"{v}%").pack(side="right", padx=(0, px(14)))

        def test():
            d = app.data
            from .app import fmt_w
            app.notify(t("test_title"), t("test_msg", soc=d["soc"], p=fmt_w(d["load_w"])) if d else t("test_ok"))

        row = tk.Frame(p, bg=C.card)
        row.pack(fill="x", pady=(px(4), 0))
        Btn(row, t("s_test"), test).pack(side="left")
        label(p, t("s_test_hint"), muted=True, size=9, wrap=px(WIDTH), anchor="w", pady=(px(8), 0))

    def _tab_tariff(self, p):
        cfg = self.app.cfg
        card = Card(p)
        _, ctl = card.row(t("s_tariff_mode"))
        Segmented(ctl, [("single", t("tariff_single")), ("two", t("tariff_two"))], cfg["tariff_mode"],
                  self._set_mode, track=C.card).frame.pack(side="right")

        def price_row(key, title):
            r, ctl = card.row(title)
            tk.Label(ctl, text=cfg["currency"], bg=card.bg, fg=C.muted, font=("Segoe UI", 10)
                     ).pack(side="right", padx=(px(6), 0))
            var, e = entry(ctl, f"{float(cfg[key]):g}", 8, bg=C.card)
            e.configure(justify="right")
            e.pack(side="right", ipady=px(3))
            e.bind("<FocusOut>", lambda ev: self._set_price(key, var))
            e.bind("<Return>", lambda ev: self._set_price(key, var))
            return r

        self.r_day = price_row("price_day", t("s_price_day"))
        self.r_night = price_row("price_night", t("s_price_night"))

        self.r_hours, ctl = card.row(t("s_night_hours"))

        def set_h(key):
            def f(v):
                cfg[key] = int(v)
                self._save(stats=True)
            return f

        Stepper(ctl, int(cfg["night_end"]), 0, 23, 1, set_h("night_end"), fmt=lambda v: f"{v:02d}:00", wrap=True,
                width=5).pack(side="right")
        tk.Label(ctl, text="–", bg=card.bg, fg=C.muted, font=("Segoe UI", 10)).pack(side="right", padx=px(6))
        Stepper(ctl, int(cfg["night_start"]), 0, 23, 1, set_h("night_start"), fmt=lambda v: f"{v:02d}:00",
                wrap=True, width=5).pack(side="right")

        _, ctl = card.row(t("s_currency"))
        cvar, ce = entry(ctl, cfg["currency"], 5, bg=C.card)
        ce.configure(justify="center")
        ce.pack(side="right", ipady=px(3))

        def set_cur(*_):
            cfg["currency"] = cvar.get().strip()[:4] or "₴"
            self._save(stats=True)

        ce.bind("<FocusOut>", set_cur)
        ce.bind("<Return>", set_cur)
        self._tariff_card = card
        label(p, t("s_tariff_note"), muted=True, size=9, wrap=px(WIDTH), anchor="w", pady=(px(2), 0))

    def _apply_mode_rows(self):
        two = self.app.cfg["tariff_mode"] == "two"
        self.r_day.title.configure(text=t("s_price_day") if two else t("s_price"))
        for r in (self.r_night, self.r_hours):
            sep = r.master.pack_slaves()[r.master.pack_slaves().index(r) - 1] if r.winfo_manager() else None
            if two and not r.winfo_manager():
                self._show_row(r)
            elif not two and r.winfo_manager():
                r.pack_forget()
                if sep is not None:
                    sep.pack_forget()
                    r._sep = sep

    def _show_row(self, r):
        # re-insert after the previous visible row, keeping the hairline separator
        order = [self.r_day, self.r_night, self.r_hours]
        prev = [x for x in order[:order.index(r)] if x.winfo_manager()][-1]
        sep = getattr(r, "_sep", None)
        if sep is not None:
            sep.pack(fill="x", padx=px(14), after=prev)
            r.pack(fill="x", padx=px(14), pady=px(9), after=sep)
        else:
            r.pack(fill="x", padx=px(14), pady=px(9), after=prev)

    def _set_mode(self, mode):
        self.app.cfg["tariff_mode"] = mode
        self._save(stats=True)
        self._apply_mode_rows()

    def _set_price(self, key, var):
        try:
            v = float(var.get().replace(",", ".").strip())
            if v >= 0:
                self.app.cfg[key] = v
                self._save(stats=True)
                return
        except ValueError:
            pass
        var.set(f"{float(self.app.cfg[key]):g}")

    def _tab_conn(self, p):
        cfg = self.app.cfg
        card = Card(p)
        _, ctl = card.row(t("s_disc_title"), t("s_disc_desc"))
        self.find_btn = Btn(ctl, t("s_find_btn"), self._find, primary=True)
        self.find_btn.pack(side="right")
        # status area: progress + message + result rows (or skeleton rows while scanning)
        # fixed minimum height: message + progress + one row, so a scan doesn't resize the window
        holder = tk.Frame(card.frame, bg=card.bg)
        holder.pack(fill="x", padx=px(14), pady=(0, px(12)))
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, minsize=px(78))
        self.disc_area = tk.Frame(holder, bg=card.bg)
        self.disc_area.grid(row=0, column=0, sticky="new")
        self.disc_msg = tk.Label(self.disc_area, text="", bg=card.bg, fg=C.muted, font=("Segoe UI", 9),
                                 anchor="w", justify="left", wraplength=px(WIDTH - 40))
        self.disc_msg.pack(fill="x")
        self.progress = tk.Canvas(self.disc_area, height=px(4), bg=card.bg, highlightthickness=0)
        self.results = tk.Frame(self.disc_area, bg=card.bg)
        self.results.pack(fill="x")
        self._disc_card = card
        self._disc_view = None      # what the area currently shows
        self._disc_pct = 0.0        # eased progress for display
        self._skel = []

        section(p, t("s_manual"), pady=(px(6), px(6)))
        card = Card(p)
        self.host_var = self._conn_entry(card, t("s_ip"), cfg["host"], 16)
        self.serial_var = self._conn_entry(card, t("s_serial"), cfg["serial"], 16)
        self.poll_var = self._conn_entry(card, t("s_poll"), cfg["poll_seconds"], 6)
        f = tk.Frame(p, bg=C.card)
        f.pack(fill="x", pady=(px(2), 0))
        Btn(f, t("s_apply"), self._apply_conn, primary=True).pack(side="left")
        self.status = label(f, "", muted=True, size=9, side="left", padx=px(10))

    def _conn_entry(self, card, title, value, width):
        _, ctl = card.row(title)
        var, e = entry(ctl, value, width, bg=C.card)
        e.pack(side="right", ipady=px(3))
        return var

    # ------------------------------------------------------------ discovery UI
    def _find(self):
        self.app.start_discovery(auto=False)
        self._disc_view = None
        self._disc_pct = 0.0

    def _device_row(self, ip, serial):
        bg = self._disc_card.bg
        row = tk.Frame(self.results, bg=bg)
        row.pack(fill="x", pady=(px(8), 0))
        tk.Label(row, image=wifi_icon(34, bg), bg=bg, bd=0).pack(side="left")
        txt = tk.Frame(row, bg=bg)
        txt.pack(side="left", padx=px(10))
        tk.Label(txt, text=ip, bg=bg, fg=C.fg, font=("Segoe UI Semibold", 10)).pack(anchor="w")
        tk.Label(txt, text=f"SN {serial}", bg=bg, fg=C.muted, font=("Segoe UI", 9)).pack(anchor="w")
        current = ip == self.app.cfg.get("host") and int(serial) == int(self.app.cfg.get("serial") or 0)
        if current:
            tk.Label(row, text="✓  " + t("s_connected"), bg=mix(bg, C.green, 0.14), fg=C.green,
                     font=("Segoe UI Semibold", 9), padx=px(10), pady=px(3)).pack(side="right")
        else:
            Btn(row, t("s_use"), lambda: self._use({"ip": ip, "serial": serial}), primary=True, padx=12
                ).pack(side="right")

    def _skeleton_rows(self, n=2):
        bg = self._disc_card.bg
        self._skel = []
        for i in range(n):
            cv = tk.Canvas(self.results, height=px(34), bg=bg, highlightthickness=0)
            cv.pack(fill="x", pady=(px(8), 0))
            items = [cv.create_oval(1, 1, px(34) - 1, px(34) - 1, outline=""),
                     rrect(cv, px(40), px(3), px(40 + 120 - 30 * i), px(13), px(4)),
                     rrect(cv, px(40), px(18), px(40 + 80), px(27), px(4))]
            self._skel.append((cv, items))

    def _set_view(self, view, results=None):
        """Rebuild the area only when what it shows changes."""
        key = (view, tuple((r["ip"], r["serial"]) for r in results or ()),
               self.app.cfg.get("host"), self.app.cfg.get("serial"))
        if key == self._disc_view:
            return
        self._disc_view = key
        for w in self.results.winfo_children():
            w.destroy()
        self._skel = []
        if view == "scan":
            self._msg(" ")
            self.progress.pack(fill="x", pady=(px(8), 0), before=self.results)
            self._skeleton_rows(1)
            self.find_btn.set_enabled(False)
            return
        self.progress.pack_forget()
        self.find_btn.set_enabled(True)
        cfg = self.app.cfg
        if view == "done":
            self.find_btn.set_text(t("s_find_again"))
            if results:
                self._msg(t("s_found", n=len(results)))
                for r in results:
                    self._device_row(r["ip"], r["serial"])
            else:
                self._msg(t("s_found_none"), C.amber)
        elif cfg.get("host") and cfg.get("serial"):
            self._msg("")
            self._device_row(cfg["host"], cfg["serial"])
        else:
            self._msg(t("s_disc_hint"))

    # ------------------------------------------------------------ updates UI
    def _upd_click(self):
        if self.app.update_offered():
            self.app.install_update()
        else:
            self.app.check_updates()

    def _upd_notes(self):
        info = self.app.upd["info"]
        if info:
            import webbrowser
            webbrowser.open(info["url"])

    def _sync_update(self):
        u = self.app.upd
        st, info = u["state"], u["info"]
        v = info["version"] if info else ""
        color = C.muted
        btn, primary, enabled = t("upd_check"), False, True
        if st == "checking":
            desc, enabled = t("upd_checking"), False
        elif st == "latest":
            desc = t("upd_latest")
        elif st == "error":
            desc, color = u["error"] or t("upd_error"), C.amber
        elif st in ("available", "downloading", "ready"):
            desc = (t("upd_downloading", p=round(u["pct"] * 100)) if st == "downloading"
                    else t("upd_ready", v=v) if st == "ready" else t("upd_available", v=v))
            if u["error"]:
                desc, color = f"{desc} · {u['error']}", C.amber
            elif st != "downloading":
                color = C.blue
            btn, primary = t("upd_install", v=v), True
            enabled = not u["install_after"]
            if u["install_after"]:
                btn = t("upd_installing")
        elif st == "installing":
            desc, btn, primary, enabled = t("upd_installing"), t("upd_installing"), True, False
        else:
            desc = "" if winutil.FROZEN else t("upd_source")
        key = (desc, color, btn, primary, enabled, bool(info))
        if key == self._upd_view:
            return
        self._upd_view = key
        self.upd_desc.configure(text=desc or " ", fg=color)
        self.upd_btn.primary = primary
        self.upd_btn.configure(font=("Segoe UI Semibold" if primary else "Segoe UI", 10))
        self.upd_btn.set_text(btn)
        self.upd_btn.set_enabled(enabled)
        shown = bool(self.upd_notes.winfo_manager())
        if info and not shown:
            self.upd_notes.pack(side="right", padx=(0, px(8)))
        elif not info and shown:
            self.upd_notes.pack_forget()

    def _poll_disc(self):
        if not self.alive():
            return
        self._sync_update()
        disc = self.app.disc
        if disc["running"]:
            self._set_view("scan")
            pct = disc["pct"]
            self._disc_pct += (pct - self._disc_pct) * 0.12
            if pct <= 0:
                msg = t("s_udp")
            elif pct >= 100:
                msg = t("s_probing")
            else:
                msg = t("s_scanning", p=round(self._disc_pct))
            self._msg(msg)
            self._draw_progress(pct)
            a, b = skeleton_colors(self._disc_card.bg)
            col = mix(a, b, pulse())
            for cv, items in self._skel:
                for it in items:
                    cv.itemconfig(it, fill=col)
            delay = 40
        else:
            self._set_view("done" if disc["results"] is not None else "idle", disc["results"])
            delay = 250
        self._poll_job = self.win.after(delay, self._poll_disc)

    def _draw_progress(self, pct):
        p = self.progress
        p.delete("all")
        w, h = max(p.winfo_width(), 10), px(4)
        bg = self._disc_card.bg
        p.create_rectangle(0, 0, w, h, fill=mix(bg, C.node_edge, 0.9), outline="")
        if pct <= 0 or pct >= 100:
            # indeterminate phase: a segment gliding back and forth
            ph = (time.monotonic() % 1.8) / 1.8
            x = (0.5 - 0.5 * math.cos(ph * 2 * math.pi)) * (w * 0.75)
            p.create_rectangle(x, 0, x + w * 0.25, h, fill=C.blue, outline="")
        else:
            p.create_rectangle(0, 0, w * self._disc_pct / 100, h, fill=C.blue, outline="")

    def _msg(self, text, color=None):
        self.disc_msg.configure(text=text, fg=color or C.muted)
        shown = bool(self.disc_msg.winfo_manager())
        if text and not shown:
            self.disc_msg.pack(fill="x", before=self.results)
        elif not text and shown:
            self.disc_msg.pack_forget()

    def _use(self, r):
        self.app.apply_connection(r["ip"], r["serial"])
        self.host_var.set(r["ip"])
        self.serial_var.set(str(r["serial"]))
        self.status.config(text=t("s_saved"), fg=C.green)

    def _apply_conn(self):
        try:
            serial = int(self.serial_var.get().strip())
            poll = max(3, min(300, int(self.poll_var.get().strip())))
        except ValueError:
            self.status.config(text=t("s_err_num"), fg=C.red)
            return
        self.app.apply_connection(self.host_var.get().strip(), serial, poll)
        self.status.config(text=t("s_saved"), fg=C.green)

    # ------------------------------------------------------------ helpers
    def _save(self, stats=False):
        from .app import save_config
        save_config(self.app.cfg)
        if stats and self.app.stats_win and self.app.stats_win.alive():
            self.app.stats_win.refresh_data()

