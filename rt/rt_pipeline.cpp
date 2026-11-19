// Real-time ECG/PPG acquisition + PTT pipeline for Raspberry Pi Zero 2 W.
//
//   producer (core 2, SCHED_FIFO 80): ADS1115 single-shot AIN0 then AIN1, absolute
//                                     4 ms deadlines, timestamps per channel
//   SPSC ring (static, 1024 pairs)
//   consumer (core 3, SCHED_FIFO 70): biquad filters, R peak, PPG foot, PTT
//
//   rt_pipeline [--i2c /dev/i2c-1] [--addr 0x48] [--duration S] [--no-rt]
//   rt_pipeline --selftest        synthetic ECG/PPG with a known PTT, no hardware
//
// The chip is owned by ONE reader at a time: stop the bp-monitor service
// (bin/sensor) before running this against the real ADS1115.
// Research/education only: this measures a timing interval, it is not a
// blood-pressure measurement and has not been validated against one.

#include <cmath>
#include <csignal>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include <pthread.h>
#include <unistd.h>

#include "ads1115_driver.hpp"
#include "ptt_dsp.hpp"
#include "rt_common.hpp"
#include "rt_utils.hpp"
#include "spsc_ring_buffer.hpp"

namespace {

using rt::Ads1115Driver;
using rt::SamplePair;

constexpr int kProducerCpu = 2;
constexpr int kProducerPriority = 80;
constexpr int kConsumerCpu = 3;
constexpr int kConsumerPriority = 70;
constexpr std::size_t kThreadStackBytes = 256 * 1024;

constexpr std::size_t kHistBins = 128;          // scheduling-latency histogram, 5 us bins
constexpr int64_t kHistBinNs = 5000;

typedef rt::SpscRingBuffer<SamplePair, 1024> PairRing;

// Static storage: nothing below allocates once the threads are running.
PairRing g_ring;
volatile std::sig_atomic_t g_stop = 0;

void onSignal(int) { g_stop = 1; }

struct ProducerStats {
    uint64_t pairs;
    uint64_t overruns;
    uint64_t ring_drops;
    uint64_t bus_errors;
    uint64_t timeouts;
    uint64_t lat_sum_ns;
    int64_t lat_max_ns;
    uint32_t hist[kHistBins];
};

struct ProducerContext {
    Ads1115Driver* adc;
    ProducerStats* stats;
    bool realtime;
    int64_t period_ns;
};

struct ConsumerContext {
    rt::PttPipeline* pipeline;
    bool realtime;
    uint64_t consumed;
};

ProducerStats g_producer_stats;

void* producerMain(void* argument) {
    ProducerContext* ctx = static_cast<ProducerContext*>(argument);
    if (ctx->realtime) {
        rt::pinAndPrioritize(kProducerCpu, kProducerPriority);
    }
    rt::prefaultStack(64 * 1024);

    Ads1115Driver& adc = *ctx->adc;
    ProducerStats& st = *ctx->stats;
    uint32_t seq = 0;
    const int64_t period_ns = ctx->period_ns;
    int64_t next = rt::nowNs() + 20000000;   // first cycle 20 ms from now

    while (g_stop == 0) {
        rt::sleepUntilNs(next);
        const int64_t woke = rt::nowNs();
        const int64_t latency = woke - next;
        st.lat_sum_ns += static_cast<uint64_t>(latency);
        if (latency > st.lat_max_ns) st.lat_max_ns = latency;
        std::size_t bin = static_cast<std::size_t>(latency / kHistBinNs);
        if (bin >= kHistBins) bin = kHistBins - 1;
        ++st.hist[bin];

        SamplePair pair;
        std::memset(&pair, 0, sizeof(pair));
        pair.seq = seq++;

        int64_t started = 0;
        int16_t raw = 0;

        // ---- ECG (AIN0) ----
        bool ok = adc.startConversion(Ads1115Driver::Channel::Ain0, started);
        Ads1115Driver::ReadStatus status =
            ok ? adc.readConversion(started, raw) : Ads1115Driver::ReadStatus::BusError;
        pair.t_ecg_ns = started + Ads1115Driver::kSampleCentreOffsetNs;
        if (status == Ads1115Driver::ReadStatus::Ok) {
            pair.ecg_raw = raw;
        } else {
            pair.flags |= rt::kFlagEcgBad;
            if (status == Ads1115Driver::ReadStatus::Timeout) ++st.timeouts; else ++st.bus_errors;
        }

        // ---- PPG (AIN1): its own start, its own timestamp ----
        ok = adc.startConversion(Ads1115Driver::Channel::Ain1, started);
        status = ok ? adc.readConversion(started, raw) : Ads1115Driver::ReadStatus::BusError;
        pair.t_ppg_ns = started + Ads1115Driver::kSampleCentreOffsetNs;
        if (status == Ads1115Driver::ReadStatus::Ok) {
            pair.ppg_raw = raw;
        } else {
            pair.flags |= rt::kFlagPpgBad;
            if (status == Ads1115Driver::ReadStatus::Timeout) ++st.timeouts; else ++st.bus_errors;
        }

        if (!g_ring.tryPush(pair)) ++st.ring_drops;
        ++st.pairs;

        next += period_ns;
        const int64_t now = rt::nowNs();
        while (next <= now) {          // missed one or more slots: skip, never burst
            next += period_ns;
            ++st.overruns;
        }
    }
    return nullptr;
}

void printMeasurement(const rt::PttMeasurement& m) {
    char line[160];
    const int n = std::snprintf(line, sizeof(line),
                                "PTT %7.1f ms   RR %6.0f ms   PPG rise %.3f V   t=%.3f s\n",
                                m.ptt_s * 1e3, m.rr_s * 1e3, m.ppg_amp_v,
                                static_cast<double>(m.t_r_ns) * 1e-9);
    if (n > 0) {
        const ssize_t ignored = ::write(STDOUT_FILENO, line, static_cast<std::size_t>(n));
        (void)ignored;
    }
}

void* consumerMain(void* argument) {
    ConsumerContext* ctx = static_cast<ConsumerContext*>(argument);
    if (ctx->realtime) {
        rt::pinAndPrioritize(kConsumerCpu, kConsumerPriority);
    }
    rt::prefaultStack(64 * 1024);

    SamplePair pair;
    rt::PttMeasurement m;
    bool reported_valid = true;   // say so only when the state changes
    bool reported_once = false;
    for (;;) {
        if (g_ring.tryPop(pair)) {
            ++ctx->consumed;
            if (ctx->pipeline->process(pair, m)) {
                printMeasurement(m);
            }
            const bool valid = ctx->pipeline->ecgValid();
            if (valid != reported_valid || (!reported_once && ctx->consumed > 2 * 250)) {
                reported_valid = valid;
                reported_once = true;
                const char* text = valid ? "ECG: signal valid, PTT enabled\n"
                                         : "ECG: no valid signal (flat or pinned to a rail), "
                                           "PTT suppressed\n";
                const ssize_t ignored = ::write(STDERR_FILENO, text, std::strlen(text));
                (void)ignored;
            }
            continue;
        }
        if (g_stop != 0) {
            break;   // drained and asked to stop
        }
        // Empty: sleep instead of spinning, the ring holds 4 s of data and
        // busy-polling an isolated core would burn battery.
        rt::sleepUntilNs(rt::nowNs() + 2000000);
    }
    return nullptr;
}

bool startThread(pthread_t& thread, void* (*entry)(void*), void* argument) {
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setstacksize(&attr, kThreadStackBytes);
    const int rc = pthread_create(&thread, &attr, entry, argument);
    pthread_attr_destroy(&attr);
    if (rc != 0) {
        std::fprintf(stderr, "pthread_create: %s\n", std::strerror(rc));
        return false;
    }
    return true;
}

uint64_t percentileNs(const ProducerStats& st, double fraction) {
    uint64_t total = 0;
    for (std::size_t i = 0; i < kHistBins; ++i) total += st.hist[i];
    if (total == 0) return 0;
    const uint64_t target = static_cast<uint64_t>(fraction * static_cast<double>(total));
    uint64_t seen = 0;
    for (std::size_t i = 0; i < kHistBins; ++i) {
        seen += st.hist[i];
        if (seen >= target) return static_cast<uint64_t>(i + 1) * static_cast<uint64_t>(kHistBinNs);
    }
    return static_cast<uint64_t>(kHistBins) * static_cast<uint64_t>(kHistBinNs);
}

// ------------------------------------------------------------------ self test

struct Lcg {
    uint32_t state;
    double next() {   // uniform in [-1, 1)
        state = state * 1664525U + 1013904223U;
        return static_cast<double>(state >> 8) / 8388608.0 - 1.0;
    }
};

double gauss(double t, double centre, double sigma, double amp) {
    const double z = (t - centre) / sigma;
    return amp * std::exp(-0.5 * z * z);
}

struct SelfTestResult {
    int beats;
    int measured;
    double mean_err_ms;
    double std_err_ms;
    double max_abs_err_ms;
};

SelfTestResult runSyntheticCase(bool use_true_ppg_timestamps, double ptt_onset_s,
                                double rise_s, int ecg_mode = 0) {
    constexpr double kDuration = 70.0;
    const double truth_ptt = ptt_onset_s + rise_s * (0.5 - 1.0 / rt::kPi);   // tangent foot

    std::vector<double> beats;
    double t = 1.0;
    while (t < kDuration) {
        beats.push_back(t);
        t += 0.833 * (1.0 + 0.03 * std::sin(2.0 * rt::kPi * 0.1 * t));
    }

    Lcg rng = {12345U};
    rt::PttPipeline pipeline(rt::kPairRateHz, 1e-4, 2e-3);
    std::vector<double> errors;

    const int64_t base_ns = 1000000000000LL;
    const int64_t skew_ns = 1550000;   // AIN1 is converted ~1.55 ms after AIN0
    const int cycles = static_cast<int>(kDuration / 0.004);

    for (int k = 0; k < cycles; ++k) {
        const int64_t jitter = static_cast<int64_t>(rng.next() * 150000.0);   // +/-150 us
        const int64_t t0 = base_ns + static_cast<int64_t>(k) * rt::kPairPeriodNs + jitter;
        SamplePair pair;
        std::memset(&pair, 0, sizeof(pair));
        pair.t_ecg_ns = t0 + Ads1115Driver::kSampleCentreOffsetNs;
        pair.t_ppg_ns = pair.t_ecg_ns + skew_ns;   // the REAL physical sampling instant

        const double te = static_cast<double>(pair.t_ecg_ns - base_ns) * 1e-9;
        const double tp = static_cast<double>(pair.t_ppg_ns - base_ns) * 1e-9;

        double ecg = 1.65 + 0.15 * std::sin(2.0 * rt::kPi * 0.25 * te) +
                     0.05 * std::sin(2.0 * rt::kPi * 50.0 * te) + 0.002 * rng.next();
        for (std::size_t b = 0; b < beats.size(); ++b) {
            if (std::fabs(te - beats[b]) < 0.5) {
                ecg += gauss(te, beats[b], 0.010, 0.6) + gauss(te, beats[b] + 0.25, 0.04, 0.12);
            }
        }

        if (ecg_mode == 1) {            // electrodes off: square wave between the rails
            ecg = ((k / 10) % 2) ? 3.208 : 0.0;
        } else if (ecg_mode == 2) {     // pinned at the upper rail
            ecg = 3.207;
        }

        double ppg = 1.0 + 0.03 * std::sin(2.0 * rt::kPi * 0.2 * tp) + 0.001 * rng.next();
        for (std::size_t b = 0; b < beats.size(); ++b) {
            const double tau = tp - (beats[b] + ptt_onset_s);
            if (tau < 0.0 || tau > 3.0) continue;
            if (tau < rise_s) {
                const double s = std::sin(0.5 * rt::kPi * tau / rise_s);
                ppg += 0.25 * s * s;
            } else {
                ppg += 0.25 * std::exp(-(tau - rise_s) / 0.30);
            }
        }

        pair.ecg_raw = static_cast<int16_t>(std::lround(ecg / rt::kAdcVoltsPerCount));
        pair.ppg_raw = static_cast<int16_t>(std::lround(ppg / rt::kAdcVoltsPerCount));
        if (!use_true_ppg_timestamps) {
            pair.t_ppg_ns = pair.t_ecg_ns;   // the naive "both sampled together" assumption
        }
        pair.seq = static_cast<uint32_t>(k);

        rt::PttMeasurement m;
        if (pipeline.process(pair, m)) {
            const double tr = static_cast<double>(m.t_r_ns - base_ns) * 1e-9;
            double nearest = 1e9;
            for (std::size_t b = 0; b < beats.size(); ++b) {
                if (std::fabs(beats[b] - tr) < std::fabs(nearest)) nearest = beats[b] - tr;
            }
            if (std::fabs(nearest) < 0.05) {
                errors.push_back((m.ptt_s - truth_ptt) * 1e3);
            }
        }
    }

    SelfTestResult r;
    int expected = 0;
    for (std::size_t b = 0; b < beats.size(); ++b) {
        if (beats[b] > 4.0 && beats[b] < kDuration - 1.5) ++expected;
    }
    r.beats = expected;
    r.measured = static_cast<int>(errors.size());
    double sum = 0.0;
    r.max_abs_err_ms = 0.0;
    for (std::size_t i = 0; i < errors.size(); ++i) {
        sum += errors[i];
        if (std::fabs(errors[i]) > r.max_abs_err_ms) r.max_abs_err_ms = std::fabs(errors[i]);
    }
    r.mean_err_ms = errors.empty() ? 0.0 : sum / static_cast<double>(errors.size());
    double var = 0.0;
    for (std::size_t i = 0; i < errors.size(); ++i) {
        var += (errors[i] - r.mean_err_ms) * (errors[i] - r.mean_err_ms);
    }
    r.std_err_ms = errors.size() > 1 ? std::sqrt(var / static_cast<double>(errors.size() - 1)) : 0.0;
    return r;
}

int runSelfTest() {
    rt::PttPipeline probe(rt::kPairRateHz, 1e-4, 2e-3);
    std::printf("group delay at one frequency: ECG %.1f ms @ %.0f Hz, PPG %.1f ms @ %.0f Hz\n",
                probe.ecgGroupDelayS() * 1e3, rt::PttPipeline::kEcgFeatureHz,
                probe.ppgGroupDelayS() * 1e3, rt::PttPipeline::kPpgFeatureHz);
    std::printf("calibrated feature delay used : ECG %.1f ms, PPG %.1f ms\n",
                probe.ecgFeatureDelayS() * 1e3, probe.ppgFeatureDelayS() * 1e3);

    // The calibration template is rise 0.140 s / decay 0.30 s.  Test on DIFFERENT
    // shapes too, otherwise the check would only confirm the template against itself.
    const double rises[3] = {0.100, 0.140, 0.180};
    const double onsets[3] = {0.180, 0.200, 0.260};
    SelfTestResult results[3];
    bool pass = true;
    for (int i = 0; i < 3; ++i) {
        results[i] = runSyntheticCase(true, onsets[i], rises[i]);
        std::printf("rise %3.0f ms, true PTT %5.1f ms : %d/%d beats, error mean %+5.2f ms, "
                    "sd %.2f ms, max %.2f ms\n",
                    rises[i] * 1e3, (onsets[i] + rises[i] * (0.5 - 1.0 / rt::kPi)) * 1e3,
                    results[i].measured, results[i].beats, results[i].mean_err_ms,
                    results[i].std_err_ms, results[i].max_abs_err_ms);
        const bool ok = results[i].measured * 10 >= results[i].beats * 8 &&
                        std::fabs(results[i].mean_err_ms) <= 6.0 && results[i].std_err_ms <= 6.0;
        pass = pass && ok;
    }
    // Garbage ECG with a perfectly good PPG must produce NO PTT at all.
    const char* garbage_name[2] = {"ECG square wave between the rails", "ECG pinned at 3.207 V"};
    for (int mode = 1; mode <= 2; ++mode) {
        const SelfTestResult g = runSyntheticCase(true, 0.200, 0.140, mode);
        std::printf("%-36s: %d PTT values emitted (must be 0)\n", garbage_name[mode - 1], g.measured);
        pass = pass && g.measured == 0;
    }
    const SelfTestResult naive = runSyntheticCase(false, 0.200, 0.140);
    std::printf("same case, ECG/PPG share one timestamp (ignores MUX skew): error mean %+5.2f ms\n",
                naive.mean_err_ms);

    std::printf("%s\n", pass ? "SELFTEST PASS" : "SELFTEST FAIL");
    return pass ? 0 : 1;
}

}  // namespace

