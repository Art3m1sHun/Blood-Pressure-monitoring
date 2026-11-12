#include "bpmon/zero_phase.h"

#include "bpmon/config.h"

#include <stdlib.h>
#include <string.h>

#define ZP_TS_LEN 32

struct zp_stream
{
    filter_chain_t ecg_chain;
    filter_chain_t ppg_chain;

    size_t pad;
    size_t hop;
    size_t capacity;        /* 2 * pad + hop */
    size_t count;

    double *ecg;
    double *ppg;
    char   *ts;             /* capacity * ZP_TS_LEN */

    double *work_ecg;       /* scratch the block is filtered in */
    double *work_ppg;
};

static void reverse(double *x, size_t n)
{
    for(size_t i = 0; i < n / 2; i++)
    {
        double t = x[i];
        x[i] = x[n - 1 - i];
        x[n - 1 - i] = t;
    }
}

void zero_phase_filter(filter_chain_t *chain, double *x, size_t n)
{
    if(n == 0)
    {
        return;
    }

    /* The band-pass has no DC gain, so removing the mean changes nothing in
     * the result but keeps the start-up step (an ADC sitting at 1.65 V) from
     * ringing through the first seconds of the block. */
    double mean = 0.0;
    for(size_t i = 0; i < n; i++)
    {
        mean += x[i];
    }
    mean /= (double)n;

    filter_chain_reset(chain);
    for(size_t i = 0; i < n; i++)
    {
        x[i] = filter_chain_process(chain, x[i] - mean);
    }

    reverse(x, n);
    filter_chain_reset(chain);
    for(size_t i = 0; i < n; i++)
    {
        x[i] = filter_chain_process(chain, x[i]);
    }
    reverse(x, n);

    filter_chain_reset(chain);
}

zp_stream_t *zp_stream_create(double fs_hz,
                              double ecg_lo_hz, double ecg_hi_hz,
                              double ecg_notch_hz,
                              double ppg_lo_hz, double ppg_hi_hz,
                              size_t pad, size_t hop)
{
    if(pad == 0 || hop == 0)
    {
        return NULL;
    }

    zp_stream_t *s = calloc(1, sizeof(*s));
    if(s == NULL)
    {
        return NULL;
    }

    s->pad      = pad;
    s->hop      = hop;
    s->capacity = 2 * pad + hop;

    s->ecg = malloc(s->capacity * sizeof(double));
    s->ppg = malloc(s->capacity * sizeof(double));
    s->ts  = malloc(s->capacity * ZP_TS_LEN);
    s->work_ecg = malloc(s->capacity * sizeof(double));
    s->work_ppg = malloc(s->capacity * sizeof(double));

    if(s->ecg == NULL || s->ppg == NULL || s->ts == NULL ||
       s->work_ecg == NULL || s->work_ppg == NULL ||
       filter_chain_init_bandpass(&s->ecg_chain, fs_hz, ecg_lo_hz, ecg_hi_hz) != 0 ||
       filter_chain_init_bandpass(&s->ppg_chain, fs_hz, ppg_lo_hz, ppg_hi_hz) != 0 ||
       (ecg_notch_hz > 0.0 &&
        filter_chain_append_notch(&s->ecg_chain, fs_hz, ecg_notch_hz, ECG_NOTCH_Q) != 0))
    {
        zp_stream_destroy(s);
        return NULL;
    }

    return s;
}

void zp_stream_destroy(zp_stream_t *s)
{
    if(s == NULL)
    {
        return;
    }

    free(s->ecg);
    free(s->ppg);
    free(s->ts);
    free(s->work_ecg);
    free(s->work_ppg);
    free(s);
}

void zp_stream_reset(zp_stream_t *s)
{
    s->count = 0;
}

size_t zp_stream_push(zp_stream_t *s, double ecg, double ppg,
                      const char *timestamp, zp_emit_fn emit, void *ctx)
{
    char *slot = s->ts + s->count * ZP_TS_LEN;

    s->ecg[s->count] = ecg;
    s->ppg[s->count] = ppg;

    if(timestamp != NULL)
    {
        strncpy(slot, timestamp, ZP_TS_LEN - 1);
        slot[ZP_TS_LEN - 1] = '\0';
    }
    else
    {
        slot[0] = '\0';
    }

    s->count++;

    if(s->count < s->capacity)
    {
        return 0;
    }

    /* Filter a copy: the raw samples are still needed as context for the next
     * block, and filtering them twice would defeat the point. */
    memcpy(s->work_ecg, s->ecg, s->capacity * sizeof(double));
    memcpy(s->work_ppg, s->ppg, s->capacity * sizeof(double));

    zero_phase_filter(&s->ecg_chain, s->work_ecg, s->capacity);
    zero_phase_filter(&s->ppg_chain, s->work_ppg, s->capacity);

    for(size_t i = s->pad; i < s->pad + s->hop; i++)
    {
        emit(ctx, s->work_ecg[i], s->work_ppg[i], s->ts + i * ZP_TS_LEN);
    }

    size_t emitted = s->hop;

    /* Slide forward by 'hop'; the 2 * pad newest samples stay as context. */
    size_t keep = s->capacity - s->hop;
    memmove(s->ecg, s->ecg + s->hop, keep * sizeof(double));
    memmove(s->ppg, s->ppg + s->hop, keep * sizeof(double));
    memmove(s->ts,  s->ts  + s->hop * ZP_TS_LEN, keep * ZP_TS_LEN);
    s->count = keep;

    return emitted;
}
