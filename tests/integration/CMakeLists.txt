# Full pipeline: simulated sensor -> gateway -> band-pass -> model -> SBP/DBP.
find_program(BASH_EXECUTABLE bash)

if(NOT BASH_EXECUTABLE)
    message(STATUS "No bash: skipping the end-to-end test")
    return()
endif()

add_test(NAME test_end_to_end
    COMMAND ${BASH_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/test_end_to_end.sh
            ${BPMON_BIN_DIR}
            ${PROJECT_SOURCE_DIR}
            ${BPMON_PYTHON}
)

set_tests_properties(test_end_to_end PROPERTIES
    LABELS integration
    TIMEOUT 300
    SKIP_REGULAR_EXPRESSION "^SKIP"
    DEPENDS "test_util;test_signal_filter;test_window_buffer"
)
