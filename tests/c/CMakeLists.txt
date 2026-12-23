# Each C test is a standalone binary linking only the module it exercises.
# They live in bin/tests/ so they never shadow the real binaries in bin/.
set(BPMON_TEST_BIN_DIR ${BPMON_BIN_DIR}/tests)

function(bpmon_add_c_test name)
    add_executable(${name} ${name}.c)

    target_include_directories(${name} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_link_libraries(${name} PRIVATE ${ARGN})

    set_target_properties(${name} PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY ${BPMON_TEST_BIN_DIR}
    )

    add_test(NAME ${name} COMMAND ${name})

    # database and sensor_list write scratch files into the working directory.
    set_tests_properties(${name} PROPERTIES
        WORKING_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}
        LABELS unit
    )
endfunction()

bpmon_add_c_test(test_util          bpmon_common)
bpmon_add_c_test(test_signal_filter bpmon_dsp)
bpmon_add_c_test(test_zero_phase    bpmon_dsp)
bpmon_add_c_test(test_window_buffer bpmon_dsp)
bpmon_add_c_test(test_ecg_quality   bpmon_dsp)
bpmon_add_c_test(test_sensor_list   bpmon_core bpmon_common)
bpmon_add_c_test(test_database      bpmon_core bpmon_common)
bpmon_add_c_test(test_iio_scan      bpmon_sensor_client)
bpmon_add_c_test(test_sensor_pace   bpmon_sensor_client)

# process_sample_line() lives in src/gateway/sample_protocol.c, a private
# translation unit of the gateway executable rather than a library -- pull
# its source in directly instead of linking a gateway library that doesn't
# exist.
add_executable(test_sample_protocol
    test_sample_protocol.c
    ${PROJECT_SOURCE_DIR}/src/gateway/sample_protocol.c
)
target_include_directories(test_sample_protocol PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}
    ${PROJECT_SOURCE_DIR}/src/gateway
)
target_link_libraries(test_sample_protocol PRIVATE bpmon_core bpmon_common)
set_target_properties(test_sample_protocol PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${BPMON_TEST_BIN_DIR}
)
add_test(NAME test_sample_protocol COMMAND test_sample_protocol)
set_tests_properties(test_sample_protocol PROPERTIES
    WORKING_DIRECTORY ${CMAKE_CURRENT_BINARY_DIR}
    LABELS unit
)
