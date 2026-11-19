/*
 * Verifies the zero-phase stream that conditions the stored ECG and PPG.
 *
 * What matters is timing: a feature that happens at the same instant in both
 * channels has to come out on the same sample.  A causal band-pass fails
 * that, so the first test measures the lag it would have introduced.
 */

#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <stdlib.h>

#include "test_harness.h"

#include "bpmon/config.h"
#include "bpmon/zero_phase.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define N_SAMPLES 4000

typedef struct
{
    double ecg[N_SAMPLES];
    double ppg[N_SAMPLES];
    size_t n;
} capture_t;

static void capture(void *ctx, double ecg, double ppg, const char *ts)
{
    capture_t *c = ctx;
    (void)ts;
    c->ecg[c->n] = ecg;
    c->ppg[c->n] = ppg;
    c->n++;
}

/* Lag in samples (can be fractional) of 'y' behind a sine of 'freq' that
 * started at sample 'first', estimated from the phase at the zero crossing. */
static double lag_samples(const double *y, size_t first, size_t count, double freq)
{
    double re = 0.0, im = 0.0;

    for(size_t i = 0; i < count; i++)
    {
        double w = 2.0 * M_PI * freq * (double)(first + i) / BP_FS_HZ;
        re += y[i] * sin(w);
        im += y[i] * cos(w);
    }

    /* y = A sin(w - phi)  ->  phi = -atan2(im, re) */
    double phi = -atan2(im, re);
    return phi / (2.0 * M_PI * freq) * BP_FS_HZ;
}

static void run(zp_stream_t *s, double freq, capture_t *out)
{
    out->n = 0;
    for(int i = 0; i < N_SAMPLES; i++)
    {
        /* 1.65 V rail underneath, as the real ADC sits. */
        double v = 1.65 + 0.2 * sin(2.0 * M_PI * freq * i / BP_FS_HZ);
        zp_stream_push(s, v, v, "t", capture, out);
    }
}

