"""What FeT TV changes on the Pi: fetsetup's System (NetworkManager, raspi-config, timedatectl; no shell, every value
its own argument) and a little more: the picture size in cmdline.txt, the club WiFi password kept by NetworkManager
(a reopened setup can keep it), restart, and the settings file."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from fetsetup.system import System, split_terse

from . import settings as S

CMDLINE = "/boot/firmware/cmdline.txt"
DATA_DIR = "/var/lib/fet-tv"


def write_atomic(path: Path, text: str, mode: int = 0o644) -> None:
    """Written in full or not at all, and on the card before it returns (the TV may lose power any moment)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, text.encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


class TVSystem(System):
    def __init__(self, *a, data_dir: str = DATA_DIR, **kw):
        super().__init__(*a, **kw)
        self.data_dir = data_dir

    # ------------------------------------------------------------------------------------- the settings file
    def settings_path(self) -> Path:
        return self.path(self.data_dir) / "settings.json"

    def load_settings(self) -> Optional[dict]:
        try:
            return S.loaded(json.loads(self.settings_path().read_text()))
        except (OSError, ValueError):
            return None

    def save_settings(self, cfg: dict) -> None:
        write_atomic(self.settings_path(), json.dumps(S.public(cfg), indent=1) + "\n")

    # ------------------------------------------------------------------------------------- the picture
    def set_screen(self, screen: str) -> bool:
        """The picture size for the next start; True if it changed (the Pi has to restart for it)."""
        p = self.path(CMDLINE)
        try:
            old = p.read_text()
        except OSError:
            return False                          # not a Raspberry Pi OS card (tests, another system): nothing to set
        new = S.cmdline_with(old, screen)
        if new.split() == old.split():
            return False
        write_atomic(p, new)
        return True

    def saved_psk(self, name: str = "fet-wifi") -> Optional[str]:
        """The club WiFi password NetworkManager keeps (root only), so a reopened setup need not ask for it again."""
        out = self.run(["nmcli", "-s", "-t", "-f", "802-11-wireless-security.psk", "connection", "show", name], check=False)
        for line in out.splitlines():
            f = split_terse(line)
            if len(f) == 2 and f[0] == "802-11-wireless-security.psk" and f[1]:
                return f[1]
        return None

    def restart(self) -> None:
        self.run(["systemctl", "reboot"], check=False)
