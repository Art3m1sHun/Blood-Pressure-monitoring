#!/usr/bin/env bash
#
# Configures and builds the project with CMake.
#
#   scripts/build.sh              release build into build/, binaries in bin/
#   scripts/build.sh --debug      -O0 -g with assertions
#   scripts/build.sh --clean      wipe build/ and bin/ first
#   scripts/build.sh --test       build, then run the full CTest suite
#   scripts/build.sh --clean --debug --test
#
# BP_PYTHON selects the interpreter used for the model (needs numpy, scipy and
# onnxruntime). If unset, the script prefers a conda env named Blood_Pressure,
# then falls back to python3.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="$REPO_ROOT/build"

BUILD_TYPE="Release"
DO_CLEAN=0
DO_TEST=0

while [ $# -gt 0 ]; do
    case "$1" in
        --debug)   BUILD_TYPE="Debug" ;;
        --release) BUILD_TYPE="Release" ;;
        --clean)   DO_CLEAN=1 ;;
        --test)    DO_TEST=1 ;;
        -h|--help)
            sed -n '2,17p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
            exit 0
            ;;
        *)
            echo "Unknown option: $1 (try --help)" >&2
            exit 1
            ;;
    esac
    shift
done

if ! command -v cmake >/dev/null 2>&1; then
    echo "cmake not found. Install it with:" >&2
    echo "    sudo apt install cmake" >&2
    exit 1
fi

# Pick the interpreter that actually has the model's dependencies.
if [ -z "${BP_PYTHON:-}" ]; then
    for candidate in \
        "$HOME/anaconda3/envs/Blood_Pressure/bin/python" \
        "$HOME/miniconda3/envs/Blood_Pressure/bin/python" \
        "$(command -v python3 || true)"
    do
        if [ -x "$candidate" ] && "$candidate" -c 'import numpy, scipy, onnxruntime' 2>/dev/null; then
            BP_PYTHON="$candidate"
            break
        fi
    done
fi

if [ -n "${BP_PYTHON:-}" ]; then
    export BP_PYTHON
    echo "Model interpreter: $BP_PYTHON"
else
    echo "Warning: no interpreter with numpy+scipy+onnxruntime found."
    echo "         The gateway will build, but BP estimation will be disabled."
    echo "         Install them, or set BP_PYTHON to a suitable interpreter."
fi

if [ "$DO_CLEAN" -eq 1 ]; then
    echo "Cleaning build/ and bin/"
    rm -rf "$BUILD_DIR" "$REPO_ROOT/bin"

    # CMake output is the "build" the flag name promises, but every module
    # under model_ai/ and bpmon_gui/ also leaves compiled bytecode behind the
    # moment it's imported -- stale .pyc next to a since-edited .py is a
    # classic source of "I fixed it but it still does the old thing".
    # find, not `rm -rf **/__pycache__`: the repo has no shopt globstar and a
    # plain glob would miss nested ones anyway.
    find "$REPO_ROOT" -depth -name '__pycache__' -type d -exec rm -rf {} +
fi

echo "Configuring ($BUILD_TYPE)"
cmake -S "$REPO_ROOT" -B "$BUILD_DIR" \
      -DCMAKE_BUILD_TYPE="$BUILD_TYPE" \
      ${BP_PYTHON:+-DBPMON_PYTHON="$BP_PYTHON"}

echo "Building"
cmake --build "$BUILD_DIR" --parallel "$(nproc 2>/dev/null || echo 2)"

if [ "$DO_TEST" -eq 1 ]; then
    echo "Testing"
    ctest --test-dir "$BUILD_DIR" --output-on-failure
fi

echo
echo "Build complete. Binaries in $REPO_ROOT/bin:"
ls -1 "$REPO_ROOT/bin" 2>/dev/null | sed 's/^/    /'
echo
echo "Run the system with:  ./blood_pressure"