int main(int argc, char** argv) {
    const char* device = "/dev/i2c-1";
    uint8_t address = 0x48;
    double duration_s = 0.0;
    bool realtime = true;
    int64_t period_ns = rt::kPairPeriodNs;

    for (int i = 1; i < argc; ++i) {
        if (std::strcmp(argv[i], "--selftest") == 0) {
            return runSelfTest();
        } else if (std::strcmp(argv[i], "--i2c") == 0 && i + 1 < argc) {
            device = argv[++i];
        } else if (std::strcmp(argv[i], "--addr") == 0 && i + 1 < argc) {
            address = static_cast<uint8_t>(std::strtoul(argv[++i], nullptr, 0));
        } else if (std::strcmp(argv[i], "--duration") == 0 && i + 1 < argc) {
            duration_s = std::atof(argv[++i]);
        } else if (std::strcmp(argv[i], "--period-us") == 0 && i + 1 < argc) {
            period_ns = static_cast<int64_t>(std::atol(argv[++i])) * 1000;
            if (period_ns < 3000000) {
                std::fprintf(stderr, "period below 3000 us cannot be met by the ADS1115\n");
                return 2;
            }
        } else if (std::strcmp(argv[i], "--no-rt") == 0) {
            realtime = false;
        } else {
            std::fprintf(stderr,
                         "usage: %s [--i2c DEV] [--addr 0x48] [--duration S] [--period-us N] [--no-rt] | --selftest\n",
                         argv[0]);
            return 2;
        }
    }

    struct sigaction sa;
    std::memset(&sa, 0, sizeof(sa));
    sa.sa_handler = onSignal;
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);

    if (realtime) {
        rt::lockAllMemory();
    }

    Ads1115Driver adc;
    if (!adc.open(device, address)) {
        return 1;
    }

    rt::PttPipeline pipeline(1e9 / static_cast<double>(period_ns), 1e-4, 2e-3);
    std::memset(&g_producer_stats, 0, sizeof(g_producer_stats));

    ProducerContext producer_ctx = {&adc, &g_producer_stats, realtime, period_ns};
    ConsumerContext consumer_ctx = {&pipeline, realtime, 0};

    pthread_t producer_thread;
    pthread_t consumer_thread;
    if (!startThread(consumer_thread, consumerMain, &consumer_ctx) ||
        !startThread(producer_thread, producerMain, &producer_ctx)) {
        g_stop = 1;
        return 1;
    }

    const int64_t started = rt::nowNs();
    while (g_stop == 0) {
        rt::sleepUntilNs(rt::nowNs() + 100000000);
        if (duration_s > 0.0 &&
            static_cast<double>(rt::nowNs() - started) * 1e-9 >= duration_s) {
            g_stop = 1;
        }
    }

    pthread_join(producer_thread, nullptr);
    pthread_join(consumer_thread, nullptr);

    const ProducerStats& st = g_producer_stats;
    const double seconds = static_cast<double>(rt::nowNs() - started) * 1e-9;
    std::fprintf(stderr,
                 "\n%llu pairs in %.1f s (%.1f Hz/channel)  overruns %llu  ring drops %llu  "
                 "bus errors %llu  timeouts %llu  polls/conv %.2f\n",
                 static_cast<unsigned long long>(st.pairs), seconds,
                 seconds > 0.0 ? static_cast<double>(st.pairs) / seconds : 0.0,
                 static_cast<unsigned long long>(st.overruns),
                 static_cast<unsigned long long>(st.ring_drops),
                 static_cast<unsigned long long>(st.bus_errors),
                 static_cast<unsigned long long>(st.timeouts),
                 st.pairs ? static_cast<double>(adc.pollCount()) / (2.0 * static_cast<double>(st.pairs))
                          : 0.0);
    std::fprintf(stderr,
                 "wake-up latency: mean %.1f us, p99 %.0f us, max %.1f us   "
                 "beats %u, PTT %u, rejected %u, RR-rejected %u, ECG-bad blocks %u, gaps %u\n",
                 st.pairs ? static_cast<double>(st.lat_sum_ns) / static_cast<double>(st.pairs) / 1e3 : 0.0,
                 static_cast<double>(percentileNs(st, 0.99)) / 1e3,
                 static_cast<double>(st.lat_max_ns) / 1e3, pipeline.beats(),
                 pipeline.measurements(), pipeline.rejected(), pipeline.rrRejected(),
                 pipeline.ecgBadBlocks(), pipeline.gaps());
    return 0;
}
