"""The flash station: a device plugged into one of the Pi's USB ports is identified and, if it is a FeT Bridge (ESP-01 /
ESP-01S on a USB programmer), given the newest FeT Bridge image for its flash size.

Range Control -> Flash a device. The server runs esptool / avrdude itself (the service user is in the dialout group;
no root needed), one job at a time in the background, and the page follows the job. Nothing is written to a device
before it has been identified and the match director (Range Control) confirmed, and the device must still be the
same one (its MAC) when the write starts.

Identification, read-only:
- the USB side from sysfs (vendor/product/serial of /dev/ttyUSB* and /dev/ttyACM*);
- `esptool flash_id`: ESP8266 / ESP32 chip, MAC, flash size; for an ESP8266 the start of its flash is read and
  searched for FeT Bridge's identification string (`fet-monitor-bridge/x.y.z`) to know what it runs now;
- otherwise `avrdude -n` (read-only) asks for an ATmega2560's signature: a freETarget Arduino Mega, and what it prints
  at start-up (or answers to {"VERSION":0}) names its freETarget version.
FeT Bridge images come from the firmware store (signed releases or Range Control uploads; firmware.py checks them).
A device that does not run FeT Bridge yet is first copied whole to flash-backups/, then erased (a first install
needs a full erase), written and verified. A target's Arduino Mega gets FeT target firmware (avrdude). The ESP32 board
(6.2, ESP32-S3, 8 MB) gets FeT target firmware too: a first install saves the whole 8 MB, writes the full image and
gives the board its key (and WiFi settings, if filled in); a reinstall writes only the app and keeps the board's key,
settings and queued shots. Its USB link (FTDI) is reliable only at ESP32_BAUD.
A CYD shot monitor (ESP32-2432S028R: the classic ESP32, 4 MB) gets FeT Display (displayfw.py): the whole chip erased on a
first install (or to start over), the image written at 0x1000 and verified; then, with the range WiFi filled in and a
target chosen, it is registered as that target's lane display (lanedisplays.py program) and its settings go in over
USB through MicroPython's raw REPL (mpraw.py): it shows that target as soon as it starts, no code to type. Identify asks
a display what it runs the same way (lib/fetdisplay.py), then restarts it.

Configure (FeT Bridge 0.3.0 and newer): the settings (WiFi, this server's address, port and token, the target's name)
go over the serial port in the bridge's first minute after start (firmware src/core/provision.h): "FETCFG HELLO", then
one checked line, then the bridge restarts with them. On an auto-reset programmer the station restarts the ESP itself;
with a PROG/UART switch the person sets UART and plugs it in again while the station waits. The WiFi password is never
kept in the job (the page shows the job).
"""
from __future__ import annotations

import binascii
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import mpraw
from .firmware import ID_RE, flash_label, version_tuple
from .seriallink import SerialLink

ESPTOOL_SHIM = str(Path(__file__).resolve().parent / "esptool_shim" / "run.py")   # esptool with the ESP32 stubs Debian leaves out

SYS_TTY = "/sys/class/tty"
BAUD = "230400"                        # 460800 garbled transfers: the ESP32 board's FTDI (B59) and an ESP-01 on a Pi 3 (2026-11)
ESP32_BAUD = "230400"
SLOW_BAUD = "115200"                   # once more at this speed when a transfer still arrives garbled
GARBLED_RE = re.compile(r"Invalid SLIP escape|Corrupt data|Invalid head of packet|Packet content transfer stopped|"
                        r"MD5 of file does not match|checksum mismatch", re.I)
ESP32_APP, ESP32_OTADATA = 0x10000, (0xE000, 0x2000)   # the 8 MB layout: app slot 0; which slot boots
ESP32_FULL = 8 << 20
# Write, then verify, with the board still in its boot loader: esptool restarts it after a write by default, and FeT
# target firmware's first start writes to flash at once (settings store, file system), so a full-chip verify then
# failed, before the key step (range install, 2026-11-08). The verify's own restart starts it.
NO_RESET = ["--after", "no_reset"]
APP_READ = 0x80000                     # the first 512 KB holds the application (and its identification string)
ESP_ADAPTERS = {("1a86", "7523"): "CH340", ("1a86", "55d4"): "CH9102", ("10c4", "ea60"): "CP2102", ("0403", "6001"): "FTDI",
                ("0403", "6015"): "FTDI"}
ARDUINO_VID = "2341"
ESPRESSIF_VID = "303a"                 # ESP32-S2/S3/C3 native USB
CHIP_RE = re.compile(r"Chip (?:is|type:)\s*(ESP[0-9A-Z\-]+)", re.I)
MAC_RE = re.compile(r"MAC:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})", re.I)
SIZE_RE = re.compile(r"Detected flash size:\s*(\d+)\s*(MB|KB)", re.I)
PCT_RE = re.compile(r"\((\d{1,3}) ?%\)")
SIG_RE = re.compile(r"device signature = 0x([0-9a-f]{6})", re.I)
M2560 = "1e9801"
CLASSIC_ESP32_RE = re.compile(r"^ESP32(-D0|-D2|-U4|-PICO|$)")   # the CYD's chip: not an ESP32-S2/S3/C3/C6/H2
CYD_FLASH = 4 << 20
DISPLAY_ADDRESS = 0x1000
IPV4_RE = re.compile(r"^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$")
# ESP: <mac>-<date>-<time>.bin; Mega: mega-<USB serial>-<date>-<time>.hex (program) and .eep (EEPROM)
BACKUP_NAME_RE = re.compile(r"[0-9a-f]{12}-\d{8}-\d{6}\.bin|mega-[0-9A-Za-z]{1,20}-\d{8}-\d{6}\.(?:hex|eep)")
def ft_info(line: str):
    """(firmware version, key fingerprint or None) from a FeT target "FT1 H ..." hello or "FT1 I ..." reply; else None."""
    if not (line.startswith("FT1 H ") or line.startswith("FT1 I ")):
        return None
    f = dict(p.split("=", 1) for p in line.split(" ")[2:] if "=" in p)
    fw, key = f.get("fw", ""), f.get("key", "")
    if not re.fullmatch(r"[0-9A-Za-z.\-]{1,20}", fw) or not re.fullmatch(r"[0-9a-f]{8}|none", key):
        return None
    return fw, None if key == "none" else key
ESP32_BRIDGE_FROM = (0, 4, 4)          # FeT target ESP32 answers "FT1 B": its server and saved command number


