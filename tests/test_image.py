"""The SD card image: the pi-gen stage, the GitHub Actions workflow and the image signing in tools/release.py. The
image build itself runs on GitHub (pi-gen needs Linux and Docker); these tests check what can be checked here."""
import hashlib
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
STAGE = ROOT / "image/stage-fet"
WORKFLOW = (ROOT / ".github/workflows/image.yml").read_text()


class Stage(unittest.TestCase):
    def test_scripts(self):
        for rel in ("prerun.sh", "00-fet/01-run.sh", "00-fet/02-run-chroot.sh"):
            p = STAGE / rel
            self.assertTrue(os.access(p, os.X_OK), f"{rel} must be executable (pi-gen skips it otherwise)")
            self.assertEqual(subprocess.run(["bash", "-n", str(p)]).returncode, 0, rel)
        chroot = (STAGE / "00-fet/02-run-chroot.sh").read_text()
        self.assertIn("./install.sh --image", chroot)
        self.assertIn("systemctl disable ssh", chroot)
        self.assertIn("usermod --lock --expiredate 1 --shell /usr/sbin/nologin fetimage", chroot, "the build user never logs in")
        self.assertIn("copy_previous", (STAGE / "prerun.sh").read_text())
        self.assertTrue((STAGE / "EXPORT_IMAGE").exists(), "the stage is exported as the image")
        pkgs = (STAGE / "00-fet/00-packages").read_text().split()
        for p in ("python3", "network-manager", "dnsmasq-base", "rfkill", "openssh-client"):
            self.assertIn(p, pkgs)


class TVStage(unittest.TestCase):
    """FeT TV's stage: its code and units only (no FeT Monitor server, data or passwords), nothing written while it runs."""
    TV = ROOT / "image/stage-tv"

    def test_scripts(self):
        for rel in ("prerun.sh", "00-tv/01-run.sh", "00-tv/02-run-chroot.sh"):
            p = self.TV / rel
            self.assertTrue(os.access(p, os.X_OK), f"{rel} must be executable (pi-gen skips it otherwise)")
            self.assertEqual(subprocess.run(["bash", "-n", str(p)]).returncode, 0, rel)
        self.assertIn("copy_previous", (self.TV / "prerun.sh").read_text())
        self.assertTrue((self.TV / "EXPORT_IMAGE").exists())
        pkgs = (self.TV / "00-tv/00-packages").read_text().split()
        for p in ("python3", "network-manager", "dnsmasq-base", "rfkill", "cage", "chromium"):
            self.assertIn(p, pkgs)
        self.assertIn("fettv/__main__.py", (self.TV / "00-tv/01-run.sh").read_text(), "a release without fettv/ stops the build")

    def test_what_the_image_gets(self):
        chroot = (self.TV / "00-tv/02-run-chroot.sh").read_text()
        self.assertIn("for pkg in fettv fetsetup fetserver; do", chroot)
        self.assertNotIn("install.sh", chroot, "the FeT Monitor server is not installed on a TV")
        for line in ("systemctl enable fet-tv.service fet-tv-kiosk.service", "systemctl disable getty@tty1.service",
                     "systemctl disable ssh.service", "Storage=volatile", "apt-daily.timer", "disable_splash=1",
                     'cmdline_with(old, "1080p")', "usermod --lock --expiredate 1 --shell /usr/sbin/nologin fetimage",
                     "--shell /usr/sbin/nologin fet-tv", "/etc/chromium/policies/managed/fet-tv.json"):
            self.assertIn(line, chroot)
        policy = chroot[chroot.index("<<'JSON'") + 8:chroot.index("\nJSON\n")]
        self.assertFalse(json.loads(policy)["PasswordManagerEnabled"])

    def test_units(self):
        run = (ROOT / "deploy/fet-tv.service").read_text()
        self.assertIn("ExecStart=/usr/bin/python3 -m fettv run", run)
        self.assertIn("Restart=always", run)
        kiosk = (ROOT / "deploy/fet-tv-kiosk.service").read_text()
        for line in ("User=fet-tv", "PAMName=login", "TTYPath=/dev/tty1", "Conflicts=getty@tty1.service", "WLR_LIBINPUT_NO_DEVICES=1",
                     "ExecStart=/usr/bin/cage -s -d -- /usr/bin/python3 -m fettv kiosk", "Restart=always", "Environment=PYTHONPATH=/opt/fet-tv"):
            self.assertIn(line, kiosk)
        self.assertNotIn("User=", run, "fet-tv.service is root: it changes the network")


