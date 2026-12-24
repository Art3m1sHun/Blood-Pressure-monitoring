SUMMARY = "ONNX Runtime for Python (prebuilt wheel)"
DESCRIPTION = "The wheel published on PyPI. No scarthgap layer used here has an ONNX Runtime recipe."
HOMEPAGE = "https://onnxruntime.ai"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://onnxruntime/LICENSE;md5=0f7e3b1308cb5c00b372a6e78835732d"

WHEEL_URI = "https://files.pythonhosted.org/packages/3c/35/4e40f2fba272a6698d62be2cd21ddc3675edfc1a4b9ddefcc4648f115315/onnxruntime-1.23.2-cp312-cp312-manylinux_2_27_aarch64.manylinux_2_28_aarch64.whl"
SRC_URI[sha256sum] = "76ff670550dc23e58ea9bc53b5149b99a44e63b34b524f7b8547469aaa0dcb8c"

require recipes-python/prebuilt-wheel.inc

RDEPENDS:${PN} += "python3-modules python3-numpy"
