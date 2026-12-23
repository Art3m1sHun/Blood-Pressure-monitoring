#!/usr/bin/env bash
#
# scripts/boot_speed.sh and scripts/install_service.sh on a copy of the system files.
#
# A mistake in these can stop the board from starting or bring back an old cuff reading, and
# neither shows until a reboot. BP_SYSROOT points both scripts at a scratch tree, and stubs
# stand in for systemctl and the other system programs, so this needs no root and no Pi.
#
# Usage: test_boot_speed.sh <repo_root> [python]

set -uo pipefail

REPO_ROOT="${1:?repo root required}"
PYTHON="${2:-python3}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

export BP_SYSROOT="$WORK/root"
R="$BP_SYSROOT"
BOOT="$R/boot/firmware"
UNIT="$R/etc/systemd/system/bp-monitor.service"
GENERATORS="$R/etc/systemd/system-generators"
KERNEL=6.18.50+rpt-rpi-v8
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
has() { grep -qxF -- "$2" "$1"; }                         # has <file> <whole line>
same() { cmp -s "$1" "$2"; }
is_state() { [ "$(systemctl is-enabled "$1")" = "$2" ]; }
is_user_state() { [ "$(systemctl --global is-enabled "$1")" = "$2" ]; }
boot_speed() { "$REPO_ROOT/scripts/boot_speed.sh" "$@" > "$WORK/out" 2>&1; }
says() { grep -qF -- "$1" "$WORK/out"; }

# --- stubs ------------------------------------------------------------------

mkdir -p "$WORK/stubs" "$WORK/units" "$WORK/user-units"
export PATH="$WORK/stubs:$PATH" WORK

cat > "$WORK/stubs/systemctl" <<'EOF'
#!/bin/sh
# Keeps "enabled", "static", ... per unit in $WORK/units, like systemctl is-enabled reports it,
# and in $WORK/user-units with --global.
echo "$*" >> "$WORK/systemctl_calls"
dir="$WORK/units"
case "$1" in --system) shift ;; --global) dir="$WORK/user-units"; shift ;; esac
cd "$dir" || exit 1
verb="$1"; shift
[ "${1:-}" = --now ] && shift
for u in "$@"; do
    case "$verb" in
        mask) [ "$u" = "${UNMASKABLE:-}" ] && { echo "Failed to mask unit" >&2; continue; } ;;
    esac
    case "$verb" in
        is-enabled) if [ -f "$u.masked" ]; then echo masked; elif [ -f "$u" ]; then cat "$u"; else echo not-found; fi ;;
        mask)   : > "$u.masked" ;;
        unmask) rm -f "$u.masked" ;;
        enable) echo enabled > "$u" ;;
    esac