static void test_no_phase_lag(void)
{
    static capture_t out;
    zp_stream_t *s = zp_stream_create(BP_FS_HZ,
                                      ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                      ECG_NOTCH_HZ,
                                      PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                      BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    CHECK(s != NULL);

    const double freqs[] = { 1.5, 2.0, 5.0 };

    for(size_t k = 0; k < sizeof(freqs) / sizeof(freqs[0]); k++)
    {
        zp_stream_reset(s);
        run(s, freqs[k], &out);
        CHECK(out.n > 1000);

        /* Emitted sample j is input sample j + PAD. */
        size_t first = BP_STORE_PAD_SAMPLES;
        double ecg_lag = lag_samples(out.ecg, first, out.n, freqs[k]);
        double ppg_lag = lag_samples(out.ppg, first, out.n, freqs[k]);

        /* Both channels sit on their input, and therefore on each other,
         * to well under a millisecond (0.1 sample = 0.8 ms). */
        CHECK_NEAR(0.0, ecg_lag, 0.1);
        CHECK_NEAR(0.0, ppg_lag, 0.1);
        CHECK_NEAR(0.0, ecg_lag - ppg_lag, 0.1);
    }

    zp_stream_destroy(s);
}

static void test_rejects_dc_and_has_no_startup_ring(void)
{
    static capture_t out;
    zp_stream_t *s = zp_stream_create(BP_FS_HZ,
                                      ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                      ECG_NOTCH_HZ,
                                      PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                      BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    out.n = 0;

    for(int i = 0; i < N_SAMPLES; i++)
    {
        zp_stream_push(s, 1.65, 1.65, "t", capture, &out);
    }

    CHECK(out.n > 1000);

    /* A constant rail must come out as zero from the very first emitted
     * sample, not as a decaying baseline. */
    double worst = 0.0;
    for(size_t i = 0; i < out.n; i++)
    {
        if(fabs(out.ecg[i]) > worst) worst = fabs(out.ecg[i]);
        if(fabs(out.ppg[i]) > worst) worst = fabs(out.ppg[i]);
    }
    CHECK(worst < 1e-6);

    zp_stream_destroy(s);
}

static void test_latency_and_count(void)
{
    static capture_t out;
    zp_stream_t *s = zp_stream_create(BP_FS_HZ,
                                      ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                      ECG_NOTCH_HZ,
                                      PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                      BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    out.n = 0;

    const size_t pad = BP_STORE_PAD_SAMPLES, hop = BP_STORE_HOP_SAMPLES;
    size_t first_emit_at = 0;

    for(size_t i = 0; i < 3000; i++)
    {
        zp_stream_push(s, 0.0, 0.0, "t", capture, &out);
        if(out.n > 0 && first_emit_at == 0)
        {
            first_emit_at = i + 1;
        }
    }

    /* Nothing comes out until a whole block exists... */
    CHECK_EQ_INT(2 * pad + hop, first_emit_at);

    /* ...and then a hop at a time: every sample from index 'pad' up to
     * 'pad' behind the newest block edge. */
    CHECK((out.n % hop) == 0);
    CHECK(out.n + 2 * pad <= 3000);
    CHECK(out.n + 2 * pad + hop > 3000);

    zp_stream_destroy(s);
}

static void test_reset_discards_pending(void)
{
    static capture_t out;
    zp_stream_t *s = zp_stream_create(BP_FS_HZ,
                                      ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                      ECG_NOTCH_HZ,
                                      PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                      BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    out.n = 0;

    for(int i = 0; i < 1000; i++)
    {
        zp_stream_push(s, 1.0, 1.0, "t", capture, &out);
    }
    zp_stream_reset(s);

    /* After a gap the stream starts from nothing: a full new block is needed
     * before anything is emitted, so samples from before the gap never mix
     * with samples after it. */
    size_t before = out.n;
    for(size_t i = 0; i < 2 * BP_STORE_PAD_SAMPLES + BP_STORE_HOP_SAMPLES - 1; i++)
    {
        zp_stream_push(s, 1.0, 1.0, "t", capture, &out);
    }
    CHECK_EQ_INT(before, out.n);

    zp_stream_destroy(s);
}

/* Peak amplitude of the ECG output for a sine of 'freq' with amplitude 1. */
static double ecg_gain(double notch_hz, double freq)
{
    static capture_t out;
    zp_stream_t *s = zp_stream_create(BP_FS_HZ,
                                      ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                      notch_hz,
                                      PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                      BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    out.n = 0;

    for(int i = 0; i < N_SAMPLES; i++)
    {
        double v = sin(2.0 * M_PI * freq * i / BP_FS_HZ);
        zp_stream_push(s, v, 0.0, "t", capture, &out);
    }

    double peak = 0.0;
    for(size_t i = 0; i < out.n; i++)
    {
        if(fabs(out.ecg[i]) > peak) peak = fabs(out.ecg[i]);
    }

    zp_stream_destroy(s);
    return peak;
}

static void test_mains_notch(void)
{
    /* With the 30 Hz low-pass the band-pass alone already takes 50 Hz down
     * hard, so "40 dB more" from the notch is no longer a meaningful target
     * (it would sit at the numerical floor).  What matters: 50 Hz is below
     * -40 dB overall, and the notch never makes it worse. */
    double with    = ecg_gain(ECG_NOTCH_HZ, 50.0);
    double without = ecg_gain(0.0, 50.0);
    CHECK(without > 0.0);
    CHECK(with <= without * 1.05);
    CHECK(with < 0.01);

    /* ...and the ECG band is not disturbed by it: QRS energy lives at 5-25 Hz,
     * and 40-45 Hz neighbours must not lose more than the notch's skirt. */
    CHECK_NEAR(ecg_gain(0.0, 10.0), ecg_gain(ECG_NOTCH_HZ, 10.0), 0.01);
    CHECK_NEAR(ecg_gain(0.0, 25.0), ecg_gain(ECG_NOTCH_HZ, 25.0), 0.02);

    /* Notch does not move the other channel's timing or the ECG's: lag is
     * already covered by test_no_phase_lag, which now runs with the notch. */
}

static void test_rejects_bad_design(void)
{
    CHECK(zp_stream_create(BP_FS_HZ, 0.5, 40.0, 70.0, 0.7, 10.0, 500, 125) == NULL);

    CHECK(zp_stream_create(BP_FS_HZ, 0.0, 40.0, 50.0, 0.7, 10.0, 500, 125) == NULL);
    CHECK(zp_stream_create(BP_FS_HZ, 0.5, 40.0, 50.0, 0.7, 10.0, 0, 125) == NULL);
    CHECK(zp_stream_create(BP_FS_HZ, 0.5, 40.0, 50.0, 0.7, 10.0, 500, 0) == NULL);
}

int main(void)
{
    RUN(test_no_phase_lag);
    RUN(test_rejects_dc_and_has_no_startup_ring);
    RUN(test_latency_and_count);
    RUN(test_reset_discards_pending);
    RUN(test_mains_notch);
    RUN(test_rejects_bad_design);

    return test_summary("zero_phase");
}
