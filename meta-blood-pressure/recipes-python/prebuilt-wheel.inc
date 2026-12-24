# Installs a binary wheel (WHEEL_URI) as published on PyPI.

inherit python3native python3-dir

# A wheel is a zip file; the name makes bitbake unpack it. It adds unzip-native by itself only for
# addresses that end in .zip.
SRC_URI = "${WHEEL_URI};downloadfilename=${BP}-wheel.zip;subdir=wheel"
S = "${WORKDIR}/wheel"
do_unpack[depends] += "unzip-native:do_populate_sysroot"

COMPATIBLE_HOST = "aarch64.*-linux"
COMPATIBLE_HOST:libc-musl = "null"

python () {
    # The compiled modules only load in the Python version they were built for.
    if 'cp' + d.getVar('PYTHON_BASEVERSION').replace('.', '') not in d.getVar('WHEEL_URI'):
        raise bb.parse.SkipRecipe('this wheel is not for Python ' + d.getVar('PYTHON_BASEVERSION'))
}

do_configure[noexec] = "1"
do_compile[noexec] = "1"

do_install() {
    install -d ${D}${PYTHON_SITEPACKAGES_DIR}
    cp -R --no-dereference --preserve=mode,links ${S}/. ${D}${PYTHON_SITEPACKAGES_DIR}/
    # The service cannot write here, so without this every start compiles all of it again.
    # nativepython3 is the target's Python version.
    nativepython3 -m compileall -q --invalidation-mode unchecked-hash \
        -s ${D} ${D}${PYTHON_SITEPACKAGES_DIR}
}

FILES:${PN} += "${PYTHON_SITEPACKAGES_DIR}"

# The binaries were stripped and had their library paths rewritten when the wheel was made.
# They carry their own copies of some libraries, which no other package may link to.
INHIBIT_PACKAGE_STRIP = "1"
INHIBIT_PACKAGE_DEBUG_SPLIT = "1"
INHIBIT_SYSROOT_STRIP = "1"
SKIP_FILEDEPS = "1"
EXCLUDE_FROM_SHLIBS = "1"
INSANE_SKIP:${PN} += "already-stripped ldflags dev-so file-rdeps"
RDEPENDS:${PN} += "glibc libgcc libstdc++"
