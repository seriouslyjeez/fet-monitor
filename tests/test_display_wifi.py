"""FeT Display's WiFi station (firmware/display/lib/wifi.py) and its first contact with FeT Monitor (http.health).
User 2026-11-29: every lane display at a range showed "CAN'T REACH ... [Errno 116] ETIMEDOUT" at first, then came and
went, while the targets and the Pi were fine. The display left the ESP32's WiFi power save on (the targets turn it
off) and gave FeT Monitor one try of 5 s. Now: the radio awake, 802.11b/g, 3 tries of 8 s, and the signal shown."""
import socket
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "firmware" / "display" / "lib"))
import http as _stdlib_http  # noqa: E402,F401  (the standard library's, imported first: the display's own is loaded below)
import importlib.util  # noqa: E402

import wifi  # noqa: E402

_spec = importlib.util.spec_from_file_location("display_http", str(Path(wifi.__file__).with_name("http.py")))
dhttp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dhttp)


class Sta:
    """A stand-in for network.WLAN(STA_IF)."""
    def __init__(self, connected=True, rssi=-63, chan=6, refuse=()):
        self.connected, self._rssi, self.chan, self.refuse, self.set = connected, rssi, chan, refuse, {}

    def isconnected(self):
        return self.connected

    def status(self, what=None):
        assert what == "rssi"
        if isinstance(self._rssi, Exception):
            raise self._rssi
        return self._rssi

    def config(self, *args, **kw):
        if args:
            return self.chan
        for k, v in kw.items():
            if k in self.refuse:
                raise OSError("not supported")
            self.set[k] = v


class Awake(unittest.TestCase):
    def test_power_save_off_and_802_11bg(self):
        sta = Sta()
        wifi.awake(sta)
        self.assertEqual(sta.set, {"pm": 0, "protocol": 3}, "WIFI_PS_NONE; WIFI_PROTOCOL_11B | 11G")

    def test_one_refused_setting_does_not_stop_the_other(self):
        sta = Sta(refuse=("pm",))
        wifi.awake(sta)
        self.assertEqual(sta.set, {"protocol": 3})
        sta = Sta(refuse=("protocol",))
        wifi.awake(sta)
        self.assertEqual(sta.set, {"pm": 0})


class Signal(unittest.TestCase):
    def test_rssi(self):
        self.assertEqual(wifi.rssi(Sta(rssi=-63)), -63)
        self.assertIsNone(wifi.rssi(Sta(connected=False)), "not joined")
        for bad in (0, 5, -128, None, "x", OSError("no")):
            self.assertIsNone(wifi.rssi(Sta(rssi=bad)), bad)

    def test_text(self):
        self.assertEqual(wifi.signal_text(Sta(rssi=-63, chan=6)), "WiFi -63 dBm, channel 6")
        self.assertEqual(wifi.signal_text(Sta(rssi=-70, chan=11)), "WiFi -70 dBm, channel 11")
        self.assertEqual(wifi.signal_text(Sta(rssi=-71, chan=1)), "WiFi -71 dBm weak, channel 1", "below -70: weak")
        self.assertEqual(wifi.signal_text(Sta(rssi=-80, chan=None)), "WiFi -80 dBm weak")
        self.assertEqual(wifi.signal_text(Sta(connected=False)), "")
        self.assertLessEqual(len(wifi.signal_text(Sta(rssi=-100, chan=13))), 38, "one line at scale 1 (320 px)")


class Health(unittest.TestCase):
    def serve(self, fail_first):
        """A FeT Monitor whose first `fail_first` connections get no answer (they wait past the timeout)."""
        seen = {"n": 0}

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                seen["n"] += 1
                if seen["n"] <= fail_first:
                    threading.Event().wait(1.0)            # no answer within the 0.3 s timeout
                    return
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1], seen

    def test_a_lost_first_try_is_tried_again(self):
        port, seen = self.serve(fail_first=2)
        pauses = []
        st, body = dhttp.health("127.0.0.1", port, tries=3, timeout=0.3, pause_ms=5, sleep_ms=pauses.append)
        self.assertEqual((st, body, seen["n"], pauses), (200, {"ok": True}, 3, [5, 5]))

    def test_the_last_error_when_none_answers(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()                                          # nothing listens: refused at once
        pauses = []
        with self.assertRaises(OSError):
            dhttp.health("127.0.0.1", port, tries=3, timeout=0.3, pause_ms=5, sleep_ms=pauses.append)
        self.assertEqual(pauses, [5, 5], "3 tries, a pause between them, none after the last")


if __name__ == "__main__":
    unittest.main()
