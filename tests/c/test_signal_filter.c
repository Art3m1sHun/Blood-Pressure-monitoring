/*
 * Verifies the band-pass that conditions ECG and PPG.
 *
 * These are the checks that would have caught the original EMA "filter":
 * a DC-blocking assertion and a stop-band assertion.  An EMA passes DC at
 * unity gain and would fail the first test outright.
 */

#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <stdlib.h>

#include "test_harness.h"

#include "bpmon/config.h"
#include "bpmon/signal_filter.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define SETTLE_SAMPLES 2000

/* Drives the chain with a sine at `freq` and returns the steady-state
 * amplitude gain, measured after the transient has decayed. */
static double measure_gain(double lo, double hi, double freq)
{
    filter_chain_t chain;

    if(filter_chain_init_bandpass(&chain, BP_FS_HZ, lo, hi) != 0)
    {
        return -1.0;
    }

    double peak = 0.0;

    /* Enough cycles that even the 0.5 Hz high-pass has settled. */
    int total = SETTLE_SAMPLES + (int)(BP_FS_HZ * 20);

    for(int n = 0; n < total; n++)
    {
        double t = n / BP_FS_HZ;
        double y = filter_chain_process(&chain, sin(2.0 * M_PI * freq * t));

        if(n > SETTLE_SAMPLES && fabs(y) > peak)
        {
            peak = fabs(y);
        }
    }

    return peak;
}

static void test_rejects_dc(void)
{
    filter_chain_t chain;

    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ,
                                     ECG_BAND_LO_HZ, ECG_BAND_HI_HZ) == 0);

    /* A constant 1.65 V rail, exactly what an AC-coupled AFE sits at. */
    double y = 0.0;

    for(int n = 0; n < 20000; n++)
    {
        y = filter_chain_process(&chain, 1.65);
    }

    /* The electrode offset must be gone, not merely reduced. */
    CHECK_NEAR(0.0, y, 1e-6);
}

static void test_passband_is_flat(void)
{
    /* Well inside the ECG band: QRS energy lives around 10-20 Hz. */
    CHECK_NEAR(1.0, measure_gain(ECG_BAND_LO_HZ, ECG_BAND_HI_HZ, 10.0), 0.05);
    CHECK_NEAR(1.0, measure_gain(ECG_BAND_LO_HZ, ECG_BAND_HI_HZ, 20.0), 0.05);

    /* PPG band is much narrower; 2 Hz is a 120 bpm fundamental. */
    CHECK_NEAR(1.0, measure_gain(PPG_BAND_LO_HZ, PPG_BAND_HI_HZ, 2.0), 0.05);
}

static void test_corners_are_minus_3db(void)
{
    const double minus_3db = 1.0 / sqrt(2.0);

    /* A 4th-order Butterworth is -3 dB at each corner by construction; the
     * two cascaded sections must not shift it. */
    CHECK_NEAR(minus_3db, measure_gain(ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                       ECG_BAND_HI_HZ), 0.08);
    CHECK_NEAR(minus_3db, measure_gain(PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                       PPG_BAND_HI_HZ), 0.08);
}

static void test_attenuates_stopband(void)
{
    /* 50 Hz mains hum must be well outside the PPG band... */
    double hum_ppg = measure_gain(PPG_BAND_LO_HZ, PPG_BAND_HI_HZ, 50.0);
    CHECK(hum_ppg < 0.01);

    /* ...and baseline wander from respiration/motion below 0.1 Hz must be
     * gone from both. */
    CHECK(measure_gain(ECG_BAND_LO_HZ, ECG_BAND_HI_HZ, 0.05) < 0.05);
    CHECK(measure_gain(PPG_BAND_LO_HZ, PPG_BAND_HI_HZ, 0.05) < 0.05);
}

static void test_rejects_invalid_design(void)
{
    filter_chain_t chain;

    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ, 0.0,  40.0) != 0);
    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ, 40.0, 0.5)  != 0);
    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ, 0.5,  BP_FS_HZ)  != 0);

    /* Exactly Nyquist is not representable either. */
    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ, 0.5, BP_FS_HZ / 2.0) != 0);
}

static void test_reset_clears_state(void)
{
    filter_chain_t chain;

    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ,
                                     ECG_BAND_LO_HZ, ECG_BAND_HI_HZ) == 0);

    double first = filter_chain_process(&chain, 1.0);

    for(int n = 0; n < 100; n++)
    {
        filter_chain_process(&chain, (double)n);
    }

    filter_chain_reset(&chain);

    /* Same input, same output: a stale filter carried across a sensor
     * reconnect would otherwise leak the previous session's baseline. */
    CHECK_NEAR(first, filter_chain_process(&chain, 1.0), 1e-12);
}

static void test_is_stable_over_long_runs(void)
{
    filter_chain_t chain;

    CHECK(filter_chain_init_bandpass(&chain, BP_FS_HZ,
                                     ECG_BAND_LO_HZ, ECG_BAND_HI_HZ) == 0);

    unsigned seed = 1;
    double y = 0.0;

    /* Ten minutes of noise: enough for a marginally stable design or a
     * denormal spiral to show up. */
    for(int n = 0; n < (int)(BP_FS_HZ * 600); n++)
    {
        double x = ((double)rand_r(&seed) / RAND_MAX - 0.5) * 2.0;
        y = filter_chain_process(&chain, x);

        CHECK_EQ_INT(1, isfinite(y));

        if(!isfinite(y))
        {
            break;
        }
    }

    CHECK(fabs(y) < 10.0);
}

int main(void)
{
    RUN(test_rejects_dc);
    RUN(test_passband_is_flat);
    RUN(test_corners_are_minus_3db);
    RUN(test_attenuates_stopband);
    RUN(test_rejects_invalid_design);
    RUN(test_reset_clears_state);
    RUN(test_is_stable_over_long_runs);

    return test_summary("signal_filter");
}
