SUMMARY = "Root shell over the USB port of the Raspberry Pi Zero 2 W"
DESCRIPTION = "The Pi appears on the connected computer as a serial port. No password: whoever can \
plug in a cable can take the SD card as well. Needs ENABLE_DWC2_PERIPHERAL in local.conf."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/MIT;md5=0835ade698e0bcf8506ecda2f7b4f302"

SRC_URI = "file://modules.conf file://60-bp-usb-console.rules file://autologin.conf"
S = "${WORKDIR}"

inherit features_check
REQUIRED_DISTRO_FEATURES = "systemd"

do_install() {
    install -D -m 0644 ${WORKDIR}/modules.conf ${D}${nonarch_libdir}/modules-load.d/bp-usb-console.conf
    install -D -m 0644 ${WORKDIR}/60-bp-usb-console.rules \
        ${D}${nonarch_base_libdir}/udev/rules.d/60-bp-usb-console.rules
    install -D -m 0644 ${WORKDIR}/autologin.conf \
        ${D}${systemd_system_unitdir}/serial-getty@ttyGS0.service.d/autologin.conf
}

FILES:${PN} = "${nonarch_libdir} ${nonarch_base_libdir} ${systemd_system_unitdir}"
RDEPENDS:${PN} = "systemd-serialgetty util-linux-agetty"
