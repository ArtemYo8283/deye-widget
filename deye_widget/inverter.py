"""Reading and decoding Deye single-phase hybrid inverters (SG03LP1 / SG04LP1 / SG05LP1 …)
through a Solarman stick logger."""
import threading
from datetime import datetime

from .solarman import SolarmanV5


def s16(v):
    return v - 65536 if v > 32767 else v


def u32(r, lo, hi):
    """32-bit energy counter in 0.1 kWh from two registers -> kWh."""
    return (r[lo] + (r[hi] << 16)) / 10


def read_device_info(client: SolarmanV5) -> dict:
    r = client.read_holding(0, 25)
    sn = "".join(chr(v >> 8) + chr(v & 0xFF) for v in r[3:8]).strip("\x00 ")
    rated = ((r[17] << 16) | r[16]) / 10   # W
    return {"inv_sn": sn, "rated_w": rated if 500 <= rated <= 100000 else None}


def read_status(client: SolarmanV5) -> dict:
    r = {}
    for start, count in ((59, 62), (150, 50), (204, 16)):
        vals = client.read_holding(start, count)
        r.update({start + i: v for i, v in enumerate(vals)})

    grid_v = r[150] / 10
    pv1, pv2 = r[186], r[187]
    return {
        "state": r[59],                    # 0 standby, 1 self-check, 2 normal, 3 alarm, 4 fault
        "grid_v": grid_v,
        "grid_hz": r[79] / 100,
        "grid_w": s16(r[169]),             # + import, - export
        "grid_on": grid_v > 100,
        "out_v": r[154] / 10,
        "load_v": r[157] / 10,
        "load_w": r[178],                  # backup (UPS) port load
        "inv_w": s16(r[175]),
        "pv_w": pv1 + pv2,
        "batt_temp": (r[182] - 1000) / 10,
        "batt_v": r[183] / 100,
        "soc": r[184],
        "batt_w": s16(r[190]),             # + discharge, - charge
        "batt_a": s16(r[191]) / 100,
        "dc_temp": (r[90] - 1000) / 10,
        "ac_temp": (r[91] - 1000) / 10,
        "day_batt_in": r[70] / 10,
        "day_batt_out": r[71] / 10,
        "day_grid_in": r[76] / 10,
        "day_grid_out": r[77] / 10,
        "day_load": r[84] / 10,
        "day_pv": r[108] / 10,
        # lifetime counters (0.1 kWh, low word first; 79 is grid frequency, so grid buy's high
        # word is 80). They let the history account for time when this PC was off.
        "tot_batt_in": u32(r, 72, 73),
        "tot_batt_out": u32(r, 74, 75),
        "tot_grid_in": u32(r, 78, 80),
        "tot_grid_out": u32(r, 81, 82),
        "tot_load": u32(r, 85, 86),
        "tot_pv": u32(r, 96, 97),
        "capacity_ah": r[204],
        "shutdown_soc": r[217],
        "time": datetime.now(),
    }


def battery_eta(d: dict):
    """(hours, target_soc) for the current charge/discharge, or (None, None)."""
    bw, soc = d["batt_w"], d["soc"]
    wh = d["capacity_ah"] * d["batt_v"]
    if not wh:
        return None, None
    if bw > 30:
        return wh * max(soc - d["shutdown_soc"], 0) / 100 / bw, d["shutdown_soc"]
    if bw < -30 and soc < 100:
        return wh * (100 - soc) / 100 / -bw, 100
    return None, None


class Poller(threading.Thread):
    """Background thread. Puts into the queue:
    ("data", dict) | ("error", str) | ("unconfigured", None) | ("lost", None)
    "lost" = several failures in a row (the logger may have changed IP; the app can rescan).
    """

    def __init__(self, cfg, out_q):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.q = out_q
        self.wake = threading.Event()
        self.client = None
        self.info = {}
        self._target = None

    def _ensure_client(self):
        target = (self.cfg.get("host"), self.cfg.get("serial"))
        if target != self._target:
            if self.client:
                self.client.close()
            self._target = target
            self.info = {}
            self.client = SolarmanV5(target[0], int(target[1])) if target[0] and target[1] else None
        return self.client

    def reconnect(self):
        self._target = None
        self.wake.set()

    def run(self):
        fails = 0
        while True:
            client = self._ensure_client()
            if client is None:
                self.q.put(("unconfigured", None))
            else:
                try:
                    if not self.info:
                        self.info = read_device_info(client)
                    d = read_status(client)
                    d.update(self.info)
                    self.q.put(("data", d))
                    fails = 0
                except Exception as e:  # noqa: BLE001
                    fails += 1
                    client.close()
                    self.q.put(("error", str(e) or e.__class__.__name__))
                    if fails == 3:
                        self.q.put(("lost", None))
            self.wake.wait(self.cfg["poll_seconds"])
            self.wake.clear()
