#!/bin/sh
#
# First step of the monitor at power-on: CPU clock, I2C bus, OLED start screen.
#
# scripts/install_service.sh copies this to /usr/local/lib/bp-monitor/, where
# bp-monitor-prepare.service runs it as root. It runs next to the root filesystem check, so by
# the time ./blood_pressure may write to the disk the bus is up and the ADS1115 answers.

HERE="$(dirname "$0")"

# A fixed clock keeps the 125 Hz sampling steady.
for g in /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do
    echo performance > "$g"
done

# udev loads the same modules and sets the same permissions, but seconds later.
modprobe -a i2c-bcm2835 i2c-dev
chgrp i2c /dev/i2c-1 && chmod 660 /dev/i2c-1

# The picture tools/oled_display.py opens with. No display connected is fine.
if [ -s "$HERE/oled_boot.txt" ]; then
    while read -r message; do
        # shellcheck disable=SC2086  # each line is a list of arguments
        i2ctransfer -y $message 2> /dev/null || break
    done < "$HERE/oled_boot.txt"
fi

# The /dev node appears before the ADS1115 reads reliably. Never fatal: after 10 s the monitor
# starts anyway, and ./blood_pressure keeps restarting the sensor.
command -v i2cget > /dev/null || exit 0
read -r now _ < /proc/uptime
give_up=$((${now%.*} + 10))
until i2cget -y 1 0x48 0x01 w > /dev/null 2>&1; do
    # By the clock, not by counting tries: on a hung bus every try takes a second.
    read -r now _ < /proc/uptime
    if [ "${now%.*}" -ge "$give_up" ]; then
        echo "ADS1115 not answering yet, starting anyway" >&2
        break
    fi
    sleep 0.1
done
exit 0
