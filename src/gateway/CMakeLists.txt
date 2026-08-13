# gateway -- the acquisition server: accepts the sensor, conditions the
# signals, persists them, and drives the model.
add_executable(gateway
    main.c
)

target_link_libraries(gateway
    PRIVATE bpmon_common
            bpmon_dsp
            bpmon_core
            bpmon_ai
)

set_target_properties(gateway PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${BPMON_BIN_DIR}
)
