#!/usr/bin/env bash
#
# Give the installed monitor a new cuff reading.
#
#   scripts/cuff.sh S/D     for example 125/80; run it right after taking the reading
#   scripts/cuff.sh         show the stored reading
#
# Works from any folder and changes nothing else about the service (bp-monitor).
#
# The model counts every start of the monitor as the moment of the cuff reading. So this
# restarts the monitor at once, also when the numbers are the same as before; the recording in
# progress is closed and kept in sessions/. It also means that the stored reading is used again
# at every power-on as if it were new: give a fresh one before each session.

set -uo pipefail
SYSROOT="${BP_SYSROOT:-}"      # tests work on a copy of the unit instead of the installed one
UNIT="$SYSROOT/etc/systemd/system/bp-monitor.service"

fail() { echo "$1" >&2; exit 1; }

[ -f "$UNIT" ] || fail "The bp-monitor service is not installed: see scripts/install_service.sh."
STORED="$(sed -nE 's|^ExecStart=.* --calib ([^ ]+).*|\1|p' "$UNIT")"
[ -n "$STORED" ] || fail "$UNIT has no --calib S/D. Install the service again: see scripts/install_service.sh."

if [ $# -eq 0 ]; then
    echo "Stored cuff reading: $STORED"
    echo "Change it right after taking a new one:  scripts/cuff.sh S/D"
    exit 0
fi

READING="$*"
[[ "$READING" =~ ^([1-9][0-9]{1,2})/([1-9][0-9]{1,2})$ ]] ||
    fail "'$READING' is not SBP/DBP in whole mmHg, for example 125/80. Nothing was changed."
SBP="${BASH_REMATCH[1]}" DBP="${BASH_REMATCH[2]}"
# What the model package accepts (add_cuff in model_ai/stream.py). With anything else the
# monitor would record but never show a number.
[ "$SBP" -ge 50 ] && [ "$SBP" -le 260 ] && [ "$DBP" -ge 25 ] && [ "$DBP" -le 160 ] && [ "$DBP" -lt "$SBP" ] ||
    fail "$READING cannot be right: SBP is 50-260, DBP is 25-160 and lower than SBP. Nothing was changed."

[ -n "$SYSROOT" ] || [ "$(id -u)" -eq 0 ] || exec sudo "${BASH_SOURCE[0]}" "$READING"

sed -i -E "/^ExecStart=/s|( --calib )[^ ]+|\1$READING|" "$UNIT" || fail "Could not write $UNIT."
systemctl daemon-reload || fail "Stored $READING, but systemd did not reload it. Restart the Pi."
echo "Cuff reading: $STORED -> $READING"

# Stopped on purpose, for example by `scripts/mode.sh debug`: a second monitor would take the
# port and the sensor from the one that is being debugged.
if [ "$(systemctl is-active bp-monitor)" = inactive ]; then
    echo "The monitor is stopped. It will count this reading as taken when it starts:"
    echo "    sudo systemctl start bp-monitor"
    exit 0
fi
systemctl restart bp-monitor ||
    fail "The monitor did not restart, so it is not using this reading. See: journalctl -u bp-monitor -n 30"
echo "The monitor has restarted and counts this reading as taken now."
echo "The first SBP/DBP needs about half a minute of clean signal."
