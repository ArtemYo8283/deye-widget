"""Main application: desktop widget, tray icon, notifications, history, logger discovery."""
import ctypes
import json
import math
import os
import queue
import threading
import time
import tkinter as tk
from datetime import datetime

import pystray
from PIL import Image, ImageTk
from pystray._util import win32 as _pywin32

from . import __version__, discovery, i18n, toast, updater, winutil
from .history import History
from .i18n import t
from .inverter import Poller, battery_eta
from .render import Layout, Renderer, app_icon, soc_color, tray_image
from .tariff import Tariff
from .theme import C, mix
from .winutil import DATA_DIR

CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DEFAULT_CONFIG = {
    "host": None,
    "serial": None,
    "poll_seconds": 10,
    "x": None,
    "y": None,
    "visible": True,
    "on_top": False,          # False = lives on the desktop, under all other windows
    "scale": 1.0,
    "opacity": 1.0,
    "theme": "dark",          # dark | light | system
    "lang": i18n.DEFAULT_LANG,
    "show_pv": True,
    "animations": True,
    "notify_grid_off": True,
    "notify_grid_on": True,
    "notify_low_batt": True,
    "low_batt_soc": 30,
    "outage_known": False,    # whether the current outage start time is real (seen by the app)
    "tariff_mode": "two",     # single | two
    "price_day": 4.32,
    "price_night": 2.16,
    "night_start": 23,
    "night_end": 7,
    "currency": "₴",
    "update_check": True,     # look for a newer release on GitHub
    "update_auto": True,      # install it on startup (after a toast and the UAC prompt)
    "update_notified": None,  # version already announced
}
SCALES = (0.8, 0.9, 1.0, 1.15, 1.3, 1.5)
TWEEN_KEYS = ("soc", "batt_w", "load_w", "grid_w", "pv_w", "batt_v")
TWEEN_SEC = 1.0


# ---------------------------------------------------------------- helpers

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def fmt_w(w):
    w = abs(w)
    return f"{w / 1000:.2f} {t('kw')}" if w >= 1000 else f"{w:.0f} {t('w')}"


def fmt_dur(hours):
    if hours is None or hours <= 0 or hours > 99:
        return ""
    h, m = divmod(int(round(hours * 60)), 60)
    return t("dur_hm", h=h, m=m) if h else t("dur_m", m=m)


def state_text(code):
    return t(f"state_{code}") if code in (0, 1, 2, 3, 4) else t("state_code", c=code)


def ease_out(x):
    return 1 - (1 - x) ** 3


def taskbar_light():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "SystemUsesLightTheme")[0])
    except OSError:
        return False


class TrayIcon(pystray.Icon):
    """pystray uses id(self) as the icon id, which changes every launch, so Windows forgets
    that the user pinned the icon. Use a fixed id instead."""

    def _message(self, code, flags, **kwargs):
        _pywin32.Shell_NotifyIcon(code, _pywin32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(_pywin32.NOTIFYICONDATAW), hWnd=self._hwnd, hID=1, uFlags=flags, **kwargs))


# ---------------------------------------------------------------- app

