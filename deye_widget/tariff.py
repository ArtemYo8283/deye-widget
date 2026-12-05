"""Electricity tariff: single-zone or two-zone (day / night) with configurable prices and hours."""


class Tariff:
    def __init__(self, cfg):
        self.cfg = cfg

    @property
    def two_zone(self):
        return self.cfg.get("tariff_mode") == "two"

    @property
    def currency(self):
        return self.cfg.get("currency") or "₴"

    def is_night(self, hour: int) -> bool:
        if not self.two_zone:
            return False
        s, e = int(self.cfg["night_start"]), int(self.cfg["night_end"])
        return (s <= hour or hour < e) if s > e else (s <= hour < e)

    def price(self, night=False):
        if self.two_zone and night:
            return float(self.cfg["price_night"])
        return float(self.cfg["price_day"])

    def cost(self, day_kwh, night_kwh):
        return day_kwh * self.price(False) + night_kwh * self.price(True)

    def money(self, v):
        return f"{v:,.2f} {self.currency}".replace(",", " ")
