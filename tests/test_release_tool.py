"""tools/release.py: the gh command it prints. GitHub's "Latest" must always be a FeT Monitor (server) release, so
the /releases/latest link in docs/INSTALL.md leads to the SD card image, never to FeT Bridge firmware."""
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release_tool", ROOT / "tools/release.py")
rt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rt)


class LatestMark(unittest.TestCase):
    def command(self, kind):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            sums = folder / "SHA256SUMS"
            sums.write_bytes(b"")
            built = lambda a: (folder, ["x.bin"], {"server": "v9.9.9", "firmware": "fw-9.9.9", "target": "tgt-9.9.9", "esp32": "esp32-9.9.9", "display": "display-9.9.9"}[kind], "T")
            out = io.StringIO()
            with mock.patch.object(rt, kind, built), mock.patch.object(rt, "sums_for", lambda f, n: sums), mock.patch.object(rt, "published", lambda t: ""), \
                    mock.patch.object(rt, "sign", lambda s, k: None), mock.patch.object(rt, "parse_sums", lambda b: {"x.bin": ""}), \
                    mock.patch.object(sys, "argv", ["release.py", kind, "9.9.9"]), contextlib.redirect_stdout(out):
                self.assertEqual(rt.main(), 0)
        return out.getvalue().split("Publish with:\n", 1)[1].split()

    def test_a_published_version_is_never_signed_again(self):
        signed = []
        with tempfile.TemporaryDirectory() as tmp:
            built = lambda a: (Path(tmp), ["x.bin"], "display-0.2.0", "T")
            err = io.StringIO()
            with mock.patch.object(rt, "display", built), mock.patch.object(rt, "published", lambda t: t + " is already published on GitHub (2026-11-14)"), \
                    mock.patch.object(rt, "sign", lambda s, k: signed.append(s)), mock.patch.object(sys, "argv", ["release.py", "display", "0.2.0"]), \
                    contextlib.redirect_stderr(err):
                self.assertEqual(rt.main(), 1)
        self.assertEqual(signed, [], "refused before the passphrase is asked")
        self.assertIn("already published", err.getvalue())
        self.assertIn("bump the version", err.getvalue())

    def test_published_asks_git_and_github(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv[:3] if argv[0] == "git" else argv[:3])
            out = {"tag": "", "ls-remote": "", "release": ""}
            if argv[0] == "git" and argv[3] == "tag":
                return mock.Mock(returncode=0, stdout=self.local)
            if argv[0] == "git":
                return mock.Mock(returncode=self.remote_rc, stdout=self.remote)
            return mock.Mock(returncode=self.gh_rc, stdout="2026-11-14T21:14:30Z\n")
        for local, remote_rc, remote, gh_rc, want in (("", 0, "", 1, ""), ("v9.9.9\n", 0, "", 1, "a tag in this repository"),
                                                      ("", 0, "abc refs/tags/v9.9.9\n", 1, "a tag on GitHub"), ("", 0, "", 0, "published on GitHub (2026-11-14")):
            self.local, self.remote_rc, self.remote, self.gh_rc = local, remote_rc, remote, gh_rc
            with mock.patch.object(rt.subprocess, "run", run):
                got = rt.published("v9.9.9")
            self.assertTrue(want in got if want else got == "", (want, got))
        self.local, self.remote_rc, self.remote = "", 128, ""
        with mock.patch.object(rt.subprocess, "run", run), self.assertRaisesRegex(rt.ReleaseError, "cannot ask GitHub"):
            rt.published("v9.9.9")

    def test_server_releases_are_latest(self):
        cmd = self.command("server")
        self.assertIn("--latest", cmd)
        self.assertNotIn("--latest=false", cmd)

    def test_firmware_releases_never_are(self):
        cmd = self.command("firmware")
        self.assertIn("--latest=false", cmd)
        self.assertNotIn("--latest", cmd)

    def test_target_firmware_releases_never_are(self):
        cmd = self.command("target")
        self.assertIn("--latest=false", cmd)
        self.assertIn("tgt-9.9.9", cmd)

    def test_esp32_firmware_releases_never_are(self):
        cmd = self.command("esp32")
        self.assertIn("--latest=false", cmd)
        self.assertIn("esp32-9.9.9", cmd)

    def test_display_releases_never_are(self):
        cmd = self.command("display")
        self.assertIn("--latest=false", cmd)
        self.assertIn("display-9.9.9", cmd)

    def test_display_kind_builds_a_checked_folder(self):
        def img(v, chip=b"\0\0", size=0x20000):
            head = bytes([0xE9, 3, 2, 0x20]) + bytes(8) + chip
            body = head + bytes(64) + b"MicroPython ... fet-display/" + v.encode() + b" ..."
            return body + b"\xff" * (size - len(body))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "dist/display").mkdir(parents=True)
            for name, data in (("9.9.9", img("9.9.9")), ("9.9.8", img("9.9.9")), ("9.9.7", img("9.9.7", chip=b"\x09\0")),
                               ("9.9.6", img("9.9.6", size=0x200000)), ("9.9.5", b"\xe9" + bytes(100))):
                (root / ("dist/display/fet-display-%s.bin" % name)).write_bytes(data)
            with mock.patch.object(rt, "ROOT", root):
                folder, names, tag, _ = rt.display(mock.Mock(version="9.9.9"))
                self.assertEqual((names, tag, (folder / names[0]).is_file()), (["fet-display-9.9.9.bin"], "display-9.9.9", True))
                for v, why in (("9.9.8", "not FeT Display 9.9.8"), ("9.9.7", "not an ESP32 image"), ("9.9.6", "larger than"), ("9.9.5", "not an ESP32")):
                    with self.assertRaisesRegex(rt.ReleaseError, why):
                        rt.display(mock.Mock(version=v))
                with self.assertRaises(SystemExit):
                    rt.display(mock.Mock(version="9.9.4"))

    def test_the_built_display_says_its_version(self):
        mod = (ROOT / "firmware/display/lib/fetdisplay.py").read_text()
        import re
        v = re.search(r'^VERSION = "([0-9.]+)"', mod, re.M).group(1)
        self.assertIn('MARKER = "fet-display/%s"' % v, mod, "the marker names the version (deepTENS and release.py look for it)")
        self.assertIn("from fetdisplay import VERSION", (ROOT / "firmware/display/lib/app.py").read_text(), "one version, in one place")

    def test_esp32_kind_builds_a_checked_folder(self):
        import tempfile
        from tests.test_esp32fw import full_image
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "dist/target-firmware").mkdir(parents=True)
            (root / "dist/target-firmware/fet-target-esp32-9.9.9.bin").write_bytes(full_image("9.9.9")[0])
            (root / "dist/target-firmware/fet-target-esp32-9.9.8.bin").write_bytes(full_image("9.9.9")[0])
            with mock.patch.object(rt, "ROOT", root):
                folder, names, tag, _ = rt.esp32(mock.Mock(version="9.9.9"))
                self.assertEqual((names, tag), (["fet-target-esp32-9.9.9.bin"], "esp32-9.9.9"))
                with self.assertRaises(SystemExit):
                    rt.esp32(mock.Mock(version="9.9.8"))

    def test_target_kind_builds_a_checked_folder(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "dist/target-firmware").mkdir(parents=True)
            prog = b"fet-target-mega/9.9.9"
            r = bytes([len(prog), 0, 0, 0]) + prog
            (root / "dist/target-firmware/fet-target-mega-9.9.9.hex").write_text(":" + (r + bytes([(-sum(r)) & 0xFF])).hex().upper() + "\n:00000001FF\n")
            (root / "dist/target-firmware/fet-target-mega-9.9.8.hex").write_text(":" + (r + bytes([(-sum(r)) & 0xFF])).hex().upper() + "\n:00000001FF\n")
            with mock.patch.object(rt, "ROOT", root):
                folder, names, tag, title = rt.target(mock.Mock(version="9.9.9"))
                self.assertEqual((names, tag, (folder / names[0]).is_file()), (["fet-target-mega-9.9.9.hex"], "tgt-9.9.9", True))
                with self.assertRaises(SystemExit, msg="the file says another version"):
                    rt.target(mock.Mock(version="9.9.8"))
                with self.assertRaises(SystemExit):
                    rt.target(mock.Mock(version="1.0.0"))


