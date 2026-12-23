# Model-side tests. Skipped rather than failed when the interpreter lacks the
# runtime dependencies, so a C-only build still reports green.
if(NOT BPMON_PYTHON)
    message(STATUS "No interpreter: skipping Python model tests")
    return()
endif()

add_test(NAME test_bp_model
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_bp_model.py
)

set_tests_properties(test_bp_model PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS model
    TIMEOUT 300
    # Only the runtime libraries may be missing.  A missing model_ai/ module used
    # to match too, so deleting the model's front-end showed up as a skip.
    SKIP_REGULAR_EXPRESSION "No module named '(numpy|scipy|onnxruntime)"
    RESOURCE_LOCK model_ram
)

add_test(NAME test_pulse_rate
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_pulse_rate.py
)

set_tests_properties(test_pulse_rate PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS unit
    TIMEOUT 60
)

# Framing and gap handling of the ESP32 serial bridge; standard library only.
add_test(NAME test_serial_bridge
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_serial_bridge.py
)

set_tests_properties(test_serial_bridge PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS unit
    TIMEOUT 60
)
