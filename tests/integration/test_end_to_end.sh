#!/usr/bin/env bash
#
# End-to-end check of the deployed pipeline:
#
#   sensor_sim --TCP--> gateway --band-pass--> SQLite
#                          `----10 s window---> ONNX model --> SBP/DBP
#
# Passes only if the gateway prints a physiologically plausible SBP/DBP that
# it actually got from the model, and if the conditioned samples reached the
# database. Uses the simulator, so no ADS1115 is required.
#
# Usage: test_end_to_end.sh <bin_dir> <repo_root> [python]

set -uo pipefail

BIN_DIR="${1:?bin dir required}"
REPO_ROOT="${2:?repo root required}"
BP_PYTHON="${3:-python3}"

PORT="${BP_TEST_PORT:-24680}"
# Model start-up + inference + margin.  The first window arrives as a burst
# (BP_SIM_BURST below), so this no longer includes 10 s of real-time filling.
TIMEOUT_S="${BP_TEST_TIMEOUT:-90}"

WORK_DIR="$(mktemp -d)"
GATEWAY_PID=""
SENSOR_PID=""

cleanup() {
    [ -n "$SENSOR_PID" ]  && kill "$SENSOR_PID"  2>/dev/null
    [ -n "$GATEWAY_PID" ] && kill -INT "$GATEWAY_PID" 2>/dev/null
    # Give the gateway a moment to export and tear down its logger child.
    for _ in $(seq 1 30); do
        kill -0 "$GATEWAY_PID" 2>/dev/null || break
        sleep 0.2
    done
    kill -9 "$GATEWAY_PID" 2>/dev/null
    wait 2>/dev/null
}
trap cleanup EXIT

fail() { echo "FAIL end_to_end: $*"; exit 1; }

for binary in gateway sensor_sim; do
    [ -x "$BIN_DIR/$binary" ] || fail "missing $BIN_DIR/$binary"
done

if ! "$BP_PYTHON" -c 'import numpy, scipy, onnxruntime' 2>/dev/null; then
    echo "SKIP end_to_end: $BP_PYTHON lacks numpy/scipy/onnxruntime"
    exit 0
fi

# The gateway resolves current_session.db, sessions/ and FIFO-log relative to
# its working directory, so run it in a scratch dir.
cd "$WORK_DIR" || fail "cannot enter $WORK_DIR"

export BP_PYTHON
export BP_SERVICE="$REPO_ROOT/src/bpmon_ml/serving/infer_service.py"
# Pin the calibration point so the assertions below are deterministic.
export BP_CALIB_SBP=118
export BP_CALIB_DBP=76

echo "  starting gateway on port $PORT (work dir $WORK_DIR)"
"$BIN_DIR/gateway" "$PORT" > gateway.stdout 2> gateway.stderr &
GATEWAY_PID=$!

# Wait for the listener rather than sleeping a guessed amount.
for _ in $(seq 1 50); do
    grep -q "listening on port" gateway.stdout 2>/dev/null && break
    sleep 0.2
done
grep -q "listening on port" gateway.stdout || fail "gateway never listened$(echo; cat gateway.stderr)"

# Send one full window unpaced, then continue in real time.  The gateway
# counts samples, not seconds, so the model sees the same 1250-sample window;
# only its stored timestamps are compressed.
echo "  starting simulated sensor"
BP_SIM_BURST=1250 "$BIN_DIR/sensor_sim" 127.0.0.1 "$PORT" 72 > sensor.stdout 2> sensor.stderr &
SENSOR_PID=$!

echo "  waiting up to ${TIMEOUT_S}s for the first estimate"
DEADLINE=$((SECONDS + TIMEOUT_S))
ESTIMATE=""
while [ $SECONDS -lt $DEADLINE ]; do
    if ! kill -0 "$GATEWAY_PID" 2>/dev/null; then
        fail "gateway exited early$(echo; cat gateway.stderr)"
    fi
    ESTIMATE="$(grep -m1 '^SBP:' gateway.stdout 2>/dev/null || true)"
    [ -n "$ESTIMATE" ] && break
    sleep 0.1
