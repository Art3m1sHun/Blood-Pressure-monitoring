/*
 * The sampling clock shared by the sensor clients.
 *
 * The model reads the delay between ECG and PPG off this timeline, so time may
 * neither stretch quietly (the old behaviour: 124.4-124.8 Hz labelled 125) nor
 * lose a long stall without a word.
 */

#define _POSIX_C_SOURCE 200809L

#include <time.h>

#include "test_harness.h"

#include "bpmon/config.h"
#include "bpmon/sensor_client_common.h"

#define PERIOD_NS 8000000L

static double seconds(const struct timespec *t)
{
    return (double)t->tv_sec + (double)t->tv_nsec / 1e9;
}

/* A deadline `periods` sample periods before now. */
static struct timespec periods_ago(int periods)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);

    long long ns = (long long)t.tv_sec * 1000000000LL + t.tv_nsec
                 - (long long)periods * PERIOD_NS;

    t.tv_sec  = (time_t)(ns / 1000000000LL);
    t.tv_nsec = (long)(ns % 1000000000LL);
    return t;
}

static void test_on_time_sleeps_until_the_deadline(void)
{
    struct timespec deadline = periods_ago(0);
    double due = seconds(&deadline) + PERIOD_NS / 1e9;

    CHECK_EQ_INT(SENSOR_PACE_ON_TIME, sensor_pace_wait(&deadline, PERIOD_NS));
    CHECK_NEAR(due, seconds(&deadline), 1e-6);

    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    CHECK(seconds(&now) >= due);
}

static void test_small_stall_is_caught_up(void)
{
    /* 60 ms late, about the worst seen in recorded sessions. */
    struct timespec deadline = periods_ago(8);
    double start = seconds(&deadline);
    int late = 0;
    int calls = 0;

    for(; calls < 100; calls++)
    {
        int pace = sensor_pace_wait(&deadline, PERIOD_NS);

        /* The schedule moves by exactly one period per sample, late or not. */
        CHECK_NEAR(start + (calls + 1) * PERIOD_NS / 1e9, seconds(&deadline), 1e-5);
        CHECK(pace != SENSOR_PACE_LOST);

        if(pace == SENSOR_PACE_ON_TIME)
        {
            break;
        }
        late++;
    }

    CHECK(late >= 7);
    CHECK(calls < 100);
}

static void test_long_stall_is_reported(void)
{
    struct timespec deadline = periods_ago(BP_STALL_LIMIT_SAMPLES + 5);

    CHECK_EQ_INT(SENSOR_PACE_LOST, sensor_pace_wait(&deadline, PERIOD_NS));

    /* The schedule restarts from now instead of rushing to make up the loss. */
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    CHECK(seconds(&now) - seconds(&deadline) < 0.1);
    CHECK_EQ_INT(SENSOR_PACE_ON_TIME, sensor_pace_wait(&deadline, PERIOD_NS));
}

static void test_limit_is_inclusive_of_ordinary_stalls(void)
{
    /* One period is added before the comparison, so this is just inside. */
    struct timespec deadline = periods_ago(BP_STALL_LIMIT_SAMPLES - 5);

    CHECK_EQ_INT(SENSOR_PACE_LATE, sensor_pace_wait(&deadline, PERIOD_NS));
}

int main(void)
{
    RUN(test_on_time_sleeps_until_the_deadline);
    RUN(test_small_stall_is_caught_up);
    RUN(test_long_stall_is_reported);
    RUN(test_limit_is_inclusive_of_ordinary_stalls);

    return test_summary("sensor_pace");
}
