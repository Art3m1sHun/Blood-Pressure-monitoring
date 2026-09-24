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

# Bit-for-bit comparison of every estimation-path intermediate against a
# golden file made before the bpmon_ml split (fixtures/feature_golden.npz).
add_test(NAME test_feature_parity
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_feature_parity.py
)

set_tests_properties(test_feature_parity PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS model
    TIMEOUT 300
    SKIP_REGULAR_EXPRESSION "ModuleNotFoundError"
)

add_test(NAME test_evaluation
    COMMAND ${BPMON_PYTHON} ${CMAKE_CURRENT_SOURCE_DIR}/test_evaluation.py
)

set_tests_properties(test_evaluation PROPERTIES
    WORKING_DIRECTORY ${PROJECT_SOURCE_DIR}
    LABELS model
    TIMEOUT 120
    SKIP_REGULAR_EXPRESSION "ModuleNotFoundError"
)
