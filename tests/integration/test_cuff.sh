#!/usr/bin/env bash
#
# scripts/cuff.sh on a copy of the installed unit, with a stub in place of systemctl.
#
# A wrong cuff reading shifts every number the monitor shows, and nothing on the display gives
# that away. So: one number changes and nothing else, impossible readings leave the service
# alone, and the monitor restarts, because it takes that moment as the time of the reading.
#
# Usage: test_cuff.sh <repo_root>

set -uo pipefail

REPO_ROOT="${1:?repo root required}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

export BP_SYSROOT="$WORK/root" WORK
UNIT="$BP_SYSROOT/etc/systemd/system/bp-monitor.service"
CHECKS=0
FAILED=0

check() {   # check <what> <command...>
    CHECKS=$((CHECKS + 1))
    if ! "${@:2}"; then
        FAILED=$((FAILED + 1))
        echo "FAIL: $1"
    fi
}
not() { ! "$@"; }
says() { grep -qF -- "$1" "$WORK/out"; }
calls() { [ "$(tr '\n' ';' < "$WORK/calls")" = "$1" ]; }
untouched() { cmp -s "$UNIT" "$WORK/unit.orig" && calls ""; }
fresh() { cp "$WORK/unit.orig" "$UNIT"; chmod 644 "$UNIT"; : > "$WORK/calls"; echo active > "$WORK/state"; }
cuff() { "$REPO_ROOT/scripts/cuff.sh" "$@" > "$WORK/out" 2>&1; }

mkdir -p "$WORK/stubs" "$(dirname "$UNIT")"
export PATH="$WORK/stubs:$PATH"
cat > "$WORK/stubs/systemctl" <<'EOS'
#!/bin/sh
echo "$*" >> "$WORK/calls"
case "$1" in
    is-active) cat "$WORK/state"; [ "$(cat "$WORK/state")" = active ] ;;
    restart) exit "${RESTART_EXIT:-0}" ;;
esac
EOS
chmod +x "$WORK/stubs/systemctl"

cat > "$WORK/unit.orig" <<'EOS'
[Unit]
Description=Blood-pressure monitor (education/research only, not a medical device)

[Service]
User=someone
WorkingDirectory=/home/someone/bp-deploy
Environment=BP_PYTHON=/home/someone/repo/.venv/bin/python
ExecStartPre=/bin/echo before --calib 1/1
ExecStart=/home/someone/bp-deploy/blood_pressure --port 1234 --calib 118/76 --no-oled
Restart=on-failure
EOS

# --- a new reading ----------------------------------------------------------

fresh
cuff 125/80
check "a new reading succeeds" [ $? -eq 0 ]
check "only the reading changes" \
    [ "$(diff "$WORK/unit.orig" "$UNIT" | grep '^[<>]')" = "$(printf '%s\n' \
        '< ExecStart=/home/someone/bp-deploy/blood_pressure --port 1234 --calib 118/76 --no-oled' \
        '> ExecStart=/home/someone/bp-deploy/blood_pressure --port 1234 --calib 125/80 --no-oled')" ]
check "the unit stays readable for everyone" [ "$(stat -c %a "$UNIT")" = 644 ]
check "systemd reads it before the restart" calls "daemon-reload;is-active bp-monitor;restart bp-monitor;"
check "the old and the new reading are shown" says "118/76 -> 125/80"
check "it says from when the reading counts" says "counts this reading as taken now"

: > "$WORK/calls"
cuff 125/80
check "the same numbers again still restart it: the reading is new" \
    calls "daemon-reload;is-active bp-monitor;restart bp-monitor;"

cuff
check "without arguments: shows the stored reading" says "Stored cuff reading: 125/80"

# --- readings that cannot be right ------------------------------------------

for bad in S/D 118 118/ /76 76/118 100/100 118/76/5 118.5/76 1180/76 118/7 018/76 -118/76 \
           "118 76" "118/76 --sim" "118/76|" "" 49/30 261/90 200/161 90/24; do
    fresh
    cuff "$bad"
    check "refused: '$bad'" [ $? -ne 0 ]
    check "refused, nothing touched: '$bad'" untouched
    check "refused, and says so: '$bad'" says "Nothing was changed"
done
for good in 50/25 260/160; do
    fresh
    cuff "$good"
    check "accepted at the limit: $good" grep -q -- "--calib $good " "$UNIT"
done
check "the limits are those of the model package" \
    grep -q '50 <= sbp <= 260 and 25 <= dbp <= 160 and dbp < sbp' "$REPO_ROOT/model_ai/stream.py"

# --- a monitor that is not running, or does not come back -------------------

fresh
echo inactive > "$WORK/state"
cuff 125/80
check "stopped monitor: stored" grep -q -- '--calib 125/80 ' "$UNIT"
check "stopped monitor: not started" calls "daemon-reload;is-active bp-monitor;"
check "stopped monitor: says how to start it" says "sudo systemctl start bp-monitor"

fresh
echo failed > "$WORK/state"
cuff 125/80
check "failed monitor: started with the new reading" calls "daemon-reload;is-active bp-monitor;restart bp-monitor;"

fresh
RESTART_EXIT=1 cuff 125/80
check "a failed restart is an error" [ $? -ne 0 ]
check "a failed restart is not reported as done" eval 'says "did not restart" && ! says "taken now"'

# --- nothing to change ------------------------------------------------------

fresh
sed -i 's/ --calib 118\/76//' "$UNIT"
cp "$UNIT" "$WORK/unit.nocalib"
cuff 125/80
check "a service without a reading: error" [ $? -ne 0 ]
check "a service without a reading: untouched" eval 'cmp -s "$UNIT" "$WORK/unit.nocalib" && calls ""'
rm "$UNIT"
cuff 125/80
check "no service: error" [ $? -ne 0 ]
check "no service: none is created" eval '[ ! -e "$UNIT" ] && calls "" && says "not installed"'

if [ "$FAILED" -gt 0 ]; then
    echo "FAIL cuff: $FAILED of $CHECKS checks failed"
    exit 1
fi
echo "PASS cuff: $CHECKS checks"
