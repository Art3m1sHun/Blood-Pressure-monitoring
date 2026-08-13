# bpmon_common -- dependency-free helpers shared by every binary.
add_library(bpmon_common STATIC
    util.c
    log.c
)

target_include_directories(bpmon_common PUBLIC ${PROJECT_SOURCE_DIR}/include)
target_link_libraries(bpmon_common PUBLIC Threads::Threads)
