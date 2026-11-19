/*
 * The ECG lead-off detector.  The case that matters most is the one measured
 * on the real sensor with the electrodes off: a trace that jumps between the
 * rails and then sits at 3.207 V.  The case that must never fire is a real
 * ECG: a small positive R wave on a baseline mid-supply.
 */

#include "test_harness.h"

#include <math.h>

#include "bpmon/config.h"
#include "bpmon/ecg_quality.h"

static int feed_seconds(ecg_quality_t *q, double seconds, double (*gen)(int))
{
    int changes = 0;
    int n = (int)(seconds * BP_FS_HZ);
    for(int i = 0; i < n; i++)
    {
        changes += ecg_quality_push(q, gen(i));
    }
    return changes;
}

static double real_ecg(int i)
{
    /* 72 bpm, baseline 1.62 V, R wave 0.9 V wide ~6 samples, small noise. */
    double phase = fmod(i, 104.0);
    double r = (phase < 6.0) ? 0.9 * sin(3.14159265358979 * phase / 6.0) : 0.0;
    return 1.62 + r + 0.01 * sin(i * 1.7);
}

static double pinned_high(int i) { (void)i; return 3.207; }
static double constant_zero(int i) { (void)i; return 0.0; }
static double square_rails(int i) { return ((i / 20) % 2) ? 3.208 : 0.0; }

static void test_real_ecg_is_never_flagged(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    CHECK_EQ_INT(0, feed_seconds(&q, 30, real_ecg));
    CHECK_EQ_INT(ECG_Q_OK, ecg_quality_state(&q));
}

static void test_pinned_at_rail_is_flat(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    CHECK_EQ_INT(1, feed_seconds(&q, 10, pinned_high));
    CHECK_EQ_INT(ECG_Q_FLAT, ecg_quality_state(&q));
}

static void test_zero_ecg_from_iio_sensor_is_flat(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    CHECK_EQ_INT(1, feed_seconds(&q, 10, constant_zero));
    CHECK_EQ_INT(ECG_Q_FLAT, ecg_quality_state(&q));
}

static void test_square_between_rails_is_railed(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    CHECK_EQ_INT(1, feed_seconds(&q, 10, square_rails));
    CHECK_EQ_INT(ECG_Q_RAILED, ecg_quality_state(&q));
}

static void test_one_bad_second_does_not_flap(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    feed_seconds(&q, 10, real_ecg);
    CHECK_EQ_INT(0, feed_seconds(&q, 1, pinned_high));
    CHECK_EQ_INT(0, feed_seconds(&q, 10, real_ecg));
    CHECK_EQ_INT(ECG_Q_OK, ecg_quality_state(&q));
}

static void test_recovery_is_reported(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    CHECK_EQ_INT(1, feed_seconds(&q, 10, pinned_high));
    CHECK_EQ_INT(1, feed_seconds(&q, 10, real_ecg));
    CHECK_EQ_INT(ECG_Q_OK, ecg_quality_state(&q));
}

static void test_not_a_number_is_ignored(void)
{
    ecg_quality_t q;
    ecg_quality_init(&q);

    for(int i = 0; i < 2000; i++)
    {
        CHECK_EQ_INT(0, ecg_quality_push(&q, NAN));
    }
    CHECK_EQ_INT(ECG_Q_OK, ecg_quality_state(&q));
}

int main(void)
{
    RUN(test_real_ecg_is_never_flagged);
    RUN(test_pinned_at_rail_is_flat);
    RUN(test_zero_ecg_from_iio_sensor_is_flat);
    RUN(test_square_between_rails_is_railed);
    RUN(test_one_bad_second_does_not_flap);
    RUN(test_recovery_is_reported);
    RUN(test_not_a_number_is_ignored);

    return test_summary("ecg_quality");
}
