#include "test_harness.h"

#include <stdint.h>
#include <string.h>

#include "bpmon/iio_scan.h"

#define PERIOD 8000000LL    /* 125 Hz */

static void test_contiguous_samples_are_not_gaps(void)
{
    struct iio_gap_tracker t;
    iio_gap_init(&t, PERIOD);

    CHECK_EQ_INT(0, iio_gap_observe(&t, 1000000000LL));   /* first: no reference */

    int64_t ts = 1000000000LL;
    for(int i = 0; i < 100; i++)
    {
        ts += PERIOD;
        CHECK_EQ_INT(0, iio_gap_observe(&t, ts));
    }

    CHECK_EQ_INT(0, t.gap_events);
    CHECK_EQ_INT(101, t.samples);
}

static void test_jitter_below_half_period_is_not_a_gap(void)
{
    struct iio_gap_tracker t;
    iio_gap_init(&t, PERIOD);

    iio_gap_observe(&t, 0);
    CHECK_EQ_INT(0, iio_gap_observe(&t, PERIOD + 3000000));   /* 11 ms late */
    CHECK_EQ_INT(0, iio_gap_observe(&t, PERIOD + 3000000 + PERIOD - 2000000));
    CHECK_EQ_INT(0, t.gap_events);
    CHECK_EQ_INT(3000000, t.max_dev_ns);
}

static void test_one_lost_sample(void)
{
    struct iio_gap_tracker t;
    iio_gap_init(&t, PERIOD);

    iio_gap_observe(&t, 0);
    iio_gap_observe(&t, PERIOD);
    CHECK_EQ_INT(1, iio_gap_observe(&t, 3 * PERIOD));         /* t=2P missing */
    CHECK_EQ_INT(0, iio_gap_observe(&t, 4 * PERIOD));         /* recovered    */
    CHECK_EQ_INT(1, t.gap_events);
    CHECK_EQ_INT(1, t.missed_samples);
}

static void test_long_stall_counts_every_missing_period(void)
{
    struct iio_gap_tracker t;
    iio_gap_init(&t, PERIOD);

    iio_gap_observe(&t, 0);
    CHECK_EQ_INT(124, iio_gap_observe(&t, 125 * PERIOD));     /* one second */
    CHECK_EQ_INT(1, t.gap_events);
    CHECK_EQ_INT(124, t.missed_samples);
}

static void test_non_advancing_timestamp_is_a_gap(void)
{
    struct iio_gap_tracker t;
    iio_gap_init(&t, PERIOD);

    iio_gap_observe(&t, 5 * PERIOD);
    CHECK_EQ_INT(1, iio_gap_observe(&t, 5 * PERIOD));         /* duplicate */
    CHECK_EQ_INT(1, iio_gap_observe(&t, 2 * PERIOD));         /* backwards */
}

static void test_decode_single_channel_record(void)
{
    uint8_t rec[IIO_RECORD_BYTES];
    int16_t v = -1234;
    int64_t ts = 0x1122334455667788LL;

    memset(rec, 0xEE, sizeof(rec));      /* padding must not leak into results */
    memcpy(rec, &v, sizeof(v));
    memcpy(rec + 8, &ts, sizeof(ts));

    int16_t got;
    int64_t got_ts;

    iio_record_decode(rec, &got, &got_ts);
    CHECK_EQ_INT(-1234, got);
    CHECK(got_ts == ts);
}

int main(void)
{
    printf("test_iio_scan\n");
    RUN(test_contiguous_samples_are_not_gaps);
    RUN(test_jitter_below_half_period_is_not_a_gap);
    RUN(test_one_lost_sample);
    RUN(test_long_stall_counts_every_missing_period);
    RUN(test_non_advancing_timestamp_is_a_gap);
    RUN(test_decode_single_channel_record);
    return test_summary("test_iio_scan");
}
