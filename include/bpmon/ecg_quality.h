#ifndef BPMON_ECG_QUALITY_H
#define BPMON_ECG_QUALITY_H

#include <stddef.h>

/*
 * Detects an ECG channel that carries no ECG: electrodes off, or the AFE
 * (AD8232) saturated against a supply rail.  Measured on the real sensor with
 * the electrodes off: 89 % of samples within 50 mV of 3.208 V, 10 % at 0 V,
 * and the last 10 s pinned at 3.207-3.208 V.  Filtering that gives a smooth,
 * convincing trace with no heart in it, which is exactly the confident wrong
 * output this codebase tries not to produce, so the gateway logs the state
 * instead of letting the stored trace look fine.
 *
 * Works on RAW samples in volts, one block of ECG_QUALITY_BLOCK samples at a
 * time (1 s at 125 Hz).  A state is reported only after
 * ECG_QUALITY_CONFIRM_BLOCKS identical blocks in a row, so one noisy second
 * does not flap the log.  The rail constants are hardware specific
 * (ADS1115 +/-4.096 V range, AD8232 on 3.3 V) and live in config.h.
 *
 * Logging only: it tells the operator early that the electrodes are off.  What
 * keeps a dead ECG out of the estimates is the model's own quality check
 * (model_ai/sqi.py), which refuses the window.
 */
typedef enum
{
    ECG_Q_OK = 0,
    ECG_Q_FLAT,        /* no variation: not connected or pinned          */
    ECG_Q_RAILED       /* swinging into the supply rails: lead-off/clip  */
} ecg_quality_state_t;

typedef struct
{
    size_t n;
    size_t at_rail;
    double min;
    double max;

    ecg_quality_state_t reported;
    ecg_quality_state_t candidate;
    int candidate_blocks;
} ecg_quality_t;

void ecg_quality_init(ecg_quality_t *q);

/* Feed one raw sample.  Returns 1 when the reported state just changed. */
int ecg_quality_push(ecg_quality_t *q, double ecg_volts);

ecg_quality_state_t ecg_quality_state(const ecg_quality_t *q);

const char *ecg_quality_describe(ecg_quality_state_t state);

#endif