class App:
    def __init__(self, script_path):
        winutil.set_dpi_aware()
        self.script_path = script_path
        self.cfg = load_config()
        i18n.set_lang(self.cfg.get("lang"))
        C.apply(self.cfg.get("theme", "dark"))
        winutil.autostart_enabled(script_path)   # repairs a stale autostart path
        self.tariff = Tariff(self.cfg)
        try:
            self.history = History(os.path.join(DATA_DIR, "history.db"))
        except Exception:  # noqa: BLE001
            self.history = None

        self.root = tk.Tk()
        self.root.title("Deye")
        self.dpi_k = self.root.winfo_fpixels("1i") / 96.0
        self.k = self.dpi_k * float(self.cfg["scale"])
        self.L = Layout(bool(self.cfg["show_pv"]))
        self.root.overrideredirect(True)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.configure(bg=C.key)
        self.root.attributes("-transparentcolor", C.key)
        self.root.attributes("-alpha", 0.0 if self.cfg["animations"] else float(self.cfg["opacity"]))
        w, h = self.s(self.L.W), self.s(self.L.H)
        x = self.cfg["x"] if self.cfg["x"] is not None else self.root.winfo_screenwidth() - w - self.s(24)
        y = self.cfg["y"] if self.cfg["y"] is not None else self.s(24)
        x, y = winutil.fit_on_screen(x, y, w, h)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        icon = app_icon()
        icon_path = os.path.join(DATA_DIR, "icon.png")
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            icon.save(icon_path)
            toast.register(icon_path)
        except OSError:
            pass
        self._icon_photo = ImageTk.PhotoImage(icon.resize((64, 64), Image.LANCZOS))
        self.root.iconphoto(True, self._icon_photo)

        self.c = tk.Canvas(self.root, width=w, height=h, bg=C.key, highlightthickness=0)
        self.c.pack()
        self.renderer = Renderer(self.k)
        self._photo = None

        # state
        self.status = "connecting"   # connecting | ok | error | unconfigured | searching
        self.error = None
        self.data = None             # latest real reading
        self.disp = None             # what is drawn (tweened towards self.data)
        self.tween = None            # (from_values, to_values, t0)
        self.dots = []
        self.anim_t = 0.0
        self.fade_t0 = time.monotonic()
        self.blink_t = 0.0
        self.grid_confirmed = None
        self.grid_pending = (None, 0)
        self.low_notified = False
        self.settings_win = None
        self.stats_win = None
        self.disc = {"running": False, "pct": 0, "results": None, "auto": False}
        self._disc_cancel = threading.Event()
        # update state: idle | checking | latest | available | downloading | ready | installing | error
        self.upd = {"state": "idle", "info": None, "pct": 0.0, "path": None, "error": None,
                    "startup": False, "install_after": False}

        self.q = queue.Queue()
        self.poller = Poller(self.cfg, self.q)

        self.topmost_var = tk.BooleanVar(value=bool(self.cfg["on_top"]))
        self._build_menu()
        self.c.bind("<ButtonPress-1>", self._press)
        self.c.bind("<B1-Motion>", self._drag)
        self.c.bind("<ButtonRelease-1>", self._release)
        self.c.bind("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root))
        self.c.bind("<Double-Button-1>", lambda e: self.poller.wake.set())
        self.c.bind("<Control-MouseWheel>", self._wheel_scale)
        self.root.bind("<FocusIn>", lambda e: self._keep_bottom())

        self.root.update_idletasks()
        self.hwnd = winutil.toplevel_hwnd(self.root)
        self._apply_layer()

        self._start_tray()
        winutil.listen_for_quit(lambda: self.q.put(("cmd", "quit")))   # the installer closing us
        if not self.cfg["visible"]:
            self.root.withdraw()
        self.poller.start()
        self.draw()
        self.root.after(300, self._pump)
        self.root.after(40, self._animate)
        self.root.after(5000, self._tick)
        self.root.after(8000, self._update_tick)
        threading.Thread(target=updater.cleanup, daemon=True).start()

    # ------------------------------------------------------------ small helpers
    def s(self, v):
        return int(round(v * self.k))

    def font(self, size, bold=False):
        px = -max(int(round(size * 96 / 72 * self.k)), 6)   # negative = pixels, follows widget scale
        return ("Segoe UI Semibold" if bold else "Segoe UI", px)

    def text(self, x, y, txt, size=10, color=None, bold=False, anchor="nw", tags=()):
        return self.c.create_text(self.s(x), self.s(y), text=txt, fill=color or C.fg, anchor=anchor,
                                  tags=tags, font=self.font(size, bold))

    def crect(self, x1, y1, x2, y2, r, **kw):
        x1, y1, x2, y2, r = (v * self.k for v in (x1, y1, x2, y2, r))
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
               x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.c.create_polygon(pts, smooth=True, **kw)

    @property
    def anim(self):
        return bool(self.cfg["animations"])

    # ------------------------------------------------------------ window: layer, size, theme
    def _apply_layer(self):
        on_top = bool(self.cfg["on_top"])
        self.root.attributes("-topmost", on_top)
        try:
            winutil.pin_to_desktop(self.hwnd, not on_top)
        except Exception:  # noqa: BLE001
            pass

    def _keep_bottom(self):
        if not self.cfg["on_top"]:
            try:
                winutil.send_to_bottom(self.hwnd)
            except Exception:  # noqa: BLE001
                pass

    def set_on_top(self, on):
        self.cfg["on_top"] = bool(on)
        self.topmost_var.set(bool(on))
        save_config(self.cfg)
        self._apply_layer()
        self._refresh_settings()

    def _resize(self):
        self.renderer = Renderer(self.k)
        w, h = self.s(self.L.W), self.s(self.L.H)
        x, y = winutil.fit_on_screen(self.root.winfo_x(), self.root.winfo_y(), w, h)
        self.c.config(width=w, height=h)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.draw()

    def set_scale(self, scale):
        scale = min(SCALES, key=lambda v: abs(v - scale))
        if abs(scale - float(self.cfg["scale"])) < 1e-6:
            return
        self.cfg["scale"] = scale
        save_config(self.cfg)
        self.k = self.dpi_k * scale
        self._resize()
        self._refresh_settings()

    def _wheel_scale(self, e):
        i = SCALES.index(min(SCALES, key=lambda v: abs(v - float(self.cfg["scale"]))))
        i = max(0, min(len(SCALES) - 1, i + (1 if e.delta > 0 else -1)))
        self.set_scale(SCALES[i])

    def set_pv(self, on):
        self.cfg["show_pv"] = bool(on)
        save_config(self.cfg)
        self.L = Layout(bool(on))
        self._resize()

    def set_theme(self, choice):
        self.cfg["theme"] = choice
        save_config(self.cfg)
        C.apply(choice)
        self.root.configure(bg=C.key)
        self.root.attributes("-transparentcolor", C.key)
        self.c.config(bg=C.key)
        self.draw()
        for win in (self.settings_win, self.stats_win):
            if win and win.alive():
                win.rebuild()

    def set_opacity(self, v):
        self.cfg["opacity"] = v
        save_config(self.cfg)
        self.root.attributes("-alpha", v)

    def set_animations(self, on):
        self.cfg["animations"] = bool(on)
        save_config(self.cfg)
        self.tween = None
        self.disp = self.data
        self.draw()

    def set_language(self, code):
        i18n.set_lang(code)
        self.cfg["lang"] = i18n.get_lang()
        save_config(self.cfg)
        self._build_menu()
        self.tray.update_menu()
        self._update_tray()
        self.draw()
        for win in (self.settings_win, self.stats_win):
            if win and win.alive():
                win.rebuild()

    def set_visible(self, v):
        self.cfg["visible"] = v
        save_config(self.cfg)
        if v:
            self.root.deiconify()
            if self.cfg["on_top"]:
                self.root.lift()
            self._apply_layer()
        else:
            self.root.withdraw()
        self.tray.update_menu()
        self._refresh_settings()

    def _ensure_on_screen(self):
        if not self.cfg["visible"]:
            return
        x, y = self.root.winfo_x(), self.root.winfo_y()
        nx, ny = winutil.fit_on_screen(x, y, self.root.winfo_width(), self.root.winfo_height())
        if (nx, ny) != (x, y):
            self.root.geometry(f"+{nx}+{ny}")

    def _refresh_settings(self):
        if self.settings_win and self.settings_win.alive():
            self.settings_win.refresh()

    # ------------------------------------------------------------ connection & discovery
    def apply_connection(self, host, serial, poll=None):
        self.cfg["host"], self.cfg["serial"] = host, int(serial)
        if poll:
            self.cfg["poll_seconds"] = poll
        save_config(self.cfg)
        self.status, self.error, self.data, self.disp = "connecting", None, None, None
        self.poller.reconnect()
        self.draw()

    def start_discovery(self, auto=False, want_serial=None):
        """auto=True: configure automatically if exactly one logger (or the wanted serial) is found."""
        if self.disc["running"]:
            return
        self.disc.update(running=True, pct=0, results=None, auto=auto)
        self._disc_cancel.clear()
        if auto and not self.data:
            self.status = "searching"
            self.draw()

        def progress(done, total):
            self.disc["pct"] = int(done * 100 / max(total, 1))

        def run():
            try:
                res = discovery.discover(progress, self._disc_cancel)
            except Exception:  # noqa: BLE001
                res = []
            self.q.put(("discovery", (res, auto, want_serial)))

        threading.Thread(target=run, daemon=True).start()

    def _on_discovery(self, res, auto, want_serial):
        self.disc.update(running=False, pct=100, results=res)
        if want_serial:   # logger lost: look for the same serial at a new address
            for r in res:
                if r["serial"] == int(want_serial) and r["ip"] != self.cfg["host"]:
                    self.apply_connection(r["ip"], r["serial"])
            return
        if auto and len(res) == 1:
            self.apply_connection(res[0]["ip"], res[0]["serial"])
        elif not self.cfg.get("host"):
            self.status = "unconfigured"
            self.draw()
            if auto and len(res) > 1:
                self.open_settings("conn")

    # ------------------------------------------------------------ tray
    def _start_tray(self):
        menu = pystray.Menu(
            pystray.MenuItem(lambda _: t("upd_install", v=(self.upd["info"] or {}).get("version", "")),
                             lambda: self.q.put(("cmd", "update")), visible=lambda _: self.update_offered()),
            pystray.MenuItem(lambda _: t("show_widget"), lambda: self.q.put(("cmd", "toggle")),
                             checked=lambda _: bool(self.cfg["visible"]), default=True),
            pystray.MenuItem(lambda _: t("stats"), lambda: self.q.put(("cmd", "stats"))),
            pystray.MenuItem(lambda _: t("refresh"), lambda: self.poller.wake.set()),
            pystray.MenuItem(lambda _: t("settings"), lambda: self.q.put(("cmd", "settings"))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(lambda _: t("exit"), lambda: self.q.put(("cmd", "quit"))),
        )
        self.tray = TrayIcon("DeyeWidget", tray_image(None, None), t("tray_connecting"), menu)
        self.tray.run_detached()
        self.tray.visible = True

    def _update_tray(self):
        d = self.data
        light = taskbar_light()
        if d is None:
            self.tray.icon = tray_image(None, None, light_taskbar=light)
            self.tray.title = (t("tray_not_configured") if self.status in ("unconfigured", "searching")
                               else t("tray_no_link") if self.error else t("tray_connecting"))
            return
        ok = not self.error
        self.tray.icon = tray_image(d["soc"], d["grid_on"], ok, light_taskbar=light)
        lines = [t("tray_head", soc=d["soc"], grid=t("grid_ok") if d["grid_on"] else t("grid_down"))]
        bw = d["batt_w"]
        hrs, target = battery_eta(d)
        eta = t("eta_to", d=fmt_dur(hrs), t=target) if hrs else ""
        if bw > 30:
            lines.append(t("discharge", p=fmt_w(bw)) + eta)
        elif bw < -30:
            lines.append(t("charge", p=fmt_w(bw)) + eta)
        lines.append(t("load", p=fmt_w(d["load_w"])))
        if not ok:
            lines.append(t("no_link_short"))
        self.tray.title = "\n".join(lines)[:127]

    def notify(self, title, msg, urgent=False):
        try:
            toast.show(title, msg, urgent=urgent)
        except Exception:  # noqa: BLE001
            try:
                self.tray.notify(msg, title)
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------ events: outages, low battery
    def _check_events(self, d):
        now = datetime.now()
        g = d["grid_on"]
        h = self.history
        if self.grid_confirmed is None:
            self.grid_confirmed = g
            if g:
                if h:
                    h.outage_end()
                self.cfg["outage_known"] = False
            elif h and h.current_outage() is None:
                h.outage_start()             # started before the app: real start unknown
                self.cfg["outage_known"] = False
            save_config(self.cfg)
        else:
            val, n = self.grid_pending
            n = n + 1 if val == g else 1
            self.grid_pending = (g, n)
            if g != self.grid_confirmed and n >= 2:   # two readings in a row -> real change
                self.grid_confirmed = g
                if not g:
                    if h:
                        h.outage_start()
                    self.cfg["outage_known"] = True
                    save_config(self.cfg)
                    if self.cfg["notify_grid_off"]:
                        hrs, target = battery_eta(d)
                        eta = t("eta_to", d=fmt_dur(hrs), t=target) if hrs and target != 100 else ""
                        self.notify(t("n_off_title"), t("n_off_msg", soc=d["soc"], eta=eta), urgent=True)
                else:
                    start = h.current_outage() if h else None
                    known = self.cfg.get("outage_known")
                    if h:
                        h.outage_end()
                    self.cfg["outage_known"] = False
                    save_config(self.cfg)
                    if self.cfg["notify_grid_on"]:
                        extra = ""
                        if start and known:
                            dur = (time.time() - start) / 3600
                            extra = t("n_on_dur", d=fmt_dur(dur) or t("less_minute"))
                        self.notify(t("n_on_title"), t("n_on_msg", extra=extra, soc=d["soc"]))
        thr = int(self.cfg["low_batt_soc"])
        if not g and d["soc"] <= thr and not self.low_notified:
            self.low_notified = True
            if self.cfg["notify_low_batt"]:
                hrs, _ = battery_eta(d)
                eta = t("n_low_eta", d=fmt_dur(hrs)) if hrs else ""
                self.notify(t("n_low_title"), t("n_low_msg", soc=d["soc"], eta=eta), urgent=True)
        elif g or d["soc"] > thr + 3:
            self.low_notified = False

    # ------------------------------------------------------------ updates
    def update_offered(self):
        return self.upd["state"] in ("available", "downloading", "ready") and self.upd["info"] is not None

    def _update_tick(self):
        if self.cfg.get("update_check", True):
            self.check_updates(startup=self.upd["state"] == "idle")
        self.root.after(12 * 3600 * 1000, self._update_tick)

    def check_updates(self, startup=False):
        if self.upd["state"] in ("checking", "downloading", "installing"):
            return
        self.upd.update(state="checking", error=None, startup=startup)
        self._update_changed()

        def run():
            try:
                self.q.put(("update", ("checked", updater.check())))
            except updater.UpdateError as e:
                self.q.put(("update", ("error", str(e))))

        threading.Thread(target=run, daemon=True).start()

    def _download_update(self):
        if self.upd["state"] == "downloading" or not self.upd["info"]:
            return
        self.upd.update(state="downloading", pct=0.0, error=None)
        info = self.upd["info"]

        def progress(f):
            self.upd["pct"] = f

        def run():
            try:
                self.q.put(("update", ("downloaded", updater.download(info, progress))))
            except updater.UpdateError as e:
                self.q.put(("update", ("dl_error", str(e))))

        threading.Thread(target=run, daemon=True).start()

    def _on_update(self, kind, payload):
        u = self.upd
        if kind == "checked":
            if payload is None:
                u.update(state="latest", info=None)
            else:
                u.update(state="available", info=payload)
                if winutil.FROZEN and payload["asset"]:
                    self._download_update()   # in the background; announced when ready
                else:
                    self._announce_update()
        elif kind == "downloaded":
            u.update(state="ready", path=payload, pct=1.0)
            if u["install_after"] or (u["startup"] and self.cfg.get("update_auto", True)):
                self.install_update()
            else:
                self._announce_update()
        elif kind == "dl_error":
            u.update(state="available", error=t("upd_dl_error"), install_after=False)
            self._announce_update()
        elif kind == "error":
            u.update(state="error", error=t("upd_error"))
        self._update_changed()

    def _announce_update(self):
        v = self.upd["info"]["version"]
        if self.cfg.get("update_notified") != v:
            self.cfg["update_notified"] = v
            save_config(self.cfg)
            self.notify(t("upd_n_title", v=v), t("upd_n_msg"))

    def _update_changed(self):
        self._build_menu()
        try:
            self.tray.update_menu()
        except Exception:  # noqa: BLE001
            pass
        self.draw()

    def install_update(self):
        u = self.upd
        if not u["info"]:
            return
        if not winutil.FROZEN or not u["info"]["asset"]:
            import webbrowser
            webbrowser.open(u["info"]["url"])
            return
        if u["state"] in ("available", "downloading"):
            u["install_after"] = True
            self._download_update()
            self._update_changed()
            return
        if u["state"] != "ready":
            return
        v = u["info"]["version"]
        self.notify(t("upd_n_installing", v=v), t("upd_n_installing_msg"))
        proc = updater.launch(u["path"], winutil.autostart_enabled(self.script_path))
        if proc is None:
            u.update(state="ready", error=t("upd_dl_error"), install_after=False)
        else:
            # the installer closes this process once it is elevated; if it exits while we are
            # still here, the UAC prompt was declined or the install failed
            u.update(state="installing", error=None)
            self._watch_installer(proc)
        self._update_changed()

    def _watch_installer(self, proc):
        if proc.poll() is None:
            self.root.after(1000, lambda: self._watch_installer(proc))
            return
        self.upd.update(state="ready", error=None if proc.returncode == 0 else t("upd_cancelled"),
                        install_after=False)
        self._update_changed()

    # ------------------------------------------------------------ menu & mouse
    def _build_menu(self):
        if getattr(self, "menu", None):
            self.menu.destroy()
        m = tk.Menu(self.root, tearoff=0)
        if self.update_offered():
            m.add_command(label=t("upd_install", v=self.upd["info"]["version"]), command=self.install_update)
            m.add_separator()
        m.add_command(label=t("refresh_now"), command=self.poller.wake.set)
        m.add_command(label=t("stats"), command=self.open_stats)
        m.add_command(label=t("settings"), command=self.open_settings)
        m.add_checkbutton(label=t("topmost"), variable=self.topmost_var,
                          command=lambda: self.set_on_top(self.topmost_var.get()))
        m.add_command(label=t("hide_tray"), command=lambda: self.set_visible(False))
        m.add_separator()
        m.add_command(label=t("exit"), command=self.quit)
        self.menu = m

    def _press(self, e):
        self._keep_bottom()
        self._dx, self._dy, self._moved = e.x, e.y, False
        self._hit = self.c.gettags("current")

    def _drag(self, e):
        if abs(e.x - self._dx) + abs(e.y - self._dy) > 3 or self._moved:
            self._moved = True
            self.root.geometry(f"+{self.root.winfo_x() + e.x - self._dx}+{self.root.winfo_y() + e.y - self._dy}")

    def _release(self, _e):
        if self._moved:
            self.cfg["x"], self.cfg["y"] = self.root.winfo_x(), self.root.winfo_y()
            save_config(self.cfg)
        elif "gear" in self._hit:
            self.open_settings()
        elif "statsbtn" in self._hit:
            self.open_stats()
        elif "setup" in self._hit:
            self.start_discovery(auto=True)

    def quit(self):
        self._disc_cancel.set()
        try:
            self.tray.stop()
        except Exception:  # noqa: BLE001
            pass
        if self.history:
            try:
                self.history.close()
            except Exception:  # noqa: BLE001
                pass
        self.root.destroy()

    # ------------------------------------------------------------ data pump
    def _pump(self):
        changed = False
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "data":
                    self._on_data(payload)
                    changed = True
                elif kind == "error":
                    self.error = payload
                    if self.status != "ok":
                        self.status = "error"
                    changed = True
                elif kind == "unconfigured":
                    if self.status not in ("unconfigured", "searching"):
                        self.status = "unconfigured"
                        changed = True
                        if not self.disc["running"] and self.disc["results"] is None:
                            self.start_discovery(auto=True)
                elif kind == "lost":
                    if self.cfg.get("serial"):
                        self.start_discovery(want_serial=self.cfg["serial"])
                elif kind == "discovery":
                    self._on_discovery(*payload)
                elif kind == "update":
                    self._on_update(*payload)
                elif kind == "cmd":
                    if payload == "toggle":
                        self.set_visible(not self.cfg["visible"])
                    elif payload == "settings":
                        self.open_settings()
                    elif payload == "stats":
                        self.open_stats()
                    elif payload == "update":
                        self.install_update()
                    elif payload == "quit":
                        self.quit()
                        return
        except queue.Empty:
            pass
        if changed:
            if not self.tween:
                self.draw()
            self._update_tray()
        self.root.after(300, self._pump)

    def _on_data(self, d):
        prev = self.disp
        self.data, self.error, self.status = d, None, "ok"
        self.blink_t = time.monotonic()
        if self.anim and prev is not None:
            self.tween = ({k: prev[k] for k in TWEEN_KEYS}, {k: d[k] for k in TWEEN_KEYS}, time.monotonic())
        else:
            self.disp = d
        self._check_events(d)
        if self.history:
            try:
                self.history.record(d)
            except Exception:  # noqa: BLE001
                pass

    def _tick(self):
        if self.data:
            self.draw()   # keeps the "stale" marker and the outage timer fresh
        self._ensure_on_screen()
        self.root.after(30000, self._tick)

    # ------------------------------------------------------------ drawing
    def _flows(self, d):
        def sgn(v, thr=30):
            return 1 if v > thr else -1 if v < -thr else 0

        return {
            "batt": sgn(d["batt_w"]),
            "grid": sgn(d["grid_w"]) if d["grid_on"] else 0,
            "load": -1 if d["load_w"] > 10 else 0,
            "pv": 1 if d.get("pv_w", 0) > 10 else 0,
        }

    def draw(self):
        c = self.c
        c.delete("all")
        self.dots = []
        L = self.L
        d = self.disp
        flows = self._flows(d) if d else None
        self._photo = ImageTk.PhotoImage(self.renderer.render(L, d, flows))
        c.create_image(0, 0, image=self._photo, anchor="nw")
        self._header_buttons()

        if d is None:
            self._draw_placeholder()
            return

        stale = (datetime.now() - d["time"]).total_seconds() > 60 or bool(self.error)
        rated = d.get("rated_w")
        title = (t("title", kw=f"{rated / 1000:g}", state=state_text(d["state"])) if rated
                 else t("title_norated", state=state_text(d["state"])))
        self.text(16, 13, title, 9, C.red if d["state"] in (3, 4) else C.muted)

        # battery runtime block
        bw, soc = d["batt_w"], int(round(d["soc"]))
        hrs, target = battery_eta(d)
        if bw > 30:
            head, big, sub, col = (t("remaining"), fmt_dur(hrs) or "—",
                                   t("to_soc_discharge", target=target, p=fmt_w(bw)), C.amber)
        elif bw < -30:
            head, big, sub, col = t("to_full"), fmt_dur(hrs) or "—", t("charging_p", p=fmt_w(bw)), C.blue
        else:
            head, big, sub, col = t("battery"), t("charged") if soc >= 99 else t("idle"), "", C.fg
        rx, ry = L.runtime
        self.text(rx, ry, head, 8, C.muted)
        self.text(rx - 1, ry + 14, big, 16, col, bold=True)
        if sub:
            self.text(rx, ry + 44, sub, 8, C.muted)

        # grid node
        gx, gy = L.GRID
        if d["grid_on"]:
            self.text(gx, gy - 38, t("online"), 8, C.green, anchor="center")
            self.text(gx, gy + 45, fmt_w(d["grid_w"]), 12, bold=True, anchor="center")
            self.text(gx, gy + 63, f"{t('grid')} · {d['grid_v']:.0f} {t('v')}", 8, C.muted, anchor="center")
        else:
            dur = ""
            start = self.history.current_outage() if self.history else None
            if start and self.cfg.get("outage_known"):
                dur = " " + (fmt_dur((time.time() - start) / 3600) or t("lt_1min"))
            self.text(gx, gy - 38, t("offline") + dur, 8, C.red, bold=True, anchor="center")
            self.text(gx, gy + 45, fmt_w(0), 12, bold=True, anchor="center")
            self.text(gx, gy + 63, t("grid"), 8, C.muted, anchor="center")

        # battery node
        bx, by = L.BATT
        self.text(bx, by - 13, f"{soc}%", 11, soc_color(soc), bold=True, anchor="center")
        self.text(bx, by + 45, fmt_w(bw), 12, bold=True, anchor="center")
        self.text(bx, by + 63, f"{t('battery')} · {d['batt_v']:.1f} {t('v')}", 8, C.muted, anchor="center")

        # load node
        lx, ly = L.LOAD
        self.text(lx, ly + 45, fmt_w(d["load_w"]), 12, bold=True, anchor="center")
        self.text(lx, ly + 63, t("ups_load"), 8, C.muted, anchor="center")

        # PV node
        if L.pv:
            px, py = L.PV
            self.text(px, py + 45, fmt_w(d.get("pv_w", 0)), 12, bold=True, anchor="center")
            self.text(px, py + 63, t("pv"), 8, C.muted, anchor="center")

        # footer
        if L.pv:
            today = t("today_pv", g=f"{d['day_grid_in']:.1f}", l=f"{d['day_load']:.1f}", p=f"{d.get('day_pv', 0):.1f}")
        else:
            today = t("today", g=f"{d['day_grid_in']:.1f}", l=f"{d['day_load']:.1f}",
                      bi=f"{d['day_batt_in']:.1f}", bo=f"{d['day_batt_out']:.1f}")
        self.text(16, L.footer1, today, 8, C.muted)
        self.text(16, L.footer2, t("temps", inv=f"{max(d['dc_temp'], d['ac_temp']):.0f}", bt=f"{d['batt_temp']:.0f}"),
                  8, C.muted)
        if stale:
            self.text(L.W - 16, L.footer2, t("stale", t=f"{d['time']:%H:%M}"), 8, C.red, anchor="ne")
        else:
            item = self.text(L.W - 16, L.footer2, t("updated", t=f"{d['time']:%H:%M:%S}"), 8, C.muted, anchor="ne")
            x0, y0, _, y1 = c.bbox(item)
            r = 2.5 * self.k
            cy = (y0 + y1) / 2
            c.create_oval(x0 - 5 * self.k - r, cy - r, x0 - 5 * self.k + r, cy + r, fill=C.card, outline="",
                          tags=("blink",))

        # animated parts
        if not stale and self.anim:
            powers = {"grid": abs(d["grid_w"]), "load": d["load_w"], "batt": abs(bw), "pv": d.get("pv_w", 0)}
            paths = {"grid": L.path_grid, "load": L.path_load, "batt": L.path_batt, "pv": L.path_pv}
            for key, direction in flows.items():
                if not direction or paths[key] is None:
                    continue
                p = powers[key]
                n = 1 + (p > 1500) + (p > 3500)
                speed = 14 + 10 * math.log10(1 + p / 50)   # px/s along the line
                for i in range(n):
                    glow = c.create_oval(0, 0, 0, 0, fill=C.glow, outline="")
                    dot = c.create_oval(0, 0, 0, 0, fill=C.blue, outline="")
                    self.dots.append((paths[key], direction, glow, dot, i / n, speed))
            if not d["grid_on"]:
                c.create_oval(0, 0, 0, 0, outline=C.red, width=max(1, int(2 * self.k)), tags=("ring",))
            self._place_dots()
            self._place_ring()

    def _header_buttons(self):
        W = self.L.W
        c = self.c
        # stats (three bars) and gear; an invisible card-coloured rect is the hit area
        for tag, cx in (("statsbtn", W - 48), ("gear", W - 22)):
            c.create_rectangle(self.s(cx - 11), self.s(11), self.s(cx + 11), self.s(33), fill=C.card, outline="",
                               tags=(tag,))
        bx = W - 48
        for i, hgt in enumerate((7, 12, 9)):
            x = bx - 7 + i * 5.5
            self.crect(x, 29 - hgt, x + 3.5, 29, 1, fill=C.muted, outline="", tags=("statsbtn",))
        self.text(W - 22, 22, "⚙", 13, C.muted, anchor="center", tags=("gear",))
        if self.update_offered():   # small dot: an update is waiting
            r, k = 3.5, self.k
            cx, cy = (W - 22 + 7) * k, (22 - 7) * k
            self.c.create_oval(cx - r * k, cy - r * k, cx + r * k, cy + r * k, fill=C.blue, outline=C.card,
                               width=max(1, int(1.5 * k)), tags=("gear",))

    def _draw_placeholder(self):
        L = self.L
        W, H = L.W, L.H
        if self.status in ("unconfigured", "searching"):
            self.text(16, 13, t("title_idle"), 9, C.muted)
            searching = self.status == "searching" or self.disc["running"]
            self.text(W / 2, H / 2 - 34, t("searching") if searching else t("not_configured"), 12,
                      anchor="center")
            if searching:
                self.c.create_arc(0, 0, 0, 0, start=0, extent=100, style="arc", outline=C.blue,
                                  width=max(2, int(3 * self.k)), tags=("spinner",))
                self._place_spinner()
            else:
                bw = 130
                self.crect(W / 2 - bw / 2, H / 2 - 8, W / 2 + bw / 2, H / 2 + 22, 15, fill=C.blue, outline="",
                           tags=("setup",))
                self.text(W / 2, H / 2 + 7, t("find_logger"), 10, C.on_accent, bold=True, anchor="center",
                          tags=("setup",))
            return
        if self.status == "error":
            self.text(16, 13, t("title_idle"), 9, C.muted)
            self.text(W / 2, H / 2 - 10, t("no_link"), 12, C.red, anchor="center")
            if self.error:
                self.text(W / 2, H / 2 + 14, self.error[:50], 8, C.muted, anchor="center")
            return
        # connecting: skeleton that pulses until the first reading arrives
        sk = {"fill": C.skeleton, "outline": "", "tags": ("skel",)}
        self.crect(16, 12, 150, 22, 4, **sk)
        rx, ry = L.runtime
        self.crect(rx, ry + 2, rx + 110, ry + 10, 4, **sk)
        self.crect(rx, ry + 18, rx + 140, ry + 38, 6, **sk)
        self.crect(rx, ry + 46, rx + 100, ry + 54, 4, **sk)
        nodes = [L.GRID, L.BATT, L.LOAD, L.INV] + ([L.PV] if L.pv else [])
        for (x, y) in nodes:
            self.crect(x - 27, y - 27, x + 27, y + 27, 13, **sk)
            if (x, y) != L.INV:
                self.crect(x - 26, y + 39, x + 26, y + 51, 5, **sk)
        self.crect(16, L.footer1 + 2, 250, L.footer1 + 10, 4, **sk)
        self.crect(16, L.footer2 + 2, 150, L.footer2 + 10, 4, **sk)

    # ------------------------------------------------------------ animation
    def _place_dots(self):
        k = self.k
        for path, direction, glow, dot, offset, speed in self.dots:
            total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
            dist = ((self.anim_t * speed) / total + offset) % 1 * total
            if direction == -1:
                dist = total - dist
            x, y = path[-1]
            for a, b in zip(path, path[1:]):
                seg = math.dist(a, b)
                if dist <= seg:
                    f = dist / seg if seg else 0
                    x, y = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
                    break
                dist -= seg
            r1, r2 = 7 * k, 3.5 * k
            self.c.coords(glow, x * k - r1, y * k - r1, x * k + r1, y * k + r1)
            self.c.coords(dot, x * k - r2, y * k - r2, x * k + r2, y * k + r2)

    def _place_ring(self):
        items = self.c.find_withtag("ring")
        if not items:
            return
        ph = (self.anim_t % 2.6) / 2.6
        gx, gy = self.L.GRID
        r = (27 + 2 + 7 * ph) * self.k
        self.c.coords(items[0], gx * self.k - r, gy * self.k - r, gx * self.k + r, gy * self.k + r)
        self.c.itemconfig(items[0], outline=mix(C.red, C.card, ph))

    def _place_spinner(self):
        items = self.c.find_withtag("spinner")
        if not items:
            return
        W, H = self.L.W, self.L.H
        r = 13 * self.k
        cx, cy = W / 2 * self.k, (H / 2 + 6) * self.k
        self.c.coords(items[0], cx - r, cy - r, cx + r, cy + r)
        self.c.itemconfig(items[0], start=-(self.anim_t * 200) % 360)

    def _animate(self):
        now = time.monotonic()
        # real elapsed time (clamped), so speed doesn't depend on how fast Tk delivers frames
        self.anim_t += min(now - getattr(self, "_anim_last", now - 0.04), 0.1)
        self._anim_last = now
        # fade in on start
        target = float(self.cfg["opacity"])
        if self.fade_t0 is not None:
            f = min((now - self.fade_t0) / 0.8, 1.0) if self.anim else 1.0
            self.root.attributes("-alpha", target * ease_out(f))
            if f >= 1.0:
                self.fade_t0 = None
        if self.cfg["visible"]:
            # number tween
            if self.tween:
                frm, to, t0 = self.tween
                f = min((now - t0) / TWEEN_SEC, 1.0)
                e = ease_out(f)
                disp = dict(self.data)
                for k in TWEEN_KEYS:
                    disp[k] = frm[k] + (to[k] - frm[k]) * e
                self.disp = disp
                if f >= 1.0:
                    self.tween = None
                    self.disp = self.data
                self.draw()
            if self.anim:
                self._place_dots()
                self._place_ring()
                self._place_spinner()
                skel = self.c.find_withtag("skel")
                if skel:
                    col = mix(C.skeleton, C.skeleton_hi, (math.sin(self.anim_t * 2 * math.pi / 1.8) + 1) / 2)
                    for it in skel:
                        self.c.itemconfig(it, fill=col)
                blink = self.c.find_withtag("blink")
                if blink:
                    f = min((now - self.blink_t) / 2.0, 1.0)
                    self.c.itemconfig(blink[0], fill=mix(C.green, C.card, f))
        self.root.after(40, self._animate)

    # ------------------------------------------------------------ windows
    def open_settings(self, tab=None):
        from .settings_window import SettingsWindow
        if self.settings_win and self.settings_win.alive():
            self.settings_win.show(tab)
            return
        self.settings_win = SettingsWindow(self, tab)

    def open_stats(self):
        from .stats_window import StatsWindow
        if self.stats_win and self.stats_win.alive():
            self.stats_win.show()
            return
        self.stats_win = StatsWindow(self)

    def run(self):
        self.root.mainloop()


def main(script_path):
    if not winutil.single_instance():
        return
    App(script_path).run()
