# Shared TCP-client mechanics (send, connect, absolute-deadline pacing) used
# identically by the real ADS1115 reader and the simulator.
add_library(bpmon_sensor_client STATIC sensor_client_common.c)
target_include_directories(bpmon_sensor_client PUBLIC ${PROJECT_SOURCE_DIR}/include)

# Sensor clients: the real ADS1115 reader and a hardware-free simulator that
# speaks the same protocol.
add_executable(sensor     read_sensor.c)
add_executable(sensor_sim sensor_sim.c)

target_link_libraries(sensor     PRIVATE bpmon_common bpmon_sensor_client)
target_link_libraries(sensor_sim PRIVATE bpmon_common bpmon_sensor_client m)

set_target_properties(sensor sensor_sim PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${BPMON_BIN_DIR}
)
