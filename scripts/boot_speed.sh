#!/usr/bin/env bash
#
# Shorten the time from power-on to the first sample on the Pi Zero 2 W.
#
#   sudo scripts/boot_speed.sh apply      switch services, prepare faster boot files
#   sudo reboot '0 tryboot'               start once with those boot files
#   sudo scripts/boot_speed.sh confirm    keep them; run this during that trial boot
#
#   sudo scripts/boot_speed.sh status     where the time goes and what is in effect
#   sudo scripts/boot_speed.sh revert     undo everything any version of this script did
#
# If the Pi is not back two minutes after the trial reboot, unplug it and plug it in again: it
# then starts with the old boot files, which `apply` leaves alone.
#
# What it changes:
#  1. bp-monitor starts as soon as the root filesystem is writable, and the OLED shows a start
#     screen just before that (scripts/install_service.sh, scripts/boot_prepare.sh).
#  2. Services this device does not use are switched off: see SERVICES and USER_SERVICES below.
#     cloud-init, which only does first-boot setup, is disabled too. The HDMI console asks for a
#     password instead of logging in by itself, which started a whole user session at every boot.
#  3. The swap layout is saved. Working it out in Python on every boot held up all services by
#     2-3 s. The swap itself stays the same.
#  4. Boot files: no initramfs (the kernel can mount the SD card itself), an uncompressed kernel
#     (the boot firmware is slow at unpacking it), no probing for cameras, DSI displays or HATs,
#     and no HDMI picture until the kernel's own display driver has loaded. The firmware keeps
#     16 MB of RAM instead of 64 MB, which selects its small build: no video codecs, no 3D.
#  5. One kernel option, see KERNEL_OPTION below.
#
# Not touched: ssh, NetworkManager, wpa_supplicant, the check of the root filesystem,
# serial-getty@ttyGS0 and the USB-gadget modules (dwc2, g_serial).
#
# A kernel update installs a compressed kernel again. The Pi still boots, a little slower:
# `status` says so, and `apply` prepares a new trial. Run `revert` before turning on the
# read-only overlay filesystem in raspi-config, which needs the initramfs.
#
# What was measured stays in /var/lib/boot_speed, also after `revert`: the next round of tuning
# needs it.
#
# Caveat: the Pi has no battery clock. Until NTP syncs, the date is the one saved when the Pi was
# last running, so the first session timestamps after power-on lag behind.

set -uo pipefail
SYSROOT="${BP_SYSROOT:-}"      # tests work on a copy of the system files instead of /
case "${1:-}" in
    status) ;;
    apply|confirm|revert)
        [ -n "$SYSROOT" ] || [ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; } ;;
    *) sed -n '3,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT="$SYSROOT/etc/systemd/system/bp-monitor.service"
STATE_DIR="$SYSROOT/var/lib/boot_speed"
OFF_LIST="$SYSROOT/var/lib/boot_speed.disabled"      # "unit mask" or "unit user-mask" per line
AUTOLOGIN="$SYSROOT/etc/systemd/system/getty@tty1.service.d/autologin.conf"
GENERATORS="$SYSROOT/etc/systemd/system-generators"
BOOT="$SYSROOT/boot/firmware"
TRIAL_KERNEL=kernel8_raw.img
TRIAL_CMDLINE=cmdline_try.txt

# trace_eval_init fills in names for the kernel's tracing files, in the background. Kernels
# before the fix "tracing: skip boot kprobe setup when no events were requested" (6.18.50 is
# one) stop and wait for it, 1.15 s on a Zero 2 W. Without it tracing still works and shows
# numbers instead of some names.
KERNEL_OPTION=initcall_blacklist=trace_eval_init

SERVICES=(
    # Remote desktop: the board runs without one.
    wayvnc.service wayvnc-control.service
    # Only makes services wait for the network, and nothing here needs that.
    NetworkManager-wait-online.service
    # Printing and network drives.
    cups.service cups.socket cups.path nfs-client.target
    # Raspberry Pi 4/5 boot EEPROM; graphics settings for the X desktop.
    rpi-eeprom-update.service glamor-test.service rp1-test.service
    # Works on LVM volumes only.
    e2scrub_reap.service e2scrub_all.timer
    # Boot splash. Not plymouth-quit: the initramfs starts a splash of its own, and as long as a
    # boot still uses the initramfs, that is what ends it.
    plymouth-start.service
    # Background upkeep that competes with the monitor. `apt update` by hand still works.
    apt-daily.timer apt-daily-upgrade.timer man-db.timer
)
# Sound. These belong to the user session, so every login starts them.
USER_SERVICES=(
    pipewire.service pipewire.socket pipewire-pulse.service pipewire-pulse.socket
    wireplumber.service filter-chain.service mpris-proxy.service
)
# The kernel's own console keyboard is US. Any other layout still needs these two.
grep -qs '^XKBLAYOUT="us"' "$SYSROOT/etc/default/keyboard" &&
    SERVICES+=(keyboard-setup.service console-setup.service)

