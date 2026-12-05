"""Dump raw holding registers from the inverter, for mapping new models.

Usage:  python tools/dump_registers.py <logger-ip> [logger-serial]

If the serial is omitted it is read from the logger itself.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deye_widget.solarman import SolarmanV5, probe_serial  # noqa: E402

BLOCKS = [(0, 60), (60, 60), (120, 30), (150, 50), (200, 50)]


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    host = sys.argv[1]
    serial = int(sys.argv[2]) if len(sys.argv) > 2 else probe_serial(host)
    if not serial:
        print(f"Could not read the logger serial from {host}; pass it as the second argument.")
        return 1
    print(f"Logger {host}, serial {serial}")

    c = SolarmanV5(host, serial)
    regs = {}
    for start, count in BLOCKS:
        try:
            regs.update({start + i: v for i, v in enumerate(c.read_holding(start, count))})
        except Exception as e:  # noqa: BLE001 - report and keep going
            print(f"{start}-{start + count - 1}: {e}")
    c.close()

    sn = "".join(chr(regs[r] >> 8) + chr(regs[r] & 0xFF) for r in range(3, 8) if r in regs)
    print("Inverter SN:", sn)
    for r in sorted(regs):
        v = regs[r]
        if v:
            print(f"{r:4d}: {v:6d}  (signed {v - 65536 if v > 32767 else v})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
