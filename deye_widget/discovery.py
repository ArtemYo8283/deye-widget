"""Find Solarman stick loggers (LSW-3 / LSW-5 / LSE …) on the local network.

1. UDP broadcast "WIFIKIT-214028-READ" to port 48899 on every local interface;
   loggers answer "IP,MAC,SERIAL" (may be blocked by the Windows firewall).
2. TCP scan of every local /24 subnet for port 8899 (Solarman V5); the serial of each hit is
   read from the logger's own reply header (see solarman.probe_serial).
"""
import concurrent.futures
import ipaddress
import socket
import threading
import time

from .solarman import probe_serial

UDP_PORT = 48899
TCP_PORT = 8899
UDP_MAGIC = b"WIFIKIT-214028-READ"


def local_ipv4s():
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the interface used for the default route
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    def usable(ip):
        a = ipaddress.ip_address(ip)
        return a.is_private and not a.is_loopback and not a.is_link_local

    return sorted(ip for ip in ips if usable(ip))


def udp_discover(local_ips, timeout=2.0):
    found = {}
    socks = []
    for ip in local_ips:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0))
            s.settimeout(0.2)
            net = ipaddress.ip_network(f"{ip}/24", strict=False)
            for target in (str(net.broadcast_address), "255.255.255.255"):
                try:
                    s.sendto(UDP_MAGIC, (target, UDP_PORT))
                except OSError:
                    pass
            socks.append(s)
        except OSError:
            pass
    end = time.monotonic() + timeout
    while time.monotonic() < end and socks:
        for s in socks:
            try:
                data, addr = s.recvfrom(1024)
            except OSError:
                continue
            parts = data.decode(errors="replace").strip().split(",")
            if len(parts) >= 3 and parts[2].strip().isdigit():
                found[parts[0]] = {"ip": parts[0], "mac": parts[1], "serial": int(parts[2])}
    for s in socks:
        s.close()
    return found


def _port_open(ip, timeout=0.5):
    try:
        with socket.create_connection((ip, TCP_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def discover(progress=None, cancel: threading.Event | None = None):
    """Return a list of {"ip", "serial", "mac"} for every logger found.

    progress(done, total) is called from worker threads; cancel stops the scan early.
    """
    cancel = cancel or threading.Event()
    local_ips = local_ipv4s()
    results = udp_discover(local_ips)

    hosts = []
    for ip in local_ips:
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
        hosts += [str(h) for h in net.hosts() if str(h) != ip]
    hosts = list(dict.fromkeys(hosts))
    total, done = len(hosts), 0
    lock = threading.Lock()

    def check(host):
        nonlocal done
        hit = None
        if not cancel.is_set() and _port_open(host):
            hit = host
        with lock:
            done += 1
            if progress:
                progress(done, total)
        return hit

    with concurrent.futures.ThreadPoolExecutor(max_workers=128) as ex:
        open_hosts = [h for h in ex.map(check, hosts) if h]

    for host in open_hosts:
        if cancel.is_set():
            break
        if host not in results:
            serial = probe_serial(host)
            if serial:
                results[host] = {"ip": host, "mac": "", "serial": serial}
    return sorted(results.values(), key=lambda r: tuple(int(p) for p in r["ip"].split(".")))
