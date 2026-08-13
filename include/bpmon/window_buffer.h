#ifndef BPMON_WINDOW_BUFFER_H
#define BPMON_WINDOW_BUFFER_H

#include <stddef.h>

/*
 * Fixed-capacity ring buffer holding the most recent N (ecg, ppg) pairs.
 *
 * The BP model needs a contiguous 10 s window of RAW samples; this keeps that
 * window rolling without reallocating.  Samples are stored unfiltered on
 * purpose -- the Python front-end applies the exact zero-phase band-pass the
 * model was trained with, and pre-filtering here would filter twice.
 */
typedef struct
{
    double *ecg;
    double *ppg;

    size_t capacity;
    size_t count;       /* samples currently held, <= capacity */
    size_t head;        /* next write slot                     */

} window_buffer_t;

int  window_buffer_init(window_buffer_t *wb, size_t capacity);
void window_buffer_free(window_buffer_t *wb);
void window_buffer_reset(window_buffer_t *wb);

void window_buffer_push(window_buffer_t *wb, double ecg, double ppg);

int  window_buffer_is_full(const window_buffer_t *wb);

/* Copies the window oldest-first into two caller-owned arrays of at least
 * `capacity` doubles.  Returns 0 on success, -1 if the buffer is not yet
 * full (a partial window would be rejected by the model anyway). */
int  window_buffer_copy(const window_buffer_t *wb, double *ecg_out, double *ppg_out);

#endif
