#include "ptt_dsp.hpp"

#include <cmath>

namespace rt {

namespace {

constexpr double kNsToS = 1e-9;
constexpr double kSToNs = 1e9;

constexpr double kRefractoryS = 0.25;      // no second R peak within 250 ms
constexpr uint32_t kWarmupSamples = 750;   // 3 s at 250 Hz: let the 0.67 Hz high-pass settle
constexpr uint32_t kOutputWarmupPairs = 1500;  // 6 s: the 0.2 Hz PPG high-pass needs ~5 time constants
constexpr uint32_t kHoldSamples = 10;      // 40 ms after threshold crossing before locating the peak
constexpr std::size_t kPreSamples = 14;    // look this far back from the crossing as well
constexpr double kThresholdFraction = 0.35;

constexpr double kFootSearchStartS = 0.04; // PPG upstroke is searched in [R+40 ms, R+560 ms]
constexpr double kFootSearchEndS = 0.56;
constexpr double kFootSlopeFraction = 0.05;  // upstroke starts where slope < 5 % of its maximum
constexpr double kPttMinS = 0.03;
constexpr double kPttMaxS = 0.55;

}  // namespace

// ---------------------------------------------------------------- RPeakDetector

RPeakDetector::RPeakDetector(double fs_hz, double min_envelope_v2) noexcept
    : fs_(fs_hz), min_env_(min_envelope_v2),
      decay_(std::pow(0.5, 1.0 / (2.0 * fs_hz))),   // envelope halves in 2 s
      x1_(0.0), x2_(0.0), ma_sum_(0.0), ma_i_(0), env_(0.0), n_(0), arm_n_(0), armed_(false),
      last_r_ns_(0) {
    for (std::size_t i = 0; i < kMaSamples; ++i) ma_[i] = 0.0;
}

void RPeakDetector::reset() noexcept {
    ring_.clear();
    x1_ = x2_ = 0.0;
    for (std::size_t i = 0; i < kMaSamples; ++i) ma_[i] = 0.0;
    ma_sum_ = 0.0;
    ma_i_ = 0;
    env_ = 0.0;
    n_ = 0;
    arm_n_ = 0;
    armed_ = false;
    last_r_ns_ = 0;
}

bool RPeakDetector::push(double x, int64_t t_ns, int64_t& t_peak_ns) noexcept {
    ring_.push(x, t_ns);
    ++n_;

    const double d = x - x2_;       // two-sample difference: emphasises the QRS slope
    x2_ = x1_;
    x1_ = x;
    const double e = d * d;
    ma_sum_ += e - ma_[ma_i_];
    ma_[ma_i_] = e;
    ma_i_ = (ma_i_ + 1U) % kMaSamples;
    const double es = ma_sum_ / static_cast<double>(kMaSamples);

    env_ = (es > env_ * decay_) ? es : env_ * decay_;
    if (n_ < kWarmupSamples) {
        return false;
    }

    if (!armed_) {
        const double since_last_s = static_cast<double>(t_ns - last_r_ns_) * kNsToS;
        if (es > kThresholdFraction * env_ && env_ > min_env_ &&
            (last_r_ns_ == 0 || since_last_s > kRefractoryS)) {
            armed_ = true;
            arm_n_ = n_;
        }
        return false;
    }
    if (n_ - arm_n_ < kHoldSamples) {
        return false;
    }
    armed_ = false;

    // Locate the largest |x| around the crossing, then refine with a parabola.
    const std::size_t span = static_cast<std::size_t>(n_ - arm_n_) + kPreSamples;
    std::size_t best_k = 0;
    double best = -1.0;
    for (std::size_t k = 0; k < span && k + 1 < ring_.size(); ++k) {
        const double a = std::fabs(ring_.xBack(k));
        if (a > best) {
            best = a;
            best_k = k;
        }
    }

    int64_t t_peak = ring_.tBack(best_k);
    if (best_k >= 1 && best_k + 1 < ring_.size()) {
        const double y_old = std::fabs(ring_.xBack(best_k + 1));
        const double y_mid = std::fabs(ring_.xBack(best_k));
        const double y_new = std::fabs(ring_.xBack(best_k - 1));
        const double denom = y_old - 2.0 * y_mid + y_new;
        if (denom < -1e-12) {
            double delta = 0.5 * (y_old - y_new) / denom;   // in samples, toward newer if > 0
            if (delta > 0.5) delta = 0.5;
            if (delta < -0.5) delta = -0.5;
            const int64_t t_mid = ring_.tBack(best_k);
            if (delta >= 0.0) {
                t_peak = t_mid + static_cast<int64_t>(
                                     delta * static_cast<double>(ring_.tBack(best_k - 1) - t_mid));
            } else {
                t_peak = t_mid + static_cast<int64_t>(
                                     delta * static_cast<double>(t_mid - ring_.tBack(best_k + 1)));
            }
        }
    }

    last_r_ns_ = t_peak;
    t_peak_ns = t_peak;
    return true;
}

// -------------------------------------------------------------- PpgFootDetector

PpgFootDetector::PpgFootDetector(double min_amplitude_v) noexcept
    : min_amp_(min_amplitude_v), pending_count_(0), rejected_(0) {
    for (std::size_t i = 0; i < kMaxPending; ++i) pending_[i] = 0;
}

void PpgFootDetector::reset() noexcept {
    ring_.clear();
    pending_count_ = 0;
}

void PpgFootDetector::pushSample(double x, int64_t t_ns) noexcept { ring_.push(x, t_ns); }

void PpgFootDetector::onRPeak(int64_t t_r_ns) noexcept {
    if (pending_count_ < kMaxPending) {
        pending_[pending_count_++] = t_r_ns;
    } else {
        ++rejected_;   // beats arriving faster than they can be evaluated
    }
}

bool PpgFootDetector::poll(Result& out) noexcept {
    if (pending_count_ == 0 || ring_.size() < 4) {
        return false;
    }
    const int64_t t_r = pending_[0];
    const int64_t latest = ring_.tAt(ring_.size() - 1);
    if (static_cast<double>(latest - t_r) * kNsToS < kFootSearchEndS) {
        return false;   // the window has not fully arrived yet
    }

    // Consume this beat whatever the outcome.
    for (std::size_t i = 1; i < pending_count_; ++i) pending_[i - 1] = pending_[i];
    --pending_count_;

    const std::size_t n = ring_.size();
    std::size_t i0 = 0;
    while (i0 < n && ring_.tAt(i0) < t_r) ++i0;
    if (i0 == 0 || i0 + 2 >= n) {
        ++rejected_;   // ring no longer holds the start of this beat
        return false;
    }

    double best_slope = 0.0;
    std::size_t im = 0;
    bool found = false;
    for (std::size_t i = i0; i + 1 < n; ++i) {
        const double since_r = static_cast<double>(ring_.tAt(i) - t_r) * kNsToS;
        if (since_r < kFootSearchStartS || since_r > kFootSearchEndS) continue;
        const double dt = static_cast<double>(ring_.tAt(i + 1) - ring_.tAt(i - 1)) * kNsToS;
        if (dt <= 0.0) continue;
        const double slope = (ring_.xAt(i + 1) - ring_.xAt(i - 1)) / dt;
        if (slope > best_slope) {
            best_slope = slope;
            im = i;
            found = true;
        }
    }
    if (!found) {
        ++rejected_;
        return false;
    }

    // Walk back from the steepest point to where the slope has died away: that is
    // the start of the upstroke.  A plain minimum over [R, steepest] would be pulled
    // down by the undershoot the high-pass leaves after the previous pulse, and that
    // undershoot moves with the beat timing.
    std::size_t ib = im;
    while (ib > i0) {
        const double dt_s = static_cast<double>(ring_.tAt(ib) - ring_.tAt(ib - 1)) * kNsToS;
        const double local_slope = (ring_.xAt(ib) - ring_.xAt(ib - 1)) / dt_s;
        if (local_slope <= kFootSlopeFraction * best_slope) break;
        --ib;
    }
    const double amp = ring_.xAt(im) - ring_.xAt(ib);
    if (amp < min_amp_) {
        ++rejected_;
        return false;
    }

    const double t_foot_off_s = (ring_.xAt(im) - ring_.xAt(ib)) / best_slope;
    const int64_t t_foot = ring_.tAt(im) - static_cast<int64_t>(t_foot_off_s * kSToNs);
    const double ptt_raw = static_cast<double>(t_foot - t_r) * kNsToS;
    if (t_foot < ring_.tAt(ib) - 20000000LL || t_foot > ring_.tAt(im) || ptt_raw < kPttMinS ||
        ptt_raw > kPttMaxS) {
        ++rejected_;
        return false;
    }

    out.t_r_ns = t_r;
    out.t_foot_ns = t_foot;
    out.ptt_raw_s = ptt_raw;
    out.amp_v = amp;
    return true;
}

// ------------------------------------------------------------------ PttPipeline

PttPipeline::PttPipeline(double fs_hz, double ecg_min_envelope_v2,
                         double ppg_min_amplitude_v) noexcept
    : rpeak_(fs_hz, ecg_min_envelope_v2), foot_(ppg_min_amplitude_v), gd_ecg_s_(0.0),
      gd_ppg_s_(0.0), delay_ecg_s_(0.0), delay_ppg_s_(0.0), pairs_seen_(0), prev_r_ns_(0), beats_(0),
      measurements_(0), gaps_(0), block_pairs_(static_cast<uint32_t>(kQualityBlockS * fs_hz)),
      block_n_(0), block_at_rail_(0), block_min_v_(1e9), block_max_v_(-1e9), ecg_valid_(false),
      ecg_bad_blocks_(0), rr_rejected_(0) {
    // ECG 0.67-30 Hz plus a 50 Hz mains notch (same corners as the C gateway's
    // stored ECG).  PPG is filtered 0.2-20 Hz, NOT the model's 0.7-10 Hz: for foot
    // timing the 0.7 Hz high-pass moved the tangent foot by ~29 ms depending on pulse
    // shape (measured on synthetic pulses, rise 100-180 ms), while 0.2 Hz leaves ~3 ms.
    // The foot uses the local slope and baseline, so it needs no strong drift removal.
    // Causal 2nd-order sections.
    ecg_chain_.add(Biquad::highpass(0.67, fs_hz, 0.70710678));
    ecg_chain_.add(Biquad::lowpass(30.0, fs_hz, 0.70710678));
    ecg_chain_.add(Biquad::notch(50.0, fs_hz, 30.0));
    ppg_chain_.add(Biquad::highpass(0.2, fs_hz, 0.70710678));
    ppg_chain_.add(Biquad::lowpass(20.0, fs_hz, 0.70710678));
    gd_ecg_s_ = ecg_chain_.groupDelaySeconds(kEcgFeatureHz, fs_hz);
    gd_ppg_s_ = ppg_chain_.groupDelaySeconds(kPpgFeatureHz, fs_hz);
    calibrateFeatureDelays(fs_hz, ecg_min_envelope_v2, ppg_min_amplitude_v);
}

// Pushes a template beat train through COPIES of the real chains and detectors and
// measures the shift of the exact feature each detector reports.  The template
// (R: 10 ms Gaussian; PPG: 140 ms sin^2 rise, 300 ms decay, tangent foot at
// onset + rise*(1/2 - 1/pi)) fixes the compensation at construction time, before
// the real-time loop starts; stack arrays only, nothing is allocated.
void PttPipeline::calibrateFeatureDelays(double fs_hz, double ecg_min_envelope_v2,
                                         double ppg_min_amplitude_v) noexcept {
    constexpr double kBeatS = 0.8;
    constexpr double kRise = 0.14;
    constexpr double kDecay = 0.30;
    constexpr double kOnsetAfterR = 0.20;
    constexpr double kTotalS = 14.0;
    constexpr int kBeats = 16;
    constexpr double kFirstBeatS = 1.0;
    const double dt = 1.0 / fs_hz;
    const int64_t dt_ns = static_cast<int64_t>(dt * kSToNs);
    const std::size_t n = static_cast<std::size_t>(kTotalS * fs_hz);
    const double foot_offset = kRise * (0.5 - 1.0 / kPi);   // tangent foot after the onset

    BiquadChain ecg_copy = ecg_chain_;
    BiquadChain ppg_copy = ppg_chain_;
    ecg_copy.reset();
    ppg_copy.reset();
    RPeakDetector r_detector(fs_hz, ecg_min_envelope_v2);
    PpgFootDetector f_detector(ppg_min_amplitude_v);

    double ecg_sum = 0.0;
    int ecg_count = 0;
    double ppg_sum = 0.0;
    int ppg_count = 0;

    for (std::size_t i = 0; i < n; ++i) {
        const double t = static_cast<double>(i) * dt;
        const int64_t t_ns = static_cast<int64_t>(i) * dt_ns;

        double ecg = 0.0;
        double ppg = 0.0;
        for (int b = 0; b < kBeats; ++b) {
            const double beat = kFirstBeatS + static_cast<double>(b) * kBeatS;
            const double z = (t - beat) / 0.010;
            if (z > -8.0 && z < 8.0) {
                ecg += 0.6 * std::exp(-0.5 * z * z);
            }
            const double tau = t - (beat + kOnsetAfterR);
            if (tau >= 0.0 && tau < 3.0) {
                if (tau < kRise) {
                    const double sn = std::sin(0.5 * kPi * tau / kRise);
                    ppg += 0.25 * sn * sn;
                } else {
                    ppg += 0.25 * std::exp(-(tau - kRise) / kDecay);
                }
            }
        }

        const double ecg_f = ecg_copy.process(ecg);
        const double ppg_f = ppg_copy.process(ppg);
        f_detector.pushSample(ppg_f, t_ns);

        int64_t t_peak = 0;
        if (r_detector.push(ecg_f, t_ns, t_peak)) {
            // Which template beat is this?  The nearest one in time.
            const double t_peak_s = static_cast<double>(t_peak) * kNsToS;
            const int idx = static_cast<int>(std::lround((t_peak_s - kFirstBeatS) / kBeatS));
            const double true_r = kFirstBeatS + static_cast<double>(idx) * kBeatS;
            if (idx >= 4 && idx < kBeats - 2) {     // skip the filter/threshold warm-up
                ecg_sum += t_peak_s - true_r;
                ++ecg_count;
            }
            // Feed the true R time: the foot delay must not inherit the ECG delay.
            f_detector.onRPeak(static_cast<int64_t>(true_r * kSToNs));
        }

        PpgFootDetector::Result r;
        if (f_detector.poll(r)) {
            const double r_s = static_cast<double>(r.t_r_ns) * kNsToS;
            const int idx = static_cast<int>(std::lround((r_s - kFirstBeatS) / kBeatS));
            const double true_foot = r_s + kOnsetAfterR + foot_offset;
            if (idx >= 4 && idx < kBeats - 2) {
                ppg_sum += static_cast<double>(r.t_foot_ns) * kNsToS - true_foot;
                ++ppg_count;
            }
        }
    }

    delay_ecg_s_ = (ecg_count > 0) ? ecg_sum / static_cast<double>(ecg_count) : 0.0;
    delay_ppg_s_ = (ppg_count > 0) ? ppg_sum / static_cast<double>(ppg_count) : 0.0;
}

void PttPipeline::reset() noexcept {
    ecg_chain_.reset();
    ppg_chain_.reset();
    rpeak_.reset();
    foot_.reset();
    prev_r_ns_ = 0;
    pairs_seen_ = 0;
    block_n_ = 0;
    block_at_rail_ = 0;
    block_min_v_ = 1e9;
    block_max_v_ = -1e9;
    ecg_valid_ = false;
}

bool PttPipeline::process(const SamplePair& pair, PttMeasurement& out) noexcept {
    if ((pair.flags & (kFlagEcgBad | kFlagPpgBad)) != 0U) {
        // A missing sample breaks time continuity: drop the beat in progress
        // rather than interpolate across a hole.
        ++gaps_;
        rpeak_.reset();
        foot_.reset();
        prev_r_ns_ = 0;
        return false;
    }

    // ---- ECG validity gate (on the RAW volts, before any filtering) ----
    const double ecg_v = static_cast<double>(pair.ecg_raw) * kAdcVoltsPerCount;
    if (ecg_v < block_min_v_) block_min_v_ = ecg_v;
    if (ecg_v > block_max_v_) block_max_v_ = ecg_v;
    if (ecg_v >= kEcgRailHiV || ecg_v <= kEcgRailLoV) ++block_at_rail_;
    if (++block_n_ >= block_pairs_) {
        const bool flat = (block_max_v_ - block_min_v_) < kEcgFlatRangeV;
        const bool railed = static_cast<double>(block_at_rail_) >=
                            kEcgRailFraction * static_cast<double>(block_n_);
        const bool good = !flat && !railed;
        if (!good) {
            ++ecg_bad_blocks_;
            rpeak_.reset();     // forget everything learned from garbage
            foot_.reset();
            prev_r_ns_ = 0;
        }
        ecg_valid_ = good;
        block_n_ = 0;
        block_at_rail_ = 0;
        block_min_v_ = 1e9;
        block_max_v_ = -1e9;
    }

    const double ecg = ecg_chain_.process(ecg_v);
    const double ppg = ppg_chain_.process(static_cast<double>(pair.ppg_raw) * kAdcVoltsPerCount);

    if (pairs_seen_ < kOutputWarmupPairs) {
        ++pairs_seen_;
    }
    if (!ecg_valid_) {
        return false;           // no ECG, no R peaks, no PTT
    }
    foot_.pushSample(ppg, pair.t_ppg_ns);

    int64_t t_peak = 0;
    if (rpeak_.push(ecg, pair.t_ecg_ns, t_peak)) {
        ++beats_;
        foot_.onRPeak(t_peak);
    }

    PpgFootDetector::Result r;
    if (!foot_.poll(r) || pairs_seen_ < kOutputWarmupPairs) {
        return false;   // never report while the filters are still settling
    }

    const int64_t gd_ecg_ns = static_cast<int64_t>(delay_ecg_s_ * kSToNs);
    const int64_t gd_ppg_ns = static_cast<int64_t>(delay_ppg_s_ * kSToNs);
    const int64_t t_r = r.t_r_ns - gd_ecg_ns;
    const int64_t t_foot = r.t_foot_ns - gd_ppg_ns;

    const double ptt = static_cast<double>(t_foot - t_r) * kNsToS;
    const double rr = (prev_r_ns_ != 0) ? static_cast<double>(t_r - prev_r_ns_) * kNsToS : 0.0;
    prev_r_ns_ = t_r;
    // A heart does not beat faster than 200 bpm, and the foot of a pulse comes before the
    // next beat: anything else means the "R peaks" are not R peaks.
    if ((rr > 0.0 && (rr < kRrMinS || rr > kRrMaxS)) || (rr > 0.0 && ptt > 0.9 * rr)) {
        ++rr_rejected_;
        return false;
    }

    out.t_r_ns = t_r;
    out.t_foot_ns = t_foot;
    out.ptt_s = ptt;
    out.rr_s = rr;
    out.ppg_amp_v = r.amp_v;
    ++measurements_;
    return true;
}

}  // namespace rt
