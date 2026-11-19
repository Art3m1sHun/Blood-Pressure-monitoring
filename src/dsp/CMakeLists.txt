# bpmon_dsp -- signal conditioning and the rolling inference window.
# Pure computation, no I/O: this is the part the unit tests lean on hardest.
add_library(bpmon_dsp STATIC
    signal_filter.c
    zero_phase.c
    window_buffer.c
    ecg_quality.c
)

target_include_directories(bpmon_dsp PUBLIC ${PROJECT_SOURCE_DIR}/include)
target_link_libraries(bpmon_dsp PUBLIC m)
