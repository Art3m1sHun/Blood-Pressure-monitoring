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
    SKIP_REGULAR_EXPRESSION "ModuleNotFoundError"
)

add_test(NAME test_pulse_rate
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_pulse_rate.py
)

set_tests_properties(test_pulse_rate PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS unit
    TIMEOUT 60
)

# Serial bridge framing and gap handling; stdlib only.
add_test(NAME test_serial_bridge
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_serial_bridge.py
)

set_tests_properties(test_serial_bridge PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS unit
    TIMEOUT 60
)
