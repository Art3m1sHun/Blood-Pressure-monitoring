// Causal DSP for Pulse Transit Time: ECG R peak -> PPG systolic foot.
//
// Everything works on per-sample timestamps (the real sampling instants), not on
// sample index / nominal rate, so ADC timing jitter and the ECG-vs-PPG MUX skew
// do not leak into PTT.  Two further biases are removed explicitly:
//   * causal filters delay ECG and PPG by different amounts -> subtract each
//     chain's group delay at its feature frequency (BiquadChain::groupDelaySeconds)
//   * feature times are interpolated between samples (parabola for the R peak,
//     tangent intersection for the foot) so resolution is better than 1/fs.
// No heap allocation anywhere in here: fixed arrays only.
#pragma once

#include <cstddef>
#include <cstdint>

#include "biquad.hpp"
#include "rt_common.hpp"

namespace rt {

template <std::size_t N>
class SampleRing {
    static_assert((N & (N - 1)) == 0, "N must be a power of two");

public:
    SampleRing() noexcept : head_(0), count_(0) {}
    void clear() noexcept {
        head_ = 0;
        count_ = 0;
    }
    void push(double x, int64_t t_ns) noexcept {
        x_[head_ & kMask] = x;
        t_[head_ & kMask] = t_ns;
        ++head_;
        if (count_ < N) ++count_;
    }
    std::size_t size() const noexcept { return count_; }
    // Index 0 is the oldest sample held.
    double xAt(std::size_t i) const noexcept { return x_[(head_ - count_ + i) & kMask]; }
    int64_t tAt(std::size_t i) const noexcept { return t_[(head_ - count_ + i) & kMask]; }
    // k samples ago; 0 is the newest.
    double xBack(std::size_t k) const noexcept { return x_[(head_ - 1 - k) & kMask]; }
    int64_t tBack(std::size_t k) const noexcept { return t_[(head_ - 1 - k) & kMask]; }

private:
    static constexpr std::size_t kMask = N - 1;
    double x_[N];
    int64_t t_[N];
    std::size_t head_;
    std::size_t count_;
};

struct PttMeasurement {
    int64_t t_r_ns;       // R peak, group-delay corrected
    int64_t t_foot_ns;    // PPG foot, group-delay corrected
    double ptt_s;         // t_foot - t_r
    double rr_s;          // R-R interval to the previous beat (0 if unknown)
    double ppg_amp_v;     // filtered PPG rise, a quality indicator
};

// Adaptive R-peak detector (derivative -> square -> short moving average, then
// the peak is refined on the band-passed waveform with a parabola).
class RPeakDetector {
public:
    explicit RPeakDetector(double fs_hz, double min_envelope_v2) noexcept;
    void reset() noexcept;
    // Feed one filtered ECG sample.  Returns true when a beat was just confirmed.
    bool push(double x, int64_t t_ns, int64_t& t_peak_ns) noexcept;

private:
    static constexpr std::size_t kMaSamples = 8;

    SampleRing<128> ring_;
    double fs_;
    double min_env_;
    double decay_;
    double x1_, x2_;
    double ma_[kMaSamples];
    double ma_sum_;
    std::size_t ma_i_;
    double env_;
    uint32_t n_;
    uint32_t arm_n_;
    bool armed_;
    int64_t last_r_ns_;
};

// Finds the systolic foot of the PPG pulse that follows each R peak by the
// intersecting-tangent method (tangent at max upslope meets the diastolic
// baseline).
class PpgFootDetector {
public:
    struct Result {
        int64_t t_r_ns;
        int64_t t_foot_ns;
        double ptt_raw_s;   // before group-delay correction
        double amp_v;
    };

    explicit PpgFootDetector(double min_amplitude_v) noexcept;
    void reset() noexcept;
    void pushSample(double x, int64_t t_ns) noexcept;
    void onRPeak(int64_t t_r_ns) noexcept;
    // Evaluates the oldest beat whose window has completely arrived.  Returns
    // true with a result; false if none ready or the beat was rejected.
    bool poll(Result& out) noexcept;
    uint32_t rejected() const noexcept { return rejected_; }

private:
    static constexpr std::size_t kMaxPending = 4;

    SampleRing<512> ring_;
    double min_amp_;
    int64_t pending_[kMaxPending];
    std::size_t pending_count_;
    uint32_t rejected_;
};

// ECG + PPG filter chains, detectors and the PTT bookkeeping in one object.
class PttPipeline {
public:
    PttPipeline(double fs_hz, double ecg_min_envelope_v2, double ppg_min_amplitude_v) noexcept;
    void reset() noexcept;
    // Returns true when `out` holds a new measurement.
    bool process(const SamplePair& pair, PttMeasurement& out) noexcept;

    // Informational: classic group delay of each chain at its feature frequency.
    double ecgGroupDelayS() const noexcept { return gd_ecg_s_; }
    double ppgGroupDelayS() const noexcept { return gd_ppg_s_; }
    // What is actually subtracted: how far the detector's feature time (R peak /
    // tangent foot) moves when a template beat goes through the real causal chain.
    // Group delay at one frequency does not predict this for a broadband pulse.
    double ecgFeatureDelayS() const noexcept { return delay_ecg_s_; }
    double ppgFeatureDelayS() const noexcept { return delay_ppg_s_; }
    uint32_t beats() const noexcept { return beats_; }
    uint32_t measurements() const noexcept { return measurements_; }
    uint32_t rejected() const noexcept { return foot_.rejected(); }
    uint32_t gaps() const noexcept { return gaps_; }
    uint32_t ecgBadBlocks() const noexcept { return ecg_bad_blocks_; }
    uint32_t rrRejected() const noexcept { return rr_rejected_; }
    // False while the ECG channel carries no ECG (flat or pinned to a rail); no PTT is
    // produced in that state.
    bool ecgValid() const noexcept { return ecg_valid_; }

    // Frequencies at which the filter delay is evaluated (QRS energy / PPG upstroke).
    static constexpr double kEcgFeatureHz = 12.0;
    static constexpr double kPpgFeatureHz = 3.0;

private:
    BiquadChain ecg_chain_;
    BiquadChain ppg_chain_;
    RPeakDetector rpeak_;
    PpgFootDetector foot_;
    void calibrateFeatureDelays(double fs_hz, double ecg_min_envelope_v2,
                                double ppg_min_amplitude_v) noexcept;

    double gd_ecg_s_;
    double gd_ppg_s_;
    double delay_ecg_s_;
    double delay_ppg_s_;
    uint32_t pairs_seen_;
    int64_t prev_r_ns_;
    uint32_t beats_;
    uint32_t measurements_;
    uint32_t gaps_;

    // ECG validity gate, one decision per kQualityBlockS.
    uint32_t block_pairs_;
    uint32_t block_n_;
    uint32_t block_at_rail_;
    double block_min_v_;
    double block_max_v_;
    bool ecg_valid_;
    uint32_t ecg_bad_blocks_;
    uint32_t rr_rejected_;
};

}  // namespace rt