done

# The simulated signal is clean, so the quality index must accept it; a
# REJECTED line here means a threshold moved past what sensor_sim produces.
[ -n "$ESTIMATE" ] || fail "no SBP/DBP produced within ${TIMEOUT_S}s$(echo; grep -m3 '^REJECTED' gateway.stdout; tail -20 gateway.stderr)"

echo "  got: $ESTIMATE"

SBP="$(echo "$ESTIMATE" | sed -n 's/^SBP: \([0-9.]*\).*/\1/p')"
DBP="$(echo "$ESTIMATE" | sed -n 's/.*DBP: \([0-9.]*\).*/\1/p')"
STATUS="$(echo "$ESTIMATE" | sed -n 's/.*(\([a-z_]*\), SQI .*/\1/p')"
SQI="$(echo "$ESTIMATE" | sed -n 's/.*, SQI \([0-9.]*\)).*/\1/p')"

[ -n "$SBP" ] && [ -n "$DBP" ] || fail "could not parse the estimate line"

awk -v s="$SBP" 'BEGIN { exit !(s >= 40 && s <= 300) }' || fail "SBP $SBP out of range"
awk -v d="$DBP" 'BEGIN { exit !(d >= 20 && d <= 200) }' || fail "DBP $DBP out of range"
awk -v s="$SBP" -v d="$DBP" 'BEGIN { exit !(s > d) }'   || fail "SBP $SBP not above DBP $DBP"
[ -n "$SQI" ] || fail "estimate line carries no SQI"
awk -v q="$SQI" 'BEGIN { exit !(q >= 0.5 && q <= 1) }' || fail "accepted window has SQI $SQI, expected 0.5-1"

# BP_CALIB_* was exported, so the model must be using it -- a "population"
# status here would mean the calibration never reached the service.
[ "$STATUS" = "calibrated" ] || fail "expected calibrated mode, got '$STATUS'"

# The conditioned samples must have landed in the database too.
if command -v sqlite3 >/dev/null 2>&1; then
    ROWS="$(sqlite3 current_session.db 'SELECT COUNT(*) FROM sensor_data;' 2>/dev/null || echo 0)"
    [ "${ROWS:-0}" -gt 100 ] || fail "expected conditioned samples in sensor_data, got ${ROWS:-0}"
    echo "  sensor_data rows: $ROWS"

    # Allow a moment for the row to be committed and become visible.
    BP_ROWS=0
    for _ in $(seq 1 20); do
        BP_ROWS="$(sqlite3 current_session.db 'SELECT COUNT(*) FROM bp_estimate;' 2>/dev/null || echo 0)"
        [ "${BP_ROWS:-0}" -ge 1 ] && break
        sleep 0.5
    done
    [ "${BP_ROWS:-0}" -ge 1 ] || fail "estimate was printed but not stored"
    echo "  bp_estimate rows: $BP_ROWS"

    STORED_STATUS="$(sqlite3 current_session.db \
        'SELECT status FROM bp_estimate ORDER BY id LIMIT 1;' 2>/dev/null)"
    [ "$STORED_STATUS" = "calibrated" ] \
        || fail "stored estimate has status '$STORED_STATUS', expected calibrated"

    STORED_SQI="$(sqlite3 current_session.db \
        'SELECT sqi FROM bp_estimate ORDER BY id LIMIT 1;' 2>/dev/null)"
    [ -n "$STORED_SQI" ] || fail "stored estimate has no SQI"

    # Every assessed window gets a quality row, and the estimate's window
    # is among them as accepted.
    ACCEPTED="$(sqlite3 current_session.db \
        'SELECT COUNT(*) FROM window_quality WHERE accepted = 1;' 2>/dev/null || echo 0)"
    [ "${ACCEPTED:-0}" -ge 1 ] || fail "no accepted row in window_quality"
    echo "  window_quality accepted rows: $ACCEPTED, stored SQI: $STORED_SQI"
fi

echo "PASS end_to_end"
exit 0
