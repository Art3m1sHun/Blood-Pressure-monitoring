# Shared TCP-client mechanics (send, connect, absolute-deadline pacing) used
# identically by the real ADS1115 readers and the simulator, plus the IIO
# record decoding / gap detection used by sensor_iio.
add_library(bpmon_sensor_client STATIC sensor_client_common.c iio_scan.c)
target_include_directories(bpmon_sensor_client PUBLIC ${PROJECT_SOURCE_DIR}/include)

# Sensor clients: the ADS1115 reader over /dev/i2c (sensor), the same ADC
# through the kernel IIO subsystem (sensor_iio), and a hardware-free simulator
# that speaks the same protocol.
add_executable(sensor     read_sensor.c)
add_executable(sensor_iio read_sensor_iio.c)
add_executable(sensor_sim sensor_sim.c)

target_link_libraries(sensor     PRIVATE bpmon_common bpmon_sensor_client)
target_link_libraries(sensor_iio PRIVATE bpmon_common bpmon_sensor_client)
target_link_libraries(sensor_sim PRIVATE bpmon_common bpmon_sensor_client m)

set_target_properties(sensor sensor_iio sensor_sim PROPERTIES
    RUNTIME_OUTPUT_DIRECTORY ${BPMON_BIN_DIR}
)
