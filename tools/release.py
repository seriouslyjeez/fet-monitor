#!/usr/bin/env python3
"""Build, sign and (optionally) publish a release.

    python3 tools/release.py server [--notes NOTES.md] [--publish]
    python3 tools/release.py firmware 0.2.2 [--notes NOTES.md] [--publish]
    python3 tools/release.py image 0.6.30 [--publish]
    python3 tools/release.py target 0.1.2 [--notes NOTES.md] [--publish]
    python3 tools/release.py esp32 0.1.1 [--notes NOTES.md] [--publish]
    python3 tools/release.py display 0.2.0 [--notes NOTES.md] [--publish]

server   : the server archive from the committed tree (tools/make_release.py) -> dist/server-<ver>/
firmware : the collected images dist/firmware/fet-bridge-<ver>-*.bin (tools/collect_firmware.py) -> dist/fw-<ver>/
target   : the FeT target firmware for the Arduino Mega, dist/target-firmware/fet-target-mega-<ver>.hex -> dist/tgt-<ver>/
esp32    : the FeT target firmware for the ESP32 board, dist/target-firmware/fet-target-esp32-<ver>.bin (the full 8 MB
           image, fet_target_esp32.ino.merged.bin) -> dist/esp32-<ver>/
display  : FeT Display for the CYD, dist/display/fet-display-<ver>.bin (firmware/display/micropython/build.py: one image
           with MicroPython, the display and fetcore, flashed at 0x1000) -> dist/display-<ver>/
image    : the SD card images GitHub Actions built for server release v<ver> (.github/workflows/image.yml: FeT Monitor's
           and FeT TV's): downloads them and their IMAGE-SHA256SUMS, checks each hash here, signs -> IMAGE-SHA256SUMS.sig,
           uploads that (with --publish)

Each folder gets SHA256SUMS and SHA256SUMS.sig (ssh-keygen -Y sign with your release key, kept in
1Password, which asks you to approve; or --key <private key file>), and the signature is checked against fetserver/release_signers before anything is published. Without
--publish it prints the `gh release create` command; with --publish it runs it after you confirm. Tags: v<ver> for the
server, fw-<ver> for FeT Bridge firmware, tgt-<ver> / esp32-<ver> for FeT target firmware (what the Pi looks for), display-<ver> for FeT Display (what
deepTENS's "Program a display" installs).
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fetserver.firmware import BadImage, inspect  # noqa: E402
from fetserver.releases import SIGN_NAMESPACE, SIGNERS, ReleaseError, check_archive, parse_sums, verify_signature  # noqa: E402

KEY = Path.home() / ".ssh" / "fet-monitor-release.pub"    # the public half: the private key stays in 1Password
AGENT = Path.home() / "Library/Group Containers/2BUA8C4S2C.com.1password/t/agent.sock"   # 1Password's SSH agent
TOKEN_REF = Path.home() / ".config/fet-monitor/publish-token-ref"    # op://... : where 1Password keeps the publishing token


def published(tag: str) -> str:
    """"" if tag is new everywhere; else where it already is (a local tag, GitHub's tags, or a GitHub release). A version
    is never released twice (the Pi compares versions; 2026-11-14: a 0.2.0 was rebuilt after it was published). It must
    be able to ask GitHub: without an answer nothing is signed."""
    if subprocess.run(["git", "-C", str(ROOT), "tag", "-l", tag], capture_output=True, text=True).stdout.strip():
        return f"{tag} is already a tag in this repository"
    r = subprocess.run(["git", "-C", str(ROOT), "ls-remote", "--tags", "origin", "refs/tags/" + tag], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise ReleaseError("cannot ask GitHub whether " + tag + " exists (git ls-remote failed): try again online")
    if r.stdout.strip():
        return f"{tag} is already a tag on GitHub"
    r = subprocess.run(["gh", "release", "view", tag, "--json", "publishedAt", "-q", ".publishedAt"], capture_output=True, text=True, timeout=60)
    if r.returncode == 0:
        return f"{tag} is already published on GitHub ({r.stdout.strip()})"
    return ""


def sums_for(folder: Path, names) -> Path:
    lines = [f"{hashlib.sha256((folder / n).read_bytes()).hexdigest()}  {n}" for n in sorted(names)]
    p = folder / "SHA256SUMS"
    p.write_text("\n".join(lines) + "\n")
    return p


def token_from_1password() -> str:
    """The publishing token through 1Password's CLI, or "" when that is not set up (TOKEN_REF holds an op:// address,
    not the token). 1Password asks for a fingerprint: that is the maintainer's approval to publish. Signed out again at
    once, so that the next publish asks again. The token is never printed or kept."""
    ref = TOKEN_REF.read_text().strip().strip('"') if TOKEN_REF.is_file() else ""
    if not ref or not shutil.which("op"):
        return ""
    try:
        r = subprocess.run(["op", "read", ref], capture_output=True, text=True, timeout=180)
    finally:
        subprocess.run(["op", "signout"], capture_output=True, timeout=60)
    if r.returncode or not r.stdout.strip():
        raise ReleaseError("1Password did not give the publishing token (not approved?): nothing published. " + r.stderr.strip()[:200])
    return r.stdout.strip()


def publish(cmd: list, question: str) -> bool:
    """Run a gh command that publishes, once the maintainer approves it: by fingerprint when the token comes from
    1Password, else by typing yes and pasting the token. The gh sign-in kept on this computer only reads."""
    if TOKEN_REF.is_file() and shutil.which("op"):
        print("\n" + question + " Approve it in 1Password (cancel to stop).", flush=True)
    token = token_from_1password()
    if not token:
        if input(question + " Type yes: ").strip() != "yes":
            return False
        token = getpass.getpass("GitHub publishing token (from 1Password; Enter: gh's own sign-in): ").strip()
    env = dict(os.environ)
    if token:
        env["GH_TOKEN"] = token
    subprocess.run(cmd, env=env, check=True)
    return True


def sign(sums: Path, key: Path) -> None:
    sig = sums.with_name(sums.name + ".sig")
    if sig.exists():
        sig.unlink()
    env = dict(os.environ)
    if key.suffix == ".pub" and AGENT.exists():                       # ssh-keygen then asks the agent to sign
        env["SSH_AUTH_SOCK"] = str(AGENT)
        print(f"Signing {sums} with {key.name}: approve it in 1Password.")
    else:
        print(f"Signing {sums} with {key} (enter the key's passphrase):")
    subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", SIGN_NAMESPACE, str(sums)], check=True, env=env)
    verify_signature(sums.read_bytes(), sig.read_bytes(), SIGNERS)      # the same check the Pi makes
    print("Signature verified against fetserver/release_signers.")


def server(args) -> tuple:
    out = subprocess.run([sys.executable, str(ROOT / "tools/make_release.py")], capture_output=True, text=True)
    if out.returncode:
        sys.exit(out.stderr.strip() or "make_release failed")
    archive = Path(out.stdout.splitlines()[0])
    version = re.search(r"fet-monitor-(\d+\.\d+\.\d+)\.tar\.gz$", archive.name).group(1)
    check_archive(archive.read_bytes(), version)
    folder = ROOT / "dist" / f"server-{version}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copyfile(archive, folder / archive.name)
    return folder, [archive.name], f"v{version}", f"FeT Monitor {version}"


def firmware(args) -> tuple:
    v = args.version
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v or ""):
        sys.exit("give the firmware version, e.g. 0.2.2")
    images = sorted((ROOT / "dist/firmware").glob(f"fet-bridge-{v}-*MB.bin"))
    if not images:
        sys.exit(f"no dist/firmware/fet-bridge-{v}-*MB.bin: export from Arduino and run tools/collect_firmware.py first")
    folder = ROOT / "dist" / f"fw-{v}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for img in images:
        try:
            meta = inspect(img.read_bytes())
        except BadImage as exc:
            sys.exit(f"{img.name}: {exc}")
        if meta["version"] != v:
            sys.exit(f"{img.name} says it is {meta['version']}")
        shutil.copyfile(img, folder / img.name)
    return folder, [i.name for i in images], f"fw-{v}", f"FeT Bridge firmware {v}"


def target(args) -> tuple:
    from fetserver.targetfw import BadImage as BadHex, inspect as inspect_hex
    v = args.version
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v or ""):
        sys.exit("give the target firmware version, e.g. 0.1.2")
    name = f"fet-target-mega-{v}.hex"
    src = ROOT / "dist/target-firmware" / name
    if not src.is_file():
        sys.exit(f"no dist/target-firmware/{name}: build firmware/target/mega with arduino-cli first")
    try:
        meta = inspect_hex(src.read_bytes())
    except BadHex as exc:
        sys.exit(f"{name}: {exc}")
    if meta["version"] != v:
        sys.exit(f"{name} says it is {meta['version']}")
    folder = ROOT / "dist" / f"tgt-{v}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copyfile(src, folder / name)
    return folder, [name], f"tgt-{v}", f"FeT target firmware {v} (Arduino Mega)"


def esp32(args) -> tuple:
    from fetserver.esp32fw import BadImage as BadEsp32, inspect as inspect_e32
    v = args.version
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v or ""):
        sys.exit("give the ESP32 firmware version, e.g. 0.1.1")
    name = f"fet-target-esp32-{v}.bin"
    src = ROOT / "dist/target-firmware" / name
    if not src.is_file():
        sys.exit(f"no dist/target-firmware/{name}: build firmware/target/esp32 and copy its .merged.bin there")
    try:
        meta = inspect_e32(src.read_bytes())
    except BadEsp32 as exc:
        sys.exit(f"{name}: {exc}")
    if meta["version"] != v:
        sys.exit(f"{name} says it is {meta['version']}")
    folder = ROOT / "dist" / f"esp32-{v}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copyfile(src, folder / name)
    return folder, [name], f"esp32-{v}", f"FeT target firmware {v} (ESP32 board)"


DISPLAY_MAX = 0x200000 - 0x1000          # the image ends before the display's file system (0x200000)


def check_display(data: bytes, v: str) -> None:
    """FeT Display's image (flashed at 0x1000): an ESP32 boot loader first (0xE9, chip id 0: the ESP32, not the S3),
    the version's marker inside (firmware/display/lib/app.py MARKER), and short of the file system."""
    if len(data) < 0x10000 or data[0] != 0xE9 or data[12:14] != b"\0\0":
        raise ReleaseError("not an ESP32 image to flash at 0x1000")
    if b"fet-display/" + v.encode() not in data:
        raise ReleaseError(f"not FeT Display {v} (no fet-display/{v} inside: build it again)")
    if len(data) > DISPLAY_MAX:
        raise ReleaseError("larger than the room before the display's file system")


