# Real-time ECG/PPG pipeline for the Raspberry Pi Zero 2 W (Cortex-A53).
#   make            build rt_pipeline
#   make test       run the hardware-free self test
#   make check-auto fail if the keyword "auto" appears in the sources
CXX      ?= g++
CXXFLAGS := -std=c++17 -O3 -march=armv8-a+crc -mtune=cortex-a53 \
            -Wall -Wextra -Wpedantic -Wshadow
LDFLAGS  := -pthread

SRC := ads1115_driver.cpp ptt_dsp.cpp rt_utils.cpp rt_pipeline.cpp
OBJ := $(SRC:.cpp=.o)
BIN := rt_pipeline

all: $(BIN)

$(BIN): $(OBJ)
	$(CXX) $(CXXFLAGS) -o $@ $(OBJ) $(LDFLAGS)

%.o: %.cpp $(wildcard *.hpp)
	$(CXX) $(CXXFLAGS) -c $< -o $@

test: $(BIN)
	./$(BIN) --selftest

check-auto:
	@! grep -nwE 'auto' *.cpp *.hpp || (echo "forbidden keyword: auto" && exit 1)
	@echo "no 'auto' found"

clean:
	rm -f $(OBJ) $(BIN)

.PHONY: all test check-auto clean
