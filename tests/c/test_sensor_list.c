/*
 * The producer-consumer queue between the socket threads and the processing
 * thread.  The concurrency test is the point: samples must come out in
 * acquisition order and none may be lost, because the model's PAT/HRV
 * features are computed on the sample ordering.
 */

#define _POSIX_C_SOURCE 200809L

#include <pthread.h>
#include <stdlib.h>
#include <string.h>

#include "test_harness.h"

#include "bpmon/sensor_list.h"

/* sensor_list.c reads these for its monotonic timestamps; the gateway
 * normally defines them. */
struct timespec start_time;
int acquisition_started = 0;

static void test_pop_on_empty_list(void)
{
    sensor_list_t list;
    double ecg = 1.0, ppg = 2.0;
    char ts[32];

    sensor_list_init(&list);

    CHECK_EQ_INT(0, sensor_list_pop(&list, &ecg, &ppg, ts));

    /* Out-params must be untouched on failure. */
    CHECK_NEAR(1.0, ecg, 1e-12);
    CHECK_NEAR(2.0, ppg, 1e-12);
}

static void test_fifo_order(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    for(int i = 0; i < 5; i++)
    {
        sensor_list_insert(&list, i, i * 2.0);
    }

    for(int i = 0; i < 5; i++)
    {
        CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
        CHECK_NEAR(i, ecg, 1e-12);
        CHECK_NEAR(i * 2.0, ppg, 1e-12);
    }

    CHECK_EQ_INT(0, sensor_list_pop(&list, &ecg, &ppg, ts));
}

static void test_timestamp_is_preserved(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    sensor_list_insert_with_timestamp(&list, 1.0, 2.0, "12.345678901");

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
    CHECK_EQ_INT(0, strcmp("12.345678901", ts));
}

static void test_oversized_timestamp_is_truncated_not_overflowed(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char ts[32];

    sensor_list_init(&list);

    /* Longer than the 32-byte node field.  snprintf must clamp it; if it did
     * not, sensor_list_pop's strcpy into the caller's 32-byte buffer would
     * smash the stack. */
    sensor_list_insert_with_timestamp(&list, 1.0, 2.0,
        "0123456789012345678901234567890123456789012345678901234567890123456789");

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, ts));
    CHECK(strlen(ts) < 32);
}

static void test_auto_timestamp_is_monotonic(void)
{
    sensor_list_t list;
    double ecg, ppg;
    char first[32], second[32];

    sensor_list_init(&list);
    acquisition_started = 0;

    sensor_list_insert(&list, 0.0, 0.0);
    sensor_list_insert(&list, 0.0, 0.0);

    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, first));
    CHECK_EQ_INT(1, sensor_list_pop(&list, &ecg, &ppg, second));

    CHECK(strtod(first, NULL) <= strtod(second, NULL));
    CHECK(strtod(first, NULL) >= 0.0);
}

#define PRODUCERS        4
#define PER_PRODUCER  2000

typedef struct
{
    sensor_list_t *list;
    int id;

} producer_arg_t;

static void *producer(void *args)
{
    producer_arg_t *arg = (producer_arg_t*)args;

    for(int i = 0; i < PER_PRODUCER; i++)
    {
        sensor_list_insert(arg->list, arg->id, i);
    }

    return NULL;
}

static void test_concurrent_producers_lose_nothing(void)
{
    sensor_list_t list;
    pthread_t threads[PRODUCERS];
    producer_arg_t args[PRODUCERS];

    sensor_list_init(&list);

    for(int i = 0; i < PRODUCERS; i++)
    {
        args[i].list = &list;
        args[i].id   = i;
        CHECK_EQ_INT(0, pthread_create(&threads[i], NULL, producer, &args[i]));
    }

    for(int i = 0; i < PRODUCERS; i++)
    {
        pthread_join(threads[i], NULL);
    }

    /* Every sample present, and each producer's own samples still ordered. */
    int counts[PRODUCERS] = {0};
    double last[PRODUCERS];

    for(int i = 0; i < PRODUCERS; i++)
    {
        last[i] = -1.0;
    }

    double ecg, ppg;
    char ts[32];
    int total = 0;

    while(sensor_list_pop(&list, &ecg, &ppg, ts))
    {
        int id = (int)ecg;

        CHECK(id >= 0 && id < PRODUCERS);

        if(id >= 0 && id < PRODUCERS)
        {
            CHECK(ppg > last[id]);
            last[id] = ppg;
            counts[id]++;
        }

        total++;
    }

    CHECK_EQ_INT(PRODUCERS * PER_PRODUCER, total);

    for(int i = 0; i < PRODUCERS; i++)
    {
        CHECK_EQ_INT(PER_PRODUCER, counts[i]);
    }
}

int main(void)
{
    RUN(test_pop_on_empty_list);
    RUN(test_fifo_order);
    RUN(test_timestamp_is_preserved);
    RUN(test_oversized_timestamp_is_truncated_not_overflowed);
    RUN(test_auto_timestamp_is_monotonic);
    RUN(test_concurrent_producers_lose_nothing);

    return test_summary("sensor_list");
}