# --- timing -----------------------------------------------------------------

# Seconds the boot firmware ran before the kernel started. The kernel log cannot show it: its
# clock starts at zero. The chip's 1 MHz counter runs from power-on, so take that counter
# minus the kernel clock. Root only.
firmware_seconds() {
    grep -qs bcm2837 /proc/device-tree/compatible || return
    python3 - 2>/dev/null <<'EOF'
import mmap, os, struct, time
with open("/proc/device-tree/soc/ranges", "rb") as f:
    peripherals = struct.unpack(">2I", f.read(8))[1]
fd = os.open("/dev/mem", os.O_RDONLY | os.O_SYNC)
page = mmap.mmap(fd, 4096, mmap.MAP_SHARED, mmap.PROT_READ, offset=peripherals + 0x3000)
counter = memoryview(page).cast("I")
high, low = counter[2], counter[1]
if counter[2] != high:      # the low half wrapped between the two reads
    high, low = counter[2], counter[1]
seconds = (high << 32 | low) / 1e6 - time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
if 0 < seconds < 60:
    print(f"{seconds:.2f}")
EOF
}

show_seconds() { systemctl show -P "$@" 2>/dev/null | awk '$1 > 0 { printf "%.2f", $1 / 1e6 }'; }

# This boot as key=value lines, in seconds after the kernel started.
measure() {
    echo "firmware=$(firmware_seconds)"
    echo "systemd=$(show_seconds UserspaceTimestampMonotonic)"
    echo "services=$(show_seconds UnitsLoadFinishTimestampMonotonic)"
    echo "oled=$(show_seconds ActiveEnterTimestampMonotonic bp-monitor-prepare.service)"
    echo "sampling=$(journalctl -b -u bp-monitor -o short-monotonic --no-pager 2>/dev/null |
        sed -n '/sampling at 125 Hz/{s/^\[ *\([0-9.]*\)\].*/\1/p;q}')"
    echo "ram=$(awk '/^MemTotal/ { printf "%.0f", $2 / 1024 }' /proc/meminfo)"
}

# One line per measured boot. Never deleted, so that later rounds can be compared.
record() { echo "$(date '+%F %T') $1 $(tr '\n' ' ' < "$2")" >> "$STATE_DIR/boots.txt"; }

value() { sed -n "s/^$2=//p" "$1"; }

# print_times <file>...: one column per file, counted from power-on if every file allows it.
print_times() {
    local file key add=1
    for file in "$@"; do [ -n "$(value "$file" firmware)" ] || add=0; done
    if [ "$add" -eq 1 ]; then
        echo "Seconds after power-on:"
    else
        echo "Seconds after the kernel started (firmware time not included, it needs sudo):"
    fi
    for key in firmware:"kernel starts" systemd:"systemd starts" services:"first services start" \
               oled:"OLED start screen is on" sampling:"sampling starts"; do
        [ "$key" = "firmware:kernel starts" ] && [ "$add" -eq 0 ] && continue
        printf '  %-26s' "${key#*:}"
        for file in "$@"; do
            awk -v t="$(value "$file" "${key%%:*}")" -v fw="$(value "$file" firmware)" \
                -v add="$add" -v first="${key%%:*}" 'BEGIN {
                    if (t == "") printf "%10s", "-"
                    else printf "%10.1f", t + (add && first != "firmware" ? fw : 0) }'
        done
        echo
    done
    printf '  %-26s' "RAM Linux can use, MB"
    for file in "$@"; do printf '%10s' "$(value "$file" ram)"; done
    echo
}

# --- services ---------------------------------------------------------------

