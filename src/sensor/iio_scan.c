#define _POSIX_C_SOURCE 200809L

#include <string.h>

#include "bpmon/iio_scan.h"

#if !defined(__BYTE_ORDER__) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "iio_scan.c decodes IIO records as little-endian"
#endif

void iio_gap_init(struct iio_gap_tracker *t, int64_t period_ns)
{
    memset(t, 0, sizeof(*t));
    t->period_ns = period_ns;
}

unsigned iio_gap_observe(struct iio_gap_tracker *t, int64_t ts_ns)
{
    unsigned missed = 0;

    if(t->have_prev)
    {
        int64_t dt = ts_ns - t->prev_ns;

        if(dt <= 0)
        {
            missed = 1;
        }
        else if(dt * 2 >= t->period_ns * 3)  /* >= 1.5 periods */
        {
            /* Round to the nearest whole number of periods; the one period
             * that is expected is not a loss. */
            missed = (unsigned)((dt + t->period_ns / 2) / t->period_ns) - 1;
        }
        else
        {
            int64_t dev = dt > t->period_ns ? dt - t->period_ns
                                            : t->period_ns - dt;
            if(dev > t->max_dev_ns)
            {
                t->max_dev_ns = dev;
            }
        }

        if(missed > 0)
        {
            t->gap_events++;
            t->missed_samples += missed;
        }
    }

    t->prev_ns   = ts_ns;
    t->have_prev = 1;
    t->samples++;

    return missed;
}

void iio_record_decode(const uint8_t *rec, int16_t *value, int64_t *ts_ns)
{
    memcpy(value, rec, sizeof(*value));
    memcpy(ts_ns, rec + 8, sizeof(*ts_ns));
}
