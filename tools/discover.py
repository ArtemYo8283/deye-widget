"""Find Solarman stick loggers (LSW-3 / LSW-5 / LSE) on the local network.

Usage:  python tools/discover.py

Tries UDP discovery (port 48899) first, then scans every local /24 for TCP 8899
and asks each open host for its logger serial over Solarman V5.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from deye_widget.discovery import discover, local_ipv4s  # noqa: E402


def main():
    print("Local addresses:", ", ".join(local_ipv4s()) or "none")
    t = time.time()
    last = [0]

    def progress(done, total):
        pct = done * 100 // total
        if pct >= last[0] + 10:
            last[0] = pct
            print(f"  scanned {pct}%", flush=True)

    found = discover(progress)
    print(f"Done in {time.time() - t:.1f} s")
    if not found:
        print("No loggers found.")
        return 1
    for d in found:
        print(f"  {d['ip']:15}  serial {d['serial']}  {d.get('mac') or ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
