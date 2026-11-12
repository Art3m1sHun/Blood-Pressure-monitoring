#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <string.h>

#include "bpmon/signal_filter.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/*
 * A 4th-order Butterworth response is the product of two biquads whose pole
 * quality factors are these.  (Q = 1 / (2*sin((2k+1)*pi/(2N))) for N = 4.)
 */
static const double BUTTER4_Q[2] = { 0.54119610014619698, 1.30656296487637652 };

void biquad_reset(biquad_t *bq)
{
    bq->z1 = 0.0;
    bq->z2 = 0.0;
}

double biquad_process(biquad_t *bq, double x)
{
    /* Transposed direct form II: fewer state updates and better numerical
     * behaviour at the very low corner frequencies used for the 0.5 Hz
     * high-pass than direct form I. */
    double y = bq->b0 * x + bq->z1;

    bq->z1 = bq->b1 * x - bq->a1 * y + bq->z2;
    bq->z2 = bq->b2 * x - bq->a2 * y;

    return y;
}

static void biquad_lowpass(biquad_t *bq, double fs, double fc, double q)
{
    double w0    = 2.0 * M_PI * fc / fs;
    double cosw0 = cos(w0);
    double alpha = sin(w0) / (2.0 * q);

    double a0 = 1.0 + alpha;

    bq->b0 = ((1.0 - cosw0) / 2.0) / a0;
    bq->b1 = (1.0 - cosw0) / a0;
    bq->b2 = bq->b0;
    bq->a1 = (-2.0 * cosw0) / a0;
    bq->a2 = (1.0 - alpha) / a0;

    biquad_reset(bq);
}

static void biquad_highpass(biquad_t *bq, double fs, double fc, double q)
{
    double w0    = 2.0 * M_PI * fc / fs;
    double cosw0 = cos(w0);
    double alpha = sin(w0) / (2.0 * q);

    double a0 = 1.0 + alpha;

    bq->b0 = ((1.0 + cosw0) / 2.0) / a0;
    bq->b1 = (-(1.0 + cosw0)) / a0;
    bq->b2 = bq->b0;
    bq->a1 = (-2.0 * cosw0) / a0;
    bq->a2 = (1.0 - alpha) / a0;

    biquad_reset(bq);
}

int filter_chain_init_bandpass(filter_chain_t *chain,
                               double fs_hz,
                               double lo_hz,
                               double hi_hz)
{
    if(chain == NULL || fs_hz <= 0.0)
    {
        return -1;
    }

    if(!(lo_hz > 0.0) || !(hi_hz > lo_hz) || !(hi_hz < fs_hz / 2.0))
    {
        return -1;
    }

    memset(chain, 0, sizeof(*chain));

    /* 4th-order high-pass at lo_hz, then 4th-order low-pass at hi_hz. */
    biquad_highpass(&chain->sections[0], fs_hz, lo_hz, BUTTER4_Q[0]);
    biquad_highpass(&chain->sections[1], fs_hz, lo_hz, BUTTER4_Q[1]);
    biquad_lowpass (&chain->sections[2], fs_hz, hi_hz, BUTTER4_Q[0]);
    biquad_lowpass (&chain->sections[3], fs_hz, hi_hz, BUTTER4_Q[1]);

    chain->count = 4;

    return 0;
}

int filter_chain_append_notch(filter_chain_t *chain,
                              double fs_hz,
                              double f0_hz,
                              double q)
{
    if(chain == NULL || chain->count >= SF_MAX_SECTIONS ||
       !(fs_hz > 0.0) || !(f0_hz > 0.0) || !(f0_hz < fs_hz / 2.0) ||
       !(q > 0.0))
    {
        return -1;
    }

    double w0    = 2.0 * M_PI * f0_hz / fs_hz;
    double cosw0 = cos(w0);
    double alpha = sin(w0) / (2.0 * q);
    double a0    = 1.0 + alpha;

    biquad_t *bq = &chain->sections[chain->count++];

    bq->b0 = 1.0 / a0;
    bq->b1 = (-2.0 * cosw0) / a0;
    bq->b2 = bq->b0;
    bq->a1 = bq->b1;
    bq->a2 = (1.0 - alpha) / a0;

    biquad_reset(bq);

    return 0;
}

void filter_chain_reset(filter_chain_t *chain)
{
    for(int i = 0; i < chain->count; i++)
    {
        biquad_reset(&chain->sections[i]);
    }
}

double filter_chain_process(filter_chain_t *chain, double x)
{
    double y = x;

    for(int i = 0; i < chain->count; i++)
    {
        y = biquad_process(&chain->sections[i], y);
    }

    return y;
}
