// Shared types and constants for the real-time ECG/PPG pipeline.
#pragma once

#include <cstddef>
#include <cstdint>

namespace rt {

// One acquisition cycle reads AIN0 (ECG) then AIN1 (PPG).  The ADS1115 runs at
// 860 SPS, but 860 SPS is the CONVERSION rate: each single-shot conversion
// needs ~1.16 ms plus I2C traffic, so one ECG+PPG pair costs ~3.5 ms.  The
// pair period is fixed at 4 ms (250 Hz per channel) to keep ~12 % margin.
constexpr int64_t kPairPeriodNs = 4000000;
constexpr double kPairRateHz = 250.0;

// Each sample carries its OWN timestamp: the effective sampling instant of that
// channel.  The ECG and PPG instants differ by one conversion cycle (~1.5 ms)
// and the DSP uses the real values, never "both sampled at the same time".
struct alignas(32) SamplePair {
    int64_t t_ecg_ns;   // CLOCK_MONOTONIC, effective sampling instant of AIN0
    int64_t t_ppg_ns;   // CLOCK_MONOTONIC, effective sampling instant of AIN1
    int16_t ecg_raw;    // ADS1115 counts, +/-4.096 V full scale (125 uV/LSB)
    int16_t ppg_raw;
    uint32_t seq;       // pair counter, gaps reveal lost pairs
    uint32_t flags;     // kFlag* bits
};
static_assert(sizeof(SamplePair) == 32, "SamplePair must be exactly half a cache line");

constexpr uint32_t kFlagEcgBad = 1U << 0;   // conversion timed out / bus error
constexpr uint32_t kFlagPpgBad = 1U << 1;

constexpr double kAdcVoltsPerCount = 4.096 / 32768.0;

// ECG validity gate (mirrors include/bpmon/config.h).  Measured with the electrodes
// off: the AD8232 output swings between 0 V and ~3.2 V, i.e. 76-89 % of samples sit at
// a supply rail.  A real ECG rides near mid-supply and never lives at the rails.
// Without this gate the R-peak detector happily fires on that square wave and the
// pipeline prints a PTT for every "beat": a confident wrong number.
constexpr double kEcgRailHiV = 3.15;
constexpr double kEcgRailLoV = 0.05;
constexpr double kEcgRailFraction = 0.5;
constexpr double kEcgFlatRangeV = 0.02;
constexpr double kQualityBlockS = 1.0;       // decision every second
constexpr double kRrMinS = 0.30;             // 200 bpm
constexpr double kRrMaxS = 2.00;             // 30 bpm

}  // namespace rt