class Publishing(unittest.TestCase):
    """With 1Password set up the fingerprint is the approval: no typed yes, and signed out again so it asks next time."""
    def run_publish(self, op_code, ref='"op://Vault/Item/token"'):
        ran = []

        def fake(cmd, **kw):
            ran.append((cmd, kw.get("env", {}).get("GH_TOKEN")))
            return mock.Mock(returncode=op_code if cmd[:2] == ["op", "read"] else 0, stdout="tok\n" if op_code == 0 else "", stderr="denied")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "ref"
            f.write_text(ref + "\n")
            with mock.patch.object(rt, "TOKEN_REF", f), mock.patch.object(rt.shutil, "which", lambda n: "/x/op"), mock.patch.object(rt.subprocess, "run", fake), \
                    mock.patch("builtins.input", side_effect=AssertionError("no typed yes")), contextlib.redirect_stdout(io.StringIO()) as out:
                try:
                    result = rt.publish(["gh", "release", "create", "v9"], "Publish?")
                except rt.ReleaseError as exc:
                    result = exc
        self.assertNotIn("tok", out.getvalue().split(), "the token is never printed")
        return result, ran

    def test_approved(self):
        result, ran = self.run_publish(0)
        self.assertIs(result, True)
        self.assertEqual([c[:2] for c, _ in ran], [["op", "read"], ["op", "signout"], ["gh", "release"]])
        self.assertEqual(ran[0][0][2], "op://Vault/Item/token", "1Password copies the address with quotes")
        self.assertEqual(ran[2][1], "tok")

    def test_refused(self):
        result, ran = self.run_publish(1)
        self.assertIsInstance(result, rt.ReleaseError)
        self.assertEqual([c[:2] for c, _ in ran], [["op", "read"], ["op", "signout"]], "nothing published")


if __name__ == "__main__":
    unittest.main()
