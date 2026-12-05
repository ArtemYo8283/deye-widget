"""Local history in SQLite (%APPDATA%\\DeyeWidget\\history.db).

* minutes  – one row per minute: average powers, SOC, grid state (power/SOC charts)
* energy   – kWh per clock hour, from deltas of the inverter's lifetime counters
* daily    – the inverter's daily counters at the last reading of each day (a lower bound)
* gaps     – periods without readings (PC off, logger unreachable)
* outages  – grid outage periods

Nothing is lost while the PC is off: the inverter's lifetime counters keep counting, so the first
reading afterwards gives the exact energy of the whole gap. Its share since midnight is exact too
(the daily counters); only the spread over the remaining hours is an even estimate, and those
hours are marked by the `gaps` table.
"""
import json
import os
import sqlite3
import time
from datetime import date, datetime, timedelta

COUNTERS = {  # data key -> column
    "day_grid_in": "grid_in", "day_load": "load", "day_pv": "pv",
    "day_batt_in": "batt_in", "day_batt_out": "batt_out", "day_grid_out": "grid_out",
}
COLS = list(COUNTERS.values())
TOTALS = {  # data key -> column (lifetime counters)
    "tot_grid_in": "grid_in", "tot_load": "load", "tot_pv": "pv",
    "tot_batt_in": "batt_in", "tot_batt_out": "batt_out", "tot_grid_out": "grid_out",
}
GAP_SEC = 300   # no reading for longer than this = a gap
KEEP_MINUTES_DAYS = 400
MAX_KW = 20   # upper bound for any energy flow; anything faster is a misread


