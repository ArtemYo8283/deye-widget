"""Colour themes. `C.<role>` always returns the colour of the active theme.

Chart series colours come from a CVD-validated categorical palette (first three slots are safe
for any pair in both modes), stepped separately for the light and the dark surface.
"""

THEMES = {
    "dark": {
        "card": "#161a21", "node": "#212631", "node_edge": "#2c3340", "icon": "#d5dae3",
        "line": "#3a4251", "arrow": "#aeb7c4", "fg": "#e9ecf1", "muted": "#8a93a3",
        "green": "#3ddc84", "amber": "#ffb020", "red": "#ff5a5a", "blue": "#4ea1ff",
        "glow": "#1d3550", "skeleton": "#232934", "skeleton_hi": "#313948",
        "gridline": "#252b35", "axis": "#3a4251", "outage": "#3d262c",
        "on_accent": "#0b1220", "accent_hover": "#7cbaff",
        # chart series (validated on the dark surface)
        "s_load": "#338ced", "s_grid": "#e76624", "s_pv": "#00a888", "s_soc": "#9887ef",
        "s_day": "#e76624", "s_night": "#9887ef",
    },
    "light": {
        "card": "#f7f8fa", "node": "#ffffff", "node_edge": "#e0e4ea", "icon": "#2b3340",
        "line": "#c3cad5", "arrow": "#5b6575", "fg": "#1b2129", "muted": "#667080",
        "green": "#16a34a", "amber": "#d97706", "red": "#e5484d", "blue": "#2f7fe0",
        "glow": "#d6e5fa", "skeleton": "#e7eaef", "skeleton_hi": "#f3f5f8",
        "gridline": "#e8eaee", "axis": "#c4c9d1", "outage": "#fbe1e3",
        "on_accent": "#ffffff", "accent_hover": "#5b9ae8",
        "s_load": "#257de0", "s_grid": "#f47230", "s_pv": "#00b894", "s_soc": "#6a4ce2",
        "s_day": "#f47230", "s_night": "#6a4ce2",
    },
}

THEME_CHOICES = ("dark", "light", "system")


def system_prefers_light() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return bool(winreg.QueryValueEx(k, "AppsUseLightTheme")[0])
    except OSError:
        return False


def _shift(hex_color: str, delta: int) -> str:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    b = b + delta if 0 <= b + delta <= 255 else b - delta
    return f"#{r:02x}{g:02x}{b:02x}"


class _Palette:
    def __init__(self):
        self.name = "dark"
        self._c = THEMES["dark"]

    def apply(self, choice: str):
        name = choice if choice in THEMES else ("light" if system_prefers_light() else "dark")
        self.name = name
        self._c = THEMES[name]

    @property
    def is_dark(self):
        return self.name == "dark"

    @property
    def key(self):
        """Transparent colour key: one step off the card colour, so anti-aliased card edges
        blend into an almost identical colour instead of leaving a dark/light fringe."""
        return _shift(self._c["card"], 1)

    def __getattr__(self, item):
        try:
            return self.__dict__["_c"][item]
        except KeyError:
            raise AttributeError(item) from None


C = _Palette()


def mix(c1: str, c2: str, t: float) -> str:
    """Linear blend of two #rrggbb colours (t=0 -> c1, t=1 -> c2)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))
