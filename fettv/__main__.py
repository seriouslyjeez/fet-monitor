"""python3 -m fettv run     the TV (fet-tv.service, root): the setup when needed, then the Monitor's TV display.
python3 -m fettv kiosk   inside cage (fet-tv-kiosk.service, user fet-tv): waits for the kiosk page, then becomes
                         Chromium showing it full screen."""
from __future__ import annotations

import argparse
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import List, Optional

KIOSK_URL = "http://127.0.0.1:8090/"
CHROMIUMS = ("/usr/bin/chromium", "/usr/bin/chromium-browser")


def chromium_argv(binary: str, profile: str, url: str = KIOSK_URL) -> List[str]:
    """Full screen, no bars, no prompts, nothing kept on the card (the profile lives in /run), no updates."""
    return [binary, "--kiosk", url, "--ozone-platform=wayland", f"--user-data-dir={profile}", "--disk-cache-dir=/dev/null",
            "--no-first-run", "--noerrdialogs", "--disable-infobars", "--disable-session-crashed-bubble",
            "--disable-features=Translate,MediaRouter,OptimizationHints,PasswordManagerOnboarding",
            "--password-store=basic", "--check-for-update-interval=31536000", "--disable-pinch",
            "--overscroll-history-navigation=0", "--autoplay-policy=no-user-gesture-required", "--disable-sync",
            "--no-default-browser-check", "--hide-scrollbars"]


def find_chromium() -> Optional[str]:
    for p in CHROMIUMS:
        if os.access(p, os.X_OK):
            return p
    return shutil.which("chromium") or shutil.which("chromium-browser")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fettv")
    ap.add_argument("command", choices=["run", "kiosk"])
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "kiosk":
        from .web import wait_for_kiosk
        if not wait_for_kiosk(KIOSK_URL + "api/screen"):
            logging.error("the kiosk page does not answer (fet-tv.service): Chromium starts anyway")
        binary = find_chromium()
        if not binary:
            logging.error("Chromium is not installed")
            return 1
        profile = os.environ.get("FET_TV_PROFILE") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "fet-tv-chromium")
        os.makedirs(profile, mode=0o700, exist_ok=True)
        os.environ["HOME"] = profile               # the screen's user has no home: Chromium's other files go here too
        os.execv(binary, chromium_argv(binary, profile))
    from .system import TVSystem
    from .tv import QUICK_S, QuickStarts, TV
    from .web import SetupPort, kiosk_server
    system = TVSystem()
    try:
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text()
    except OSError:
        boot_id = ""
    quick = QuickStarts(Path(system.data_dir) / "quick-starts", boot_id)
    n = quick.bump()
    tv = TV(system)
    tv.portal = SetupPort(tv)
    kiosk_server(tv)
    threading.Timer(QUICK_S, quick.clear).start()   # still on after QUICK_S: not a quick start
    tv.run(n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
