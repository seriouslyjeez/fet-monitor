# Installing FeT Monitor on a Raspberry Pi

This guide is for a club volunteer; no Linux experience is needed, and you never need the Pi's command line. Allow
about 20 minutes. Everything is done from a phone and, once, a computer that writes the SD card (Mac, Windows or Linux).

**You need:** a Raspberry Pi 3, 4 or 5 with its power supply (not a Pi Zero: the flash station needs full-size USB
ports for the programmers and the targets' Arduino), a microSD card (16 GB or larger, a good brand), a computer with
an SD card reader, and a phone. A network cable to the club router is optional: the Pi can
also join the club WiFi, or run its own WiFi network for the targets (no router needed).

---

## WiFi at the firing line (required)

**Every target and every CYD shot monitor needs a WiFi signal of -50 dBm or better** (-30 to -50 is good; -60 is too
weak). On most ranges that means an access point or a range extender **right next to the firing line**: a router
elsewhere in the building is not enough. With weaker signal, targets and displays drop out and shots arrive late
(they are kept on the target and delivered when it reconnects).

- The WiFi must be **2.4 GHz with WPA2**: the targets and displays cannot use 5 GHz.
- Range Control shows each target's and display's signal and marks it **weak** below -50 dBm. Check it from the firing
  line, with the range as it is on a match day, and move or add the access point until none is marked.

## Shot monitors (CYD) and their batteries

The display is also where the shooter says yes or no to a coach ([QUICKSTART.md section 4](QUICKSTART.md#4-coaching-at-the-lanes)).

The hardware we use and have on the range:

- **Display:** ESP32 "Cheap Yellow Display", 2.8", 320x240 touch (the Aideepen 3-pack,
  [Amazon B0HMGRRTK9](https://www.amazon.com/dp/B0HMGRRTK9)). Sellers change what they ship: FeT Display is written for
  the ESP32-2432S028R; if black and white look swapped, change **Screen colours** in Range Control.
- **Battery:** Miady mini power bank, 5000 mAh, with a built-in USB-C plug (12-pack,
  [Amazon B0FXMCGFH8](https://www.amazon.com/dp/B0FXMCGFH8)). Check that its built-in plug fits your display's USB
  socket before buying a set.

---

## 1. Download the FeT Monitor image

1. Open **<https://github.com/seriouslyjeez/fet-monitor/releases/latest>**. It always shows the newest FeT Monitor
   release, titled *FeT Monitor* and a version number, marked **Latest**.
2. Scroll down to **Assets** (click the word *Assets* if the list is folded away).
3. Click **`fet-monitor-<version>-pi.img.xz`** (about 600 MB) to download it. Leave it as it is: do not unpack it.
   Ignore the other files; they are for checking and for updates.

The image is Raspberry Pi OS Lite (64-bit) with FeT Monitor installed.

You do not need to check the download yourself: it comes from the project's GitHub page over a secure connection,
Raspberry Pi Imager stops if the file is damaged (the `.xz` file carries its own check), and it checks the card after
writing it. If you want proof that the image is the one the project signed, see
[Advanced: check the image's signature](#advanced-check-the-images-signature) at the end (it needs a terminal).

## 2. Write the SD card

1. Install **Raspberry Pi Imager** from <https://www.raspberrypi.com/software/> and start it.
2. **Choose Device:** your Pi model.
3. **Choose OS:** scroll to the bottom, **Use custom**, and pick the `fet-monitor-<version>-pi.img.xz` you downloaded.
4. **Choose Storage:** the SD card. Double-check it is the card, not another drive: it will be erased.
5. **Next.** When asked *"Would you like to apply OS customisation settings?"* choose **No**: the setup page does all
   of that.

Wait until Imager says it is done, then remove the card.

## 3. First start

Put the card in the Pi. If the Pi will use a cable, plug it into the club router now. Then connect the power and wait
about **2 minutes**.

## 4. The setup page (on your phone)

1. On the phone, open the WiFi settings and join the open network **`FeTMonitor-Setup-XXXX`**.
2. The setup page opens by itself (as in a hotel). If it does not, open a browser at `http://192.168.4.1/`.
3. Fill it in:
   - **This Pi:** a short name (e.g. `range`), the **country** and the **time zone** (shot times use it). The Pi's clock
     is taken from the phone if it has no internet.
   - **Range Control password:** for the page that manages targets, updates and the Pi itself. Use one you do not use
     anywhere else (the club network is not encrypted).
   - **First match director** (optional): a login for Match Control.
   - **Admin login:** only for someone who might need the Pi's command line one day. **Allow SSH** stays off unless
     you need it (it can be turned on later in Range Control).
   - **Network**, one of:
     - **Cable to the club router:** the page shows the address the Pi got. Keep it as a *fixed address* (recommended),
       or reserve it for the Pi in the router.
     - **Club WiFi:** choose it, enter its password and press **Test connection**. The setup network goes away for up to
       a minute while the Pi tries; then join `FeTMonitor-Setup-XXXX` again and reopen the page: it shows the result
       (or what went wrong, e.g. a wrong password). Keep the address as a *fixed address* (recommended).
     - **Its own range network:** the Pi makes a WiFi network (name and password of your choice) for the targets and
       phones. No router or internet is needed; the Pi is always `10.42.0.1`.
4. **Save settings.** The page shows the **address of FeT Monitor** and the **device token**. **Write both down**:
   every target needs them.
5. **Switch now.** The setup network goes away and the Pi uses its network. Put the phone back on that network (club
   WiFi, or the range network) and open the address you wrote down, e.g. `http://192.168.1.20/`.

If the Pi cannot use the network you chose (for example the cable is not plugged in), the setup network comes back
by itself: join it and correct the network.

## 5. Open FeT Monitor

On any phone, tablet or computer on the same network, open the address, for example `http://192.168.1.20/`.
(FeT Monitor answers on port 80 and on 8080; targets report to 8080, as their setup suggests.)
You see *All targets* (empty until a target reports).

## 6. Set up each target

**Easiest: the Pi's flash station.** Range Control → Flash station → *Set up a target step by step* walks you
through it with the target plugged into the Pi ([QUICKSTART.md, guide 2](QUICKSTART.md#2-your-first-target)). Without it,
using the target's own setup portal:

For each target (its WiFi bridge must already have FeT Monitor firmware; see `firmware/FLASHING.md`):

1. With the target off, make sure the WiFi module is plugged in. Switch the target **off and on three times
   quickly** (within a few seconds). This opens its setup portal.
2. On a phone, join the open WiFi network **`FeTMonitor-xxxxxx`** (older firmware: `freETarget-xxxxxx`). The setup page
   usually opens by itself; if not, browse to `http://192.168.4.1/`.
3. Enter:
   - **WiFi network** and **password** of the club network (2.4 GHz, WPA2; the module cannot use 5 GHz),
   - **Server address:** the Pi's IP address (not `range.local`),
   - **Server token:** the device token you wrote down.
4. Save. The target restarts, joins the club WiFi and appears on the FeT Monitor page within a minute.
   Fire a shot to check.

## 7. Later: the Pi itself, without a command line

- **Range Control → This Pi:** the Pi's name, time zone, clock (*Set from this device*, when it has no internet),
  network (cable, club WiFi, own range network; fixed address), SSH on or off, the admin password, **Restart** and
  **Shut down**. A new club WiFi is tried first: a wrong password changes nothing. If a new network does not come up
  within a minute, the Pi goes back to the previous one.
- **Shut down before unplugging the Pi:** pulling the power can damage the SD card.
- **A new place, or the WiFi changed:** if the Pi finds no network within 3 minutes of starting, the setup network
  `FeTMonitor-Setup-XXXX` comes back for the network settings only (passwords and logins are not changed there).
- **Updates:** Range Control → *Check for updates* → *Install*. The database is backed up first; if the new version
  does not start, the previous one comes back by itself.
- **The Pi's own software** (Raspberry Pi OS) updates itself every night at about 04:00 when no match is running and
  no shot arrived for 30 minutes, and restarts if an update needs it. *This Pi* shows when it was last updated and
  has **Update the Pi now**. A Pi on its own range network has no internet: connect it to the club network now and
  then (cable or club WiFi) and press Update the Pi now; the page warns after 30 days without an update.

## 7a. Flashing FeT Bridge from the Pi

A new FeT Bridge (an ESP-01 or ESP-01S) can get its firmware from the Pi itself: put it on a USB programmer (if the
programmer has a switch, set it to PROG or UART), plug it into a USB port of the Pi, open **Range Control → Flash
station**, press **Identify**, then **Install FeT Bridge**. The Pi uses the newest FeT Bridge image it has for that
module's flash size (*Check GitHub for FeT Bridge firmware* first if it has none). The first time, the module's
original firmware is saved (you can download it from the same page) and the chip is erased. Target boards (the
Arduino Mega and the ESP32 board) get their firmware here too: see 7b.

**Configure it at the same time** (FeT Bridge 0.3.0 and newer): fill in *Settings for the target* (WiFi name and
password, the target's name; this Pi's address is filled in) before pressing Install, and the module is set up over
USB right after the install: no setup WiFi needed. **Configure** sends the settings to a module that already runs
FeT Bridge 0.3.0 or newer.

**Which programmer?** We recommend an **auto-reset** ESP-01 programmer (CH340 with automatic download mode, usually
with a reset button): the Pi switches it between flashing and running by itself. A programmer with a **PROG/UART
switch** works too: PROG for Identify and Install; then press Configure, set the switch to UART, and unplug the
programmer and plug it in again within a minute and a half (the Pi waits for it).

**1 MB or 4 MB?** The original ESP-01 (1 MB) runs FeT Bridge on your own network. A 4 MB ESP-01S costs a few dollars
more and leaves room for remote management over HTTPS (planned), so buy 4 MB modules for new targets.

## 7b. FeT target firmware on a target board

**Always connect the target's 12 V supply.** A target board is built to run from its 12 V supply. Its USB port is for
flashing and setting it up, not for running it: on USB alone a board starts, lights its status LEDs and joins the
WiFi, so it looks fine, but its lights, paper drive and microphone circuits are not powered as designed. The status
LED for 12 V (the first of the three) is red when the 12 V is missing. Keep the 12 V connected while the board is on
USB, too.

The board's own firmware is installed from **Range Control → Flash station**: plug the board's USB into the Pi,
press **Identify**, then install. The first install saves the board's original firmware (it can be put back from the
same page) and gives the board its key. Fill in *Settings for the target* (WiFi name and password, the target's name)
to set up its WiFi over USB at the same time. Later updates go over WiFi from **Range Control → Firmware**.

## 7c. A home target on the range for a while

A target set up at home with deepTENS (deeptens.com/setup) reports to deepTENS, signed with its own key that deepTENS
holds. FeT Monitor does not take such a target as a guest. If the range needs it for a while (a target of its own has
failed, a match needs one more lane), the Range Manager makes it one of the range's targets, and the owner puts it back
afterwards. Both take a few minutes.

**At the range** (Range Manager):

1. Plug the target into the Pi: an ESP32 board by its USB-C port; for an Arduino Mega target, its Mega by USB *and*
   its ESP-01S WiFi module in a USB adapter (one after the other).
2. **Range Control → Flash station → Identify.** It already runs FeT firmware, so nothing is copied off it first.
3. Fill in *Settings for the target* with the range's WiFi and this Pi's address, then install (or **Reinstall**) and
   press **New key**. The target now signs for this Pi; the owner's key on it is replaced and kept nowhere.
4. Give it a lane in **Range Control → Targets**. It is an ordinary range target from now on.

**Afterwards** (the owner, at home): open **deeptens.com/setup** in Chrome or Edge, plug the target in and follow the
steps again: home WiFi, a new key made in the browser and kept by deepTENS. Its history on deepTENS stays as it was:
shots belong to the athletes who fired them, not to the target. Shots fired on it at the range count for an athlete
signed in on that lane, like any other.

Its settings (paper, lights, home WiFi) are not kept across the visit: the owner sets them again.

## 8. Rulebooks on the Pi

Each match follows one rulebook, and the Pi keeps a copy of each one FeT Monitor uses (ISSF, USA Shooting, CMP Air
Gun, CMP 3PAR, NRA Precision Air Rifle), so the book opens at the range without internet. The PDFs are the publishers'
copyright and are not part of FeT Monitor: the first time the server starts with internet access it downloads the
missing ones from the publishers' own sites into `/var/lib/fet-monitor/rulebooks/`. *Match Control → Rulebooks*
shows each copy (the edition FeT Monitor follows, or a different file), downloads one again, or takes a PDF you
upload from a laptop when the Pi has no internet. It also links to each publisher's rulebook page. To stop the
automatic download, add `--no-rulebook-download` to the `ExecStart` line of the service.


## 9. A TV display on a plain TV (FeT TV)

FeT Monitor's TV displays (Range Control → TV displays) open in any browser at `http://<Pi address>/<code>`. A TV
without a browser can show one through a second, small Raspberry Pi running **FeT TV**: it holds nothing secret (no
FeT Monitor, no database, no passwords except the club WiFi's), so it can sit behind the TV in a public room while
FeT Monitor stays somewhere safe.

**You need:** a Raspberry Pi **Zero 2 W, 3, 4 or 5** (not the original Pi Zero or Zero W: they cannot run the
browser), its power supply, a microSD card (8 GB or more), and an HDMI cable (a Pi Zero 2 W needs a mini-HDMI
adapter). Power the Pi from its own supply: a TV's USB socket is often too weak for a Pi 3 or later.

1. **Make a display** in Range Control → TV displays, if there is none yet, and note its 5-character **code**.
2. **Write the card** as in steps 1 and 2, but with **`fet-tv-<version>-pi.img.xz`** from the same release.
3. **Plug in** the card, the HDMI cable (TV on its HDMI input) and then the power. After about a minute the TV shows
   **Set up this TV display** with a QR code.
4. **Set it up from a phone:** scan the QR code (or join the WiFi `FeTTV-Setup-XXXX`); the setup page opens by itself
   (or browse to `http://192.168.4.1/`). Choose the country and time zone, the club WiFi (or a cable; the same
   network FeT Monitor is on), the **FeT Monitor's address** as Range Control shows it (e.g. `192.168.1.20`; port
   8080 unless you add another) and the display's **code**. You can also paste the display's whole address
   (`http://192.168.1.20:8080/K7M2Q`). The picture: 1920 × 1080 suits most TVs; 1280 × 720 for older ones.
5. **Test and start.** The setup network goes away for up to a minute while the TV joins the WiFi and asks FeT
   Monitor for the display. When it works, the TV shows the display; that is the confirmation. If not, the setup
   network comes back: join it again and the page says why (wrong WiFi password, FeT Monitor not answering, no
   display with that code). If FeT Monitor is simply off for now, **Start anyway**: the TV waits for it.

From then on the TV shows the display every time it is switched on. If FeT Monitor does not answer, the TV says so
(never a browser error page) and shows the display again as soon as it answers. What the display shows (which
targets, a scoreboard, which competition, dark or light) is changed in Range Control → TV displays, not on the TV.

**Changing the TV's settings** (another display, a new WiFi password, FeT Monitor moved): switch the Pi off as soon
as the TV shows its picture, two times in a row; at the third start the setup opens again with the settings it has.
If the TV finds no network for 3 minutes after it starts, the setup opens by itself.

The Pi writes almost nothing to its card while it runs, so switching it off with the TV is safe. FeT TV does not
update itself: write the card again with a newer `fet-tv` image when a release mentions FeT TV.

### 9a. FeT TV on a Pi that already runs Raspberry Pi OS

For someone comfortable with a terminal. Write **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager (in its
settings: a user name and password, and SSH on). A network cable is easiest: when the TV's setup network starts, the
Pi's WiFi is busy with it and an SSH session over WiFi ends. Download `fet-monitor-<version>.tar.gz` from the
release (it contains FeT TV), copy it to the Pi, then on the Pi:

    tar -xzf fet-monitor-<version>.tar.gz
    sudo bash fet-monitor-<version>/fettv/install.sh
    sudo reboot

It installs Chromium and cage (a few minutes), FeT TV and its two services, and keeps your login and SSH. After the
restart the TV shows **Set up this TV display**: continue at step 4 above. The logs (kept in memory, until the next
restart): `journalctl -b -u fet-tv -u fet-tv-kiosk`. To remove it: `sudo bash /path/to/fettv/install.sh --uninstall`.

---

## Advanced: install on a Raspberry Pi that already runs Raspberry Pi OS

For a Pi you set up yourself (Raspberry Pi OS Bookworm or Trixie, Lite or desktop). This needs the command line once.
On a Pi that already has a network, the setup network never appears (it opens only if the Pi starts without a
network), and *Range Control → This Pi* works as above.

### B1. Prepare the SD card

1. On your computer, install **Raspberry Pi Imager** from <https://www.raspberrypi.com/software/> and start it.
2. **Choose Device:** your Pi model.
3. **Choose OS:** *Raspberry Pi OS (other)* → **Raspberry Pi OS (Legacy, 32-bit) Lite**.
   (On a Pi 4 or 5 the 64-bit *Raspberry Pi OS Lite (Legacy)* also works. Pick a Bookworm-based image; FeT Monitor
   is tested on Bookworm.)
4. **Choose Storage:** the SD card. Double-check it is the card, not another drive: it will be erased.
5. Click **Next**. When asked *"Would you like to apply OS customisation settings?"* choose **Edit settings**.
   (Newer Imager versions show these as steps of a wizard; the settings are the same.)

### B2. Imager settings

On the **General** tab:

- **Hostname:** `range` (any short name; it is only a label).
- **Username and password:** choose them and write them down. You need them to log in.
- **Wireless LAN:** only if the Pi will not use a cable. Enter the network name and password, and set
  **Wireless LAN country** to your country.
- **Locale settings:** your **time zone** (important: shot times use it) and keyboard layout.

On the **Services** tab:

- Tick **Enable SSH** and choose **Use password authentication**.

Click **Save**, then **Yes** to apply the settings, and **Yes** to write the card. Wait until Imager says it is done,
then remove the card.

### B3. First boot

Put the card in the Pi, connect the network cable (if used) and then the power. Wait **2 to 3 minutes**: the first
start sets everything up and may restart once on its own.

### B4. Find the Pi's address and fix it

1. Open the router's admin page and find the list of connected devices (often called *Clients*, *DHCP leases* or
   *Attached devices*). Look for the hostname you chose (`range`). Note its IP address, for example `192.168.1.20`.
2. In the router, add a **DHCP reservation** (also called *address reservation* or *manual assignment*) for that
   device, so the Pi always gets the same address.

Why this matters: each target is told the Pi's **IP address** and sends its shots there. Names like `range.local`
did not work reliably on club networks in testing, so the targets need a number that never changes.

### B5. Log in to the Pi

On your computer open a terminal (Windows: *PowerShell*; Mac: *Terminal*) and type:

    ssh <your username>@<Pi IP>

The first time, answer `yes` to the question about the key fingerprint, then type the Pi password (nothing is shown
while you type; that is normal).

### B6. Update the Pi

    sudo apt update && sudo apt full-upgrade -y
    sudo reboot

Wait a minute, then log in again as in step B5.

### B7. Download and check FeT Monitor

Open <https://github.com/seriouslyjeez/fet-monitor/releases/latest> (always the newest FeT Monitor release; its
tag is `v<version>`, for example `v0.6.24`). Download its three
files on the Pi, replacing `0.6.24` with that version:

    cd ~
    V=0.6.24
    wget https://github.com/seriouslyjeez/fet-monitor/releases/download/v$V/fet-monitor-$V.tar.gz
    wget https://github.com/seriouslyjeez/fet-monitor/releases/download/v$V/SHA256SUMS
    wget https://github.com/seriouslyjeez/fet-monitor/releases/download/v$V/SHA256SUMS.sig

**Check that the release really comes from the FeT Monitor author** (the signature), then that the download is
complete (the checksum). First save the author's public key in a file named `signers` (one line; copy it exactly):

    echo 'release@fet-monitor namespaces="fet-monitor-release" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICZo2o3OYW8M4gMSQXrY0/dBfgHDD5kQykvSefZcm5te' > signers

Then:

    ssh-keygen -Y verify -f signers -I release@fet-monitor -n fet-monitor-release -s SHA256SUMS.sig < SHA256SUMS
    sha256sum -c SHA256SUMS

The first command must print `Good "fet-monitor-release" signature for release@fet-monitor with ED25519 key
SHA256:X50vi9/xw7zvNVO6SyaLsVb7yWCg/Uoe2Yy0am0J6B8`; the second `fet-monitor-0.6.24.tar.gz: OK` (with your version). **If either prints anything else,
stop** and do not install: delete the files and ask for help.

Where the key comes from matters: it is printed here, in the repository's `fetserver/release_signers`, and every
installed FeT Monitor shows the same file. If you can, compare the fingerprint above with one from a second source
(for example a printout from the club or the author).

> **While the repository is private** the download links above only work for its owner. Copy the three files
> from your computer instead: `scp fet-monitor-$V.tar.gz SHA256SUMS SHA256SUMS.sig <your username>@<Pi IP>:`

Do **not** install from a command that pipes a download straight into `sudo bash`. Always download, check, then run.

### B8. Install

    tar -xzf fet-monitor-$V.tar.gz
    cd fet-monitor-$V
    sudo ./install.sh

The installer checks the system, installs FeT Monitor and starts it. Along the way:

- It asks for a **Range Control password** (twice). Range Control is the page for removing, banning and updating
  targets. Choose a password you do not use anywhere else: the club network is not encrypted, so it could be
  overheard there. Write it down.
- At the end it prints a box with the **web address** and the **device token**. **Write the token down**: every
  target needs it.

If anything fails, the installer stops with a message saying which step failed. See *Troubleshooting* below.

### B9. Open FeT Monitor

On any phone, tablet or computer on the same network, open a browser at:

    http://<Pi IP>/

(or `http://<Pi IP>:8080/`: both work; targets use 8080.) You should see the FeT Monitor page with *All targets* (empty until a target reports).

### B10. Optional: automatic security updates

    sudo apt install -y unattended-upgrades

This keeps the Pi's own software patched (`openssh-client`, which checks release signatures, is part of it).
FeT Monitor itself is updated separately:

- **From Range Control**: *Check for updates* shows the newest signed release and its notes; *Install* backs up the
  database, installs it and restarts. If the new version does not start, the previous one comes back by itself.
- **By hand:** download, check and unpack a newer release as in steps B7 and B8, and run its `sudo ./install.sh`.
  Re-running the installer is the upgrade: it keeps the database, the device token and the password.

---

## Advanced: check the image's signature

For someone comfortable with a terminal (Mac or Linux). From the same release's **Assets**, download
`IMAGE-SHA256SUMS` and `IMAGE-SHA256SUMS.sig` next to the image, then in a terminal:

    cd ~/Downloads
    echo 'release@fet-monitor namespaces="fet-monitor-release" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICZo2o3OYW8M4gMSQXrY0/dBfgHDD5kQykvSefZcm5te' > signers
    ssh-keygen -Y verify -f signers -I release@fet-monitor -n fet-monitor-release -s IMAGE-SHA256SUMS.sig < IMAGE-SHA256SUMS
    shasum -a 256 -c --ignore-missing IMAGE-SHA256SUMS

The first command must print `Good "fet-monitor-release" signature`, the second `OK` for the image you downloaded
(the list also holds the other image: the FeT Monitor one and the FeT TV one). If not, do not use the image.
The key line is the same as in step B7; its fingerprint is `SHA256:X50vi9/xw7zvNVO6SyaLsVb7yWCg/Uoe2Yy0am0J6B8`.

---

## Troubleshooting

**Is it running? What does the log say?**

    systemctl status fet-monitor
    journalctl -u fet-monitor -n 50 --no-pager
    journalctl -u fet-monitor -f              # follow live; Ctrl+C to stop

`active (running)` is good. To restart it: `sudo systemctl restart fet-monitor`.

**The page does not open.**

- Check the address: `hostname -I` on the Pi prints it. Use `http://`, not `https://`. If `http://<Pi IP>/` does not
  open but `http://<Pi IP>:8080/` does, port 80 is taken (the setup page uses it while it is open) or blocked.
- Check the server answers on the Pi itself: `curl http://127.0.0.1:8080/api/v1/health` should print `"ok": true`.
  If it does, the problem is the network: is your phone on the same network (not a guest network, not mobile data)?
  Some routers isolate WiFi clients ("AP isolation" / "client isolation"); turn that off for the club network.
- If it does not, look at the log (above).

**Lost the device token.** It is stored on the Pi:

    sudo cat /var/lib/fet-monitor/device_token

**Lost the Range Control password.** Set a new one (everyone logged in is logged out):

    cd ~/fet-monitor-$V && sudo ./install.sh --reset-password

or, without the release folder:

    sudo -u fet-monitor python3 -m fetserver set-password --data-dir /var/lib/fet-monitor

(run the second form from `/opt/fet-monitor`: `cd /opt/fet-monitor` first).

**Restore the database from a backup.** A backup is made every night at 03:30 in `/var/backups/fet-monitor`
(the newest 14 are kept). To go back to one:

    ls -l /var/backups/fet-monitor                     # pick one, e.g. fet-20261025-033000.db
    sudo systemctl stop fet-monitor
    sudo mv /var/lib/fet-monitor/fetserver.db /var/lib/fet-monitor/fetserver.db.broken
    sudo rm -f /var/lib/fet-monitor/fetserver.db-wal /var/lib/fet-monitor/fetserver.db-shm
    sudo cp /var/backups/fet-monitor/fet-20261025-033000.db /var/lib/fet-monitor/fetserver.db
    sudo chown fet-monitor:fet-monitor /var/lib/fet-monitor/fetserver.db
    sudo systemctl start fet-monitor

Shots fired after that backup are lost from the database unless the targets still have them queued.
The server refuses to start if its database fails its integrity check; the log then says so, and restoring a
backup as above is the fix.

**Remove FeT Monitor.** `sudo ./install.sh --uninstall` removes the program and service but keeps the database,
backups, token and password (re-running the installer brings everything back).
`sudo ./install.sh --uninstall --purge` also deletes all data, after asking you to type `DELETE`.

**An ESP32 target keeps going offline, or its reports fail.** Check that its 12 V supply is connected (the first
status LED is green; 7b). Range Control → Targets → the target → *Device* shows its WiFi signal, how many of
its reports failed and how, and why it last started.

**The setup network `FeTMonitor-Setup-XXXX` does not appear.** Wait 3 minutes after power-on. It appears on the
first start of a new card, and later only when the Pi finds no network. If the Pi still has its network (for example
the cable is plugged in), it does not appear: open FeT Monitor at its address and use *Range Control → This Pi*.

**The setup page does not open by itself.** Open a browser at `http://192.168.4.1/` while joined to the setup network.
Some phones ask whether to *stay connected* to a network without internet: answer yes.