done
exit 0
EOF
printf '#!/bin/sh\necho %s\n' "$KERNEL" > "$WORK/stubs/uname"
printf '#!/bin/sh\n[ "$1" = -k ] && printf "%%s\\n" "initcall fast_init+0x0/0x10 returned 0 after 900 usecs" "initcall slow_init+0x0/0x10 returned 0 after 1150000 usecs"\nexit 0\n' > "$WORK/stubs/journalctl"
printf '#!/bin/sh\necho "006794.412: arm_loader: Starting ARM"\n' > "$WORK/stubs/vclog"
printf '#!/bin/sh\necho "gpu=${FIRMWARE_RAM:-16}M"\n' > "$WORK/stubs/vcgencmd"
printf '#!/bin/sh\nprintf "%%s\\n" "[    0.1] calling  slow_init+0x0/0x10 @ 1" "[    1.2] initcall slow_init+0x0/0x10 returned 0 after 1150000 usecs" "[    3.1] mmcblk0: p1 p2"\n' > "$WORK/stubs/dmesg"
printf '#!/bin/sh\necho "1 w2@0x3c 0x00 0xaf"\n' > "$WORK/stubs/python-stub"
chmod +x "$WORK"/stubs/*

for u in wayvnc.service NetworkManager-wait-online.service cups.service cups.socket cups.path \
         rpi-eeprom-update.service apt-daily.timer apt-daily-upgrade.timer keyboard-setup.service ssh.service; do
    echo enabled > "$WORK/units/$u"
done
for u in pipewire.service pipewire.socket pipewire-pulse.service pipewire-pulse.socket wireplumber.service; do
    echo enabled > "$WORK/user-units/$u"
done
echo disabled > "$WORK/user-units/filter-chain.service"
echo static > "$WORK/units/plymouth-start.service"
echo static > "$WORK/units/plymouth-quit.service"
echo disabled > "$WORK/units/man-db.timer"
# Left by the first version of the script, which disabled its units as well as masking them.
echo disabled > "$WORK/units/wayvnc-control.service"
: > "$WORK/units/wayvnc-control.service.masked"

# --- the system before ------------------------------------------------------

mkdir -p "$R"/{etc/systemd/system/getty@tty1.service.d,etc/default,etc/rpi,run,usr/bin,var/lib} "$BOOT" \
         "$R"/usr/lib/{systemd/system-generators,rpi-swap/bin} "$R/proc/device-tree/chosen/bootloader"

cat > "$UNIT" <<EOF
[Unit]
Description=Blood-pressure monitor
After=local-fs.target systemd-modules-load.service

[Service]
Type=simple
User=$(id -un)
WorkingDirectory=/home/someone/bp-deploy
Environment=BP_PYTHON=$WORK/stubs/python-stub
ExecStartPre=+/bin/sh -c 'governor'
ExecStart=/home/someone/bp-deploy/blood_pressure --calib 118/76
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
cp "$UNIT" "$WORK/unit.orig"

AUTOLOGIN="$R/etc/systemd/system/getty@tty1.service.d/autologin.conf"
printf '[Service]\nExecStart=\nExecStart=-/sbin/agetty --autologin someone %%I $TERM\n' > "$AUTOLOGIN"
cp "$AUTOLOGIN" "$WORK/autologin.orig"

cat > "$BOOT/config.txt" <<'EOF'
dtparam=i2c_arm=on
gpu_mem=64
camera_auto_detect=1
display_auto_detect=1
auto_initramfs=1
dtoverlay=vc4-kms-v3d
max_framebuffers=2
arm_64bit=1

[cm4]
otg_mode=1

[all]
dtoverlay=dwc2

EOF
cp "$BOOT/config.txt" "$WORK/config.orig"
echo "console=tty1 root=PARTUUID=0a1b2c3d-02 rootfstype=ext4 rootwait quiet" > "$BOOT/cmdline.txt"
cp "$BOOT/cmdline.txt" "$WORK/cmdline.orig"
echo "small firmware" > "$BOOT/start_cd.elf"
echo "its fixups" > "$BOOT/fixup_cd.dat"
KERNEL_OPTION=initcall_blacklist=trace_eval_init
printf 'CONFIG_%s=y\n' EXT4_FS MMC_BLOCK MMC_BCM2835 DEVTMPFS_MOUNT > "$R/boot/config-$KERNEL"
echo 'XKBLAYOUT="us"' > "$R/etc/default/keyboard"

make_kernel() {   # make_kernel <raw file> <text>: a plain arm64 kernel has "ARM\x64" at byte 56
    { head -c 56 /dev/zero; printf 'ARMd'; echo "$2"; } > "$1"
}
make_kernel "$WORK/kernel.raw" "first kernel"
gzip -c "$WORK/kernel.raw" > "$BOOT/kernel8.img"
cp "$BOOT/kernel8.img" "$WORK/kernel.orig"

boot_as() { printf '\0\0\0%b' "$1" > "$R/proc/device-tree/chosen/bootloader/tryboot"; }
boot_as '\0'

echo wayvnc-control.service > "$R/var/lib/boot_speed.disabled"

# Like the packaged generator: units where it is told, settings straight into /run.
echo "[Main]" > "$R/etc/rpi/swap.conf"
cat > "$R/usr/lib/systemd/system-generators/rpi-swap-generator" <<EOF
#!/bin/sh
echo run >> "$WORK/generator_runs"
mkdir -p "\$1/swap.target.wants" "$R/run/systemd/zram-generator.conf.d" "$R/run/sysctl.d"
echo "What=/dev/zram0" > "\$1/dev-zram0.swap"
ln -sf ../dev-zram0.swap "\$1/swap.target.wants/dev-zram0.swap"
printf '# Automatically generated by rpi-swap-generator\nzram-size=415\n' > "$R/run/systemd/zram-generator.conf.d/20-rpi.conf"
printf '# Automatically generated by rpi-swap-generator\nvm.page-cluster=0\n' > "$R/run/sysctl.d/70-rpi.conf"
EOF
chmod +x "$R/usr/lib/systemd/system-generators/rpi-swap-generator"

# --- the prepare step on a hung I2C bus, in the background: it takes 10 s ----

mkdir -p "$WORK/prepare/stubs"
printf '#!/bin/sh\nsleep 1\nexit 1\n' > "$WORK/prepare/stubs/i2cget"
printf '#!/bin/sh\necho "$*" >> "%s"\n' "$WORK/prepare/sent" > "$WORK/prepare/stubs/i2ctransfer"
for tool in modprobe chgrp chmod; do printf '#!/bin/sh\n' > "$WORK/prepare/stubs/$tool"; done
chmod +x "$WORK"/prepare/stubs/*
cp "$REPO_ROOT/scripts/boot_prepare.sh" "$WORK/prepare/"
printf '1 w2@0x3c 0x00 0xae\n1 w3@0x3c 0x40 0x01 0x02\n' > "$WORK/prepare/oled_boot.txt"
(
    start=$SECONDS
    PATH="$WORK/prepare/stubs:$PATH" sh "$WORK/prepare/boot_prepare.sh" 2> "$WORK/prepare/err"
    echo "$? $((SECONDS - start))" > "$WORK/prepare/result"
) &

# --- apply ------------------------------------------------------------------

boot_speed apply
check "apply succeeds" [ $? -eq 0 ]

check "unit: runs the same command" has "$UNIT" "ExecStart=/home/someone/bp-deploy/blood_pressure --calib 118/76"
check "unit: same folder" has "$UNIT" "WorkingDirectory=/home/someone/bp-deploy"
check "unit: same interpreter" has "$UNIT" "Environment=BP_PYTHON=$WORK/stubs/python-stub"
check "unit: waits only for the root filesystem" has "$UNIT" "After=bp-monitor-prepare.service systemd-remount-fs.service"
check "unit: no longer waits for all filesystems" not grep -q '^After=.*local-fs' "$UNIT"
check "unit: no implicit wait for basic.target" has "$UNIT" "DefaultDependencies=no"
check "unit: stopped at shutdown" has "$UNIT" "Conflicts=shutdown.target"
check "prepare: unit written" [ -s "$R/etc/systemd/system/bp-monitor-prepare.service" ]
check "prepare: script is executable" [ -x "$R/usr/local/lib/bp-monitor/boot_prepare.sh" ]
check "prepare: start screen drawn" has "$R/usr/local/lib/bp-monitor/oled_boot.txt" "1 w2@0x3c 0x00 0xaf"

for u in wayvnc.service cups.service cups.socket cups.path rpi-eeprom-update.service \
         apt-daily.timer apt-daily-upgrade.timer plymouth-start.service keyboard-setup.service; do
    check "off: $u" is_state "$u" masked
done
for u in pipewire.service pipewire.socket pipewire-pulse.service wireplumber.service filter-chain.service; do
    check "off for every login: $u" is_user_state "$u" masked
done
check "no automatic login on the HDMI console" [ ! -e "$AUTOLOGIN" ]
check "what is off is listed" eval 'grep "off:" "$WORK/out" | grep "wayvnc.service" | grep "pipewire.socket" | grep -q "login-on-HDMI-console"'
check "ssh is left alone" is_state ssh.service enabled
check "whatever ends the initramfs splash is left alone" is_state plymouth-quit.service static
check "one systemctl call switches them all off" [ "$(grep -c '^mask' "$WORK/systemctl_calls")" -eq 1 ]
check "cloud-init is off" [ -e "$R/etc/cloud/cloud-init.disabled" ]
check "the boot before the change is recorded" grep -qE '^20[0-9-]+ [0-9:]+ before .*ram=[0-9]+' "$R/var/lib/boot_speed/boots.txt"
check "the full firmware's log is recorded" grep -q 'Starting ARM' "$R/var/lib/boot_speed/firmware.log"

check "config.txt is untouched before confirm" same "$BOOT/config.txt" "$WORK/config.orig"
check "kernel8.img is untouched before confirm" same "$BOOT/kernel8.img" "$WORK/kernel.orig"
check "cmdline.txt is untouched" same "$BOOT/cmdline.txt" "$WORK/cmdline.orig"
check "trial kernel is the unpacked kernel" same "$BOOT/kernel8_raw.img" "$WORK/kernel.raw"
check "trial names that kernel" has "$BOOT/tryboot.txt" "kernel=kernel8_raw.img"
check "trial names its cmdline" has "$BOOT/tryboot.txt" "cmdline=cmdline_try.txt"
check "trial cmdline is one line" [ "$(wc -l < "$BOOT/cmdline_try.txt")" -eq 1 ]
check "trial cmdline keeps the root device" grep -q 'root=PARTUUID=0a1b2c3d-02 .*initcall_debug' "$BOOT/cmdline_try.txt"
check "trial cmdline skips the slow kernel job" grep -q " $KERNEL_OPTION " "$BOOT/cmdline_try.txt"
check "trial sets gpu_mem once, to 16" [ "$(grep '^gpu_mem' "$BOOT/tryboot.txt")" = gpu_mem=16 ]
for key in auto_initramfs camera_auto_detect display_auto_detect force_eeprom_read max_framebuffers; do
    check "trial sets $key once, to 0" [ "$(grep "^$key=" "$BOOT/tryboot.txt")" = "$key=0" ]
done
check "trial keeps the other settings" has "$BOOT/tryboot.txt" "dtoverlay=dwc2"
check "the new settings are not inside a model section" \
    [ "$(grep '^\[' "$BOOT/tryboot.txt" | tail -1)" = "[all]" ]
check "status asks for the trial" eval 'boot_speed status; says "ready to try"'

# --- the saved swap layout --------------------------------------------------

replay() { rm -rf "$WORK/gen" "$R/run/systemd" "$R/run/sysctl.d"; mkdir "$WORK/gen"
           "$GENERATORS/rpi-swap-generator" "$WORK/gen" "$WORK/gen" "$WORK/gen"; }
runs() { wc -l < "$WORK/generator_runs"; }

before=$(runs)
replay
check "swap: replayed without the packaged generator" [ "$(runs)" -eq "$before" ]
check "swap: same unit" has "$WORK/gen/dev-zram0.swap" "What=/dev/zram0"
check "swap: still enabled through a link" [ "$(readlink "$WORK/gen/swap.target.wants/dev-zram0.swap")" = ../dev-zram0.swap ]
check "swap: same zram settings" has "$R/run/systemd/zram-generator.conf.d/20-rpi.conf" "zram-size=415"
check "swap: same sysctl" has "$R/run/sysctl.d/70-rpi.conf" "vm.page-cluster=0"
check "swap: no second definition of zram0" [ "$(readlink "$GENERATORS/zram-generator")" = /dev/null ]
echo "[Zram]" >> "$R/etc/rpi/swap.conf"
replay
check "swap: changed settings run the packaged generator" [ "$(runs)" -eq $((before + 1)) ]
check "swap: status reports changed settings" eval 'boot_speed status; says "swap settings have changed"'

# --- confirm ----------------------------------------------------------------

boot_speed confirm
check "confirm refuses outside the trial boot" [ $? -ne 0 ]
check "confirm explains how to start the trial" says "sudo reboot '0 tryboot'"
check "a refused confirm changes nothing" same "$BOOT/config.txt" "$WORK/config.orig"

boot_as '\1'
make_kernel "$WORK/kernel2.raw" "second kernel"
gzip -c "$WORK/kernel2.raw" > "$BOOT/kernel8.img"
boot_speed confirm
check "confirm refuses when the kernel was updated since" [ $? -ne 0 ]
check "the updated kernel stays" eval 'zcat "$BOOT/kernel8.img" | cmp -s - "$WORK/kernel2.raw"'
cp "$WORK/kernel.orig" "$BOOT/kernel8.img"

boot_speed confirm
check "confirm succeeds in the trial boot" [ $? -eq 0 ]
check "kernel8.img is the kernel that was tried" same "$BOOT/kernel8.img" "$WORK/kernel.raw"
check "config.txt switches the initramfs off" has "$BOOT/config.txt" "auto_initramfs=0"
check "config.txt uses the standard kernel name" not grep -q '^kernel=' "$BOOT/config.txt"
check "config.txt uses the standard cmdline" not grep -q '^cmdline=' "$BOOT/config.txt"
check "config.txt keeps what the trial has shown" has "$BOOT/config.txt" "gpu_mem=16"
check "cmdline.txt: one line, the old one plus the option" \
    [ "$(cat "$BOOT/cmdline.txt")" = "$(cat "$WORK/cmdline.orig") $KERNEL_OPTION" ]
check "old config.txt is kept" same "$BOOT/config.txt.boot_speed.bak" "$WORK/config.orig"
check "old cmdline.txt is kept" same "$BOOT/cmdline.txt.boot_speed.bak" "$WORK/cmdline.orig"
check "old kernel is kept" same "$BOOT/kernel8.img.boot_speed.bak" "$WORK/kernel.orig"
check "trial files are gone" [ -z "$(ls "$BOOT" | grep -E 'tryboot|_try|_raw|\.new')" ]
check "slowest kernel step is recorded" grep -q '^1150000 slow_init' "$R/var/lib/boot_speed/kernel_steps.txt"
check "kernel log is recorded without the debug lines" \
    [ "$(cat "$R/var/lib/boot_speed/kernel.log")" = "[    3.1] mmcblk0: p1 p2" ]
check "the trial boot is recorded" grep -q ' trial ' "$R/var/lib/boot_speed/boots.txt"

boot_as '\0'
check "status: fast" eval 'boot_speed status; says "boot files      fast"'
boot_speed apply
check "a second apply prepares no new trial" [ ! -e "$BOOT/tryboot.txt" ]
check "a second apply keeps the unit's command" has "$UNIT" "ExecStart=/home/someone/bp-deploy/blood_pressure --calib 118/76"
check "the replaced settings are saved again" eval 'before=$(runs); replay; [ "$(runs)" -eq "$before" ]'

# Files kept by an earlier version of the script, without the newer settings.
cp "$BOOT/config.txt" "$WORK/config.kept"; cp "$BOOT/cmdline.txt" "$WORK/cmdline.kept"
cp "$WORK/cmdline.orig" "$BOOT/cmdline.txt"
check "status reports settings not tried yet" eval 'boot_speed status; says "has more to try"'
boot_speed apply
check "apply prepares a trial for them" grep -q "$KERNEL_OPTION" "$BOOT/cmdline_try.txt"

# A firmware that ignores the setting in the trial: it must not get into config.txt untested.
boot_as '\1'
FIRMWARE_RAM=64 boot_speed confirm
check "a setting without effect is left out" not grep -q '^gpu_mem' "$BOOT/config.txt"
check "that is said" says "did not use gpu_mem=16"
check "the rest of the trial is kept" eval 'has "$BOOT/config.txt" "auto_initramfs=0" && same "$BOOT/cmdline.txt" "$WORK/cmdline.kept"'
boot_as '\0'
boot_speed apply
check "apply does not try it again and again" [ ! -e "$BOOT/tryboot.txt" ]
cp "$WORK/config.kept" "$BOOT/config.txt"

# A kernel update brings a compressed kernel.
gzip -c "$WORK/kernel2.raw" > "$BOOT/kernel8.img"
check "status reports the kernel update" eval 'boot_speed status; says "run apply again"'
boot_speed apply
check "apply then prepares a new trial" same "$BOOT/kernel8_raw.img" "$WORK/kernel2.raw"
check "each setting still appears once" [ "$(grep -c '^auto_initramfs=' "$BOOT/tryboot.txt")" -eq 1 ]

# --- revert -----------------------------------------------------------------

sed -i 's|--calib 118/76|--calib 125/80|' "$UNIT"      # a newer cuff reading
sed -i 's/ quiet / quiet mine=1 /' "$BOOT/cmdline.txt"    # an option somebody added since
boot_speed revert
check "revert succeeds" [ $? -eq 0 ]
check "revert: cmdline.txt loses our option and nothing else" \
    [ "$(cat "$BOOT/cmdline.txt")" = "$(sed 's/ quiet$/ quiet mine=1/' "$WORK/cmdline.orig")" ]
sed -i 's/ mine=1//' "$BOOT/cmdline.txt"
check "revert: cmdline.txt is back, byte for byte" same "$BOOT/cmdline.txt" "$WORK/cmdline.orig"
check "revert: config.txt is back, byte for byte" same "$BOOT/config.txt" "$WORK/config.orig"
check "revert: the updated kernel stays" eval 'zcat "$BOOT/kernel8.img" | cmp -s - "$WORK/kernel2.raw"'
check "revert: only the original boot files are left" \
    [ "$(ls "$BOOT" | tr '\n' ' ')" = "cmdline.txt config.txt fixup_cd.dat kernel8.img start_cd.elf " ]
check "revert: old start order" has "$UNIT" "After=local-fs.target systemd-modules-load.service"
check "revert: keeps the newer cuff reading" has "$UNIT" "ExecStart=/home/someone/bp-deploy/blood_pressure --calib 125/80"
check "revert: apart from that the old unit" eval 'sed "s|125/80|118/76|" "$UNIT" | cmp -s - "$WORK/unit.orig"'
check "revert: prepare step is gone" [ ! -e "$R/etc/systemd/system/bp-monitor-prepare.service" ]
check "revert: generators are the packaged ones" [ ! -e "$GENERATORS" ]
for u in wayvnc.service wayvnc-control.service cups.service cups.socket cups.path apt-daily.timer \
         keyboard-setup.service; do
    check "revert: $u is enabled again" is_state "$u" enabled
done
for u in pipewire.service pipewire.socket pipewire-pulse.service wireplumber.service; do
    check "revert: $u is back for every login" is_user_state "$u" enabled
done
check "revert: a user unit that was off stays off" is_user_state filter-chain.service disabled
check "revert: automatic login is back" same "$AUTOLOGIN" "$WORK/autologin.orig"
check "revert: the measurements stay" eval 'grep -q " trial " "$R/var/lib/boot_speed/boots.txt" && [ -s "$R/var/lib/boot_speed/kernel_steps.txt" ]'
check "revert: says that it goes back to the original boot" says "Reverted to the original boot"
check "revert: a static unit stays static" is_state plymouth-start.service static
check "revert: a unit that was off stays off" is_state man-db.timer disabled

# Boot files this script does not understand are left alone.
for case in "root=LABEL=rootfs|cmdline.txt" "kernel=mine.img|config.txt"; do
    cp "$WORK/config.orig" "$BOOT/config.txt"; cp "$WORK/cmdline.orig" "$BOOT/cmdline.txt"
    if [ "${case#*|}" = cmdline.txt ]; then echo "console=tty1 ${case%|*}" > "$BOOT/cmdline.txt"
    else echo "${case%|*}" >> "$BOOT/config.txt"; fi
    boot_speed apply
    check "no trial with ${case%|*}" [ ! -e "$BOOT/tryboot.txt" ]
    boot_speed revert
done

# Without the small firmware's files, gpu_mem=16 would leave the board without a firmware.
cp "$WORK/config.orig" "$BOOT/config.txt"; cp "$WORK/cmdline.orig" "$BOOT/cmdline.txt"
mv "$BOOT/start_cd.elf" "$WORK/"
boot_speed apply
check "no gpu_mem=16 without start_cd.elf" eval '[ -s "$BOOT/tryboot.txt" ] && ! grep -q "^gpu_mem=16" "$BOOT/tryboot.txt"'
check "each apply after a revert measures again" [ "$(grep -c ' before ' "$R/var/lib/boot_speed/boots.txt")" -ge 2 ]
echo "newer" > "$AUTOLOGIN"
boot_speed revert
check "revert: a newer login setting is not overwritten" has "$AUTOLOGIN" newer
mv "$WORK/start_cd.elf" "$BOOT/"

# One unit that cannot be masked is named, and the others still go off.
UNMASKABLE=cups.service boot_speed apply
check "a unit that stays on is reported" says "could not switch off: cups.service"
check "a unit that stays on is not listed as off" not grep -q 'off:.*cups.service.*cups' "$WORK/out"
check "the other units are off" is_state cups.socket masked
boot_speed revert

wait
read -r status seconds < "$WORK/prepare/result"
check "prepare: a missing ADS1115 does not stop the monitor" [ "$status" -eq 0 ]
check "prepare: gives up after 10 s, not after 100 slow tries (took ${seconds} s)" [ "$seconds" -le 14 ]
check "prepare: says so" grep -q "ADS1115 not answering" "$WORK/prepare/err"
check "prepare: one I2C message per call" \
    [ "$(cat "$WORK/prepare/sent")" = "$(sed 's/^/-y /' "$WORK/prepare/oled_boot.txt")" ]

# The real start screen: ten i2ctransfer calls, each with as many bytes as it announces.
if "$PYTHON" -c 'import PIL' 2>/dev/null; then
    "$PYTHON" "$REPO_ROOT/tools/oled_display.py" --boot-frame > "$WORK/frame.txt"
    check "start screen: setup, 8 pages, display on" [ "$(wc -l < "$WORK/frame.txt")" -eq 10 ]
    check "start screen: announced lengths match" \
        awk '{ split(substr($2, 2), a, "@"); if (a[1] != NF - 2) exit 1 }' "$WORK/frame.txt"
    check "start screen: is not blank" [ "$(grep -o '0x[0-9a-f]*' "$WORK/frame.txt" | sort -u | wc -l)" -gt 30 ]
fi

if [ "$FAILED" -gt 0 ]; then
    echo "FAIL boot_speed: $FAILED of $CHECKS checks failed"
    exit 1
fi
echo "PASS boot_speed: $CHECKS checks"
