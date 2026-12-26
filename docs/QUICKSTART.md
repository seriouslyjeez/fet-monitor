# FeT Monitor quick start

Four short guides for a club volunteer. Each fits on a page; the full details are in [INSTALL.md](INSTALL.md).

1. [FeT Monitor on the range in 30 minutes](#1-fet-monitor-on-the-range-in-30-minutes)
2. [Your first target](#2-your-first-target)
3. [Linking the range to deepTENS](#3-linking-the-range-to-deeptens)
4. [A TV display on a plain TV](#4-a-tv-display-on-a-plain-tv)

---

## 1. FeT Monitor on the range in 30 minutes

**You need:** a Raspberry Pi 3, 4 or 5 with its power supply, a microSD card (16 GB or more), a computer with an SD
card reader, and a phone.

1. **Write the card.** Download `fet-monitor-<version>-pi.img.xz` from the
   [latest release](https://github.com/seriouslyjeez/fet-monitor/releases/latest) and write it with
   Raspberry Pi Imager ("Use custom"). Details: [INSTALL.md, steps 1-2](INSTALL.md#1-download-the-fet-monitor-image).
2. **Start the Pi.** Card in, a network cable if you use one, then power. Wait about 2 minutes.
3. **Set it up from your phone.** Join the open WiFi network `FeTMonitor-Setup-XXXX`; the setup page opens by itself
   (or browse to `http://192.168.4.1/`). Choose a **Range Control password**, the time zone, and the network: a cable,
   the club WiFi, or the Pi's own range network (no router needed). **Save settings**, and write down the
   **address** it shows.
4. **Open FeT Monitor.** Put the phone back on the range network and open the address, for example
   `http://192.168.1.20/`. Use the IP address: names ending in `.local` do not work on most club networks.
5. **Sign in** (menu, **Staff sign in**) as `admin` with the password from step 3, then open **Range Control**. From here you set up targets
   ([guide 2](#2-your-first-target)), firmware, TV displays, staff logins and the Pi itself.

**WiFi at the firing line is a requirement:** targets and shot monitors need -50 dBm or better, usually from an access
point or extender right by the line ([INSTALL.md](INSTALL.md#wifi-at-the-firing-line-required)).

**Shut the Pi down from Range Control → This Pi** before you unplug it: pulling the power can damage the SD card.

## 2. Your first target

The Pi has a **flash station**: plug a target (or its WiFi module) into one of the Pi's USB ports, and the Pi
installs the firmware, gives the target its own key, and connects it to the range WiFi. No computer needed.

1. In **Range Control → Flash station**, choose your target under **Set up a target step by step**:
   - **Arduino Mega target:** a blue Arduino Mega board with a small WiFi module on top (most freETarget-compatible
     targets). You also need a USB programmer for the WiFi module (ESP-01); one with automatic download mode needs
     no hands, one with a PROG / UART switch works too.
   - **ESP32 target:** one board with a USB-C socket and a chip marked ESP32-S3.
2. Follow the steps. Each step shows only what it needs, and the progress of what the Pi is doing:
   - *Connect the target:* switch it on (12 V) and plug its USB cable into the Pi; press **Identify**.
   - *Install:* press **Install**. A first install saves the board's original firmware first (it can be put back),
     then writes and checks the new firmware and gives the target its key.
   - *WiFi:* fill in the range WiFi's name and password (a 2.4 GHz network) once; Install sends them.
   - *Mega targets only:* the WiFi module comes out (target **off**), goes into the programmer for its own install,
     then back in (target still off, the same way round).
3. **Test:** switch the target on and fire a shot. The last step lists the targets reporting now. A yellow dot
   (*No 12 V*) means an ESP32 target is running from USB alone: connect its 12 V supply.
4. **Put it on a lane:** Range Control → Targets.
5. **Give the lane a display (recommended).** A CYD lane display (Range Control → Flash station, then Lane displays)
   shows the shooter their shots, score and buttons at the firing point. Phones on the line distract shooters (first
   range day, 2026-11-22): with a display at every firing point, phones are only needed to sign in, then put away.
   Range Control → Lane displays lists the lanes that have none.

A target set up at home on deepTENS, or at another range, comes to your range the same way: run the steps (it gets
your range's WiFi and a new key). Its owner sets it up again at home afterwards.

## 3. Linking the range to deepTENS

Linking is optional: FeT Monitor runs a range on its own. Linked, your range's matches and results go to
deeptens.com, athletes sign in at a lane with their deepTENS account, and the range can host virtual matches.
Shooting never waits for the internet: what is for deepTENS waits on the Pi while the internet is down.

1. On deeptens.com, the **Range Manager** signs up. Staff sign in with a code sent by email (or a passkey); a Range Manager can require a passkey or an authenticator app (the range's page, Staff sign-in).
2. In FeT Monitor, open **Range Control → This Pi → deepTENS** and press **Link to deepTENS**. It shows a short
   **code** and a QR code.
3. On a phone or computer with internet, open the address it shows (or scan the code), sign in as the Range Manager,
   choose your range (or create it), and enter the code.
4. FeT Monitor says **Linked**. On deeptens.com, give your members their roles: Match Director, Range Officer, Coach.

**Signing in.** Staff and coaches sign in once (menu, **Staff sign in**). Their picture at the top right then lists what
their roles allow, and **Sign out**. The roles:
Range manager (who may also coach), Match director, Range officer, Coach. On a linked range they can sign in with deepTENS. Someone with no
role yet presses **Ask the Range Manager for access** there; the Range Manager gives the roles on the range's page at
deeptens.com. The Pi's own users and `admin` keep working when deepTENS or the internet is down.

## 4. Coaching at the lanes

A coach can follow a lane from their phone: see the shots, put sight clicks on the lane, switch between practice and
sighters, start a new series or an ammo test, and look back at earlier series. It is not available during a match.

1. **Add the coach.** On the Pi: **Range Control → Staff**, add a user with the **Coach** role (one user can hold
   several roles); the coach signs in and opens **Coaching** in FeT Monitor's menu. With deepTENS: the Range Manager gives the **Coach** role on the range's
   page at deeptens.com; the coach then opens **Your ranges → Coach at the lanes** (needs the range's internet).
2. The coach presses **Ask** on a lane. The shooter answers **Yes** or **No** on the lane's display. A lane without a
   display is answered on the lane page or the signed-in athlete's phone.
3. Either side can end it (**End coach** on the display, **End coaching** on the coach's page). It also ends after 30
   minutes with no shot and no coach action, when the athlete changes, and when a match starts.

A coach sees the signed-in athlete's past series; with nobody signed in, only the lane's series since they connected.
An athlete **under 13** who is signed in takes only a coach their parent approved on deepTENS. A child who shoots
without signing in cannot be recognised. A lane display needs FeT Display 0.4.0 or later.

## 5. A TV display on a plain TV

A TV with an HDMI socket and no browser shows a TV display through a second Raspberry Pi (Zero 2 W, 3, 4 or 5)
running **FeT TV**. It holds nothing secret, so it can stay behind the TV; FeT Monitor stays where it is.

1. In **Range Control → TV displays**, make a display and note its 5-character **code**.
2. Write **`fet-tv-<version>-pi.img.xz`** (same release page as FeT Monitor) to a card, put it in the Pi, connect the
   TV by HDMI and switch on. The TV shows **Set up this TV display** with a QR code.
3. Scan the QR code with a phone (it joins `FeTTV-Setup-XXXX`); the setup page opens. Choose the club WiFi, type
   FeT Monitor's address (e.g. `192.168.1.20`) and the code, and press **Test and start**.
4. The TV shows the display. Every time it is switched on afterwards, it comes back to it by itself.

To change its settings later, switch the Pi off as soon as the TV shows its picture, two times in a row; the third
start opens the setup again. Details: [INSTALL.md section 9](INSTALL.md#9-a-tv-display-on-a-plain-tv-fet-tv).
