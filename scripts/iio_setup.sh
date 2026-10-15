#!/usr/bin/env bash
#
# One-time-per-boot privileged setup for bin/sensor_iio.
#
#   sudo scripts/iio_setup.sh
#
# Loads the IIO modules, creates the 125 Hz hrtimer trigger, and hands the
# sysfs attributes sensor_iio writes (plus /dev/iio:deviceN) to group "i2c"
# so the sensor itself runs unprivileged.  Re-run after a reboot or after the
# ADC is rebound; sysfs permissions do not persist.
#
# It does NOT load the ADS1115 device-tree overlay.  Add to
# /boot/firmware/config.txt and reboot:
#
#   dtoverlay=ads1115,cha_enable,cha_cfg=5
#
# cfg 5 = AIN1 vs GND (the PPG input bin/sensor reads); the overlay's default
# gain (±4.096 V) and data rate (860 SPS) match bin/sensor.  It appears as
# in_voltage1.  The driver buffers only ONE channel, so --iio is PPG-only and
# the ECG column is sent as 0.  Once the kernel driver owns the chip, bin/sensor
# can no longer open it over /dev/i2c: use one or the other.
#
# Environment: BP_IIO_GROUP (i2c), BP_IIO_TRIGGER (bpmon-hrtimer),
#              BP_IIO_DEVICE (ads1115).

set -euo pipefail

GROUP="${BP_IIO_GROUP:-i2c}"
TRIGGER="${BP_IIO_TRIGGER:-bpmon-hrtimer}"
DEVICE="${BP_IIO_DEVICE:-ads1115}"
IIO=/sys/bus/iio/devices
CONFIGFS=/sys/kernel/config

if [ "$(id -u)" -ne 0 ]; then
    echo "Needs root: sudo $0" >&2
    exit 1
fi

for m in industrialio-triggered-buffer iio-trig-hrtimer ti-ads1015; do
    modprobe "$m"
done

mountpoint -q "$CONFIGFS" || mount -t configfs none "$CONFIGFS"

# The hrtimer trigger is created by mkdir in configfs; EEXIST on a re-run is fine.
mkdir -p "$CONFIGFS/iio/triggers/hrtimer/$TRIGGER"

find_iio() {   # find_iio <prefix> <name> -> path
    local d
    for d in "$IIO"/"$1"*; do
        [ -r "$d/name" ] && [ "$(cat "$d/name")" = "$2" ] && { echo "$d"; return 0; }
    done
    return 1
}

if ! DEV_DIR="$(find_iio iio:device "$DEVICE")"; then
    echo "No IIO device '$DEVICE'. Is the overlay in config.txt (see the header" >&2
    echo "of this script), the board rebooted, and the ADC wired at 0x48?" >&2
    exit 1
fi

TRIG_DIR="$(find_iio trigger "$TRIGGER")" || {
    echo "Trigger '$TRIGGER' did not appear under $IIO" >&2
    exit 1
}

grant() {
    local f
    for f in "$@"; do
        [ -e "$f" ] || continue
        chgrp "$GROUP" "$f"
        chmod g+w "$f"
    done
}

grant "$TRIG_DIR/sampling_frequency" \
      "$DEV_DIR/buffer/enable" \
      "$DEV_DIR/buffer/length" \
      "$DEV_DIR/trigger/current_trigger" \
      "$DEV_DIR/current_timestamp_clock" \
      "$DEV_DIR"/in_voltage*_sampling_frequency \
      "$DEV_DIR"/scan_elements/*_en

NODE="/dev/$(basename "$DEV_DIR")"
chgrp "$GROUP" "$NODE"
chmod g+r "$NODE"

echo "IIO ready: $DEV_DIR + $TRIG_DIR, writable by group $GROUP, node $NODE"
echo "Run: ./blood_pressure --iio   (or bin/sensor_iio <ip> <port>)"