def ft_bridge(line: str):
    """{"url", "cmd", "forgot"} from an ESP32 board's "FT1 B url=... cmd=... forget=0|1"; else None."""
    if not line.startswith("FT1 B "):
        return None
    f = dict(p.split("=", 1) for p in line.split(" ")[2:] if "=" in p)
    url, cmd = f.get("url", ""), f.get("cmd", "")
    if not re.fullmatch(r"[\x21-\x7e]{1,200}", url) or not re.fullmatch(r"\d{1,19}", cmd):
        return None
    return {"url": None if url == "-" else url, "cmd": int(cmd), "forgot": f.get("forget") == "1"}


HELLO_RE = re.compile(r"FETCFG HELLO (\S+) (\S+)")
OK_RE = re.compile(r"FETCFG OK (\S+)")
ERROR_RE = re.compile(r"FETCFG ERROR (.*)")
BRIDGE_RE = re.compile(r"FET bridge firmware (\d+\.\d+\.\d+)")           # its start-up line, any version
FET_BANNER_RE = re.compile(r'freETarget\W*"?([0-9][^"\r\n]*)')
FET_VERSION_RE = re.compile(r'"?VERSION"?\s*:\s*(?:"([0-9][^"]*)"|([0-9][^",}\s]*))')
PROVISION_FROM = (0, 3, 0)
SETTING_KEYS = ("ssid", "pass", "host", "port", "token", "name", "ip", "gw", "mask")
PROG_SWITCH = ("set the programmer's switch to UART, unplug it and plug it in again (or press its reset button)")
ONE_MB_ADVICE = ("1 MB module: FeT Monitor on this network only. A 4 MB ESP-01S costs a few dollars more and can also be "
                 "managed remotely over HTTPS (planned).")
Runner = Callable[[List[str], float, Optional[Callable[[str], None]]], tuple]


class FlashError(ValueError):
    """Something a person has to do or know (shown on the page)."""


def run_tool(argv: List[str], timeout: float, on_line: Optional[Callable[[str], None]] = None) -> tuple:
    """(exit code, all output). Lines (split at \\n and \\r: esptool's progress) go to on_line as they come. A tool
    that goes silent and never ends is stopped after timeout seconds (exit code 124)."""
    try:
        p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except FileNotFoundError:
        return 127, f"{argv[0]} is not installed"
    out = []

    def read():
        buf = b""
        while True:
            chunk = p.stdout.read(256)
            if not chunk:
                break
            buf += chunk
            while True:
                i = min([k for k in (buf.find(b"\n"), buf.find(b"\r")) if k >= 0], default=-1)
                if i < 0:
                    break
                line, buf = buf[:i].decode(errors="replace"), buf[i + 1:]
                out.append(line + "\n")
                if on_line and line:
                    on_line(line)
        out.append(buf.decode(errors="replace"))
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        code = p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        code = 124
    reader.join(5)
    p.stdout.close()
    text = "".join(out)
    return code, text + (f"\n{argv[0]}: no end within {timeout:.0f} s" if code == 124 else "")


def list_ports(sys_tty: str = SYS_TTY) -> List[dict]:
    """USB serial ports with what sysfs says about the USB device behind them."""
    out = []
    root = Path(sys_tty)
    for tty in sorted(list(root.glob("ttyUSB*")) + list(root.glob("ttyACM*"))):
        dev, info = tty / "device", {}
        try:
            d = dev.resolve()
        except OSError:
            continue
        for p in [d] + list(d.parents)[:6]:                 # the USB device is a few levels up
            if (p / "idVendor").is_file():
                for k in ("idVendor", "idProduct", "manufacturer", "product", "serial"):
                    try:
                        info[k] = (p / k).read_text().strip()
                    except OSError:
                        info[k] = ""
                break
        if not info:
            continue
        vid, pid = info["idVendor"].lower(), info["idProduct"].lower()
        hint = ("arduino" if vid == ARDUINO_VID else "esp32" if vid == ESPRESSIF_VID
                else "adapter" if (vid, pid) in ESP_ADAPTERS else "unknown")
        out.append({"port": f"/dev/{tty.name}", "vid": vid, "pid": pid, "manufacturer": info["manufacturer"], "product": info["product"],
                    "serial": info["serial"], "hint": hint, "adapter": ESP_ADAPTERS.get((vid, pid), "")})
    return out


def settings_line(settings: dict) -> bytes:
    """FETCFG <JSON as hex> <crc32 of the JSON>: no braces on the wire, and a damaged line is refused."""
    body = json.dumps(settings, separators=(",", ":")).encode()
    return b"FETCFG %s %08x\n" % (body.hex().encode(), binascii.crc32(body))


def why_esptool(out: str) -> str:
    if re.search(r"Failed to connect|Timed out waiting for packet header|No serial data received", out, re.I):
        return "no answer from an ESP chip. On an ESP-01 programmer with a switch: set it to PROG (or UART), unplug and plug in again"
    if re.search(r"stub_flasher_\w+\.json", out):
        return ("this Pi's esptool has no stub flasher for this chip (Debian leaves the ESP32 ones out); "
                "FeT Monitor brings them for esptool 4.7.0 only: " + (out.strip().splitlines() or ["?"])[-1][:160])
    if re.search(r"Permission denied|could not open port", out, re.I):
        return "the port could not be opened (in use, or no permission)"
    return (out.strip().splitlines() or ["?"])[-1][:200]