# "unit state" per line. One systemctl call for all of them: each call takes a while here.
# The first argument is --system or --global (the units of every user session).
unit_states() { paste -d' ' <(printf '%s\n' "${@:2}") <(systemctl "$1" is-enabled "${@:2}" 2>/dev/null); }

listed() { awk -v how="$1" '$2 == how { print $1 }' "$OFF_LIST" 2>/dev/null; }     # listed <how>

switch_off() {   # switch_off <--system|--global> <how, as in OFF_LIST> <unit>...
    local scope="$1" how="$2" new failed
    shift 2
    mapfile -t new < <(unit_states "$scope" "$@" | awk '$2 != "not-found" && $2 !~ /^masked/ { print $1 }')
    [ "${#new[@]}" -gt 0 ] || return 0
    printf "%s $how\n" "${new[@]}" >> "$OFF_LIST"
    # Masking does not touch "enabled", so `revert` only has to unmask.
    if [ "$scope" = --global ]; then systemctl --global mask "${new[@]}"
    else systemctl mask --now "${new[@]}"; fi 2>&1 | grep -v '^Created symlink'
    failed="$(unit_states "$scope" "${new[@]}" | awk '$2 !~ /^masked/ { printf " %s", $1 }')"
    [ -z "$failed" ] || echo "   could not switch off:$failed" >&2
}

switch_off_services() {
    switch_off --system mask "${SERVICES[@]}"
    switch_off --global user-mask "${USER_SERVICES[@]}"
    # systemd only reads names that end in .conf.
    [ ! -f "$AUTOLOGIN" ] || mv "$AUTOLOGIN" "$AUTOLOGIN.boot_speed.bak"
    mkdir -p "$SYSROOT/etc/cloud"
    touch "$SYSROOT/etc/cloud/cloud-init.disabled" "$OFF_LIST"
    echo "   off: $(switched_off)"
}

switched_off() {
    local units
    mapfile -t units < <(awk '$2 != "user-mask" { print $1 }' "$OFF_LIST" 2>/dev/null)
    [ "${#units[@]}" -eq 0 ] || unit_states --system "${units[@]}" | awk '$2 ~ /^masked/ { printf "%s ", $1 }'
    mapfile -t units < <(listed user-mask)
    [ "${#units[@]}" -eq 0 ] || unit_states --global "${units[@]}" | awk '$2 ~ /^masked/ { printf "%s ", $1 }'
    [ ! -f "$AUTOLOGIN.boot_speed.bak" ] || [ -f "$AUTOLOGIN" ] || printf 'login-on-HDMI-console '
}

switch_on_services() {
    local units
    if [ -f "$AUTOLOGIN.boot_speed.bak" ]; then
        # One written since then is newer than ours.
        if [ -f "$AUTOLOGIN" ]; then rm -f "$AUTOLOGIN.boot_speed.bak"
        else mv "$AUTOLOGIN.boot_speed.bak" "$AUTOLOGIN"; fi
    fi
    [ -f "$OFF_LIST" ] || return 0
    mapfile -t units < <(listed user-mask)
    [ "${#units[@]}" -gt 0 ] && systemctl --global unmask "${units[@]}" >/dev/null 2>&1
    mapfile -t units < <(awk '$2 != "user-mask" { print $1 }' "$OFF_LIST")
    [ "${#units[@]}" -gt 0 ] && systemctl --system unmask "${units[@]}" >/dev/null 2>&1
    # The first version of this script disabled its units as well; it listed them without "mask".
    mapfile -t units < <(awk 'NF == 1' "$OFF_LIST")
    [ "${#units[@]}" -gt 0 ] && systemctl --system enable "${units[@]}" >/dev/null 2>&1
    rm -f "$OFF_LIST" "$SYSROOT/etc/cloud/cloud-init.disabled"
}

# --- swap layout ------------------------------------------------------------

