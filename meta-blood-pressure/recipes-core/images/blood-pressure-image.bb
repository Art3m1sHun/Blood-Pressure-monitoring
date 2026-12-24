SUMMARY = "Raspberry Pi Zero 2 W image that runs the blood-pressure monitor at power-on"
DESCRIPTION = "Education and research only, not a blood-pressure measuring device."
LICENSE = "MIT"

inherit core-image features_check

# The monitor is started by a systemd unit.
REQUIRED_DISTRO_FEATURES = "systemd"

IMAGE_FEATURES += "ssh-server-dropbear allow-root-login"

IMAGE_INSTALL = " \
    packagegroup-core-boot \
    blood-pressure-monitor \
    kernel-modules \
    linux-firmware-rpidistro-bcm43436 \
    linux-firmware-rpidistro-bcm43436s \
    wireless-regdb-static \
    wpa-supplicant \
    avahi-daemon \
    tzdata \
    ${@'bp-usb-console' if d.getVar('ENABLE_DWC2_PERIPHERAL') == '1' else ''} \
    ${CORE_IMAGE_EXTRA_INSTALL} \
"
IMAGE_LINGUAS = ""

# Room for recordings, in KiB: the root partition does not grow to the size of the SD card.
IMAGE_ROOTFS_EXTRA_SPACE = "1048576"

# Set these in conf/local.conf.
BP_SSH_KEY ?= ""
BP_WIFI_SSID ?= ""
BP_WIFI_PSK ?= ""
BP_WIFI_COUNTRY ?= "VN"

ROOTFS_POSTPROCESS_COMMAND += "bp_configure_access"

# Python, so that no character in the network name or password reaches a shell.
python bp_configure_access() {
    import os, re

    rootfs = d.getVar('IMAGE_ROOTFS')
    etc = rootfs + d.getVar('sysconfdir')

    def write(path, text, mode):
        bb.utils.mkdirhier(os.path.dirname(path))
        with open(path, 'w') as f:
            f.write(text)
        os.chmod(path, mode)

    usb = d.getVar('ENABLE_DWC2_PERIPHERAL') == '1'
    key = (d.getVar('BP_SSH_KEY') or '').strip()
    if key:
        ssh_dir = rootfs + d.getVar('ROOT_HOME') + '/.ssh'
        write(ssh_dir + '/authorized_keys', key + '\n', 0o600)
        os.chmod(ssh_dir, 0o700)
    elif not usb and not bb.utils.contains_any('IMAGE_FEATURES', 'debug-tweaks empty-root-password', True, False, d):
        bb.warn('No USB console and no BP_SSH_KEY: nobody can log in to this image, so it cannot be given a '
                'cuff reading and will never show SBP/DBP.')

    ssid = d.getVar('BP_WIFI_SSID') or ''
    psk = d.getVar('BP_WIFI_PSK') or ''
    if not ssid:
        if not usb:
            bb.warn('No USB console and no BP_WIFI_SSID: there is no way to reach this image.')
        return
    if re.fullmatch('[0-9a-fA-F]{64}', psk):
        secret = 'psk=' + psk
    elif 8 <= len(psk) <= 63:
        secret = 'psk="%s"' % psk      # wpa_supplicant reads up to the last quote on the line
    elif not psk:
        secret = 'key_mgmt=NONE'
    else:
        bb.fatal('BP_WIFI_PSK must have 8 to 63 characters, or be a 64-digit hexadecimal key.')

    write(etc + '/wpa_supplicant/wpa_supplicant-wlan0.conf',
          'ctrl_interface=/run/wpa_supplicant\n'
          'country=%s\n'
          'network={\n    ssid=%s\n    %s\n}\n'
          % (d.getVar('BP_WIFI_COUNTRY'), ssid.encode().hex(), secret), 0o600)
    write(etc + '/systemd/network/80-wlan0.network',
          '[Match]\nName=wlan0\n\n[Network]\nDHCP=yes\n', 0o644)
    wants = etc + '/systemd/system/multi-user.target.wants'
    bb.utils.mkdirhier(wants)
    link = wants + '/wpa_supplicant@wlan0.service'
    if not os.path.lexists(link):
        os.symlink(d.getVar('systemd_system_unitdir') + '/wpa_supplicant@.service', link)
}
