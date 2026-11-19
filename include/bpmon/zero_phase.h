#ifndef ZERO_PHASE_H
#define ZERO_PHASE_H

#include <stddef.h>

#include "bpmon/signal_filter.h"

/*
 * Zero-phase (forward-backward) band-pass for the stored and plotted traces.
 *
 * Why not the causal filter_chain alone: a one-way Butterworth delays each
 * frequency by a different amount, and ECG (0.67-30 Hz) and PPG (0.7-10 Hz)
 * have different bands.  At 2 Hz the PPG came out ~60 ms behind the ECG, at
 * 1.5 Hz ~80 ms -- against a real pulse arrival time of ~200 ms.  Running
 * each channel forward and then backward cancels the phase of both, so a
 * feature that happens at the same instant lands on the same sample in both
 * traces.  The magnitude response is squared (-6 dB at the corners), the same
 * as the model's sosfiltfilt.
 *
 * The cost is latency.  Each block is filtered whole and only its middle is
 * emitted, so a sample leaves 'pad' to 'pad + hop' samples after it arrived
 * (4-5 s at 125 Hz with the defaults).  The first 'pad' samples of a stream
 * are never emitted: they carry the start-up transient.
 */

typedef struct zp_stream zp_stream_t;

/* Called once per finished sample, in order, ECG and PPG on the same index. */
typedef void (*zp_emit_fn)(void *ctx, double ecg, double ppg, const char *timestamp);

/* In-place forward-backward filtering of one block; leaves 'chain' reset. */
void zero_phase_filter(filter_chain_t *chain, double *x, size_t n);

/* 'ecg_notch_hz' > 0 adds a mains notch (ECG only, Q = ECG_NOTCH_Q); 0 turns
 * it off.  The PPG chain never gets one: its band stops at 10 Hz already.
 *
 * 'pad' samples of context are kept on each side of what is emitted, and a
 * block is emitted every 'hop' samples.  Returns NULL on a bad design. */
zp_stream_t *zp_stream_create(double fs_hz,
                              double ecg_lo_hz, double ecg_hi_hz,
                              double ecg_notch_hz,
                              double ppg_lo_hz, double ppg_hi_hz,
                              size_t pad, size_t hop);
void zp_stream_destroy(zp_stream_t *s);

/* Drops everything pending and restarts: used when the stream has a gap. */
void zp_stream_reset(zp_stream_t *s);

/* Adds one sample; may call 'emit' for up to 'hop' older samples.  Returns the
 * number emitted. */
size_t zp_stream_push(zp_stream_t *s, double ecg, double ppg,
                      const char *timestamp, zp_emit_fn emit, void *ctx);

#endif
