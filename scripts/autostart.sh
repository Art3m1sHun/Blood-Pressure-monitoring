#!/usr/bin/env bash
#
# Start the monitor (terminal pipeline + I2C OLED) automatically when the desktop session logs in.
#
#   scripts/autostart.sh install --calib 118/78
#   scripts/autostart.sh remove
#   scripts/autostart.sh run <flags>     what the login entry executes
#
# install writes ~/.config/autostart/bp-monitor.desktop, which the Raspberry Pi
# desktop (labwc + lxsession-xdg-autostart) runs after auto-login. The flags
# are stored in that file and passed to ./blood_pressure on every boot.
#
# run makes sure the binaries are a Release build, then hands over to
# ./blood_pressure. Output goes to ~/.cache/bp-monitor/autostart.log because a
# login entry has no terminal.
#
# Calibration caveat: --calib here is replayed on every boot, and the model
# treats each start as the moment of that cuff reading. Re-install with a fresh
# reading whenever it is no longer current.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENTRY="$HOME/.config/autostart/bp-monitor.desktop"
LOG_DIR="$HOME/.cache/bp-monitor"

usage() { sed -n '3,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

case "${1:-}" in
    install)
        shift
        # Reject bad flags now rather than at the next boot, where nobody sees it.
        for arg in "$@"; do
            case "$arg" in
                *[[:space:]\"\'\\\$\`%]*)
                    echo "Unsupported character in argument: $arg" >&2; exit 1 ;;
            esac
        done
        mkdir -p "$(dirname "$ENTRY")"
        cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=BP Monitor
Comment=Blood-pressure acquisition (education/research only, not a medical device)
Exec=$REPO_ROOT/scripts/autostart.sh run $*
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
        echo "Installed $ENTRY"
        echo "  Exec: $REPO_ROOT/scripts/autostart.sh run $*"
        echo "  Log:  $LOG_DIR/autostart.log"
        ;;

    remove)
        rm -f "$ENTRY" && echo "Removed $ENTRY"
        ;;

    run)
        shift
        mkdir -p "$LOG_DIR"
        exec >> "$LOG_DIR/autostart.log" 2>&1
        echo "=== $(date '+%F %T') autostart: $*"
        cd "$REPO_ROOT" || exit 1

        build_type="$(sed -n 's/^CMAKE_BUILD_TYPE:STRING=//p' build/CMakeCache.txt 2>/dev/null)"
        if [ "$build_type" != "Release" ] || [ ! -x bin/gateway ] || [ ! -x bin/sensor ]; then
            echo "Build type '${build_type:-none}', rebuilding as Release..."
            ./scripts/build.sh --release || { echo "Build failed." >&2; exit 1; }
        fi

        exec ./blood_pressure "$@"
        ;;

    -h|--help|"")
        usage
        ;;

    *)
        echo "Unknown command: $1 (install, remove or run)" >&2
        exit 1
        ;;
esac
