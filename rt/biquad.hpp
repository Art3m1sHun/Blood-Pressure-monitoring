// Second-order IIR sections (RBJ cookbook), Direct Form II transposed, double
// precision.  Double is deliberate: a 0.67 Hz high-pass at 250 Hz has poles
// within 0.7 % of the unit circle, which single precision cannot represent well.
// No heap, no virtual calls: safe inside the real-time DSP loop.
#pragma once

#include <cmath>
#include <complex>
#include <cstddef>

namespace rt {

constexpr double kPi = 3.14159265358979323846;

class Biquad {
public:
    Biquad() noexcept : b0_(1.0), b1_(0.0), b2_(0.0), a1_(0.0), a2_(0.0), z1_(0.0), z2_(0.0) {}

    static Biquad lowpass(double fc_hz, double fs_hz, double q) noexcept {
        const double w0 = 2.0 * kPi * fc_hz / fs_hz;
        const double c = std::cos(w0);
        const double alpha = std::sin(w0) / (2.0 * q);
        return fromRaw((1.0 - c) / 2.0, 1.0 - c, (1.0 - c) / 2.0, 1.0 + alpha, -2.0 * c,
                       1.0 - alpha);
    }

    static Biquad highpass(double fc_hz, double fs_hz, double q) noexcept {
        const double w0 = 2.0 * kPi * fc_hz / fs_hz;
        const double c = std::cos(w0);
        const double alpha = std::sin(w0) / (2.0 * q);
        return fromRaw((1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0, 1.0 + alpha, -2.0 * c,
                       1.0 - alpha);
    }

    static Biquad notch(double f0_hz, double fs_hz, double q) noexcept {
        const double w0 = 2.0 * kPi * f0_hz / fs_hz;
        const double c = std::cos(w0);
        const double alpha = std::sin(w0) / (2.0 * q);
        return fromRaw(1.0, -2.0 * c, 1.0, 1.0 + alpha, -2.0 * c, 1.0 - alpha);
    }

    double process(double x) noexcept {
        const double y = b0_ * x + z1_;
        z1_ = b1_ * x - a1_ * y + z2_;
        z2_ = b2_ * x - a2_ * y;
        return y;
    }

    void reset() noexcept {
        z1_ = 0.0;
        z2_ = 0.0;
    }

    // Group delay in seconds at f_hz, by numerical differentiation of the phase
    // of H(e^jw).  Needed because a causal filter delays ECG and PPG by
    // different amounts, which would otherwise bias PTT directly.
    double groupDelaySeconds(double f_hz, double fs_hz) const noexcept {
        const double df = f_hz * 0.01 + 1e-4;
        double dphi = phase(f_hz + df, fs_hz) - phase(f_hz - df, fs_hz);
        while (dphi > kPi) dphi -= 2.0 * kPi;
        while (dphi < -kPi) dphi += 2.0 * kPi;
        return -dphi / (2.0 * kPi * 2.0 * df);
    }

private:
    static Biquad fromRaw(double b0, double b1, double b2, double a0, double a1,
                          double a2) noexcept {
        Biquad s;
        s.b0_ = b0 / a0;
        s.b1_ = b1 / a0;
        s.b2_ = b2 / a0;
        s.a1_ = a1 / a0;
        s.a2_ = a2 / a0;
        return s;
    }

    double phase(double f_hz, double fs_hz) const noexcept {
        const double w = 2.0 * kPi * f_hz / fs_hz;
        const std::complex<double> z1(std::cos(w), -std::sin(w));   // z^-1
        const std::complex<double> z2 = z1 * z1;                    // z^-2
        const std::complex<double> num = b0_ + b1_ * z1 + b2_ * z2;
        const std::complex<double> den = 1.0 + a1_ * z1 + a2_ * z2;
        return std::arg(num) - std::arg(den);
    }

    double b0_, b1_, b2_, a1_, a2_;
    double z1_, z2_;
};

// Fixed-capacity cascade of sections (no heap).
class BiquadChain {
public:
    static constexpr std::size_t kMaxStages = 4;

    BiquadChain() noexcept : count_(0) {}

    bool add(const Biquad& stage) noexcept {
        if (count_ >= kMaxStages) {
            return false;
        }
        stages_[count_++] = stage;
        return true;
    }

    double process(double x) noexcept {
        double y = x;
        for (std::size_t i = 0; i < count_; ++i) {
            y = stages_[i].process(y);
        }
        return y;
    }

    void reset() noexcept {
        for (std::size_t i = 0; i < count_; ++i) {
            stages_[i].reset();
        }
    }

    double groupDelaySeconds(double f_hz, double fs_hz) const noexcept {
        double total = 0.0;
        for (std::size_t i = 0; i < count_; ++i) {
            total += stages_[i].groupDelaySeconds(f_hz, fs_hz);
        }
        return total;
    }

private:
    Biquad stages_[kMaxStages];
    std::size_t count_;
};

}  // namespace rt
