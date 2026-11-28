#!/bin/bash -e
# The unpacked FeT Monitor release (the workflow puts it in files/fet-monitor) into the image, for 02-run-chroot.sh.
# FeT TV is part of that release (fettv/, with the fetsetup and fetserver code it uses).
[ -f files/fet-monitor/fettv/__main__.py ] || { echo "files/fet-monitor (with fettv/) is missing: build the release first"; exit 1; }
install -d "${ROOTFS_DIR}/tmp/fet-monitor"
cp -a files/fet-monitor/. "${ROOTFS_DIR}/tmp/fet-monitor/"
