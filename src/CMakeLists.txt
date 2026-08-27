# Libraries first, then the binaries that consume them.
add_subdirectory(common)
add_subdirectory(dsp)
add_subdirectory(core)
add_subdirectory(ai)

add_subdirectory(gateway)
add_subdirectory(sensor)
