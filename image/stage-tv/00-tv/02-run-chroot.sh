#!/bin/bash -e
# Inside the image: FeT TV in /opt/fet-tv, its two services, nothing written to the card in normal running (journal in
# memory, Chromium's profile in /run, no apt timers), no login on the screen, SSH off. The FeT Monitor server itself is
# NOT installed: no database, no device token, no passwords. The first start opens the setup network FeTTV-Setup-XXXX.
R=/tmp/fet-monitor
install -d /opt/fet-tv
for pkg in fettv fetsetup fetserver; do
  cp -a "$R/$pkg" /opt/fet-tv/
done
cp -a "$R/LICENSE" "$R/NOTICE" /opt/fet-tv/
find /opt/fet-tv -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root /opt/fet-tv
install -d -m 0700 /var/lib/fet-tv

# The screen's user: no password, no shell, no home; the groups for the display and the GPU
if ! id fet-tv >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin fet-tv
fi
for g in video render input; do
  if getent group "$g" >/dev/null 2>&1; then usermod -aG "$g" fet-tv; fi
done

install -m 0644 "$R/deploy/fet-tv.service" /etc/systemd/system/fet-tv.service
install -m 0644 "$R/deploy/fet-tv-kiosk.service" /etc/systemd/system/fet-tv-kiosk.service
install -d /etc/NetworkManager/conf.d
install -m 0644 "$R/deploy/fet-wifi.nm.conf" /etc/NetworkManager/conf.d/fet-wifi.conf

# Chromium: nothing to sign in to, translate, remember or ask
install -d /etc/chromium/policies/managed
cat > /etc/chromium/policies/managed/fet-tv.json <<'JSON'
{"TranslateEnabled": false, "PasswordManagerEnabled": false, "BrowserSignin": 0, "SyncDisabled": true,
 "MetricsReportingEnabled": false, "AutofillAddressEnabled": false, "AutofillCreditCardEnabled": false,
 "SpellcheckEnabled": false, "DefaultNotificationsSetting": 2, "DefaultGeolocationSetting": 2,
 "DefaultMediaStreamSetting": 2, "PromotionalTabsEnabled": false}
JSON

# Nothing written to the card while it runs: the journal in memory, no apt timers (a new card image updates FeT TV)
install -d /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' > /etc/systemd/journald.conf.d/fet-tv.conf
for t in apt-daily.timer apt-daily-upgrade.timer man-db.timer; do
  systemctl disable "$t" >/dev/null 2>&1 || true
done

# The picture: 1920x1080 forced (the setup page can change it), the console never blanks, no rainbow square
python3 - <<'PY'
import sys
sys.path.insert(0, "/opt/fet-tv")
from fettv.settings import cmdline_with
p = "/boot/firmware/cmdline.txt"
with open(p) as f:
    old = f.read()
with open(p, "w") as f:
    f.write(cmdline_with(old, "1080p"))
PY
grep -q '^disable_splash=1' /boot/firmware/config.txt || printf '\n# FeT TV\ndisable_splash=1\n' >> /boot/firmware/config.txt

systemctl enable fet-tv.service fet-tv-kiosk.service
systemctl disable getty@tty1.service >/dev/null 2>&1 || true
systemctl disable ssh.service >/dev/null 2>&1 || true
systemctl set-default multi-user.target

cd /
rm -rf "$R"
# pi-gen's build user (the workflow's username) had a throwaway password: locked, expired, no shell
if id fetimage >/dev/null 2>&1; then
  usermod --lock --expiredate 1 --shell /usr/sbin/nologin fetimage
fi