class History:
    def __init__(self, path):
        if os.path.dirname(path):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript(f"""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS minutes(ts INTEGER PRIMARY KEY, load_w REAL, grid_w REAL,
                pv_w REAL, batt_w REAL, soc REAL, grid_on INTEGER);
            CREATE TABLE IF NOT EXISTS energy(hour_ts INTEGER PRIMARY KEY, {", ".join(c + " REAL DEFAULT 0" for c in COLS)});
            CREATE TABLE IF NOT EXISTS daily(day TEXT PRIMARY KEY, {", ".join(c + " REAL DEFAULT 0" for c in COLS)});
            CREATE TABLE IF NOT EXISTS outages(start INTEGER PRIMARY KEY, end INTEGER);
            CREATE TABLE IF NOT EXISTS gaps(start INTEGER PRIMARY KEY, end INTEGER);
            CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT);
        """)
        self._bucket = None   # (minute_ts, sums dict, count)
        self._last_prune = 0

    # ------------------------------------------------------------ state
    def _get(self, key, default=None):
        row = self.db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def _set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (key, json.dumps(value)))

    # ------------------------------------------------------------ recording
    def record(self, d: dict):
        now = time.time()
        self._record_minute(now, d)
        self._record_energy(now, d)
        self.db.commit()
        if now - self._last_prune > 86400:
            self._last_prune = now
            self.db.execute("DELETE FROM minutes WHERE ts < ?", (int(now - KEEP_MINUTES_DAYS * 86400),))
            self.db.commit()

    def _record_minute(self, now, d):
        minute = int(now // 60 * 60)
        vals = {"load_w": d["load_w"], "grid_w": d["grid_w"] if d["grid_on"] else 0, "pv_w": d.get("pv_w", 0),
                "batt_w": d["batt_w"], "soc": d["soc"], "grid_on": 1 if d["grid_on"] else 0}
        if self._bucket and self._bucket[0] != minute:
            self._flush_minute()
        if not self._bucket:
            self._bucket = (minute, {k: 0.0 for k in vals}, 0)
        m, sums, n = self._bucket
        for k, v in vals.items():
            sums[k] += v
        self._bucket = (m, sums, n + 1)

    def _flush_minute(self):
        m, sums, n = self._bucket
        self._bucket = None
        if n:
            avg = {k: v / n for k, v in sums.items()}
            avg["grid_on"] = 1 if avg["grid_on"] >= 0.5 else 0
            self.db.execute("INSERT OR REPLACE INTO minutes VALUES(?,?,?,?,?,?,?)",
                            (m, avg["load_w"], avg["grid_w"], avg["pv_w"], avg["batt_w"], avg["soc"], avg["grid_on"]))

    def _record_energy(self, now, d):
        """Energy from the lifetime counters, with sanity checks: a reply that got mixed up on the
        logger (several clients polling it) must not land in the history."""
        today = date.today().isoformat()
        day_now = {col: float(d.get(key, 0) or 0) for key, col in COUNTERS.items()}
        if not all(k in d for k in TOTALS):
            self._write_daily(today, day_now)
            return
        cur = {col: float(d[key] or 0) for key, col in TOTALS.items()}
        last = self._get("totals")
        if last:
            prev = last["values"]
            cap = MAX_KW * max(now - last["ts"], 1) / 3600 + 0.25   # counters step in 0.1 kWh
            if any(cur[c] < prev.get(c, 0.0) - 0.05 or cur[c] - prev.get(c, 0.0) > cap for c in COLS):
                # implausible: ignore, unless the new level persists (then it's the real baseline)
                self._suspect = getattr(self, "_suspect", 0) + 1
                if self._suspect >= 3:
                    self._suspect = 0
                    self._set("totals", {"ts": now, "values": cur})
                return
        self._suspect = 0
        self._set("totals", {"ts": now, "values": cur})
        self._write_daily(today, day_now)
        if not last:
            self._baseline(now, day_now)
            return
        deltas = {c: max(cur[c] - last["values"].get(c, 0.0), 0.0) for c in COLS}
        t_a = last["ts"]
        if now - t_a > GAP_SEC:
            self.db.execute("INSERT OR REPLACE INTO gaps VALUES(?, ?)", (int(t_a), int(now)))
            midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
            if t_a < midnight:
                # the part since midnight is known exactly from the daily counters
                today_part = {c: min(day_now[c], deltas[c]) for c in COLS}
                self._spread(midnight, now, today_part)
                self._spread(t_a, midnight, {c: deltas[c] - today_part[c] for c in COLS})
                return
        self._spread(t_a, now, deltas)

    def _baseline(self, now, day_now):
        """First reading with no earlier lifetime snapshot: today's energy since midnight is known
        from the daily counters; add whatever the hourly table doesn't have yet, spread evenly."""
        midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
        have = self.db.execute(f"SELECT {', '.join(f'COALESCE(SUM({c}), 0)' for c in COLS)} FROM energy "
                               "WHERE hour_ts >= ? AND hour_ts < ?", (int(midnight), int(now) + 1)).fetchone()
        missing = {c: max(day_now[c] - v, 0.0) for c, v in zip(COLS, have)}
        if not any(v > 0.05 for v in missing.values()):
            return
        # the unseen time is midnight .. the first minute recorded today (or now)
        first = self.db.execute("SELECT MIN(ts) FROM minutes WHERE ts >= ?", (int(midnight),)).fetchone()[0]
        end = min(first or now, now)
        if end - midnight > GAP_SEC:
            self.db.execute("INSERT OR REPLACE INTO gaps VALUES(?, ?)", (int(midnight), int(end)))
            self._spread(midnight, end, missing)
        else:
            self._spread(midnight, now, missing)

    def _spread(self, t0, t1, vals):
        """Add energy evenly over [t0, t1), split by clock hour."""
        if not any(v > 0 for v in vals.values()):
            return
        span = max(t1 - t0, 1e-6)
        t = t0
        while True:
            h = int(datetime.fromtimestamp(t).replace(minute=0, second=0, microsecond=0).timestamp())
            end = min(h + 3600, t1)
            f = (end - t) / span if t1 > t0 else 1.0
            self.db.execute("INSERT OR IGNORE INTO energy(hour_ts) VALUES(?)", (h,))
            self.db.execute(f"UPDATE energy SET {', '.join(f'{c}={c}+?' for c in COLS)} WHERE hour_ts=?",
                            (*[vals[c] * f for c in COLS], h))
            if end >= t1:
                break
            t = end

    def _write_daily(self, day, cur):
        # inverter's daily totals: latest accepted reading of the day wins
        self.db.execute(f"INSERT OR REPLACE INTO daily(day, {', '.join(COLS)}) VALUES(?{', ?' * len(COLS)})",
                        (day, *[cur[c] for c in COLS]))

    # ------------------------------------------------------------ outages
    def outage_start(self, ts=None):
        if self.current_outage() is None:
            self.db.execute("INSERT OR IGNORE INTO outages VALUES(?, NULL)", (int(ts or time.time()),))
            self.db.commit()

    def outage_end(self, ts=None):
        self.db.execute("UPDATE outages SET end=? WHERE end IS NULL", (int(ts or time.time()),))
        self.db.commit()

    def current_outage(self):
        row = self.db.execute("SELECT start FROM outages WHERE end IS NULL ORDER BY start DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def outages(self, t0, t1):
        """[(start, end_or_None)] overlapping [t0, t1)."""
        return self.db.execute("SELECT start, end FROM outages WHERE start < ? AND (end IS NULL OR end > ?) "
                               "ORDER BY start", (int(t1), int(t0))).fetchall()

    def gaps(self, t0, t1):
        """[(start, end)] periods without readings overlapping [t0, t1)."""
        return self.db.execute("SELECT start, end FROM gaps WHERE start < ? AND end > ? ORDER BY start",
                               (int(t1), int(t0))).fetchall()

    # ------------------------------------------------------------ queries
    def minutes(self, t0, t1):
        if self._bucket:
            self._flush_minute()
            self.db.commit()
        return self.db.execute("SELECT ts, load_w, grid_w, pv_w, batt_w, soc, grid_on FROM minutes "
                               "WHERE ts >= ? AND ts < ? ORDER BY ts", (int(t0), int(t1))).fetchall()

    def hourly(self, t0, t1):
        return self.db.execute(f"SELECT hour_ts, {', '.join(COLS)} FROM energy WHERE hour_ts >= ? AND hour_ts < ? "
                               "ORDER BY hour_ts", (int(t0), int(t1))).fetchall()

    def daily(self, d0: date, d1: date):
        rows = self.db.execute(f"SELECT day, {', '.join(COLS)} FROM daily WHERE day >= ? AND day < ? ORDER BY day",
                               (d0.isoformat(), d1.isoformat())).fetchall()
        return {r[0]: dict(zip(COLS, r[1:])) for r in rows}

    def export_csv(self, path, d0: date, d1: date, tariff_fn=None):
        import csv
        days = month_energy(self, d0, d1, tariff_fn)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["date", "grid_in_kwh", "grid_day_kwh", "grid_night_kwh", "cost", "load_kwh", "pv_kwh",
                        "batt_in_kwh", "batt_out_kwh", "outage_hours", "hours_without_data"])
            for r in days:
                w.writerow([r["day"], f"{r['grid_in']:.2f}", f"{r['day_kwh']:.2f}", f"{r['night_kwh']:.2f}",
                            f"{r['cost']:.2f}", f"{r['load']:.2f}", f"{r['pv']:.2f}", f"{r['batt_in']:.2f}",
                            f"{r['batt_out']:.2f}", f"{r['outage_h']:.2f}", f"{r['nodata_h']:.2f}"])

    def close(self):
        if self._bucket:
            self._flush_minute()
        self.db.commit()
        self.db.close()


def _overlap_h(periods, ds, de, now=None):
    now = now or time.time()
    return sum(max(0, min(e or now, de) - max(s, ds)) for s, e in periods) / 3600


def month_energy(hist: History, d0: date, d1: date, tariff=None):
    """Per-day energy for [d0, d1).

    Hourly rows (from the lifetime counters, including the estimated spread over gaps) give each
    day's total and its tariff split; the inverter's daily counter at the day's last reading is a
    lower bound that wins if larger (e.g. days recorded before the lifetime counters were used).
    `estimated` marks days that contain hours without readings."""
    is_night = tariff.is_night if tariff else (lambda h: False)
    counters = hist.daily(d0, d1)
    t0 = datetime.combine(d0, datetime.min.time()).timestamp()
    t1 = datetime.combine(d1, datetime.min.time()).timestamp()
    hours = {}
    for row in hist.hourly(t0, t1):
        dt = datetime.fromtimestamp(row[0])
        h = hours.setdefault(dt.date().isoformat(), dict.fromkeys(COLS + ["_day", "_night"], 0.0))
        for c, v in zip(COLS, row[1:]):
            h[c] += v or 0.0
        h["_night" if is_night(dt.hour) else "_day"] += row[1] or 0.0
    outs = hist.outages(t0, t1)
    gaps = hist.gaps(t0, t1)
    out = []
    day = d0
    while day < d1:
        key = day.isoformat()
        cnt, h = counters.get(key), hours.get(key)
        vals = {c: max(cnt[c] if cnt else 0.0, h[c] if h else 0.0) for c in COLS}
        zd, zn = (h["_day"], h["_night"]) if h else (0.0, 0.0)
        share_night = zn / (zd + zn) if zd + zn > 0 else 0.0
        night_kwh = vals["grid_in"] * share_night
        day_kwh = vals["grid_in"] - night_kwh
        ds = datetime.combine(day, datetime.min.time()).timestamp()
        de = ds + 86400
        nodata_h = _overlap_h(gaps, ds, de)
        has_data = cnt is not None or bool(h and any(h[c] for c in COLS))
        out.append({"day": key, **vals, "day_kwh": day_kwh, "night_kwh": night_kwh,
                    "cost": tariff.cost(day_kwh, night_kwh) if tariff else 0.0,
                    "outage_h": _overlap_h(outs, ds, de), "nodata_h": nodata_h,
                    "estimated": has_data and nodata_h > 0.05, "has_data": has_data})
        day += timedelta(days=1)
    return out
