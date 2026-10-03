#!/usr/bin/env bash
# One-off restructuring into a Cookiecutter-DS-style layout, keeping git
# history. See docs/refactor_plan.md for the full mapping and rationale.
#
#   ./refactor.sh            # phase 1 (git mv) + phase 2 (path fixes)
#   ./refactor.sh --dry-run  # print the moves, change nothing
#
# Afterwards, commit in TWO steps so rename detection sees 100% similarity:
#   git commit -m "Restructure: move files into data/, models/, src/bpmon_ml/"
#   git commit -am "Update paths after restructure"
# Phase 1 only stages renames; phase 2 edits are left unstaged on purpose.
#
# Follow history across the move with `git log --follow <new path>`.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_ROOT"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

PKG=src/bpmon_ml

# --- Preconditions ---------------------------------------------------------

if [ ! -d model_ai ] || [ -d models ]; then
    echo "Error: model_ai/ missing or models/ already exists -- already refactored?" >&2
    exit 1
fi

# A dirty tracked file would get its uncommitted edits folded into the
# rename commit, which can drop similarity below git's 50% threshold and
# break `git log --follow`.
if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "Error: uncommitted changes to tracked files. Commit or stash first." >&2
    git status --short --untracked-files=no >&2
    exit 1
fi

run() {
    echo "+ $*"
    [ "$DRY_RUN" -eq 1 ] || "$@"
}

# --- Phase 1: moves (history-preserving) -----------------------------------

run mkdir -p data/raw data/processed data/external \
             "$PKG"/preprocessing "$PKG"/features "$PKG"/models \
             "$PKG"/evaluation "$PKG"/serving \
             configs notebooks reports/figures

# Trained artifacts: model_ai/<dir>/ -> models/<dir>/. `git mv` of a
# directory renames it on disk, so untracked files inside (the PPG-model
# reference copy of board_infer_example.py, UNVERIFIED_FEATURES.md) move too.
run mkdir -p models
for d in PPG-ECG-model PPG-model; do
    run git mv "model_ai/$d" "models/$d"
done

# Python inference code -> package. The module split into
# preprocessing/features/evaluation is phase 3 (a code change, not a move).
run git mv model_ai/board_infer_example.py "$PKG/models/calib_residual.py"
run git mv model_ai/bp_infer_service.py    "$PKG/serving/infer_service.py"

# Raw recordings. Only .gitkeep stays tracked (it guarantees the directory
# exists, since database.c creates only the leaf with a single mkdir()).
# The .db files were committed by mistake: untrack them, move on disk.
run mkdir -p data/raw/sessions
run git mv sessions/.gitkeep data/raw/sessions/.gitkeep
tracked_db="$(git ls-files 'sessions/*.db' 'sessions/*.db-wal' 'sessions/*.db-shm')"
if [ -n "$tracked_db" ]; then
    # shellcheck disable=SC2086
    run git rm --cached --quiet $tracked_db
