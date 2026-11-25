#!/usr/bin/env bash
#
# Run the monitor as a boot-time systemd service instead of a desktop login entry.
#
#   sudo scripts/install_service.sh --calib 118/76            install + start at boot
#   sudo scripts/install_service.sh --calib 118/76 --headless also boot without the desktop
#   --python PATH   interpreter with numpy/scipy/onnxruntime/smbus2/Pillow (default: .venv or system)
#   sudo scripts/install_service.sh remove                    undo all of it
#
# The service runs ./blood_pressure (gateway + sensor + I2C OLED) as the user who
# owns the repo, restarts it if it dies, and sets the CPU governor to
# "performance" before each start so the 125 Hz sampling clock does not wobble.
# Output: journalctl -u bp-monitor -f
#
# --headless switches the default boot target to multi-user (no lightdm, labwc,
# wayvnc: roughly 60+ MB of RAM on a 415 MB board). SSH and the USB-gadget serial
# console (serial-getty@ttyGS0) are not touched. Undo with
# `sudo systemctl set-default graphical.target` (or `remove`).
#
# Calibration caveat: --calib is replayed on every boot and the model treats each
# start as the moment of that cuff reading. Reinstall with a fresh reading.

set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OWNER="$(stat -c %U "$REPO_ROOT")"
UNIT=/etc/systemd/system/bp-monitor.service
DESKTOP_ENTRY="$(getent passwd "$OWNER" | cut -d: -f6)/.config/autostart/bp-monitor.desktop"

if [ "${1:-}" = "remove" ]; then
    systemctl disable --now bp-monitor 2>/dev/null
    rm -f "$UNIT"
    systemctl daemon-reload
    systemctl set-default graphical.target
    echo "Removed. Re-add the desktop entry with scripts/autostart.sh install --calib S/D if wanted."
    exit 0
fi

CALIB=""
PYTHON_BIN=""
HEADLESS=0
while [ $# -gt 0 ]; do
    case "$1" in
        --calib)    CALIB="${2:?--calib needs SBP/DBP}"; shift ;;
        --python)   PYTHON_BIN="${2:?--python needs a path}"; shift ;;
        --headless) HEADLESS=1 ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
    shift
done
case "$CALIB" in
    [0-9]*/[0-9]*) ;;
    *) echo "Need --calib SBP/DBP, e.g. --calib 118/76" >&2; exit 1 ;;
esac

[ -x "$REPO_ROOT/bin/gateway" ] || { echo "Build first: scripts/build.sh --release" >&2; exit 1; }

cat > "$UNIT" <<EOF
[Unit]
Description=Blood-pressure monitor (education/research only, not a medical device)
After=local-fs.target systemd-modules-load.service

[Service]
Type=simple
User=$OWNER
WorkingDirectory=$REPO_ROOT
${PYTHON_BIN:+Environment=BP_PYTHON=$PYTHON_BIN}
ExecStartPre=+/bin/sh -c 'for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > \$g; done'
# boot_speed.sh: wait for the I2C node before starting
ExecStartPre=/bin/sh -c 'for n in \$(seq 1 50); do [ -e /dev/i2c-1 ] && exit 0; sleep 0.2; done; echo "no /dev/i2c-1" >&2; exit 1'
ExecStart=$REPO_ROOT/blood_pressure --calib $CALIB
KillSignal=SIGINT
SuccessExitStatus=130 143
TimeoutStopSec=20
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

# One launcher at a time: the desktop entry would start a second copy.
rm -f "$DESKTOP_ENTRY"

systemctl daemon-reload
systemctl enable bp-monitor
[ "$HEADLESS" -eq 1 ] && systemctl set-default multi-user.target
echo "Installed $UNIT (calib $CALIB). Start now:  sudo systemctl start bp-monitor"
echo "Reboot to run it as at power-on:  sudo reboot"
