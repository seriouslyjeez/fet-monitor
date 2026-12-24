# FeT Display updating itself over WiFi, pushed from Range Control (docs/PROTOCOL.md "Lane displays"): the new app is
# written to the other app slot, checked, and started; a version that does not reach FeT Monitor is undone by the boot
# loader (CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE, micropython/boards/CYD_DOUBLE). The settings, the touch calibration
# and a kit's shots are in the file system, which an update does not touch.
# Who sent it: FeT Monitor signs the offer with this display's own token (HMAC-SHA256), and the bytes must have the
# signed SHA-256. FeT Monitor itself checked the release's signature when it fetched it.
# No hardware here at import: it also runs on a computer (tests/test_display_ota.py).
import binascii
import hashlib

BLOCK = 4096


def hmac_sha256(key, msg):
    key = key.encode() if isinstance(key, str) else key
    msg = msg.encode() if isinstance(msg, str) else msg
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + bytes(64 - len(key))
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key))
    inner.update(msg)
    outer = hashlib.sha256(bytes(b ^ 0x5C for b in key))
    outer.update(inner.digest())
    return binascii.hexlify(outer.digest()).decode()


def signed_text(version, size, sha256):
    return "fet-display-update:%s:%d:%s" % (version, size, sha256)


def genuine(info, token):
    try:
        want = hmac_sha256(token, signed_text(info["version"], info["size"], info["sha256"]))
        return isinstance(info["size"], int) and info["size"] > 0 and info["mac"] == want
    except (KeyError, TypeError, ValueError):
        return False


def supported():
    """True on a display with two app slots (flashed over USB with FeT Display 0.3.0 or newer)."""
    try:
        import esp32
        return esp32.Partition(esp32.Partition.RUNNING).info()[4].startswith("ota_")
    except Exception:
        return False


def next_slot():
    import esp32
    return esp32.Partition(esp32.Partition.RUNNING).get_next_update()


def confirm():
    """This version works (it reached FeT Monitor): the boot loader keeps it."""
    try:
        import esp32
        esp32.Partition.mark_app_valid_cancel_rollback()
    except Exception:
        pass


class Writer:
    """The app's bytes into a slot, a flash block at a time; finish() checks them."""
    def __init__(self, part, size, sha256):
        self.part, self.size, self.sha256 = part, size, sha256
        if size > part.ioctl(4, 0) * BLOCK:
            raise ValueError("the update does not fit")
        self.buf = bytearray(BLOCK)
        self.fill = self.block = self.got = 0
        self.hash = hashlib.sha256()

    def write(self, data):
        data = memoryview(data)
        if self.got + len(data) > self.size:
            raise ValueError("more than the update's size")
        self.got += len(data)
        self.hash.update(data)
        while len(data):
            n = min(len(data), BLOCK - self.fill)
            self.buf[self.fill:self.fill + n] = data[:n]
            self.fill += n
            data = data[n:]
            if self.fill == BLOCK:
                self._flush()

    def _flush(self):
        self.part.writeblocks(self.block, self.buf)
        self.block += 1
        self.fill = 0

    def finish(self):
        if self.got != self.size:
            raise ValueError("the update was cut short")
        if binascii.hexlify(self.hash.digest()).decode() != self.sha256:
            raise ValueError("the update arrived damaged")
        if self.fill:
            self.buf[self.fill:] = b"\xff" * (BLOCK - self.fill)
            self._flush()


async def download(host, port, token, info, part, progress=lambda done, size: None):
    """The offered app from FeT Monitor into part, checked. ValueError or OSError when not done; the running version
    stays the one that starts until the caller switches slots."""
    import asyncio
    if not genuine(info, token):
        raise ValueError("the offer is not signed by FeT Monitor")
    w = Writer(part, info["size"], info["sha256"])
    r, wr = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
    try:
        wr.write(("GET /api/v1/display/firmware HTTP/1.1\r\nHost: %s:%d\r\nConnection: close\r\n"
                  "Authorization: Bearer %s\r\n\r\n" % (host, port, token)).encode())
        await wr.drain()
        line = await asyncio.wait_for(r.readline(), 15)
        if line.split(b" ")[1:2] != [b"200"]:
            raise ValueError("FeT Monitor refused the download")
        while True:
            line = await asyncio.wait_for(r.readline(), 15)
            if line in (b"\r\n", b"\n"):
                break
            if not line:
                raise OSError("closed before the update")
        shown = -1
        while w.got < w.size:
            data = await asyncio.wait_for(r.read(min(2048, w.size - w.got)), 20)
            if not data:
                break
            w.write(data)
            pct = w.got * 100 // w.size
            if pct // 5 != shown:
                shown = pct // 5
                progress(w.got, w.size)
        w.finish()
    finally:
        wr.close()
        await wr.wait_closed()
