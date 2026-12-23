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
    # One model process at a time: two do not fit the RAM of a Pi Zero 2 W.
    RESOURCE_LOCK model_ram
)

# ./blood_pressure --serial with a pseudo-terminal as the ESP32 and the real model.
if(BPMON_PYTHON)
    add_test(NAME test_serial_mode
        COMMAND ${BPMON_PYTHON}
                ${CMAKE_CURRENT_SOURCE_DIR}/test_serial_mode.py
                ${PROJECT_SOURCE_DIR}
    )
    set_tests_properties(test_serial_mode PROPERTIES
        LABELS integration
        TIMEOUT 120
        SKIP_REGULAR_EXPRESSION "^SKIP"
        RESOURCE_LOCK model_ram
    )
endif()

# The boot scripts on a copy of the system files: no root, nothing on this machine changes.
add_test(NAME test_boot_speed
    COMMAND ${BASH_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/test_boot_speed.sh
            ${PROJECT_SOURCE_DIR}
            ${BPMON_PYTHON}
)
set_tests_properties(test_boot_speed PROPERTIES LABELS integration TIMEOUT 120)

# The command for a new cuff reading, on a copy of the installed service.
add_test(NAME test_cuff
    COMMAND ${BASH_EXECUTABLE}
            ${CMAKE_CURRENT_SOURCE_DIR}/test_cuff.sh
            ${PROJECT_SOURCE_DIR}
)
set_tests_properties(test_cuff PROPERTIES LABELS integration TIMEOUT 60)

# sensor_iio against a fake IIO sysfs tree and a replayed record stream.
find_program(PYTHON3_EXECUTABLE python3)

if(PYTHON3_EXECUTABLE)
    add_test(NAME test_sensor_iio
        COMMAND ${PYTHON3_EXECUTABLE}
                ${CMAKE_CURRENT_SOURCE_DIR}/test_sensor_iio.py
                ${BPMON_BIN_DIR}/sensor_iio
    )
    set_tests_properties(test_sensor_iio PROPERTIES LABELS integration TIMEOUT 60)

    # What the gateway sends to the model, with a stub in the model's place.
    add_test(NAME test_gateway_windows
        COMMAND ${PYTHON3_EXECUTABLE}
                ${CMAKE_CURRENT_SOURCE_DIR}/test_gateway_windows.py
                ${BPMON_BIN_DIR}/gateway
                ${PROJECT_SOURCE_DIR}/include/bpmon/config.h
    )
    set_tests_properties(test_gateway_windows PROPERTIES LABELS integration TIMEOUT 120)
endif()
