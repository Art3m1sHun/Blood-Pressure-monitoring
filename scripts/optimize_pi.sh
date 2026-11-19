#!/usr/bin/env bash
#
# Free RAM and CPU on a Raspberry Pi Zero 2 W (415 MB) by disabling services
# the blood-pressure monitor does not use.
#
#   sudo scripts/optimize_pi.sh          disable them
#   sudo scripts/optimize_pi.sh restore  enable them again
#
# Kept: ssh, NetworkManager, wpa_supplicant, wayvnc, lightdm, cron.
# Disabled: PackageKit (software updater), Avahi (mDNS), Bluetooth, NFS/rpcbind,
# udisks2 (USB auto-mount), ModemManager.
# Effective immediately; restore re-enables them.

set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }

SERVICES=(packagekit avahi-daemon avahi-daemon.socket bluetooth rpcbind rpcbind.socket
          nfs-blkmap udisks2 ModemManager)

for s in "${SERVICES[@]}"; do
    systemctl cat "$s" >/dev/null 2>&1 || continue
    if [ "${1:-}" = "restore" ]; then
        systemctl enable --now "$s" 2>&1 | tail -1
    else
        systemctl disable --now "$s" 2>&1 | tail -1
        systemctl mask "$s" >/dev/null 2>&1
    fi
done
[ "${1:-}" = "restore" ] && for s in "${SERVICES[@]}"; do systemctl unmask "$s" 2>/dev/null; done
free -m | sed -n 1,2p
