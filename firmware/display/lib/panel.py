# The CYD's screen colours (user 2026-11-29: "It appears we have two different versions of the CYD monitor. Some invert
# black and white along with other colors. Since I don't know what people might buy, I need to be able to invert them
# from range control or on deeptens. If we can detect this when identifying the CYD, that would be ideal").
#
# The panel's inversion (0x21 on, 0x20 off) is one setting, "invert": "auto", "on" or "off", chosen in Range Control,
# on deepTENS or on the setup page, kept in /config.json and applied at once (the panel redraws itself). "auto": by the
# panel's ID bytes (read at start, shown in Range Control and on deepTENS) once a board of that kind has been seen, else
# on, as FeT Display 0.2.0-0.2.3 did on every board. No hardware here (tests/test_display_panel.py).

CHOICES = ("auto", "on", "off")
DEFAULT = True
KNOWN = {}                    # panel id -> inversion on (True) or off (False): filled in from boards seen


def wants_invert(choice, panel_id):
    if choice == "on":
        return True
    if choice == "off":
        return False
    return KNOWN.get(panel_id, DEFAULT)


def id_text(rddid, rdid4):
    """The ID bytes read (RDDID 0x04 and RDID4 0xD3, 3 bytes each after the dummy byte) as "858552/009341", or None
    when nothing answered (all 0x00 or all 0xFF: the panel's data out is not wired, or no panel)."""
    raw = bytes(rddid) + bytes(rdid4)
    if len(raw) != 6 or all(b == 0 for b in raw) or all(b == 0xFF for b in raw):
        return None
    return "".join("%02x" % b for b in rddid) + "/" + "".join("%02x" % b for b in rdid4)
