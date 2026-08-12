cmake_minimum_required(VERSION 3.16)

project(blood_pressure_monitoring
    VERSION   1.0.0
    LANGUAGES C
    DESCRIPTION "ECG/PPG acquisition gateway with ONNX blood-pressure estimation"
)

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

# Every binary lands in bin/ at the source root, so the launcher and the
# scripts can find them without knowing which build directory was used.
set(BPMON_BIN_DIR ${PROJECT_SOURCE_DIR}/bin CACHE PATH "Where binaries are written")
file(MAKE_DIRECTORY ${BPMON_BIN_DIR})

add_compile_options(
    -Wall
    -Wextra
    -Wshadow
    -Wstrict-prototypes
    -Wmissing-prototypes
)

find_package(Threads REQUIRED)

# SQLite3::SQLite3 exists in CMake's FindSQLite3 from 3.14 onward.
find_package(SQLite3 REQUIRED)

find_library(M_LIB m)
if(M_LIB)
    add_library(m SHARED IMPORTED GLOBAL)
    set_target_properties(m PROPERTIES IMPORTED_LOCATION ${M_LIB})
else()
    # Some libcs fold libm into libc; an interface target keeps the
    # target_link_libraries(... m) calls in the module files valid.
    add_library(m INTERFACE IMPORTED GLOBAL)
endif()

# ---------------------------------------------------------------------------
# Python side (the ONNX model front-end)
# ---------------------------------------------------------------------------
# The gateway execs this at runtime rather than linking it, so CMake only
# needs to locate an interpreter for the test suite.  BP_PYTHON overrides it
# both here and at runtime.
if(DEFINED ENV{BP_PYTHON})
    set(BPMON_PYTHON $ENV{BP_PYTHON} CACHE FILEPATH "Interpreter running the BP model")
else()
    find_program(BPMON_PYTHON NAMES python3 python DOC "Interpreter running the BP model")
endif()

if(NOT BPMON_PYTHON)
    message(WARNING
        "No Python interpreter found. The gateway will build, but blood-pressure "
        "estimation and the Python tests need numpy, scipy and onnxruntime.")
endif()

add_subdirectory(src)

# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
include(CTest)

if(BUILD_TESTING)
    add_subdirectory(tests)
endif()

message(STATUS "")
message(STATUS "  blood-pressure-monitoring ${PROJECT_VERSION}")
message(STATUS "  build type : ${CMAKE_BUILD_TYPE}")
message(STATUS "  binaries   : ${BPMON_BIN_DIR}")
message(STATUS "  python     : ${BPMON_PYTHON}")
message(STATUS "  sqlite3    : ${SQLite3_VERSION}")
message(STATUS "")