def display(args) -> tuple:
    v = args.version
    if not re.fullmatch(r"\d{1,3}\.\d{1,3}\.\d{1,3}", v or ""):
        sys.exit("give the FeT Display version, e.g. 0.2.0")
    name = f"fet-display-{v}.bin"
    src = ROOT / "dist/display" / name
    if not src.is_file():
        sys.exit(f"no dist/display/{name}: python3 firmware/display/micropython/build.py")
    check_display(src.read_bytes(), v)
    folder = ROOT / "dist" / f"display-{v}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    shutil.copyfile(src, folder / name)
    return folder, [name], f"display-{v}", f"FeT Display {v} (the CYD shot monitor)"


def image(a) -> int:
    """Sign the images the workflow attached to release v<version> (FeT Monitor, and FeT TV for releases that have it), after
    checking each one's hash on this computer: IMAGE-SHA256SUMS must list the FeT Monitor image and nothing but these two."""
    if not a.version or not re.fullmatch(r"\d+\.\d+\.\d+", a.version):
        sys.exit("image: give the server version, e.g. 0.6.30")
    tag = f"v{a.version}"
    monitor, tv = f"fet-monitor-{a.version}-pi.img.xz", f"fet-tv-{a.version}-pi.img.xz"
    folder = ROOT / "dist" / f"image-{a.version}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    subprocess.run(["gh", "release", "download", tag, "-p", "IMAGE-SHA256SUMS", "-D", str(folder)], check=True)
    sums = folder / "IMAGE-SHA256SUMS"
    listed = parse_sums(sums.read_bytes())
    if monitor not in listed or not set(listed) <= {monitor, tv}:
        sys.exit(f"IMAGE-SHA256SUMS should list {monitor} (and {tv}); it lists {sorted(listed)}")
    names = sorted(listed)
    print(f"Downloading {', '.join(names)} from {tag} (the images are large)...")
    subprocess.run(["gh", "release", "download", tag, *[x for n in names for x in ("-p", n)], "-D", str(folder)], check=True)
    for name in names:
        h = hashlib.sha256()
        with open(folder / name, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != listed[name]:
            sys.exit(f"{name}: its SHA-256 here does not match IMAGE-SHA256SUMS: not signed")
        print(f"  {name}: matches")
    sign(sums, Path(a.key))
    cmd = ["gh", "release", "upload", tag, str(sums.with_name(sums.name + ".sig")), "--clobber"]
    print("\nChecked and signed. Upload with:\n  " + " ".join(cmd))
    if a.publish:
        publish(cmd, f"Upload the image signature to {tag}?")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("kind", choices=["server", "firmware", "target", "esp32", "display", "image"])
    ap.add_argument("version", nargs="?", help="firmware version (firmware), server version (image)")
    ap.add_argument("--notes", help="release notes (Markdown); shown in Range Control before updating")
    ap.add_argument("--key", default=str(KEY))
    ap.add_argument("--publish", action="store_true", help="run gh release create (asks first)")
    a = ap.parse_args()
    if a.kind == "image":
        try:
            return image(a)
        except (ReleaseError, subprocess.CalledProcessError) as exc:
            print(f"not signed: {exc}", file=sys.stderr)
            return 1
    try:
        folder, names, tag, title = {"server": server, "firmware": firmware, "target": target, "esp32": esp32, "display": display}[a.kind](a)
        where = published(tag)
        if where:
            raise ReleaseError(where + ": bump the version and build again (tools/release_status.py shows what is out)")
        sums = sums_for(folder, names)
        sign(sums, Path(a.key))
        assert set(parse_sums(sums.read_bytes())) == set(names)
    except (ReleaseError, subprocess.CalledProcessError) as exc:
        print(f"not released: {exc}", file=sys.stderr)
        return 1
    files = [str(folder / n) for n in names] + [str(sums), str(sums.with_name("SHA256SUMS.sig"))]
    cmd = ["gh", "release", "create", tag, *files, "--title", title]
    cmd += ["--notes-file", a.notes] if a.notes else ["--notes", title]
    # GitHub's "Latest" (and the /releases/latest link in docs/INSTALL.md) is always the newest FeT Monitor release
    cmd += ["--latest"] if a.kind == "server" else ["--latest=false"]
    print("\nReady in", folder)
    print("Publish with:\n  " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
    if a.publish:
        try:
            if not publish(cmd, f"Publish {tag} to GitHub?"):
                print("Not published.")
        except (ReleaseError, subprocess.CalledProcessError) as exc:
            print(f"not published: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
