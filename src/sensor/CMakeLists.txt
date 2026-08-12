# Sensor clients: the real ADS1115 reader and a hardware-free simulator that
# speaks the same protocol.
add_executable(sensor     read_sensor.c)
add_executable(sensor_sim sensor_sim.c)

target_link_libraries(sensor     PRIVATE bpmon_common)
target_link_libraries(sensor_sim PRIVATE bpmon_common m)

set_target_properties(sensor sensor_sim PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${BPMON_BIN_DIR}
)
