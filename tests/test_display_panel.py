"""FeT Display's screen colours (firmware/display/lib/panel.py): the panel's inversion chosen "auto", "on" or "off", and
the panel's ID bytes as reported (user 2026-11-29: "Some invert black and white along with other colors ... I need to
be able to invert them from range control or on deeptens. If we can detect this when identifying the CYD, that would be
ideal")."""
import importlib.util
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(        # by its file: lib/ on the path would hide the standard http
    "display_panel", str(Path(__file__).resolve().parent.parent / "firmware" / "display" / "lib" / "panel.py"))
panel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(panel)


class Colours(unittest.TestCase):
    def test_chosen(self):
        self.assertTrue(panel.wants_invert("on", None))
        self.assertFalse(panel.wants_invert("off", "858552/000000"))

    def test_auto_by_the_panel_seen_else_as_before(self):
        self.assertIs(panel.wants_invert("auto", None), True, "unknown: on, as 0.2.0-0.2.3 on every board")
        self.assertIs(panel.wants_invert(None, "000000/009341"), True)
        old = dict(panel.KNOWN)
        try:
            panel.KNOWN["858552/000000"] = False
            self.assertIs(panel.wants_invert("auto", "858552/000000"), False)
            self.assertIs(panel.wants_invert("on", "858552/000000"), True, "a choice beats the table")
        finally:
            panel.KNOWN.clear()
            panel.KNOWN.update(old)

    def test_id_text(self):
        self.assertEqual(panel.id_text(b"\x85\x85\x52", b"\x00\x93\x41"), "858552/009341")
        self.assertIsNone(panel.id_text(b"\x00\x00\x00", b"\x00\x00\x00"), "nothing answered")
        self.assertIsNone(panel.id_text(b"\xff\xff\xff", b"\xff\xff\xff"), "data out not wired")
        self.assertIsNone(panel.id_text(b"\x00", b""), "short")
        self.assertEqual(panel.id_text(b"\x00\x00\x00", b"\x00\x93\x41"), "000000/009341")


if __name__ == "__main__":
    unittest.main()
