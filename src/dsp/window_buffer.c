#define _POSIX_C_SOURCE 200809L

#include <stdlib.h>

#include "bpmon/window_buffer.h"

int window_buffer_init(window_buffer_t *wb, size_t capacity)
{
    if(wb == NULL || capacity == 0)
    {
        return -1;
    }

    wb->ecg = malloc(capacity * sizeof(double));
    wb->ppg = malloc(capacity * sizeof(double));

    if(wb->ecg == NULL || wb->ppg == NULL)
    {
        free(wb->ecg);
        free(wb->ppg);
        wb->ecg = NULL;
        wb->ppg = NULL;
        return -1;
    }

    wb->capacity = capacity;
    wb->count    = 0;
    wb->head     = 0;

    return 0;
}

void window_buffer_free(window_buffer_t *wb)
{
    if(wb == NULL)
    {
        return;
    }

    free(wb->ecg);
    free(wb->ppg);

    wb->ecg      = NULL;
    wb->ppg      = NULL;
    wb->capacity = 0;
    wb->count    = 0;
    wb->head     = 0;
}

void window_buffer_reset(window_buffer_t *wb)
{
    wb->count = 0;
    wb->head  = 0;
}

void window_buffer_push(window_buffer_t *wb, double ecg, double ppg)
{
    wb->ecg[wb->head] = ecg;
    wb->ppg[wb->head] = ppg;

    wb->head = (wb->head + 1) % wb->capacity;

    if(wb->count < wb->capacity)
    {
        wb->count++;
    }
}

int window_buffer_is_full(const window_buffer_t *wb)
{
    return wb->count == wb->capacity;
}

int window_buffer_copy(const window_buffer_t *wb, double *ecg_out, double *ppg_out)
{
    if(!window_buffer_is_full(wb))
    {
        return -1;
    }

    /* head is both the next write slot and, once full, the oldest sample. */
    for(size_t i = 0; i < wb->capacity; i++)
    {
        size_t src = (wb->head + i) % wb->capacity;

        ecg_out[i] = wb->ecg[src];
        ppg_out[i] = wb->ppg[src];
    }

    return 0;
}
