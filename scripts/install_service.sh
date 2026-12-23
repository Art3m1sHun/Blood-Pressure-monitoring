#!/usr/bin/env bash
#
# Run the monitor as a boot-time systemd service instead of a desktop login entry.
#
#   sudo scripts/install_service.sh --calib 118/76            install + start at boot
#   sudo scripts/install_service.sh --calib 118/76 --headless also boot without the desktop
#   --python PATH   interpreter with numpy/scipy/onnxruntime/smbus2/Pillow (default: .venv or system)
#   sudo scripts/install_service.sh refresh                   rewrite an installed service in the
#                                                             current form, same user, folder, flags
#   sudo scripts/install_service.sh remove                    undo all of it
#
# bp-monitor.service runs ./blood_pressure (gateway + sensor + I2C OLED) as the user who owns
# the repo and restarts it if it dies. It starts as soon as the root filesystem is writable.
# bp-monitor-prepare.service runs scripts/boot_prepare.sh as root just before it: CPU governor
# "performance" so the 125 Hz sampling clock does not wobble, I2C bus, OLED start screen.
# Output: journalctl -u bp-monitor -f
#
# --headless switches the default boot target to multi-user (no lightdm, labwc,
# wayvnc: roughly 60+ MB of RAM on a 415 MB board). SSH and the USB-gadget serial
# console (serial-getty@ttyGS0) are not touched. Undo with
# `sudo systemctl set-default graphical.target` (or `remove`).
#
# Calibration caveat: --calib is replayed on every boot and the model treats each
# start as the moment of that cuff reading. Give it a fresh one with scripts/cuff.sh.

set -uo pipefail
SYSROOT="${BP_SYSROOT:-}"      # tests write to a copy of the system files instead of /
[ -n "$SYSROOT" ] || [ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT="$SYSROOT/etc/systemd/system/bp-monitor.service"
PREPARE_UNIT="$SYSROOT/etc/systemd/system/bp-monitor-prepare.service"
LIB=/usr/local/lib/bp-monitor   # root-owned copies: the service runs these as root

# The OLED start screen, drawn now so that nothing has to load Python at power-on.
write_boot_frame() {
    local python as_owner=() oled_settings
    python="$(sed -n 's/^Environment=BP_PYTHON=//p' <<< "$ENVIRONMENT")"
    [ -n "$python" ] || { python="$REPO_ROOT/.venv/bin/python"; [ -x "$python" ] || python=python3; }
    mapfile -t oled_settings < <(sed -n 's/^Environment=\(BP_OLED_[A-Z]*=.*\)$/\1/p' <<< "$ENVIRONMENT")
    [ "$(id -u)" -eq 0 ] && as_owner=(runuser -u "$OWNER" --)
    "${as_owner[@]}" env "${oled_settings[@]}" "$python" "$REPO_ROOT/tools/oled_display.py" \
        --boot-frame > "$SYSROOT$LIB/oled_boot.txt" && return
    rm -f "$SYSROOT$LIB/oled_boot.txt"
    echo "No OLED start screen (is Pillow installed?): the display stays dark until the monitor runs." >&2
}

# Needs OWNER, WORKDIR, ENVIRONMENT (whole lines) and EXEC.
write_units() {
    mkdir -p "$SYSROOT$LIB"
    install -m 755 "$REPO_ROOT/scripts/boot_prepare.sh" "$SYSROOT$LIB/boot_prepare.sh"
    write_boot_frame

    cat > "$PREPARE_UNIT" <<EOF
# Written by scripts/install_service.sh
[Unit]
Description=CPU clock, I2C bus and OLED start screen for the blood-pressure monitor
DefaultDependencies=no
Conflicts=shutdown.target
Before=shutdown.target

[Service]
Type=oneshot
RemainAfterExit=yes
StartupCPUWeight=1000
ExecStart=$LIB/boot_prepare.sh
EOF

    cat > "$UNIT" <<EOF
# Written by scripts/install_service.sh
[Unit]
Description=Blood-pressure monitor (education/research only, not a medical device)
# It needs a writable root filesystem and nothing else, so it does not wait for /boot/firmware,
# swap, udev or the network, which take several more seconds.
DefaultDependencies=no
Wants=bp-monitor-prepare.service
After=bp-monitor-prepare.service systemd-remount-fs.service
Conflicts=shutdown.target
Before=shutdown.target

[Service]
Type=simple
User=$OWNER
WorkingDirectory=$WORKDIR
$ENVIRONMENT
ExecStart=$EXEC
KillSignal=SIGINT
SuccessExitStatus=130 143
TimeoutStopSec=20
Restart=on-failure
RestartSec=5
# Started first, and first in line for the CPU, while the rest of the system is starting.
StartupCPUWeight=1000

[Install]
WantedBy=multi-user.target
EOF
    systemctl daemon-reload
}

if [ "${1:-}" = "refresh" ]; then
    [ -f "$UNIT" ] || { echo "$UNIT not found: install the service first, with --calib S/D." >&2; exit 1; }
    OWNER="$(sed -n 's/^User=//p' "$UNIT")"
    WORKDIR="$(sed -n 's/^WorkingDirectory=//p' "$UNIT")"
    ENVIRONMENT="$(grep '^Environment=' "$UNIT")"
    EXEC="$(sed -n 's/^ExecStart=//p' "$UNIT")"
    if [ -z "$OWNER" ] || [ -z "$WORKDIR" ] || [ -z "$EXEC" ]; then
        echo "$UNIT has no User=, WorkingDirectory= or ExecStart=. Not touched." >&2
        exit 1
    fi
    write_units
    echo "Rewrote $UNIT. It still runs: $EXEC"
    exit 0
fi

OWNER="$(stat -c %U "$REPO_ROOT")"
DESKTOP_ENTRY="$(getent passwd "$OWNER" | cut -d: -f6)/.config/autostart/bp-monitor.desktop"

if [ "${1:-}" = "remove" ]; then
    systemctl disable --now bp-monitor 2>/dev/null
    systemctl stop bp-monitor-prepare 2>/dev/null
    rm -f "$UNIT" "$PREPARE_UNIT"
    rm -rf "$SYSROOT$LIB"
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

WORKDIR="$REPO_ROOT"
ENVIRONMENT="${PYTHON_BIN:+Environment=BP_PYTHON=$PYTHON_BIN}"
EXEC="$REPO_ROOT/blood_pressure --calib $CALIB"
write_units

# One launcher at a time: the desktop entry would start a second copy.
[ -n "$SYSROOT" ] || rm -f "$DESKTOP_ENTRY"

systemctl enable bp-monitor
[ "$HEADLESS" -eq 1 ] && systemctl set-default multi-user.target
echo "Installed $UNIT (calib $CALIB). Start now:  sudo systemctl start bp-monitor"
echo "Reboot to run it as at power-on:  sudo reboot"
echo "New cuff reading, right after taking it:  scripts/cuff.sh S/D"
echo "Shorten the boot itself:  sudo scripts/boot_speed.sh apply"
