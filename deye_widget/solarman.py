"""Minimal Solarman V5 client (Modbus RTU over the logger's TCP port 8899)."""
import socket
import struct


def _crc16_modbus(data: bytes) -> bytes:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return struct.pack("<H", crc)


class SolarmanError(Exception):
    pass


def probe_serial(host: str, port: int = 8899, timeout: float = 3.0):
    """Ask a Solarman logger for its serial number without knowing it.

    A request sent with serial 0 is rejected, but the logger's reply header carries its real
    serial (bytes 7..10, little-endian). Returns the serial or None.
    """
    rtu = struct.pack(">BBHH", 1, 3, 0x0003, 1)
    rtu += _crc16_modbus(rtu)
    payload = b"\x02" + b"\x00\x00" + b"\x00" * 12 + rtu
    body = b"\xa5" + struct.pack("<H", len(payload)) + b"\x10\x45" + b"\x01\x00" + struct.pack("<I", 0) + payload
    frame = body + bytes([sum(body[1:]) & 0xFF, 0x15])
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.sendall(frame)
            data = s.recv(1024)
    except OSError:
        return None
    if len(data) >= 11 and data[0] == 0xA5:
        serial = struct.unpack("<I", data[7:11])[0]
        return serial or None
    return None


class SolarmanV5:
    def __init__(self, host: str, serial: int, port: int = 8899, slave: int = 1, timeout: float = 5.0):
        self.host, self.serial, self.port, self.slave, self.timeout = host, serial, port, slave, timeout
        self._seq = 0
        self._sock = None

    # -- connection -------------------------------------------------------
    def connect(self):
        self.close()
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout)

    def close(self):
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    # -- framing ----------------------------------------------------------
    def _frame(self, rtu: bytes) -> bytes:
        self._seq = (self._seq + 1) & 0xFF
        payload = b"\x02" + b"\x00\x00" + b"\x00" * 12 + rtu
        header = (b"\xa5" + struct.pack("<H", len(payload)) + b"\x10\x45"
                  + struct.pack("<BB", self._seq, 0) + struct.pack("<I", self.serial))
        body = header + payload
        return body + bytes([sum(body[1:]) & 0xFF, 0x15])

    def _recv_frame(self) -> bytes:
        buf = b""
        while len(buf) < 3:
            chunk = self._sock.recv(1024)
            if not chunk:
                raise SolarmanError("connection closed")
            buf += chunk
        total = 11 + struct.unpack("<H", buf[1:3])[0] + 2
        while len(buf) < total:
            chunk = self._sock.recv(1024)
            if not chunk:
                raise SolarmanError("connection closed")
            buf += chunk
        return buf[:total]

    def read_holding(self, start: int, count: int) -> list[int]:
        """Modbus function 3. Returns list of unsigned 16-bit values."""
        if self._sock is None:
            self.connect()
        rtu = struct.pack(">BBHH", self.slave, 3, start, count)
        rtu += _crc16_modbus(rtu)
        try:
            self._sock.sendall(self._frame(rtu))
            for _ in range(4):  # skip heartbeats and replies that belong to another request
                resp = self._recv_frame()
                if resp[0] == 0xA5 and resp[3:5] == b"\x10\x15" and resp[5] == self._seq:
                    break
            else:
                raise SolarmanError("no matching response frame")
        except (OSError, SolarmanError):
            self.close()
            raise
        rtu_resp = resp[11 + 14:-2]
        if len(rtu_resp) < 5:
            raise SolarmanError(f"short/invalid response (wrong serial?): {resp.hex(' ')}")
        if rtu_resp[1] & 0x80:
            raise SolarmanError(f"modbus exception code {rtu_resp[2]}")
        n = rtu_resp[2]
        if rtu_resp[1] != 3 or n != 2 * count:
            # a reply to a different request (the logger mixes them up when several clients
            # poll it at once): never return it as our registers
            self.close()
            raise SolarmanError(f"unexpected response: function {rtu_resp[1]}, {n} bytes for {count} registers")
        data = rtu_resp[3:3 + n]
        if _crc16_modbus(rtu_resp[:3 + n]) != rtu_resp[3 + n:5 + n]:
            raise SolarmanError("CRC mismatch")
        return list(struct.unpack(f">{n // 2}H", data))
