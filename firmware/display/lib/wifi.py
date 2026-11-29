# FeT Display's WiFi station: the radio kept awake and 802.11b/g, as on the FeT targets (firmware/target/esp32
# net_esp32.cpp), and the signal in words. No hardware here: `sta` is a network.WLAN, or a stand-in in the tests
# (tests/test_display_wifi.py).
#
# Why (user 2026-11-29, a range: every lane display showed "CAN'T REACH ... [Errno 116] ETIMEDOUT" at first, then
# came and went, while the targets and the Pi were fine): MicroPython leaves ESP-IDF's default power save on (modem
# sleep: the radio dozes between beacons), and a reply sent to a dozing radio can be lost: the targets turn it off for
# that reason. 802.11b/g: an 802.11n link on the author's ASUS let an ESP join but not get through (FET_WIFI_PHY_G).

PM_NONE = 0                  # WIFI_PS_NONE (MicroPython: WLAN.PM_NONE)
PROTOCOL_BG = 1 | 2          # WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G
WEAK_DBM = -70               # below: "weak" (as FeT Monitor says it of a target's signal)


def awake(sta):
    """The radio awake and 802.11b/g. Before each join (802.11b/g is agreed while joining) and again once joined. What
    was not set is printed (the console) and left: the display still works, only less well."""
    for key, value in (("pm", PM_NONE), ("protocol", PROTOCOL_BG)):
        try:
            sta.config(**{key: value})
        except (OSError, ValueError, TypeError) as exc:
            print("wifi: %s not set: %r" % (key, exc))


def rssi(sta):
    """The signal in dBm (a negative number), or None when not joined or not known."""
    try:
        if not sta.isconnected():
            return None
        r = sta.status("rssi")
    except (OSError, ValueError, TypeError):
        return None
    return r if isinstance(r, int) and -127 <= r < 0 else None


def channel(sta):
    try:
        c = sta.config("channel")
    except (OSError, ValueError, TypeError):
        return None
    return c if isinstance(c, int) and 0 < c < 15 else None


def signal_text(sta):
    """For the screen: "WiFi -63 dBm, channel 6", "WiFi -78 dBm weak, channel 6", or "" when not joined."""
    r = rssi(sta)
    if r is None:
        return ""
    c = channel(sta)
    return "WiFi %d dBm%s%s" % (r, " weak" if r < WEAK_DBM else "", ", channel %d" % c if c else "")
