#!/bin/bash
# FeT TV installer: the same steps for the SD card image (image/stage-tv, in a chroot) and for a Raspberry Pi that
# already runs Raspberry Pi OS Lite 64-bit (Trixie or Bookworm), e.g. to try FeT TV before an image exists.
# Run from the unpacked release (or a copy of fettv/, fetsetup/, fetserver/, deploy/, LICENSE, NOTICE):
#   sudo bash fettv/install.sh            then: sudo reboot
# See bash fettv/install.sh --help.
set -Eeuo pipefail

# FETTV_ROOT exists only for the automated tests (a fake root folder); leave it unset.
R="${FETTV_ROOT:-}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CODE_DIR="$R/opt/fet-tv"
DATA_DIR="$R/var/lib/fet-tv"
UNIT_DIR="$R/etc/systemd/system"
NM_CONF="$R/etc/NetworkManager/conf.d/fet-wifi.conf"
POLICY="$R/etc/chromium/policies/managed/fet-tv.json"
JOURNAL_CONF="$R/etc/systemd/journald.conf.d/fet-tv.conf"
CMDLINE="$R/boot/firmware/cmdline.txt"
CONFIG_TXT="$R/boot/firmware/config.txt"
UNITS=(fet-tv.service fet-tv-kiosk.service)
CODE=(fettv fetsetup fetserver)
APT_PACKAGES=(python3 network-manager dnsmasq-base rfkill iw cage chromium fonts-dejavu-core)
QUIET_TIMERS=(apt-daily.timer apt-daily-upgrade.timer man-db.timer)

IMAGE=0
UNINSTALL=0

step_no=0
step() { step_no=$((step_no + 1)); printf '\n==> [%d] %s\n' "$step_no" "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '\n!!  WARNING: %s\n' "$*" >&2; }
die() { printf '\nXX  ERROR: %s\n' "$*" >&2; exit 1; }
trap 'printf "\nXX  ERROR: step %d failed (line %s). Nothing after it was done.\n" "$step_no" "$LINENO" >&2' ERR

usage() {
  cat <<'EOF'
FeT TV installer (Raspberry Pi OS Lite 64-bit; Raspberry Pi Zero 2 W, 3, 4 or 5)

Usage:  sudo bash fettv/install.sh [options]      from the unpacked FeT Monitor release

Installs FeT TV from THIS folder: code in /opt/fet-tv, settings in /var/lib/fet-tv, services fet-tv.service (the
setup network, then asking FeT Monitor) and fet-tv-kiosk.service (Chromium full screen on the HDMI port, user
fet-tv). The FeT Monitor server itself is not installed. After a restart the TV shows "Set up this TV display".

On a running Pi (no option) it also installs the packages it needs (apt) and KEEPS your login and SSH, so you can
read the logs while trying it:  journalctl -b -u fet-tv -u fet-tv-kiosk   (the journal is kept in memory only)

Options:
  --image       building the FeT TV SD card image (in a chroot): no apt, SSH off, nothing started
  --uninstall   remove FeT TV (services, code, settings, Chromium policy, journal setting) and give tty1 its
                login prompt back; the picture setting in cmdline.txt stays
  -h, --help    this text
EOF
}

for a in "$@"; do
  case "$a" in
    --image) IMAGE=1 ;;
    --uninstall) UNINSTALL=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; die "unknown option: $a" ;;
  esac
done

if [ -z "$R" ] && [ "$(id -u)" != 0 ]; then
  die "run it as root: sudo bash $0 $*"
fi

sc() { systemctl "$@" >/dev/null 2>&1 || true; }       # in a chroot or for a unit that is not there: not an error

# ---------------------------------------------------------------------------------------------- uninstall
if [ "$UNINSTALL" = 1 ]; then
  step "Removing FeT TV"
  for u in "${UNITS[@]}"; do sc disable --now "$u"; rm -f "$UNIT_DIR/$u"; done
  rm -rf "$CODE_DIR" "$DATA_DIR"
  rm -f "$POLICY" "$JOURNAL_CONF" "$NM_CONF"
  sc daemon-reload
  sc enable getty@tty1.service
  for t in "${QUIET_TIMERS[@]}"; do sc enable "$t"; done
  info "removed. The user fet-tv and the picture setting (video= in cmdline.txt) are left; restart the Pi."
  exit 0
fi

# ---------------------------------------------------------------------------------------------- checks
step "Checking this Pi and this folder"
for d in "${CODE[@]}"; do
  [ -f "$HERE/$d/__init__.py" ] || die "$HERE/$d is missing: run this from the unpacked release folder"
done
for u in "${UNITS[@]}"; do
  [ -f "$HERE/deploy/$u" ] || die "$HERE/deploy/$u is missing: run this from the unpacked release folder"