fi
if [ -d sessions ]; then
    for f in sessions/*; do
        [ -e "$f" ] && run mv "$f" data/raw/sessions/
    done
    run rmdir sessions
fi

# GUI CSV exports (untracked, patient data): plain mv, stays ignored.
if [ -d patient_records ]; then
    run mv patient_records data/raw/patient_records
fi

for keep in data/processed data/external configs notebooks reports/figures; do
    run touch "$keep/.gitkeep"
done
for init in "$PKG" "$PKG"/preprocessing "$PKG"/features "$PKG"/models \
            "$PKG"/evaluation "$PKG"/serving; do
    run touch "$init/__init__.py"
done

# Only __pycache__ should be left behind.
if [ "$DRY_RUN" -eq 0 ]; then
    rm -rf model_ai/__pycache__
    rmdir model_ai
    git add data/processed/.gitkeep data/external/.gitkeep configs/.gitkeep \
            notebooks/.gitkeep reports/figures/.gitkeep \
            $(find "$PKG" -name __init__.py)
fi

[ "$DRY_RUN" -eq 1 ] && { echo "(dry run: nothing changed)"; exit 0; }

# --- Phase 2: path fixes (left unstaged) -----------------------------------
#
# Literal string replacement that fails loudly when the expected text is
# missing, so a drifted source file stops the script instead of silently
# leaving a stale path behind.

PY="${BP_PYTHON:-python3}"

replace() {
    "$PY" - "$@" <<'EOF'
import sys
path, old, new = sys.argv[1:4]
text = open(path, encoding="utf-8").read()
if old not in text:
    sys.exit(f"replace: pattern not found in {path}:\n  {old!r}")
open(path, "w", encoding="utf-8").write(text.replace(old, new))
EOF
}

SERVICE="$PKG/serving/infer_service.py"
PREDICTOR="$PKG/models/calib_residual.py"

# The gateway execs the service as a plain script (bp_worker.c: execlp
# python <script>), so it must find the package without `pip install -e`.
replace "$SERVICE" \
'# Importable both as a script (`python model_ai/bp_infer_service.py`) and from
# the test suite, which runs with a different working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from board_infer_example import (' \
'# Run as a plain script by the gateway (bp_worker.c execs
# `python src/bpmon_ml/serving/infer_service.py`), so put src/ on the path
# rather than relying on `pip install -e .` in whatever env BP_PYTHON names.
_SRC_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SRC_DIR)

# Trained model directories live in <repo>/models/<model-dir>/.
MODELS_ROOT = os.path.join(os.path.dirname(_SRC_DIR), "models")

from bpmon_ml.models.calib_residual import ('
replace "$SERVICE" \
'    base_dir = os.path.dirname(os.path.abspath(__file__))' \
'    base_dir = MODELS_ROOT'
replace "$SERVICE" \
'    model_ai/ (this file'"'"'s directory), not the process'"'"'s cwd' \
'    models/ at the repo root, not the process'"'"'s cwd'

replace "$PREDICTOR" \
'EXPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PPG-ECG-model")' \
'EXPORT_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "models", "PPG-ECG-model"))'

replace include/bpmon/config.h \
'"model_ai/bp_infer_service.py"' '"src/bpmon_ml/serving/infer_service.py"'
replace blood_pressure \
'$REPO_ROOT/model_ai/bp_infer_service.py' '$REPO_ROOT/src/bpmon_ml/serving/infer_service.py'
replace tests/integration/test_end_to_end.sh \
'$REPO_ROOT/model_ai/bp_infer_service.py' '$REPO_ROOT/src/bpmon_ml/serving/infer_service.py'

replace tests/python/test_bp_model.py \
'MODEL_DIR = os.path.join(REPO_ROOT, "model_ai")
SERVICE = os.path.join(MODEL_DIR, "bp_infer_service.py")' \
'MODEL_DIR = os.path.join(REPO_ROOT, "models")
SRC_DIR = os.path.join(REPO_ROOT, "src")
SERVICE = os.path.join(SRC_DIR, "bpmon_ml", "serving", "infer_service.py")'
replace tests/python/test_bp_model.py \
'sys.path.insert(0, MODEL_DIR)' 'sys.path.insert(0, SRC_DIR)'
replace tests/python/test_bp_model.py \
'from bp_infer_service import' 'from bpmon_ml.serving.infer_service import'

for gui in bpmon_gui/core.py patient_gui.py; do
    replace "$gui" \
    'INFER_SERVICE = REPO_ROOT / "model_ai" / "bp_infer_service.py"' \
    'INFER_SERVICE = REPO_ROOT / "src" / "bpmon_ml" / "serving" / "infer_service.py"'
    replace "$gui" 'REPO_ROOT / "patient_records"' 'REPO_ROOT / "data" / "raw" / "patient_records"'
    replace "$gui" 'REPO_ROOT / "sessions"' 'REPO_ROOT / "data" / "raw" / "sessions"'
done
replace bpmon_gui/core.py 'MODEL_AI_DIR = REPO_ROOT / "model_ai"' 'MODEL_AI_DIR = REPO_ROOT / "models"'

# Session archive written by the gateway (cwd = repo root).
# A single mkdir() only creates the leaf; the unit tests run in the build
# directory, where data/raw/ does not exist yet.
replace src/core/database.c \
'    if(mkdir("sessions", 0755) < 0 && errno != EEXIST)
    {
        write_log_format("Cannot create sessions directory: %s",
                         strerror(errno));
        return -1;
    }' \
'    /* mkdir -p: the gateway runs from the repo root, the unit tests from the
     * build directory, where data/raw/ does not exist. */
    static const char *const session_dirs[] = {
        "data", "data/raw", "data/raw/sessions"
    };

    for(size_t i = 0; i < sizeof(session_dirs) / sizeof(session_dirs[0]); i++)
    {
        if(mkdir(session_dirs[i], 0755) < 0 && errno != EEXIST)
        {
            write_log_format("Cannot create %s: %s",
                             session_dirs[i], strerror(errno));
            return -1;
        }
    }'
replace src/core/database.c '"sessions/session_%Y%m%d_%H%M%S.db"' '"data/raw/sessions/session_%Y%m%d_%H%M%S.db"'
replace tests/c/test_database.c 'ls -1t sessions/session_*.db' 'ls -1t data/raw/sessions/session_*.db'
replace blood_pressure 'echo "Session saved to sessions/"' 'echo "Session saved to data/raw/sessions/"'

# Remaining mentions in comments and docs. report.txt is a dated review
# record and keeps its original paths.
mapfile -t docs_and_comments < <(git grep -lE 'model_ai|bp_infer_service\.py|board_infer_example\.py' \
    -- . ':!report.txt' ':!refactor.sh' ':!docs/refactor_plan.md' ':!models/PPG-model/board_infer_example.py')
for f in "${docs_and_comments[@]}"; do
    sed -i \
        -e 's#model_ai/bp_infer_service\.py#src/bpmon_ml/serving/infer_service.py#g' \
        -e 's#model_ai/board_infer_example\.py#src/bpmon_ml/models/calib_residual.py#g' \
        -e 's#model_ai/#models/#g' \
        -e 's#\bbp_infer_service\.py\b#infer_service.py#g' \
        -e 's#\bboard_infer_example\.py\b#calib_residual.py#g' \
        "$f"
done

echo
echo "Remaining references to old paths (should be report.txt/plan only):"
git grep -nE 'model_ai|"sessions|REPO_ROOT / "sessions"|REPO_ROOT / "patient_records"' -- . ':!report.txt' ':!refactor.sh' ':!docs/refactor_plan.md' || true

cat <<'EOF'

Done. Next:
  1. git status                          # renames staged, path edits unstaged
  2. git commit -m "Restructure: move files into data/, models/, src/bpmon_ml/"
  3. scripts/build.sh --clean --test     # C + Python + end-to-end
  4. git commit -am "Update paths after restructure"
EOF