save_swap_layout() {
    local packaged="$SYSROOT/usr/lib/systemd/system-generators/rpi-swap-generator"
    local saved="$STATE_DIR/swap" file
    [ -x "$packaged" ] || { echo "   rpi-swap is not installed, nothing to do"; return; }
    rm -rf "$saved"
    mkdir -p "$saved/units" "$saved/run" "$GENERATORS"
    if ! "$packaged" "$saved/units" "$saved/units" "$saved/units" ||
       ! ls "$saved"/units/*.swap >/dev/null 2>&1; then
        rm -rf "$saved"
        echo "   could not save it; it is worked out on every boot as before" >&2
        return
    fi
    for file in $(grep -ls 'generated by rpi-swap-generator' \
                  "$SYSROOT"/run/systemd/zram-generator.conf.d/* "$SYSROOT"/run/sysctl.d/*); do
        mkdir -p "$saved/$(dirname "${file#"$SYSROOT"/}")"
        cp "$file" "$saved/${file#"$SYSROOT"/}"
    done

    sed "s|@SYSROOT@|$SYSROOT|" > "$GENERATORS/rpi-swap-generator" <<'EOF'
#!/bin/sh
# Written by scripts/boot_speed.sh; `boot_speed.sh revert` removes it.
#
# The packaged generator works out the swap layout in Python on every boot, and no service
# starts before it is done (2-3 s on a Zero 2 W). The answer depends only on the inputs below:
# replay the saved one while they are unchanged, run the packaged generator otherwise.
root="@SYSROOT@"
packaged="$root/usr/lib/systemd/system-generators/rpi-swap-generator"
saved="$root/var/lib/boot_speed/swap"

inputs() {
    for dir in /etc /run /usr/local/lib /usr/lib; do
        cksum "$root$dir"/rpi/swap.conf "$root$dir"/rpi/swap.conf.d/*
    done 2> /dev/null
    cksum "$packaged" "$root"/usr/bin/rpi-systemd-config "$root"/usr/lib/rpi-swap/bin/* 2> /dev/null
    awk '/^MemTotal/ { print "RAM", int($2 / 65536) }' /proc/meminfo
}

if [ "${1:-}" = --inputs ]; then
    inputs
    exit 0
fi
if [ -s "$saved/inputs" ] && [ "$(inputs)" = "$(cat "$saved/inputs")" ]; then
    cp -rd "$saved/units/." "$1/" && cp -rd "$saved/run/." "$root/run/" && exit 0
fi
exec "$packaged" "$@"
EOF
    chmod 755 "$GENERATORS/rpi-swap-generator"
    # With the saved layout in place early, this one would define the same swap device again. It
    # has nothing to do here: at boot it logs "zram0: ... ignoring".
    ln -sfn /dev/null "$GENERATORS/zram-generator"
    "$GENERATORS/rpi-swap-generator" --inputs > "$saved/inputs"
    echo "   saved: $(basename -a "$saved"/units/*.swap | tr '\n' ' ')"
}

swap_layout_state() {
    [ -s "$STATE_DIR/swap/inputs" ] || { echo "worked out in Python on every boot"; return; }
    if [ "$("$GENERATORS/rpi-swap-generator" --inputs)" = "$(cat "$STATE_DIR/swap/inputs")" ]; then
        echo "saved"
    else
        echo "saved, but the swap settings have changed since: run apply again"
    fi
}

# --- boot files -------------------------------------------------------------

MARK_BEGIN="# >>> boot_speed.sh"
MARK_END="# <<< boot_speed.sh"

# config.txt without our changes (stdin to stdout).
original_config() { sed -e "/^$MARK_BEGIN/,/^$MARK_END/d" -e 's/^#boot_speed# //'; }

# config.txt with our changes. The lines they replace are commented out, so that each setting
# appears once. Arguments: extra lines.
fast_config() {
    original_config | awk '
        /^(auto_initramfs|camera_auto_detect|display_auto_detect|force_eeprom_read|max_framebuffers)=/ ||
        /^gpu_mem(_256|_512|_1024)?=/ || /^initramfs[ \t]/ { print "#boot_speed# " $0; next }
        { print }'
    printf '%s\n' "$MARK_BEGIN: 'scripts/boot_speed.sh revert' removes this block" "[all]" \
        auto_initramfs=0 camera_auto_detect=0 display_auto_detect=0 force_eeprom_read=0 \
        max_framebuffers=0 "$@" "$MARK_END"
}

# The setting for the small firmware build, unless its files are missing or config.txt asks for
# another build.
small_firmware() {
    [ -s "$BOOT/start_cd.elf" ] && [ -s "$BOOT/fixup_cd.dat" ] &&
        ! grep -qE '^[[:space:]]*(start_x|start_debug|start_file|fixup_file)=' "$BOOT/config.txt" &&
        echo gpu_mem=16
}
firmware_ram() { vcgencmd get_mem gpu 2>/dev/null | sed -n 's/^gpu=\([0-9]*\)M$/\1/p'; }

# cmdline.txt without and with our option (stdin to stdout). The kernel gets the first line.
original_cmdline() { sed "1s/ $KERNEL_OPTION//"; }
fast_cmdline() { original_cmdline | sed "1s/\$/ $KERNEL_OPTION/"; }

on_trial_boot() {
    [ "$(od -An -tu1 "$SYSROOT/proc/device-tree/chosen/bootloader/tryboot" 2>/dev/null | tr -d ' \n')" = 0001 ]
}
kernel_is_compressed() { [ "$(od -An -tx1 -N2 "$BOOT/kernel8.img" | tr -d ' ')" = 1f8b ]; }
unpacked_kernel() { if kernel_is_compressed; then zcat "$BOOT/kernel8.img"; else cat "$BOOT/kernel8.img"; fi; }
boot_files_kept() { grep -q "^$MARK_BEGIN" "$BOOT/config.txt"; }
remove_trial() { rm -f "$BOOT/tryboot.txt" "$BOOT/$TRIAL_CMDLINE" "$BOOT/$TRIAL_KERNEL"; }

# Kept, and with all that this version of the script would set. `confirm` leaves out gpu_mem if
# it had no effect in the trial, so either form counts.
boot_files_current() {
    boot_files_kept && ! kernel_is_compressed &&
        fast_cmdline < "$BOOT/cmdline.txt" | cmp -s - "$BOOT/cmdline.txt" &&
        # shellcheck disable=SC2046  # no argument at all if it prints nothing
        { fast_config < "$BOOT/config.txt" | cmp -s - "$BOOT/config.txt" ||
          fast_config $(small_firmware) < "$BOOT/config.txt" | cmp -s - "$BOOT/config.txt"; }
}

# Reasons not to touch the boot files on this system; empty if there are none.
boot_files_blocker() {
    local config="$SYSROOT/boot/config-$(uname -r)" option
    case "$(uname -r)" in *-rpi-v8) ;; *) echo "this kernel is not kernel8.img"; return ;; esac
    grep -qE '^[[:space:]]*(kernel|os_prefix|cmdline)=' "$BOOT/config.txt" &&
        { echo "config.txt already names its own kernel or cmdline"; return; }
    grep -qE '(^| )root=(PARTUUID=|/dev/mmcblk)' "$BOOT/cmdline.txt" ||
        { echo "without an initramfs the kernel only finds root=PARTUUID=... or /dev/mmcblk..."; return; }
    for option in EXT4_FS MMC_BLOCK MMC_BCM2835 DEVTMPFS_MOUNT; do
        grep -qx "CONFIG_$option=y" "$config" || { echo "CONFIG_$option is not built into the kernel"; return; }
    done
}

prepare_trial() {
    local blocker
    if on_trial_boot; then
        echo "   this is the trial boot: keep its files with  sudo scripts/boot_speed.sh confirm"
        return
    fi
    remove_trial
    if boot_files_current; then
        echo "   already in effect"
        return
    fi
    blocker="$(boot_files_blocker)"
    if [ -n "$blocker" ]; then
        echo "   not changed: $blocker" >&2
        return
    fi
    # "ARM\x64" at byte 56 marks a plain arm64 kernel. The kernel options make the trial boot
    # record how long each of its own steps takes.
    if ! unpacked_kernel > "$BOOT/$TRIAL_KERNEL" ||
       [ "$(od -An -c -j56 -N4 "$BOOT/$TRIAL_KERNEL" | tr -d ' ')" != ARMd ] ||
       ! echo "$(fast_cmdline < "$BOOT/cmdline.txt" | tr -d '\n') initcall_debug log_buf_len=1M" \
           > "$BOOT/$TRIAL_CMDLINE" ||
       ! fast_config $(small_firmware) "kernel=$TRIAL_KERNEL" "cmdline=$TRIAL_CMDLINE" \
           < "$BOOT/config.txt" > "$BOOT/tryboot.txt"; then
        remove_trial
        echo "   could not write the trial files; config.txt is unchanged" >&2
        return
    fi
    sync -f "$BOOT"
    cat <<'EOF'
   ready to try, config.txt is unchanged. Next:
       sudo reboot '0 tryboot'
       sudo scripts/boot_speed.sh confirm      (after logging in again)
   Not back after two minutes? Unplug the Pi and plug it in again: it starts with the old files.
EOF
}

confirm() {
    local file gpu_mem
    if ! on_trial_boot; then
        if [ -f "$BOOT/tryboot.txt" ]; then
            echo "This is not the trial boot. Start it with:  sudo reboot '0 tryboot'" >&2
        else
            echo "Nothing to confirm. Start with:  sudo scripts/boot_speed.sh apply" >&2
        fi
        exit 1
    fi
    if ! [ -f "$BOOT/tryboot.txt" ] || ! unpacked_kernel | cmp -s - "$BOOT/$TRIAL_KERNEL"; then
        echo "The boot files changed since apply. Run apply again after a normal reboot." >&2
        exit 1
    fi
    save_trial_details
    gpu_mem="$(grep -x 'gpu_mem=16' "$BOOT/tryboot.txt")"
    if [ -n "$gpu_mem" ] && [ "$(firmware_ram)" != 16 ]; then
        # Only what this boot has shown to work may go into config.txt.
        echo "The firmware did not use gpu_mem=16 in this trial, so that setting is left out." >&2
        gpu_mem=
    fi
    # In this order the Pi can boot after every single step.
    for file in config.txt cmdline.txt; do
        [ -f "$BOOT/$file.boot_speed.bak" ] || cp "$BOOT/$file" "$BOOT/$file.boot_speed.bak"
    done
    cp "$BOOT/kernel8.img" "$BOOT/kernel8.img.boot_speed.bak"
    fast_cmdline < "$BOOT/cmdline.txt" > "$BOOT/cmdline.txt.new" &&
        fast_config $gpu_mem < "$BOOT/config.txt" > "$BOOT/config.txt.new" && sync -f "$BOOT" &&
        mv "$BOOT/cmdline.txt.new" "$BOOT/cmdline.txt" &&
        mv "$BOOT/config.txt.new" "$BOOT/config.txt" && sync -f "$BOOT" &&
        mv "$BOOT/$TRIAL_KERNEL" "$BOOT/kernel8.img" || { echo "Could not write to $BOOT." >&2; exit 1; }
    remove_trial
    sync -f "$BOOT"
    echo "Kept. Every boot now uses these files (old ones: $BOOT/*.boot_speed.bak)."
    echo
    status
}

# What the next round of tuning needs from this boot: its times, the kernel's slowest steps, and
# when the kernel and systemd did what. No other program's messages.
save_trial_details() {
    mkdir -p "$STATE_DIR"
    measure > "$STATE_DIR/trial"
    record trial "$STATE_DIR/trial"
    journalctl -k -b -o cat --no-pager 2>/dev/null |
        sed -nE 's/^(initcall|probe of) ([^ ]+) returned .* after ([0-9]+) usecs$/\3 \2/p' |
        sort -rn | head -20 > "$STATE_DIR/kernel_steps.txt"
    dmesg 2>/dev/null | grep -vE '\] (calling|initcall|probe of|entering initcall) ' > "$STATE_DIR/kernel.log"
    journalctl -b -o short-monotonic --no-pager _PID=1 + _SYSTEMD_UNIT=bp-monitor-prepare.service \
        + _SYSTEMD_UNIT=bp-monitor.service 2>/dev/null | head -400 > "$STATE_DIR/systemd.log"
    chmod 644 "$STATE_DIR"/*.txt "$STATE_DIR"/*.log
}

revert_boot_files() {
    remove_trial
    if boot_files_kept; then
        original_config < "$BOOT/config.txt" > "$BOOT/config.txt.new" && sync -f "$BOOT" &&
            mv "$BOOT/config.txt.new" "$BOOT/config.txt"
    fi
    if head -1 "$BOOT/cmdline.txt" | grep -qF " $KERNEL_OPTION"; then
        original_cmdline < "$BOOT/cmdline.txt" > "$BOOT/cmdline.txt.new" && sync -f "$BOOT" &&
            mv "$BOOT/cmdline.txt.new" "$BOOT/cmdline.txt"
    fi
    if [ -f "$BOOT/kernel8.img.boot_speed.bak" ]; then
        # Only if it is still the same kernel: an update since then must not be undone.
        if zcat "$BOOT/kernel8.img.boot_speed.bak" 2>/dev/null | cmp -s - "$BOOT/kernel8.img"; then
            mv "$BOOT/kernel8.img.boot_speed.bak" "$BOOT/kernel8.img"
        fi
    fi
    rm -f "$BOOT"/{config.txt,cmdline.txt,kernel8.img}.boot_speed.bak
    sync -f "$BOOT"
}

# --- commands ---------------------------------------------------------------

apply() {
    [ -f "$UNIT" ] || { echo "$UNIT not found: install the service first (scripts/install_service.sh)." >&2; exit 1; }
    mkdir -p "$STATE_DIR"
    if ! [ -s "$STATE_DIR/before" ]; then
        measure > "$STATE_DIR/before"
        record before "$STATE_DIR/before"
        # The firmware's own log, while it still is the full build: the small one writes none.
        vclog --msg > "$STATE_DIR/firmware.log" 2>&1
        chmod 644 "$STATE_DIR/firmware.log"
    fi

    # First, because every systemctl step below makes systemd run the generators again.
    echo "== swap layout"
    save_swap_layout
    echo "== bp-monitor starts early"
    [ -f "$UNIT.boot_speed.bak" ] || cp -a "$UNIT" "$UNIT.boot_speed.bak"
    "$HERE/install_service.sh" refresh | sed 's/^/   /' || exit 1
    echo "== services this device does not use"
    switch_off_services
    echo "== boot files"
    prepare_trial
    echo "The other changes take effect at the next boot. The running service is not restarted."
}

status() {
    local now
    now="$(mktemp)"
    measure > "$now"
    if [ -s "$STATE_DIR/before" ]; then
        printf '%-28s%10s%10s\n' "" "before" "this boot"
        print_times "$STATE_DIR/before" "$now"
    else
        print_times "$now"
    fi
    rm -f "$now"

    echo "In effect:"
    printf '  %-16s' "bp-monitor"
    grep -qs '^After=.*systemd-remount-fs' "$UNIT" && echo "starts early" || echo "waits for the whole system"
    printf '  %-16s' "boot files"
    if on_trial_boot; then echo "trial boot, not kept yet: sudo scripts/boot_speed.sh confirm"
    elif [ -f "$BOOT/tryboot.txt" ]; then echo "ready to try: sudo reboot '0 tryboot'"
    elif ! boot_files_kept; then echo "original"
    elif kernel_is_compressed; then echo "fast, but a kernel update brought back the compressed kernel: run apply again"
    elif ! boot_files_current; then echo "fast, but this version of the script has more to try: run apply again"
    else echo "fast"; fi
    printf '  %-16s%s\n' "swap layout" "$(swap_layout_state)"
    printf '  %-16s%s\n' "switched off" "$(switched_off)"
    if [ -s "$STATE_DIR/kernel_steps.txt" ]; then
        echo "Slowest kernel steps in the trial boot:"
        head -5 "$STATE_DIR/kernel_steps.txt" | awk '{ printf "  %6.2f s  %s\n", $1 / 1e6, $2 }'
    fi
}

revert() {
    if [ -f "$UNIT.boot_speed.bak" ]; then
        # The old start order with what the service runs now: the cuff reading may be newer.
        awk 'NR == FNR { if (/^ExecStart=/) exec = $0; if (/^Environment=/) env = env $0 "\n"; next }
             /^(Environment|ExecStart)=/ { printf "%s", env; env = "" }
             /^Environment=/ { next }
             /^ExecStart=/ { print exec; next }
             { print }' "$UNIT" "$UNIT.boot_speed.bak" > "$UNIT.new" && mv "$UNIT.new" "$UNIT"
        rm -f "$UNIT.boot_speed.bak"
        if ! grep -q bp-monitor-prepare "$UNIT"; then
            rm -f "$SYSROOT/etc/systemd/system/bp-monitor-prepare.service"
            rm -rf "$SYSROOT/usr/local/lib/bp-monitor"
        fi
        echo "restored $UNIT"
    fi
    switch_on_services
    rm -f "$GENERATORS/rpi-swap-generator" "$GENERATORS/zram-generator"
    rmdir "$GENERATORS" 2>/dev/null
    revert_boot_files
    # The measurements stay; "before" goes, because the next apply starts from this slower boot.
    rm -rf "$STATE_DIR/swap" "$STATE_DIR/before"
    systemctl daemon-reload
    echo "Reverted to the original boot, without the changes of any version of this script."
    echo "Takes effect at the next boot. The measurements stay in $STATE_DIR."
}

"$1"