class Workflow(unittest.TestCase):
    def test_built_from_the_signed_release_only(self):
        verify = WORKFLOW.index("ssh-keygen -Y verify -f ../fetserver/release_signers")
        self.assertLess(verify, WORKFLOW.index("usimd/pi-gen-action"), "the signature is checked before anything is built")
        self.assertLess(WORKFLOW.index("sha256sum -c"), WORKFLOW.index("tar -xzf"))
        self.assertIn("-n fet-monitor-release", WORKFLOW)
        self.assertIn("startsWith(github.event.release.tag_name, 'v')", WORKFLOW, "server releases only (not fw-...)")

    def test_image_settings(self):
        for line in ("stage-list: stage0 stage1 stage2 ./image/${{ matrix.stage }}", "stage: stage-fet", "stage: stage-tv",
                     "files: image/stage-fet/00-fet/files", "files: image/stage-tv/00-tv/files", "image-name: ${{ matrix.product }}-${{ env.VERSION }}-pi",
                     "fail-fast: false", "enable-ssh: 0", "enable-cloud-init: 0",
                     "disable-first-boot-user-rename: 1", "pi-gen-version: arm64", "release: trixie", "compression: xz"):
            self.assertIn(line, WORKFLOW)
        self.assertIn('sha256sum "fet-monitor-$V-pi.img.xz" "fet-tv-$V-pi.img.xz" > IMAGE-SHA256SUMS', WORKFLOW, "one list, both images")
        self.assertIn("needs: image", WORKFLOW, "attached only when both images were built")
        self.assertIn("increase-runner-disk-size: false", WORKFLOW, "the action's apt purge fails on runner images without its packages")
        self.assertIn("username: fetimage", WORKFLOW)
        self.assertIn("password: ${{ env.BUILD_USER_PASS }}", WORKFLOW, "pi-gen refuses an empty password with rename off")
        self.assertIn('echo "::add-mask::$P"', WORKFLOW)
        self.assertLess(WORKFLOW.index("Free disk space"), WORKFLOW.index("usimd/pi-gen-action"))


def release_tool():
    spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools/release.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ImageSigning(unittest.TestCase):
    def setUp(self):
        self.rel = release_tool()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rel.ROOT = Path(tmp.name)
        self.signed = []

    def run_image(self, listed_hash=None, extra_name=None, tv=True, tv_hash=None):
        name, tv_name = "fet-monitor-0.6.30-pi.img.xz", "fet-tv-0.6.30-pi.img.xz"
        data = {name: b"an image", tv_name: b"a TV image"}
        self.downloads = []

        def fake_run(cmd, check=False, **kw):
            if cmd[:3] == ["gh", "release", "download"]:
                d = Path(cmd[cmd.index("-D") + 1])
                pats = [cmd[i + 1] for i, x in enumerate(cmd) if x == "-p"]
                self.downloads.append(pats)
                for p in pats:
                    if p == "IMAGE-SHA256SUMS":
                        lines = f"{listed_hash or hashlib.sha256(data[name]).hexdigest()}  {name}\n"
                        if tv:
                            lines += f"{tv_hash or hashlib.sha256(data[tv_name]).hexdigest()}  {tv_name}\n"
                        if extra_name:
                            lines += f"{'0' * 64}  {extra_name}\n"
                        (d / p).write_text(lines)
                    else:
                        (d / p).write_bytes(data[p])
            return subprocess.CompletedProcess(cmd, 0)
        with mock.patch.object(self.rel.subprocess, "run", fake_run), mock.patch.object(self.rel, "sign", lambda sums, key: self.signed.append(sums.name)):
            return self.rel.image(mock.Mock(version="0.6.30", key="k", publish=False))

    def test_checked_here_then_signed(self):
        self.assertEqual(self.run_image(), 0)
        self.assertEqual(self.signed, ["IMAGE-SHA256SUMS"])
        self.assertEqual(self.downloads, [["IMAGE-SHA256SUMS"], ["fet-monitor-0.6.30-pi.img.xz", "fet-tv-0.6.30-pi.img.xz"]],
                         "the list first, then each image it lists")
        self.signed = []
        self.assertEqual(self.run_image(tv=False), 0, "a release from before FeT TV: the FeT Monitor image alone")
        self.assertEqual(self.signed, ["IMAGE-SHA256SUMS"])

    def test_a_different_tv_image_is_not_signed(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_image(tv_hash="2" * 64)
        self.assertIn("fet-tv-0.6.30-pi.img.xz: its SHA-256 here does not match", str(cm.exception))
        self.assertEqual(self.signed, [])

    def test_a_different_image_is_not_signed(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_image(listed_hash="1" * 64)
        self.assertIn("does not match", str(cm.exception))
        with self.assertRaises(SystemExit):
            self.run_image(extra_name="other.img.xz")
        self.assertEqual(self.signed, [])
        with self.assertRaises(SystemExit):
            self.rel.image(mock.Mock(version="latest", key="k", publish=False))


if __name__ == "__main__":
    unittest.main()
