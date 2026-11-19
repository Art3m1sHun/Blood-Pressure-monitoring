#!/usr/bin/env bash
#
# Runtime tuning for the real-time ECG/PPG pipeline on a Raspberry Pi Zero 2 W.
#
#   sudo scripts/rt_setup.sh apply     disable idle services, tmpfs for logs/tmp,
#                                      sysctl, performance governor, IRQ steering
#   sudo scripts/rt_setup.sh status    show what is in effect
#   sudo scripts/rt_setup.sh revert    undo the files/units this script created and
#                                      re-enable the services it disabled
#
# Does NOT touch /boot/firmware/config.txt or cmdline.txt: a bad edit there can
# stop the board booting, so those are applied by hand (docs/rt_blueprint.md).
#
# Deliberately left alone: ssh, NetworkManager, wpa_supplicant, the bp-monitor
# service, and the USB-gadget serial console (dwc2, g_serial, serial-getty@ttyGS0).
#
# Effects to know about:
#  * /var/log and /tmp become RAM disks: logs, including `journalctl -u bp-monitor`
#    history and crash traces, are LOST at every reboot.
#  * All four cores share ONE cpufreq policy on this SoC, so "performance" applies
#    to every core, not just the isolated ones.

set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }

STAMP="# rt_setup.sh"
FSTAB=/etc/fstab
SYSCTL=/etc/sysctl.d/99-rt.conf
JOURNAL=/etc/systemd/journald.conf.d/99-rt-volatile.conf
GOV_UNIT=/etc/systemd/system/rt-governor.service
IRQ_UNIT=/etc/systemd/system/rt-irq-affinity.service
IRQ_SCRIPT=/usr/local/sbin/rt-irq-affinity.sh
STATE=/var/lib/rt_setup.disabled     # services this script disabled (kept on disk, not tmpfs)

# Not essential for headless acquisition.  Only units that exist are touched.
SERVICES=(bluetooth hciuart avahi-daemon avahi-daemon.socket ModemManager triggerhappy
          packagekit udisks2 rpcbind rpcbind.socket nfs-blkmap
          apt-daily.timer apt-daily-upgrade.timer man-db.timer e2scrub_all.timer fstrim.timer)

unit_exists() { systemctl cat "$1" >/dev/null 2>&1; }

apply() {
    mkdir -p "$(dirname "$STATE")"; touch "$STATE"   # keep earlier entries on a re-run

    echo "== services"
    for s in "${SERVICES[@]}"; do
        unit_exists "$s" || continue
        if systemctl is-enabled "$s" >/dev/null 2>&1 || systemctl is-active "$s" >/dev/null 2>&1; then
            echo "$s" >> "$STATE"
            systemctl disable --now "$s" >/dev/null 2>&1
            systemctl mask "$s" >/dev/null 2>&1
            echo "   disabled $s"
        fi
    done

    echo "== tmpfs (fstab)"
    if ! grep -q "$STAMP" "$FSTAB"; then
        cp -a "$FSTAB" "$FSTAB.rt_setup.bak"
        cat >> "$FSTAB" <<EOF
$STAMP: RAM disks to spare the SD card (contents lost on reboot)
tmpfs /tmp     tmpfs defaults,noatime,nosuid,nodev,size=48m,mode=1777 0 0
tmpfs /var/log tmpfs defaults,noatime,nosuid,nodev,size=24m,mode=0755 0 0
EOF
        if ! mount -a 2>/tmp/rt_mount.err; then
            echo "   mount -a failed, restoring fstab:"; cat /tmp/rt_mount.err
            cp -a "$FSTAB.rt_setup.bak" "$FSTAB"; exit 1
        fi
    fi
    mkdir -p "$(dirname "$JOURNAL")"
    printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' > "$JOURNAL"
    systemctl restart systemd-journald

    echo "== sysctl"
    cat > "$SYSCTL" <<'EOF'
# Swap on this board is zram (compressed RAM), so a very low swappiness would
# only starve the page cache; 20 keeps the model resident without thrashing.
vm.swappiness = 20
vm.vfs_cache_pressure = 50
# Fewer, larger SD writes.
vm.dirty_writeback_centisecs = 1500
vm.dirty_expire_centisecs = 3000
# The watchdog interrupts add jitter on the RT cores.
kernel.nmi_watchdog = 0
kernel.watchdog = 0
EOF
    sysctl --system >/dev/null

    echo "== governor"
    cat > "$GOV_UNIT" <<'EOF'
[Unit]
Description=Fixed CPU governor for the RT pipeline
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/sh -c 'for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > $g; done'
[Install]
WantedBy=multi-user.target
EOF

    echo "== IRQ steering"
    cat > "$IRQ_SCRIPT" <<'EOF'
#!/bin/sh
# Everything on cores 0-1, except the I2C controller IRQ on core 2 (the producer
# thread), so its completion wake-up needs no cross-core IPI.
for f in /proc/irq/[0-9]*/smp_affinity; do echo 3 > "$f" 2>/dev/null; done
irq=$(awk '/i2c/ {sub(":","",$1); print $1; exit}' /proc/interrupts)
[ -n "$irq" ] && echo 4 > "/proc/irq/$irq/smp_affinity" 2>/dev/null
exit 0
EOF
    chmod 755 "$IRQ_SCRIPT"
    cat > "$IRQ_UNIT" <<EOF
[Unit]
Description=Steer IRQs away from the RT cores
After=multi-user.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$IRQ_SCRIPT
[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
    systemctl enable --now rt-governor.service rt-irq-affinity.service
    status
}

status() {
    echo "-- governor : $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)  clock $(vcgencmd measure_clock arm 2>/dev/null)"
    echo "-- swappiness: $(sysctl -n vm.swappiness)"
    echo "-- tmpfs    : $(findmnt -n -o TARGET,FSTYPE,SIZE /tmp /var/log 2>/dev/null | tr '\n' ';')"
    echo "-- disabled : $(cat "$STATE" 2>/dev/null | tr '\n' ' ')"
    irq=$(awk '/i2c/ {sub(":","",$1); print $1; exit}' /proc/interrupts)
    [ -n "$irq" ] && echo "-- i2c IRQ $irq affinity mask: $(cat /proc/irq/$irq/smp_affinity)"
    echo "-- memory   : $(free -m | awk 'NR==2{print $3" MB used, "$7" MB available"}')"
}

revert() {
    systemctl disable --now rt-governor.service rt-irq-affinity.service 2>/dev/null
    rm -f "$GOV_UNIT" "$IRQ_UNIT" "$IRQ_SCRIPT" "$SYSCTL" "$JOURNAL"
    if [ -f "$FSTAB.rt_setup.bak" ] && grep -q "$STAMP" "$FSTAB"; then
        cp -a "$FSTAB.rt_setup.bak" "$FSTAB"; echo "fstab restored (reboot to drop the tmpfs mounts)"
    fi
    if [ -f "$STATE" ]; then
        while read -r s; do
            [ -n "$s" ] && { systemctl unmask "$s" 2>/dev/null; systemctl enable --now "$s" 2>/dev/null; }
        done < "$STATE"
        rm -f "$STATE"
    fi
    systemctl daemon-reload; sysctl --system >/dev/null
    echo "reverted"
}

case "${1:-}" in
    apply)  apply ;;
    status) status ;;
    revert) revert ;;
    *) sed -n '3,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
