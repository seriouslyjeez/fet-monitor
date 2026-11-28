#!/bin/bash -e
# Inside the image: FeT TV through its own installer (the same steps as on a running Pi; --image: no apt, the packages
# came from 00-packages; SSH off; nothing started). The FeT Monitor server itself is NOT installed: no database, no
# device token, no passwords. The first start opens the setup network FeTTV-Setup-XXXX.
cd /tmp/fet-monitor
bash ./fettv/install.sh --image
cd /
rm -rf /tmp/fet-monitor
# pi-gen's build user (the workflow's username) had a throwaway password: locked, expired, no shell
if id fetimage >/dev/null 2>&1; then
  usermod --lock --expiredate 1 --shell /usr/sbin/nologin fetimage
fi
