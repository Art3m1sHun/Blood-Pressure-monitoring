# bpmon_ai -- bridge to the ONNX blood-pressure model.
#
# The model's feature front-end is NumPy/SciPy, so this library does not link
# onnxruntime; it forks src/bpmon_ml/serving/infer_service.py and speaks a small binary
# protocol to it. See include/bpmon/bp_worker.h.
add_library(bpmon_ai STATIC
    bp_worker.c
)

target_include_directories(bpmon_ai PUBLIC ${PROJECT_SOURCE_DIR}/include)
