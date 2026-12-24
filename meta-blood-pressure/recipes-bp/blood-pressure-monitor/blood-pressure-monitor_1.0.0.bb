SUMMARY = "ECG/PPG acquisition with cuff-less blood-pressure estimation"
DESCRIPTION = "Education and research only, not a blood-pressure measuring device. With one cuff \
reading the SBP error (MAE) is 9.0 mmHg in the first 15 minutes and 12.8 mmHg after 2-4 hours; \
AAMI/ISO 81060-2 requires 5 mmHg."
HOMEPAGE = "https://github.com/Art3m1sHun/Blood-Pressure-monitoring"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://LICENSE;md5=6749e090fba521abb7db65c7d0a81e7e"

SRC_URI = "git://github.com/Art3m1sHun/Blood-Pressure-monitoring.git;protocol=https;branch=main \
           file://bp-monitor.service \
           file://bp-monitor-prepare.service \
           file://bp-cuff \
           file://60-bp-monitor-i2c.rules \
           "
# v1.0.0
SRCREV = "fd2580eff5756385d7541f4375b5fe141096f9c5"
S = "${WORKDIR}/git"

DEPENDS = "sqlite3"

inherit cmake python3native systemd useradd

# SKIP_RPATH: the libraries are linked by their path in the build tree, which would end up in
# the binaries.
EXTRA_OECMAKE = "-DBUILD_TESTING=OFF -DBPMON_BIN_DIR=${B}/bin -DCMAKE_SKIP_RPATH=ON"

# The gateway writes current_session.db, gateway.log and sessions/ to the folder it is started
# in, and the OLED program looks for them next to its own code. So code and data share a folder.
BP_HOME = "/opt/blood-pressure-monitor"

USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system i2c"
USERADD_PARAM:${PN} = "--system --user-group --groups i2c --home-dir ${BP_HOME} \
                       --no-create-home --shell /sbin/nologin bpmon"

do_install() {
    install -d ${D}${BP_HOME}/bin ${D}${BP_HOME}/tools ${D}${BP_HOME}/bpmon_shared \
               ${D}${BP_HOME}/model_ai ${D}${BP_HOME}/sessions
    install -m 0755 ${S}/blood_pressure ${D}${BP_HOME}/
    for b in gateway sensor sensor_iio sensor_sim; do
        install -m 0755 ${B}/bin/$b ${D}${BP_HOME}/bin/
    done
    install -m 0644 ${S}/tools/oled_display.py ${D}${BP_HOME}/tools/
    install -m 0644 ${S}/bpmon_shared/*.py ${D}${BP_HOME}/bpmon_shared/
    # The model's files belong together: whatever the folder holds is installed.
    install -m 0644 ${S}/model_ai/* ${D}${BP_HOME}/model_ai/

    # The service cannot write to the code folders, so without this every start compiles again.
    nativepython3 -m compileall -q --invalidation-mode unchecked-hash -s ${D} ${D}${BP_HOME}

    chown bpmon:bpmon ${D}${BP_HOME} ${D}${BP_HOME}/sessions

    install -d ${D}${libexecdir}/bp-monitor ${D}${bindir} ${D}${systemd_system_unitdir} \
               ${D}${nonarch_base_libdir}/udev/rules.d
    install -m 0755 ${S}/scripts/boot_prepare.sh ${D}${libexecdir}/bp-monitor/
    install -m 0755 ${WORKDIR}/bp-cuff ${D}${bindir}/
    install -m 0644 ${WORKDIR}/60-bp-monitor-i2c.rules ${D}${nonarch_base_libdir}/udev/rules.d/
    for unit in bp-monitor.service bp-monitor-prepare.service; do
        sed -e 's|@BP_HOME@|${BP_HOME}|g' -e 's|@LIBEXECDIR@|${libexecdir}|g' \
            -e 's|@BINDIR@|${bindir}|g' ${WORKDIR}/$unit > ${D}${systemd_system_unitdir}/$unit
        chmod 0644 ${D}${systemd_system_unitdir}/$unit
    done

    # tools/oled_display.py looks for the fonts in a subfolder that ttf-dejavu does not have.
    # Without them it falls back to a tiny font without saying so.
    install -d ${D}${datadir}/fonts/truetype/dejavu
    for font in DejaVuSans.ttf DejaVuSans-Bold.ttf; do
        ln -s ../$font ${D}${datadir}/fonts/truetype/dejavu/$font
    done
}

SYSTEMD_SERVICE:${PN} = "bp-monitor.service"

FILES:${PN} += "${BP_HOME} ${systemd_system_unitdir} ${nonarch_base_libdir}/udev ${datadir}/fonts"

RDEPENDS:${PN} = " \
    bash \
    i2c-tools \
    kmod \
    python3-modules \
    python3-numpy \
    python3-onnxruntime \
    python3-pillow \
    python3-scipy \
    python3-smbus2 \
    ttf-dejavu-sans \
"
RRECOMMENDS:${PN} = "kernel-module-i2c-dev kernel-module-i2c-bcm2835"