done
if [ "$IMAGE" = 0 ] && [ -z "$R" ]; then
  arch="$(uname -m)"
  case "$arch" in
    aarch64) ;;
    armv6l) die "this is an original Pi Zero / Zero W or Pi 1 (ARMv6): it cannot run the browser. Use a Pi Zero 2 W, 3, 4 or 5." ;;
    *) die "this needs Raspberry Pi OS Lite 64-bit (found $arch)" ;;
  esac
  [ -f /boot/firmware/cmdline.txt ] || die "/boot/firmware/cmdline.txt is missing: this needs Raspberry Pi OS Bookworm or later"
fi
info "ok"

if [ "$IMAGE" = 0 ] && [ -z "$R" ]; then
  step "Installing the packages (Chromium, cage, NetworkManager; a few minutes)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update
  apt-get install -y --no-install-recommends "${APT_PACKAGES[@]}"
fi

# ---------------------------------------------------------------------------------------------- code
step "Installing FeT TV in /opt/fet-tv"
mkdir -p "$CODE_DIR"
for d in "${CODE[@]}"; do
  rm -rf "$CODE_DIR/$d.new"
  cp -R "$HERE/$d" "$CODE_DIR/$d.new"
  find "$CODE_DIR/$d.new" -name __pycache__ -prune -exec rm -rf {} +
  rm -rf "$CODE_DIR/$d"
  mv "$CODE_DIR/$d.new" "$CODE_DIR/$d"
done
for f in LICENSE NOTICE; do
  if [ -f "$HERE/$f" ]; then cp "$HERE/$f" "$CODE_DIR/$f"; fi
done
chown -R root:root "$CODE_DIR"
mkdir -p "$DATA_DIR"
chmod 0700 "$DATA_DIR"
info "code in $CODE_DIR, settings in $DATA_DIR"

step "The screen's user (fet-tv: no password, no shell, no home)"
if ! id fet-tv >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin fet-tv
fi
for g in video render input; do
  if getent group "$g" >/dev/null 2>&1; then usermod -aG "$g" fet-tv; fi
done

step "Services, WiFi defaults, Chromium policy"
mkdir -p "$UNIT_DIR"
for u in "${UNITS[@]}"; do install -m 0644 "$HERE/deploy/$u" "$UNIT_DIR/$u"; done
mkdir -p "$(dirname "$NM_CONF")"
install -m 0644 "$HERE/deploy/fet-wifi.nm.conf" "$NM_CONF"
# Chromium: nothing to sign in to, translate, remember or ask
mkdir -p "$(dirname "$POLICY")"
cat > "$POLICY" <<'JSON'
{"TranslateEnabled": false, "PasswordManagerEnabled": false, "BrowserSignin": 0, "SyncDisabled": true,
 "MetricsReportingEnabled": false, "AutofillAddressEnabled": false, "AutofillCreditCardEnabled": false,
 "SpellcheckEnabled": false, "DefaultNotificationsSetting": 2, "DefaultGeolocationSetting": 2,
 "DefaultMediaStreamSetting": 2, "PromotionalTabsEnabled": false}
JSON

step "Nothing written to the card while it runs"
# the journal in memory, no apt timers (a new card image updates FeT TV)
mkdir -p "$(dirname "$JOURNAL_CONF")"
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' > "$JOURNAL_CONF"
for t in "${QUIET_TIMERS[@]}"; do sc disable "$t"; done

step "The picture: 1920x1080 forced (the setup page can change it), the screen never blanks"
if [ -f "$CMDLINE" ]; then
  if ! grep -q 'video=HDMI-A-1:' "$CMDLINE"; then       # a picture size chosen before (a re-run) is kept
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$CODE_DIR" python3 -c '
import sys
from fettv.settings import cmdline_with
p = sys.argv[1]
old = open(p).read()
open(p, "w").write(cmdline_with(old, "1080p"))' "$CMDLINE"
  fi
  info "$(cat "$CMDLINE")"
else
  warn "$CMDLINE is missing: the picture follows the TV"
fi
if [ -f "$CONFIG_TXT" ] && ! grep -q '^disable_splash=1' "$CONFIG_TXT"; then
  printf '\n# FeT TV\ndisable_splash=1\n' >> "$CONFIG_TXT"
fi

step "Starting at every boot"
sc daemon-reload
systemctl enable "${UNITS[@]}"                          # these must work
sc disable getty@tty1.service                           # the screen is FeT TV's, not a login prompt
sc set-default multi-user.target
if [ "$IMAGE" = 1 ]; then
  sc disable ssh.service
  info "SSH off; the first start opens the setup network FeTTV-Setup-XXXX"
else
  info "SSH and your login are kept (for trying it out)."
  printf '\nDone. Restart the Pi:  sudo reboot\n'
  printf 'After about a minute the TV shows "Set up this TV display". The setup network takes over the WiFi: if you\n'
  printf 'came in over WiFi, this SSH session ends then. After the setup, find the Pi at its address on the club network.\n'
  printf 'Logs:  journalctl -b -u fet-tv -u fet-tv-kiosk\n'
fi
