/*
 * process_sample_line() -- the sample-wire-protocol parser gateway/main.c
 * used to embed inline. Pulled out to its own translation unit in
 * src/gateway/sample_protocol.c so it can be exercised without a socket or
 * a thread.
 */

#define _POSIX_C_SOURCE 200809L

#include <math.h>

#include "test_harness.h"

#include "gateway_internal.h"

static void test_gap_marker_inserts_nan_pair(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    process_sample_line(&list, "GAP");

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
    CHECK(isnan(ecg));
    CHECK(isnan(ppg));
}

static void test_valid_line_inserts_values(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    process_sample_line(&list, "1.250000 -0.375000");

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
    CHECK_NEAR(1.250000, ecg, 1e-9);
    CHECK_NEAR(-0.375000, ppg, 1e-9);
}

static void test_valid_line_with_leading_space_is_accepted(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    /* process_sample_line's sscanf format is " %lf %lf %c", which skips
     * leading whitespace before the first field. */
    process_sample_line(&list, "  0.5 0.25");

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
    CHECK_NEAR(0.5, ecg, 1e-9);
    CHECK_NEAR(0.25, ppg, 1e-9);
}

static void test_malformed_line_is_dropped_not_inserted(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    process_sample_line(&list, "not a sample");

    CHECK_EQ_INT(0, sensor_list_pop(&list, &ecg, &ppg, ts));
}

static void test_line_with_trailing_garbage_is_dropped(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    /* A third token makes the %c conversion match, so sscanf returns 3, not
     * the 2 process_sample_line requires -- the line is rejected rather than
     * silently truncated to its first two fields. */
    process_sample_line(&list, "1.0 2.0 3.0");

    CHECK_EQ_INT(0, sensor_list_pop(&list, &ecg, &ppg, ts));
}

static void test_empty_line_is_dropped(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    process_sample_line(&list, "");

    CHECK_EQ_INT(0, sensor_list_pop(&list, &ecg, &ppg, ts));
}

int main(void)
{
    RUN(test_gap_marker_inserts_nan_pair);
    RUN(test_valid_line_inserts_values);
    RUN(test_valid_line_with_leading_space_is_accepted);
    RUN(test_malformed_line_is_dropped_not_inserted);
    RUN(test_line_with_trailing_garbage_is_dropped);
    RUN(test_empty_line_is_dropped);

    return test_summary("test_sample_protocol");
}
