# bpmon_core -- the thread-safe sample queue and SQLite persistence.
add_library(bpmon_core STATIC
    sensor_list.c
    database.c
)

target_include_directories(bpmon_core PUBLIC ${PROJECT_SOURCE_DIR}/include)
target_link_libraries(bpmon_core
    PUBLIC  Threads::Threads
            SQLite::SQLite3
    PRIVATE bpmon_common
)
