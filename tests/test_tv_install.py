"""fettv/install.sh in a fake root folder (FETTV_ROOT): stand-ins for systemctl/useradd/usermod/getent/id/chown record
every call. The same script builds the image (--image, in pi-gen's chroot) and installs FeT TV on a running Pi; the
apt step and the checks of the real Pi (64-bit, cmdline.txt) are skipped in a fake root and verified on hardware only."""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "fettv/install.sh"
CMDLINE = "console=serial0,115200 console=tty1 root=PARTUUID=1-02 rootfstype=ext4 fsck.repair=yes rootwait\n"

STUB = """#!/bin/sh
echo "$(basename "$0") $*" >> "$FAKE_LOG"
case "$(basename "$0") $1" in
  "id fet-tv") [ -f "$FAKE_LOG.user" ] && exit 0; exit 1 ;;
  "useradd "*) touch "$FAKE_LOG.user" ;;
  "getent group") [ "$2" = render ] && exit 2; exit 0 ;;
  "systemctl enable") [ -n "$FAKE_ENABLE_FAILS" ] && exit 1 ;;
esac
exit 0
"""


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "root"
        (self.root / "boot/firmware").mkdir(parents=True)
        (self.root / "boot/firmware/cmdline.txt").write_text(CMDLINE)
        (self.root / "boot/firmware/config.txt").write_text("[all]\ndtoverlay=vc4-kms-v3d\n")
        self.bin = Path(tmp.name) / "bin"
        self.bin.mkdir()
        for name in ("systemctl", "useradd", "usermod", "getent", "id", "chown", "apt-get"):
            p = self.bin / name
            p.write_text(STUB)
            p.chmod(p.stat().st_mode | stat.S_IEXEC)
        self.log = Path(tmp.name) / "calls.log"

    def run_install(self, *args, **env):
        e = dict(os.environ, FETTV_ROOT=str(self.root), FAKE_LOG=str(self.log), PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}", **env)
        # umask 022, as on a Pi: the settings folder must still end up 0700
        return subprocess.run(["bash", "-c", 'umask 022; exec bash "$0" "$@"', str(SCRIPT), *args], capture_output=True, text=True, env=e, timeout=120)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_image(self):
        r = self.run_install("--image")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        opt = self.root / "opt/fet-tv"
        self.assertEqual(sorted(p.name for p in opt.iterdir()), ["LICENSE", "NOTICE", "fetserver", "fetsetup", "fettv"])
        self.assertTrue((opt / "fettv/web/kiosk.html").exists() and (opt / "fetserver/web/qrcode.js").exists())
        self.assertFalse(list(opt.rglob("__pycache__")), "no compiled leftovers from the build machine")
        self.assertEqual(stat.S_IMODE((self.root / "var/lib/fet-tv").stat().st_mode), 0o700)
        for u in ("fet-tv.service", "fet-tv-kiosk.service"):
            self.assertEqual((self.root / "etc/systemd/system" / u).read_text(), (ROOT / "deploy" / u).read_text())
        self.assertTrue((self.root / "etc/NetworkManager/conf.d/fet-wifi.conf").exists())
        self.assertIn('"PasswordManagerEnabled": false', (self.root / "etc/chromium/policies/managed/fet-tv.json").read_text())
        self.assertIn("Storage=volatile", (self.root / "etc/systemd/journald.conf.d/fet-tv.conf").read_text())
        self.assertEqual((self.root / "boot/firmware/cmdline.txt").read_text(),
                         CMDLINE.strip() + " video=HDMI-A-1:1920x1080@60D consoleblank=0\n", "root=PARTUUID and the rest kept, one line")
        self.assertIn("disable_splash=1", (self.root / "boot/firmware/config.txt").read_text())
        c = self.calls()
        self.assertIn("useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin fet-tv", c)
        self.assertIn("usermod -aG video fet-tv", c)
        self.assertNotIn("usermod -aG render fet-tv", c, "a group the system lacks is skipped")
        for want in ("systemctl enable fet-tv.service fet-tv-kiosk.service", "systemctl disable getty@tty1.service",
                     "systemctl disable ssh.service", "systemctl disable apt-daily.timer", "systemctl set-default multi-user.target"):
            self.assertIn(want, c)
        self.assertFalse([x for x in c if x.startswith("apt-get")], "the image's packages come from 00-packages")
        self.assertFalse([x for x in c if "start" in x.split()[1:2]], "nothing started in a chroot")

    def test_a_running_pi_keeps_ssh_and_a_rerun_keeps_the_picture(self):
        r = self.run_install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("systemctl disable ssh.service", self.calls(), "trying it out: SSH and the login stay")
        self.assertIn("sudo reboot", r.stdout)
        cmd = self.root / "boot/firmware/cmdline.txt"
        cmd.write_text(CMDLINE.strip() + " video=HDMI-A-1:1280x720@60D consoleblank=0\n")   # the setup chose 720p
        (self.root / "var/lib/fet-tv/settings.json").write_text("{}")
        self.log.unlink()
        r = self.run_install()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("1280x720", cmd.read_text(), "a re-run keeps the picture size chosen")
        self.assertTrue((self.root / "var/lib/fet-tv/settings.json").exists(), "and the settings")
        self.assertNotIn("useradd", " ".join(self.calls()), "the user exists already")

    def test_enabling_must_work(self):
        r = self.run_install("--image", FAKE_ENABLE_FAILS="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("failed", r.stderr)

    def test_a_folder_without_the_code(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(ROOT / "fettv", tmp / "fettv")
        r = subprocess.run(["bash", str(tmp / "fettv/install.sh"), "--image"], capture_output=True, text=True,
                           env=dict(os.environ, FETTV_ROOT=str(self.root), FAKE_LOG=str(self.log), PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("fetsetup is missing", r.stderr)
        self.assertFalse((self.root / "opt/fet-tv").exists(), "nothing installed")

    def test_uninstall(self):
        self.assertEqual(self.run_install("--image").returncode, 0)
        r = self.run_install("--uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        for gone in ("opt/fet-tv", "var/lib/fet-tv", "etc/systemd/system/fet-tv.service", "etc/chromium/policies/managed/fet-tv.json",
                     "etc/systemd/journald.conf.d/fet-tv.conf"):
            self.assertFalse((self.root / gone).exists(), gone)
        self.assertIn("systemctl enable getty@tty1.service", self.calls(), "the login prompt comes back")

    def test_options(self):
        r = self.run_install("--bogus")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Usage:", r.stderr)
        self.assertIn("--image", self.run_install("--help").stdout)


if __name__ == "__main__":
    unittest.main()
