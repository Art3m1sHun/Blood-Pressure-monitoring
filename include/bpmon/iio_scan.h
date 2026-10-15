#ifndef IIO_SCAN_H
#define IIO_SCAN_H

#include <stdint.h>

/*
 * Helpers for the IIO triggered-buffer sensor client (read_sensor_iio.c).
 *
 * The ti-ads1015 driver buffers exactly one channel (its buffer setup uses
 * iio_validate_scan_mask_onehot), so one record per trigger is:
 *
 *     offset 0   int16   the enabled voltage channel
 *     offset 2   -       padding, so the timestamp is 8-byte aligned
 *     offset 8   int64   timestamp in ns, from iio_get_time_ns() when the
 *                        driver pushes the record -- i.e. after the I2C
 *                        conversion, in the trigger's threaded handler
 *
 * Little-endian only (checked at compile time in iio_scan.c).
 */
#define IIO_RECORD_BYTES 16

/*
 * Timestamp-based gap detection.
 *
 * The kernel buffer hides user-space scheduling delays, which is the point of
 * using it -- but it also means the arrival time of a record says nothing
 * about when it was sampled.  The record's own timestamp does.  A trigger
 * period that is missing from the timestamp sequence means a sample was lost
 * (I2C error inside the driver, or kfifo overflow), and the gateway has to be
 * told, because it counts samples, not time.
 */
struct iio_gap_tracker
{
    int64_t period_ns;
    int64_t prev_ns;
    int     have_prev;

    unsigned long samples;
    unsigned long gap_events;     /* discontinuities seen                  */
    unsigned long missed_samples; /* periods missing across all of them    */
    int64_t       max_dev_ns;     /* worst |interval - period| on good ones */
};

void iio_gap_init(struct iio_gap_tracker *t, int64_t period_ns);

/* Feeds the next record's timestamp.  Returns the number of sample periods
 * missing between the previous record and this one; 0 means contiguous.  A
 * timestamp that does not advance (clock step) counts as one missing sample,
 * since the interval is then unknowable. */
unsigned iio_gap_observe(struct iio_gap_tracker *t, int64_t ts_ns);

/* Splits one record into its sample and timestamp. */
void iio_record_decode(const uint8_t *rec, int16_t *value, int64_t *ts_ns);

#endif
