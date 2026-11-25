#!/usr/bin/env bash
#
# Shorten the time from power-on to the first measurement on the Pi Zero 2 W.
#
#   sudo scripts/boot_speed.sh apply     start bp-monitor early, drop unused boot services
#   sudo scripts/boot_speed.sh status    boot timing and what is in effect
#   sudo scripts/boot_speed.sh revert    undo everything this script did
#
# What it does:
#  1. bp-monitor no longer waits for multi-user.target (which pulled in wayvnc and
#     NetworkManager, ~9 s).  It starts once the filesystems are mounted, and
#     waits up to 10 s for /dev/i2c-1.  The OLED boot screen appears at that point.
#  2. cloud-init is disabled (/etc/cloud/cloud-init.disabled).  It only does
#     first-boot setup (user, hostname, Wi-Fi from the imager), already done.
#  3. wayvnc and wayvnc-control are disabled: the board runs without a desktop.
#  4. NetworkManager-wait-online is disabled: nothing we keep needs the network
#     to be up before it starts.  NetworkManager itself still runs.
#
# Not touched: ssh, NetworkManager, wpa_supplicant, serial-getty@ttyGS0 and the
# USB-gadget modules (dwc2, g_serial).
#
# Caveat: the Pi has no battery clock, so right after power-on the date is the one
# saved at the last shutdown until NTP syncs.  bp-monitor already started before
# NTP on every boot, so session timestamps were never reliable at the start; this
# makes it earlier, not new.

set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }

UNIT=/etc/systemd/system/bp-monitor.service
STATE=/var/lib/boot_speed.disabled
MARK="boot_speed.sh"
SERVICES=(wayvnc.service wayvnc-control.service NetworkManager-wait-online.service)

# systemd has no end-of-line comments (the text would become extra arguments), so the marker
# sits on its own comment line above the command.
WAIT_LINE="# $MARK: wait for the I2C node before starting\nExecStartPre=/bin/sh -c 'for n in \$(seq 1 50); do [ -e /dev/i2c-1 ] && exit 0; sleep 0.2; done; echo \"no /dev/i2c-1\" >&2; exit 1'"

status() {
    systemd-analyze 2>&1 | head -1
    echo "bp-monitor first started at: $(systemctl show bp-monitor -p ActiveEnterTimestampMonotonic --value | awk '{printf "%.1f s after kernel start", $1/1e6}')"
    echo "unit After= : $(grep -m1 '^After=' "$UNIT")"
    echo "cloud-init  : $([ -e /etc/cloud/cloud-init.disabled ] && echo disabled || echo enabled)"
    for s in "${SERVICES[@]}"; do echo "$s: $(systemctl is-enabled "$s" 2>&1)"; done
}

apply() {
    [ -f "$UNIT" ] || { echo "$UNIT not found: install the service first (scripts/install_service.sh)." >&2; exit 1; }
    touch "$STATE"

    if ! grep -q "$MARK" "$UNIT"; then
        cp -a "$UNIT" "$UNIT.boot_speed.bak"
        # Start after the filesystems, not after the whole multi-user target.
        sed -i 's/^After=multi-user.target$/After=local-fs.target systemd-modules-load.service/' "$UNIT"
        # Wait for the I2C node (udev creates it a moment after the module loads).
        awk -v line="$WAIT_LINE" '{print} /^ExecStartPre=\+/ && !done {print line; done=1}' "$UNIT" > "$UNIT.new" \
            && mv "$UNIT.new" "$UNIT"
        echo "patched $UNIT (backup: $UNIT.boot_speed.bak)"
    fi

    touch /etc/cloud/cloud-init.disabled
    for s in "${SERVICES[@]}"; do
        systemctl cat "$s" >/dev/null 2>&1 || continue
        grep -qx "$s" "$STATE" || echo "$s" >> "$STATE"
        systemctl disable --now "$s" >/dev/null 2>&1
        systemctl mask "$s" >/dev/null 2>&1
        echo "disabled $s"
    done

    systemctl daemon-reload
    systemd-analyze verify "$UNIT" 2>&1 | grep -v "^$" | head -5
    echo "Applied. Takes effect at the next boot (the running service is not restarted)."
}

revert() {
    if [ -f "$UNIT.boot_speed.bak" ]; then
        cp -a "$UNIT.boot_speed.bak" "$UNIT"
        rm -f "$UNIT.boot_speed.bak"
        echo "restored $UNIT"
    fi
    rm -f /etc/cloud/cloud-init.disabled
    if [ -f "$STATE" ]; then
        while read -r s; do
            [ -n "$s" ] && { systemctl unmask "$s" 2>/dev/null; systemctl enable "$s" 2>/dev/null; }
        done < "$STATE"
        rm -f "$STATE"
    fi
    systemctl daemon-reload
    echo "Reverted. Takes effect at the next boot."
}

case "${1:-}" in
    apply)  apply ;;
    status) status ;;
    revert) revert ;;
    *) sed -n '3,6p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
