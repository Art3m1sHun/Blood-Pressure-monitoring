SUMMARY = "SciPy: scientific computing for Python (prebuilt wheel)"
DESCRIPTION = "The wheel published on PyPI. No scarthgap layer has a SciPy recipe, and building it \
needs a Fortran cross-compiler."
HOMEPAGE = "https://scipy.org"
# The wheel also carries OpenBLAS (BSD-3-Clause) and the GCC runtime libraries.
LICENSE = "BSD-3-Clause & GPL-3.0-with-GCC-exception"
LIC_FILES_CHKSUM = "file://scipy-${PV}.dist-info/LICENSE.txt;md5=a0cba8e04f4e1e269ab845f671de85b7"

WHEEL_URI = "https://files.pythonhosted.org/packages/56/30/a6f08f84ee5b7b28b4c597aca4cbe545535c39fe911845a96414700b64ba/scipy-1.15.3-cp312-cp312-manylinux_2_17_aarch64.manylinux2014_aarch64.whl"
SRC_URI[sha256sum] = "c05045d8b9bfd807ee1b9f38761993297b10b245f012b11b13b91ba8945f7e45"

require recipes-python/prebuilt-wheel.inc

# Test suites, about 20 MB.
do_install:append() {
    find ${D}${PYTHON_SITEPACKAGES_DIR}/scipy -type d -name tests -prune -exec rm -rf {} +
}

RDEPENDS:${PN} += "python3-modules python3-numpy"