class FlashStation:
    def __init__(self, images, data_dir: Optional[Path], run: Runner = run_tool, sys_tty: str = SYS_TTY,
                 esptool: Optional[List[str]] = None, now: Callable[[], float] = time.time, background: bool = True,
                 opener: Callable[[str], SerialLink] = SerialLink, target_images=None,
                 register_key: Optional[Callable[[bytes, str], str]] = None, esp32_images=None,
                 has_module: Callable[[str], bool] = lambda name: importlib.util.find_spec(name) is not None,
                 display_images=None, program_display: Optional[Callable] = None):
        self.display_images = display_images        # FeT Display for CYD shot monitors (displayfw.DisplayFirmwareStore)
        self.program_display = program_display      # LaneDisplays.program: (hw_id, device_id, name) -> (display, token)
        self.display_wait = 8.0                     # seconds a display has to answer Identify (it may be starting)
        self.has_module = has_module
        self.images, self.run, self.sys_tty, self.now, self.background = images, run, sys_tty, now, background
        self.opener = opener
        self.target_images = target_images          # FeT target firmware for the Mega (targetfw.TargetFirmwareStore)
        self.esp32_images = esp32_images            # ... and for the ESP32 board (esp32fw.Esp32FirmwareStore)
        self.register_key = register_key            # Core.add_target_key: the server must know a key before the board does
        self.hello_wait, self.hello_every, self.reply_wait, self.mega_wait = 90.0, 1.5, 8.0, 6.0        # seconds
        self.backups = Path(data_dir) / "flash-backups" if data_dir is not None else None
        self.esptool = esptool
        self.lock = threading.Lock()
        self.job: Optional[dict] = None
        self.probes: Dict[str, dict] = {}

    # ------------------------------------------------------------------------------------- tools
    def _esptool(self) -> List[str]:
        if self.esptool is None and self.has_module("esptool"):
            self.esptool = [sys.executable, ESPTOOL_SHIM]   # the installed esptool, through esptool_shim/run.py
        if self.esptool is None:                 # Debian installs "esptool"; pip installs "esptool.py"
            for name in ("esptool", "esptool.py"):
                if self.run([name, "version"], 20, None)[0] != 127:
                    self.esptool = [name]
                    break
            else:
                raise FlashError("esptool is not installed on this Pi (sudo apt install esptool)")
        return self.esptool

    def _esp(self, port: str, args: List[str], timeout: float, progress: bool = False, baud: str = BAUD) -> str:
        code, out = self.run(self._esptool() + ["--port", port, "--baud", baud] + args, timeout,
                             self._progress if progress else None)
        if code != 0 and GARBLED_RE.search(out) and baud != SLOW_BAUD:    # the USB link, not the chip: the step once more, slower
            self._set_step(f"the USB link garbled the data: once more at {SLOW_BAUD} baud")
            code, out = self.run(self._esptool() + ["--port", port, "--baud", SLOW_BAUD] + args, timeout * 2,
                                 self._progress if progress else None)
        if code != 0:
            raise FlashError(why_esptool(out))
        return out

    def _progress(self, line: str) -> None:
        m = PCT_RE.search(line)
        with self.lock:
            if self.job is not None:
                self.job["log"] = (self.job.get("log", []) + [line])[-12:]
                if m:
                    self.job["percent"] = min(100, int(m.group(1)))

    # ------------------------------------------------------------------------------------- identify
    def identify(self, port: str) -> dict:
        """What is behind a port (read-only), and what the flash station can do for it."""
        if port not in {p["port"] for p in list_ports(self.sys_tty)}:
            raise FlashError("that port is gone: plug the device in again")
        hint = next(p for p in list_ports(self.sys_tty) if p["port"] == port)["hint"]
        if hint != "arduino":
            code, out = self.run(self._esptool() + ["--port", port, "--baud", ESP32_BAUD, "--chip", "auto", "flash_id"], 60, None)
            if code == 0:
                return self._esp_found(port, out)
            esp_err = why_esptool(out)
        else:
            esp_err = ""
        code, out = self.run(["avrdude", "-p", "m2560", "-c", "wiring", "-P", port, "-b", "115200", "-n"], 60, None)
        m = SIG_RE.search(out)
        if m and m.group(1).lower() == M2560:
            return self._mega_found(port)
        raise FlashError(esp_err or "not identified: no ESP chip and no Arduino Mega answered")

    def _esp_found(self, port: str, out: str) -> dict:
        chip = (CHIP_RE.search(out) or [None, ""])[1].upper()
        mac = (MAC_RE.search(out) or [None, ""])[1].lower()
        sm = SIZE_RE.search(out)
        size = int(sm.group(1)) * (1 << 20 if sm.group(2).upper() == "MB" else 1 << 10) if sm else 0
        if CLASSIC_ESP32_RE.match(chip):
            return self._display_found(port, chip, mac, size)
        if chip.startswith("ESP32"):
            return self._esp32_found(port, chip, mac, size)
        if not chip.startswith("ESP8266"):
            return {"port": port, "device": "esp", "chip": chip, "mac": mac, "flash_size": size,
                    "label": f"{chip or 'An ESP chip'} ({flash_label(size)} flash)", "offer": None,
                    "why_not": "not a chip FeT Monitor has firmware for"}
        running = self._fet_version(port)
        res = {"port": port, "device": "esp8266", "chip": chip, "mac": mac, "flash_size": size, "running": running,
               "label": f"ESP-01 / ESP-01S ({flash_label(size)} flash), " + (f"FeT Bridge {running}" if running else "not FeT Bridge (first install)"),
               "advice": ONE_MB_ADVICE if size == 1 << 20 else "",
               "configurable": running is not None and (version_tuple(running) or (0, 0, 0)) >= PROVISION_FROM}
        if size not in (1 << 20, 4 << 20):
            res.update(offer=None, why_not=f"flash size {flash_label(size)}: FeT Bridge is built for 1 MB and 4 MB modules")
        else:
            imgs = [m for m in self.images.list() if m["flash_size"] == size]
            best = max(imgs, key=lambda m: (version_tuple(m["version"]) or (0, 0, 0), m.get("uploaded", 0))) if imgs else None
            if best is None:
                res.update(offer=None, why_not=f"no {flash_label(size)} FeT Bridge image yet: Range Control → Check GitHub for FeT "
                                               "Bridge firmware, or upload one")
            else:
                res.update(offer={"sha256": best["sha256"], "version": best["version"], "size": best["size"]}, why_not="",
                           first_install=running is None,
                           same=running is not None and version_tuple(running) == version_tuple(best["version"]))
        with self.lock:
            self.probes[port] = res
        return res

    # ------------------------------------------------------------------------------------- the ESP32 board
    def _esp32_found(self, port: str, chip: str, mac: str, size: int) -> dict:
        running, key, bridge = self._esp32_hello(port)
        res = {"port": port, "device": "esp32", "chip": chip, "mac": mac, "flash_size": size, "running": running, "key_fp": key,
               "bridge": bridge,                         # where it reports and its saved command number (0.4.4+)
               "label": f"{chip} board ({flash_label(size)} flash), " + (f"FeT target {running} (" + (f"key {key}" if key else "no key yet") + ")"
                                                                          if running else "not FeT target firmware (first install)"),
               "can_key": running is not None, "configurable": running is not None}
        best = self.esp32_images.best() if self.esp32_images is not None else None
        if chip != "ESP32-S3" or size != ESP32_FULL:
            res.update(offer=None, why_not="FeT target firmware is built for the ESP32-S3 board 6.2 with 8 MB flash")
        elif best is None:
            res.update(offer=None, why_not="no ESP32 firmware on this Pi yet: Check GitHub for ESP32 firmware, or upload one")
        else:
            res.update(offer={"sha256": best["sha256"], "version": best["version"], "size": best["size"]}, why_not="",
                       first_install=running is None,
                       same=running is not None and version_tuple(running) == version_tuple(best["version"]))
        with self.lock:
            self.probes[port] = res
        return res

    def _esp32_hello(self, port: str) -> tuple:
        """(FeT target version, key fingerprint, its WiFi side's server and command number) if the board runs FeT target
        firmware: restarted, it says hello within a second; asked "FT1 I", it answers; from 0.4.4 asked "FT1 B", it says
        where it reports. (None, None, None) otherwise (upstream freETarget, or nothing)."""
        try:
            link = self.opener(port)
        except OSError:
            return None, None, None
        try:
            link.restart_esp()
            start = time.monotonic()
            asked = False
            while time.monotonic() - start < self.mega_wait:
                got = link.readline(0.2)
                info = ft_info(got) if got else None
                if info:
                    return info + (self._esp32_bridge(link) if (version_tuple(info[0]) or (0, 0, 0)) >= ESP32_BRIDGE_FROM else None,)
                if not asked and time.monotonic() - start > self.mega_wait / 2:
                    link.write(b"FT1 I\n")
                    asked = True
            return None, None, None
        except OSError:
            return None, None, None
        finally:
            link.close()

    def _esp32_bridge(self, link, forget: bool = False):
        link.write(b"FT1 B forget\n" if forget else b"FT1 B\n")
        start = time.monotonic()
        while time.monotonic() - start < self.mega_wait:
            got = link.readline(0.2)
            b = ft_bridge(got) if got else None
            if b:
                return b
        return None

    def start_esp32_forget(self, port: str, by: str) -> dict:
        """The board's WiFi side forgets its saved command number (user 2026-11-22: a board that reported to another
        server skipped this Pi's commands as "already done"): 0, then it restarts. FeT target ESP32 0.4.4+."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "esp32" or not probe.get("running"):
            raise FlashError("identify the board first: it must run FeT target firmware")
        if (version_tuple(probe["running"]) or (0, 0, 0)) < ESP32_BRIDGE_FROM:
            raise FlashError("this needs FeT target ESP32 0.4.4 or newer on the board: install it first")

        def work(job):
            link = self.opener(port)
            try:
                b = self._esp32_bridge(link, forget=True)
            finally:
                link.close()
            if not b or not b["forgot"]:
                raise FlashError("the board did not answer: identify it again and retry")
            with self.lock:
                probe["bridge"] = b
            return "its WiFi side's command number is 0 now; the board restarts (reports to " + (b["url"] or "no server yet") + ")"
        return self._mega_job(port, "Forget the command number", by, work)

    def _same_esp32(self, port: str, probe: dict) -> None:
        self._step("checking it is the same board")
        out = self._esp(port, ["--chip", "auto", "flash_id"], 60, baud=ESP32_BAUD)
        if (MAC_RE.search(out) or [None, ""])[1].lower() != probe["mac"]:
            raise FlashError("a different board is plugged in now: identify it again")

    def start_esp32_flash(self, port: str, sha: str, by: str, settings: Optional[dict] = None, backup: bool = True) -> dict:
        """FeT target firmware on the ESP32 board identified on port. First install: the whole 8 MB is saved (unless
        backup is False: the match director's choice, e.g. a batch of identical boards whose original is saved once),
        then the full image is written and verified, then a key (and the WiFi settings, if given) go in over USB.
        Reinstall: only the app (and which slot boots), so the board keeps its key, settings and queued shots."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "esp32" or not probe.get("offer") or probe["offer"]["sha256"] != sha:
            raise FlashError("identify the device again first")
        img = self.esp32_images.get(sha) if self.esp32_images is not None else None
        if img is None:
            raise FlashError("that firmware is not on this Pi")
        full, app = self.esp32_images.full_path(sha), self.esp32_images.app_path(sha)
        line = settings_line(self._settings(settings)) if settings else None
        first = probe["first_install"]
        if first and backup and self.backups is None:
            raise FlashError("no data folder for the backup of the original firmware")

        def work(job):
            self._same_esp32(port, probe)
            if first:
                if backup:
                    self.backups.mkdir(parents=True, exist_ok=True)
                    name = f"{probe['mac'].replace(':', '')}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self.now()))}.bin"
                    self._step("saving the original firmware (8 MB: about 7 minutes)")
                    self._esp(port, ["read_flash", "0", hex(ESP32_FULL), str(self.backups / name)], 1500, progress=True, baud=ESP32_BAUD)
                    with self.lock:
                        job["backup"] = name
                self._step("writing")
                self._esp(port, NO_RESET + ["write_flash", "--flash_mode", "keep", "--flash_size", "keep", "0x0", str(full)], 900,
                          progress=True, baud=ESP32_BAUD)
                self._step("verifying")
                self._esp(port, ["verify_flash", "0x0", str(full)], 900, baud=ESP32_BAUD)
            else:
                self._step("writing (the board keeps its key, settings and queued shots)")
                self._esp(port, ["erase_region", hex(ESP32_OTADATA[0]), hex(ESP32_OTADATA[1])], 120, baud=ESP32_BAUD)
                self._esp(port, NO_RESET + ["write_flash", "--flash_mode", "keep", "--flash_size", "keep", hex(ESP32_APP), str(app)], 900,
                          progress=True, baud=ESP32_BAUD)
                self._step("verifying")
                self._esp(port, ["verify_flash", hex(ESP32_APP), str(app)], 900, baud=ESP32_BAUD)
            with self.lock:
                probe.update(running=img["version"], first_install=False, same=True, can_key=True, configurable=True,
                             label=f"{probe['chip']} board ({flash_label(probe['flash_size'])} flash), FeT target {img['version']}")
            fp = probe.get("key_fp") if not first and probe.get("key_fp") else self._mega_key(port, f"installed ESP32 {img['version']} by {by}",
                                                                                              restart=True)
            msg = f"FeT target {img['version']} installed and verified, key {fp}" + (
                "; its original firmware was NOT saved (skipped)" if first and not backup else "")
            if line:
                self._step("sending the WiFi settings")
                msg += f"; configured as {self._configure(port, line, self.hello_wait)}"
            return msg + ": put the board back into the target"
        return self._mega_job(port, f"FeT target ESP32 {img['version']}", by, work)

    # ------------------------------------------------------------------------------------- a CYD shot monitor
    def _display_found(self, port: str, chip: str, mac: str, size: int) -> dict:
        """A classic ESP32: a CYD if it has 4 MB. What it runs: asked over USB (MicroPython's raw REPL), then restarted."""
        info = self._display_probe(port)
        running = info["version"] if info else None
        res = {"port": port, "device": "display", "chip": chip, "mac": mac, "flash_size": size, "hw_id": "cyd-" + mac.replace(":", "")[-6:],
               "running": running, "micropython": info is not None, "configured": bool(info and info["configured"]),
               "label": f"CYD shot monitor ({chip}, {flash_label(size)} flash), " + (
                   f"FeT Display {running}" if running else "FeT Display 0.2.0 or older" if info else "not FeT Display (first install)"),
               "configurable": info is not None}
        best = self.display_images.best() if self.display_images is not None else None
        if size != CYD_FLASH:
            res.update(offer=None, why_not="FeT Display is built for the CYD (ESP32-2432S028R) with 4 MB flash")
        elif best is None:
            res.update(offer=None, why_not="no FeT Display image on this Pi yet: Firmware → Check GitHub for FeT Display, or upload one")
        else:
            res.update(offer={"sha256": best["sha256"], "version": best["version"], "size": best["size"]}, why_not="",
                       first_install=info is None,
                       same=running is not None and version_tuple(running) == version_tuple(best["version"]))
        with self.lock:
            self.probes[port] = res
        return res

    def _display_probe(self, port: str) -> Optional[dict]:
        try:
            link = self.opener(port)
        except OSError:
            return None
        try:
            info = mpraw.probe(link, self.display_wait)
            if info is not None:
                mpraw.reset(link)                       # it was stopped to be asked: running again
            return info
        except OSError:
            return None
        finally:
            link.close()

    @staticmethod
    def _display_config(raw: dict) -> dict:
        """The range WiFi and this Pi, as the display's own setup page checks them (firmware/display/lib/config.py)."""
        if not isinstance(raw, dict):
            raise FlashError("no settings")
        ssid, pw, host = str(raw.get("ssid") or "").strip(), raw.get("pass") or "", str(raw.get("host") or "").strip()
        if not 1 <= len(ssid.encode()) <= 32:
            raise FlashError("the WiFi name is missing (1 to 32 characters)")
        if not isinstance(pw, str) or (pw and not 8 <= len(pw) <= 63):
            raise FlashError("the WiFi password: 8 to 63 characters (empty for a network without one)")
        if not IPV4_RE.match(host):
            raise FlashError("this Pi's address: its IP address (a display cannot use names ending in .local)")
        try:
            port = int(raw.get("port"))
        except (TypeError, ValueError):
            raise FlashError("the server port must be a number")
        return {"ssid": ssid, "password": pw, "server": f"{host}:{port}"}

    def _display_settings(self, port: str, probe: dict, settings: dict, device_id: str, by: str) -> str:
        """Registered as device_id's lane display, then its settings over USB. Returns what to say."""
        if self.program_display is None:
            raise FlashError("this server cannot register lane displays")
        cfg = self._display_config(settings)
        try:
            disp, token = self.program_display(probe["hw_id"], device_id, None)
        except ValueError as exc:                        # lanedisplays.DisplayError: no such target, ...
            raise FlashError(str(exc))
        cfg["token"] = token
        self._step(f"sending the settings ({cfg['ssid']}, this Pi at {cfg['server']})")
        try:
            link = self.opener(port)
        except OSError as exc:
            raise FlashError(f"cannot open {port}: {exc}")
        try:
            mpraw.write_settings(link, cfg)
        except OSError as exc:
            raise FlashError(f"{exc} (the display stays registered: Configure sends the settings again)")
        finally:
            link.close()
        with self.lock:
            probe["configured"] = True
        return f"it shows {disp.get('target_name') or device_id} (Lane displays: {disp.get('name')})"

    def _same_display(self, port: str, probe: dict) -> None:
        self._step("checking it is the same display")
        out = self._esp(port, ["--chip", "auto", "flash_id"], 60)
        if (MAC_RE.search(out) or [None, ""])[1].lower() != probe["mac"]:
            raise FlashError("a different board is plugged in now: identify it again")

    def start_display_flash(self, port: str, sha: str, by: str, settings: Optional[dict] = None, device_id: Optional[str] = None,
                            erase: Optional[bool] = None) -> dict:
        """FeT Display on the CYD identified on port. erase (default: a first install): the whole chip first (its
        settings, calibration and a kit's shots go); else only the image, and the display keeps them. Then, with the
        settings (range WiFi) and a target, it becomes that target's lane display."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "display" or not probe.get("offer") or probe["offer"]["sha256"] != sha:
            raise FlashError("identify the device again first")
        path = self.display_images.path(sha) if self.display_images is not None else None
        if path is None:
            raise FlashError("that firmware is not on this Pi")
        img = self.display_images.get(sha)
        if settings is not None:
            self._display_config(settings)                # checked before anything is written
            if not device_id:
                raise FlashError("choose the target the display shows")
        wipe = probe["first_install"] if erase is None else bool(erase)
        # 0.3.0 moved the file system (two app slots): across that line the chip must be erased, or what is left of the
        # old one stops the new one from starting
        two_slots = lambda v: (version_tuple(v or "") or (0, 0, 0)) >= (0, 3, 0)
        if not probe["first_install"] and two_slots(probe.get("running")) != two_slots(img["version"]):
            wipe = True

        def work(job):
            self._same_display(port, probe)
            if wipe:
                self._step("erasing the whole chip")
                self._esp(port, ["erase_flash"], 180)
            self._step("writing" if wipe else "writing (the display keeps its settings and calibration)")
            self._esp(port, NO_RESET + ["write_flash", "--flash_mode", "keep", "--flash_size", "keep", hex(DISPLAY_ADDRESS), str(path)], 600,
                      progress=True)
            self._step("verifying")
            self._esp(port, ["verify_flash", hex(DISPLAY_ADDRESS), str(path)], 300)
            with self.lock:
                probe.update(running=img["version"], micropython=True, first_install=False, same=True, configurable=True,
                             label=f"CYD shot monitor ({probe['chip']}, {flash_label(probe['flash_size'])} flash), FeT Display {img['version']}")
            msg = f"FeT Display {img['version']} installed and verified" + ("" if wipe else ", its settings kept")
            if settings is not None:
                msg += "; " + self._display_settings(port, probe, settings, device_id, by)
                if wipe:
                    msg += ". It asks to be calibrated first: tap the crosses"
            return msg
        return self._mega_job(port, f"FeT Display {img['version']}", by, work)

    def start_display_configure(self, port: str, settings: dict, device_id: str, by: str) -> dict:
        """The range WiFi and a target for a display that runs FeT Display already."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "display" or not probe.get("configurable"):
            raise FlashError("identify the display first: it must run FeT Display")
        self._display_config(settings)
        if not device_id:
            raise FlashError("choose the target the display shows")
        return self._mega_job(port, "Display settings", by, lambda job: self._display_settings(port, probe, settings, device_id, by))

    def start_esp32_key(self, port: str, by: str) -> dict:
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "esp32" or not probe.get("running"):
            raise FlashError("identify the board first: it must run FeT target firmware")
        return self._mega_job(port, "New key", by, lambda job: "new key " + self._mega_key(port, f"new key by {by}", restart=True) + " set")

    def start_esp32_restore(self, port: str, name: str, by: str) -> dict:
        """Write a saved original 8 MB image back (only onto the board it came from)."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "esp32":
            raise FlashError("identify the board first")
        path = self.backup_path(name)
        if path is None or not name.startswith(probe["mac"].replace(":", "")) or path.stat().st_size != ESP32_FULL:
            raise FlashError("no saved 8 MB image of this board with that name")

        def work(job):
            self._same_esp32(port, probe)
            self._step("writing the saved firmware back")
            self._esp(port, NO_RESET + ["write_flash", "--flash_mode", "keep", "--flash_size", "keep", "0x0", str(path)], 1500,
                      progress=True, baud=ESP32_BAUD)
            self._step("verifying")
            self._esp(port, ["verify_flash", "0x0", str(path)], 900, baud=ESP32_BAUD)
            with self.lock:
                probe.update(running=None, first_install=True, same=False, key_fp=None, can_key=False, configurable=False,
                             label=f"{probe['chip']} board, restored")
            return f"the saved firmware ({name}) is back on the board"
        return self._mega_job(port, "Restore " + name, by, work)

    def _mega_found(self, port: str) -> dict:
        info = self._mega_version(port)
        ft, up = info.get("fet_target"), info.get("freetarget")
        serial = next((p["serial"] for p in list_ports(self.sys_tty) if p["port"] == port), "")
        if ft:
            what = f"FeT target {ft} (" + (f"key {info['key_fp']}" if info.get("key_fp") else "no key yet") + ")"
        else:
            what = f"freETarget {up}" if up else "no freETarget start-up message (other firmware?)"
        res = {"port": port, "device": "mega", "freetarget": up, "fet_target": ft, "key_fp": info.get("key_fp"),
               "serial": serial, "label": "Arduino Mega 2560, " + what, "can_key": bool(ft) and self.register_key is not None}
        best = self.target_images.best() if self.target_images is not None else None
        if best is None:
            res.update(offer=None, why_not="no FeT target firmware for the Mega on this Pi yet: upload its .hex in Range Control")
        else:
            res.update(offer={"sha256": best["sha256"], "version": best["version"], "size": best["size"]}, why_not="",
                       first_install=not ft, same=bool(ft) and version_tuple(ft) == version_tuple(best["version"]))
        with self.lock:
            self.probes[port] = res
        return res

    def _mega_version(self, port: str) -> dict:
        """Opening the port restarts a Mega (DTR). freETarget prints its version as it starts, the FeT target firmware
        its hello line. If nothing comes, ask both ways (each firmware ignores the other's question)."""
        try:
            link = self.opener(port)
        except OSError:
            return {}
        try:
            deadline, asked = time.monotonic() + self.mega_wait, False
            while time.monotonic() < deadline:
                if not asked and time.monotonic() > deadline - self.mega_wait / 3:   # after its boot loader is done
                    link.write(b'{"VERSION":0}\n')
                    link.write(b"FT1 I\n")
                    asked = True
                line = link.readline(0.2)
                if line is None:
                    continue
                h = ft_info(line)
                if h:
                    return {"fet_target": h[0], "key_fp": h[1]}
                m = FET_BANNER_RE.search(line) or (FET_VERSION_RE.search(line) if asked else None)
                if m:
                    return {"freetarget": next(g for g in m.groups() if g).strip()[:60]}
        except OSError:
            return {}
        finally:
            link.close()
        return {}

    # ------------------------------------------------------------------------------------- the Mega
    def _avrdude(self, port: str, args: List[str], timeout: float) -> str:
        code, out = self.run(["avrdude", "-p", "m2560", "-c", "wiring", "-P", port, "-b", "115200"] + args, timeout, None)
        if code != 0:
            last = ((out.strip().splitlines() or ["failed"])[-1])[:200]
            raise FlashError(last if last.startswith("avrdude") else "avrdude: " + last)
        return out

    def _mega_job(self, port: str, what: str, by: str, work_fn) -> dict:
        with self.lock:
            self._not_busy()
            job = {"id": int(self.now() * 1000), "port": port, "state": "running", "step": "starting", "percent": 0, "log": [],
                   "kind": "mega", "what": what, "by": by}
            self.job = job

        def work():
            try:
                msg = work_fn(job)
            except FlashError as exc:
                with self.lock:
                    job.update(state="failed", message=str(exc))
                return
            with self.lock:
                job.update(state="done", step="done", percent=100, message=msg)
        self._go(work)
        return job

    def _same_mega(self, port: str, probe: dict) -> None:
        self._step("checking it is the same board")
        try:
            out = self._avrdude(port, ["-n"], 60)
        except FlashError:
            out = ""
        m = SIG_RE.search(out)
        if not m or m.group(1).lower() != M2560:
            raise FlashError("the Arduino Mega does not answer now: plug it in again and identify it")
        serial = next((p["serial"] for p in list_ports(self.sys_tty) if p["port"] == port), None)
        if serial != probe.get("serial"):
            raise FlashError("a different board is plugged in now: identify it again")

    def start_mega_flash(self, port: str, sha: str, by: str) -> dict:
        """Install FeT target firmware on the Mega identified on port: first install saves its program and EEPROM
        (freETarget keeps its calibration there), then avrdude writes and verifies, then a new key goes in over USB."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "mega" or not probe.get("offer") or probe["offer"]["sha256"] != sha:
            raise FlashError("identify the device again first")
        img = self.target_images.get(sha) if self.target_images is not None else None
        path = self.target_images.path(sha) if img else None
        if path is None:
            raise FlashError("that firmware is not on this Pi")
        if probe["first_install"] and self.backups is None:
            raise FlashError("no data folder for the backup of the original program")

        def work(job):
            self._same_mega(port, probe)
            if probe["first_install"]:
                self.backups.mkdir(parents=True, exist_ok=True)
                tag = re.sub(r"[^0-9A-Za-z]", "", probe.get("serial") or "")[:20] or "x"
                name = f"mega-{tag}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self.now()))}"
                self._step("saving the original program and settings (EEPROM)")
                self._avrdude(port, ["-U", f"flash:r:{self.backups / (name + '.hex')}:i",
                                     "-U", f"eeprom:r:{self.backups / (name + '.eep')}:i"], 900)
                with self.lock:
                    job["backup"] = name
            self._step("writing and verifying")
            self._avrdude(port, ["-D", "-U", f"flash:w:{path}:i"], 600)
            with self.lock:                          # what it runs now: the key step and the page know
                probe.update(fet_target=img["version"], first_install=False, same=True, key_fp=None,
                             label=f"Arduino Mega 2560, FeT target {img['version']}")
            fp = self._mega_key(port, f"installed {img['version']} by {by}")
            return f"FeT target {img['version']} installed and verified, key {fp}: put the Mega back into the target"
        return self._mega_job(port, f"FeT target {img['version']}", by, work)

    def start_mega_key(self, port: str, by: str) -> dict:
        """A new key for a Mega that runs FeT target firmware (lost key, or a board from elsewhere)."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "mega" or not probe.get("fet_target"):
            raise FlashError("identify the board first: it must run FeT target firmware")
        return self._mega_job(port, "New key", by, lambda job: "new key " + self._mega_key(port, f"new key by {by}") + " set")

    def _mega_key(self, port: str, note: str, restart: bool = False) -> str:
        """Make a key, give it to the server, then to the board over USB (the only way a key gets in). restart: the
        ESP32 board does not restart when the port opens (the Mega does): the station restarts it."""
        if self.register_key is None:
            raise FlashError("this flash station cannot store keys (no server)")
        self._step("setting the target's key")
        key = secrets.token_bytes(32)
        fp = self.register_key(key, note)
        line = b"FT1 K %s %08x\n" % (key.hex().encode(), binascii.crc32(key))
        deadline = time.monotonic() + self.hello_wait
        while time.monotonic() < deadline:
            try:
                link = self.opener(port)
            except OSError:
                time.sleep(self.hello_every / 3)
                continue
            try:
                if restart:
                    link.restart_esp()
                end = time.monotonic() + self.mega_wait                    # it restarts when the port opens
                while time.monotonic() < end:
                    got = link.readline(0.2)
                    if got is None or not ft_info(got):
                        continue
                    link.write(line)
                    end2 = time.monotonic() + self.reply_wait
                    while time.monotonic() < end2:
                        r = link.readline(0.2)
                        if r is None:
                            continue
                        if r.startswith("FT1 K ok fp="):
                            if r[len("FT1 K ok fp="):].strip() != fp:
                                raise FlashError("the board reports a different key: try again")
                            return fp
                        if r.startswith("FT1 K err "):
                            raise FlashError("the board refused the key: " + r[len("FT1 K err "):].strip())
                    raise FlashError("the board did not confirm the key: try again")
            except OSError:
                pass
            finally:
                link.close()
        raise FlashError("the board did not start FeT target firmware: plug it in again and try again")

    def start_mega_restore(self, port: str, name: str, by: str) -> dict:
        """Put a saved original program and EEPROM back."""
        with self.lock:
            probe = self.probes.get(port)
        if not probe or probe.get("device") != "mega":
            raise FlashError("identify the board first")
        hexp, eep = self.backup_path(name + ".hex"), self.backup_path(name + ".eep")
        if hexp is None or eep is None:
            raise FlashError("no such saved program")

        def work(job):
            self._same_mega(port, probe)
            self._step("writing the saved program and settings back")
            self._avrdude(port, ["-D", "-U", f"flash:w:{hexp}:i", "-U", f"eeprom:w:{eep}:i"], 900)
            with self.lock:
                probe.update(fet_target=None, first_install=True, same=False, key_fp=None, label="Arduino Mega 2560, restored")
            return f"the saved program and settings ({name}) are back on the board"
        return self._mega_job(port, "Restore " + name, by, work)

    def _fet_version(self, port: str) -> Optional[str]:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "app.bin"
            self._esp(port, ["read_flash", "0", hex(APP_READ), str(f)], 300)
            found = sorted(set(m.group(1).decode() for m in ID_RE.finditer(f.read_bytes())))
        return found[-1] if found else None

    # ------------------------------------------------------------------------------------- flash
    def start_flash(self, port: str, sha: str, by: str, settings: Optional[dict] = None) -> dict:
        """Install image sha on the device identified on port (must still be the same device), then configure it if
        settings are given (and the image can take them)."""
        with self.lock:
            self._not_busy()
            probe = self.probes.get(port)
        if not probe or not probe.get("offer") or probe["offer"]["sha256"] != sha:
            raise FlashError("identify the device again first")
        img = self.images.get(sha)
        path = self.images.path(sha)
        if not img or path is None or img["flash_size"] != probe["flash_size"]:
            raise FlashError("that image is not for this device's flash size")
        if settings is not None and (version_tuple(img["version"]) or (0, 0, 0)) < PROVISION_FROM:
            raise FlashError(f"FeT Bridge {img['version']} cannot take settings over USB (0.3.0 and newer can): set it up on its own WiFi")
        line = settings_line(self._settings(settings)) if settings is not None else None
        job = {"id": int(self.now() * 1000), "port": port, "state": "running", "step": "starting", "percent": 0, "log": [],
               "kind": "flash", "what": f"FeT Bridge {img['version']}", "version": img["version"], "by": by,
               "first_install": probe["first_install"], "configure": line is not None}
        with self.lock:
            self.job = job

        def work():
            try:
                self._flash(port, probe, path)
            except FlashError as exc:
                with self.lock:
                    job.update(state="failed", message=str(exc))
                return
            with self.lock:                      # what it runs now; a later Configure needs no new identification
                probe.update(running=img["version"], first_install=False, same=True,
                             label=f"ESP-01 / ESP-01S ({flash_label(probe['flash_size'])} flash), FeT Bridge {img['version']}",
                             configurable=(version_tuple(img["version"]) or (0, 0, 0)) >= PROVISION_FROM)
            done = f"FeT Bridge {img['version']} installed and verified"
            if line is None:
                with self.lock:
                    job.update(state="done", step="done", percent=100, message=done + ": unplug it")
                return
            try:
                dev = self._configure(port, line, self.reply_wait * 2)
            except FlashError as exc:
                with self.lock:
                    job.update(state="done", step="done", percent=100, configured=False,
                               message=f"{done}, not configured yet: {exc}")
                return
            with self.lock:
                job.update(state="done", step="done", percent=100, configured=True, device_id=dev,
                           message=f"{done} and configured ({dev}): it joins the WiFi now; unplug it")
        self._go(work)
        return job

    def start_configure(self, port: str, settings: dict, by: str) -> dict:
        """Send settings to a FeT Bridge (0.3.0+) on port. Waits up to hello_wait seconds for it to start: on a PROG/UART
        switch programmer the person sets UART and plugs it in again meanwhile."""
        if not re.fullmatch(r"/dev/tty(USB|ACM)\d{1,3}", port or ""):        # it may be unplugged right now (PROG/UART switch)
            raise FlashError("not a USB serial port")
        line = settings_line(self._settings(settings))
        with self.lock:
            self._not_busy()
            job = {"id": int(self.now() * 1000), "port": port, "state": "running", "step": "waiting for FeT Bridge to start",
                   "percent": 0, "log": [], "kind": "configure", "what": "Settings", "by": by}
            self.job = job

        def work():
            try:
                dev = self._configure(port, line, self.hello_wait)
            except FlashError as exc:
                with self.lock:
                    job.update(state="failed", message=str(exc))
                return
            with self.lock:
                job.update(state="done", step="done", percent=100, configured=True, device_id=dev,
                           message=f"Configured ({dev}): it joins the WiFi now; unplug it")
        self._go(work)
        return job

    def _not_busy(self) -> None:                 # with self.lock held
        if self.job and self.job["state"] == "running":
            raise FlashError("busy with another device: wait for it to finish")

    def _go(self, work: Callable[[], None]) -> None:
        if self.background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    @staticmethod
    def _settings(raw: dict) -> dict:
        """Only the keys the bridge knows, port as a number, empty optional ones left out. The bridge checks the values
        itself (the same checks as its setup page) and says what is wrong."""
        if not isinstance(raw, dict):
            raise FlashError("no settings")
        out = {}
        for k in SETTING_KEYS:
            v = raw.get(k)
            if v is None or (v == "" and k in ("ip", "gw", "mask")):
                continue
            if k == "port":
                try:
                    out[k] = int(v)
                except (TypeError, ValueError):
                    raise FlashError("the server port must be a number")
            elif not isinstance(v, str):
                raise FlashError(f"{k} must be text")
            else:
                out[k] = v.strip() if k not in ("pass",) else v
        for k in ("ssid", "host", "port", "token", "name"):
            if k not in out or out[k] == "":
                raise FlashError({"ssid": "the WiFi name is missing", "host": "the server address is missing",
                                  "port": "the server port is missing", "token": "the server token is missing",
                                  "name": "the target name is missing"}[k])
        return out

    def _configure(self, port: str, line: bytes, wait: float) -> str:
        """HELLO until FeT Bridge answers (re-opening the port when it comes back after a replug), then the settings line
        until OK. Returns the device id."""
        deadline = time.monotonic() + wait
        link, old, restarted = None, None, False
        try:
            while True:
                if time.monotonic() >= deadline:
                    if old:
                        raise FlashError(f"this FeT Bridge ({old}) is too old to take settings over USB: install the newest first")
                    raise FlashError("FeT Bridge did not answer. With a PROG/UART switch: " + PROG_SWITCH +
                                     ", then press Configure again. With an auto-reset programmer: press Configure again")
                if link is None:
                    try:
                        link = self.opener(port)
                    except OSError:
                        time.sleep(self.hello_every / 3)           # unplugged right now: wait for it to come back
                        continue
                    if not restarted:                              # auto-reset programmers: start the program now
                        restarted = True
                        link.restart_esp()
                try:
                    link.write(b"FETCFG HELLO\n")
                    end = time.monotonic() + self.hello_every
                    while time.monotonic() < end:
                        got = link.readline(max(0.0, end - time.monotonic()))
                        if got is None:
                            continue
                        m = BRIDGE_RE.search(got)
                        if m:
                            old = m.group(1)
                        h = HELLO_RE.search(got)
                        if h:
                            return self._send_settings(link, line, h.group(1), h.group(2))
                except OSError:
                    link.close()
                    link = None
        finally:
            if link is not None:
                link.close()

    def _send_settings(self, link, line: bytes, dev: str, fw: str) -> str:
        self._set_step(f"sending the settings to {dev} (FeT Bridge {fw})")
        for _ in range(3):                                 # a damaged line is refused (checksum): send it again
            link.write(line)
            end = time.monotonic() + self.reply_wait
            while time.monotonic() < end:
                got = link.readline(max(0.0, end - time.monotonic()))
                if got is None:
                    continue
                if OK_RE.search(got):
                    return dev
                e = ERROR_RE.search(got)
                if e and "checksum" in e.group(1):
                    break
                if e:
                    raise FlashError("FeT Bridge refused the settings: " + e.group(1).strip())
            else:
                raise FlashError("FeT Bridge did not confirm the settings: press Configure again")
        raise FlashError("the settings arrived damaged three times: check the USB cable and press Configure again")

    def _set_step(self, step: str) -> None:
        with self.lock:
            if self.job is not None:
                self.job.update(step=step)

    def _step(self, step: str) -> None:
        with self.lock:
            self.job.update(step=step, percent=0)

    def _flash(self, port: str, probe: dict, path: Path) -> None:
        self._step("checking it is the same device")
        out = self._esp(port, ["--chip", "auto", "flash_id"], 60)
        mac = (MAC_RE.search(out) or [None, ""])[1].lower()
        if mac != probe["mac"]:
            raise FlashError("a different device is plugged in now: identify it again")
        if probe["first_install"]:
            if self.backups is None:
                raise FlashError("no data folder for the backup of the original firmware")
            self.backups.mkdir(parents=True, exist_ok=True)
            name = f"{mac.replace(':', '')}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(self.now()))}.bin"
            self._step("saving the original firmware")
            self._esp(port, ["read_flash", "0", hex(probe["flash_size"]), str(self.backups / name)], 900, progress=True)
            with self.lock:
                self.job["backup"] = name
            self._step("erasing the whole chip (first install)")
            self._esp(port, ["erase_flash"], 180)
        self._step("writing")
        self._esp(port, ["write_flash", "--flash_mode", "keep", "--flash_size", "keep", "0x0", str(path)], 600, progress=True)
        self._step("verifying")
        self._esp(port, ["verify_flash", "0x0", str(path)], 300)

    # ------------------------------------------------------------------------------------- the page
    def view(self) -> dict:
        with self.lock:
            job = dict(self.job) if self.job else None
            probes = dict(self.probes)
        ports = list_ports(self.sys_tty)
        here = {p["port"] for p in ports}
        backups = []
        if self.backups is not None and self.backups.is_dir():
            backups = sorted(({"name": p.name, "size": p.stat().st_size} for p in self.backups.iterdir() if BACKUP_NAME_RE.fullmatch(p.name)),
                             key=lambda b: b["name"], reverse=True)
        return {"ports": ports, "probes": {k: v for k, v in probes.items() if k in here}, "job": job, "backups": backups}

    def backup_path(self, name: str) -> Optional[Path]:
        if self.backups is None or not BACKUP_NAME_RE.fullmatch(name or ""):
            return None
        p = self.backups / name
        return p if p.is_file() else None
