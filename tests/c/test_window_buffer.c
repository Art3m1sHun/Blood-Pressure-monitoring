/*
 * The rolling window feeding the model.  The ordering test matters most: the
 * model reads the delay from ECG to PPG off the time order, so a window handed
 * over rotated would still be 2750 valid-looking samples and would quietly
 * produce a wrong blood pressure.
 */

#include "test_harness.h"

#include "bpmon/config.h"
#include "bpmon/window_buffer.h"

static void test_init_and_free(void)
{
    window_buffer_t wb;

    CHECK(window_buffer_init(&wb, 8) == 0);
    CHECK_EQ_INT(8, (int)wb.capacity);
    CHECK_EQ_INT(0, (int)wb.count);
    CHECK_EQ_INT(0, window_buffer_is_full(&wb));

    window_buffer_free(&wb);

    CHECK(wb.ecg == NULL);
    CHECK(wb.ppg == NULL);

    /* Freeing twice must not double-free. */
    window_buffer_free(&wb);

    CHECK(window_buffer_init(&wb, 0) != 0);
    CHECK(window_buffer_init(NULL, 8) != 0);
}

static void test_partial_window_is_rejected(void)
{
    window_buffer_t wb;
    double ecg[4], ppg[4];

    CHECK(window_buffer_init(&wb, 4) == 0);

    window_buffer_push(&wb, 1.0, 2.0);
    window_buffer_push(&wb, 3.0, 4.0);

    CHECK_EQ_INT(0, window_buffer_is_full(&wb));
    CHECK(window_buffer_copy(&wb, ecg, ppg) != 0);

    window_buffer_free(&wb);
}

static void test_copy_is_oldest_first(void)
{
    window_buffer_t wb;
    double ecg[4], ppg[4];

    CHECK(window_buffer_init(&wb, 4) == 0);

    for(int i = 0; i < 4; i++)
    {
        window_buffer_push(&wb, i, i * 10.0);
    }

    CHECK_EQ_INT(1, window_buffer_is_full(&wb));
    CHECK(window_buffer_copy(&wb, ecg, ppg) == 0);

    for(int i = 0; i < 4; i++)
    {
        CHECK_NEAR(i, ecg[i], 1e-12);
        CHECK_NEAR(i * 10.0, ppg[i], 1e-12);
    }

    window_buffer_free(&wb);
}

static void test_wraparound_preserves_order(void)
{
    window_buffer_t wb;
    double ecg[4], ppg[4];

    CHECK(window_buffer_init(&wb, 4) == 0);

    /* Push well past capacity so head has wrapped several times. */
    for(int i = 0; i < 11; i++)
    {
        window_buffer_push(&wb, i, -i);
    }

    CHECK(window_buffer_copy(&wb, ecg, ppg) == 0);

    /* Must be the last four, in acquisition order: 7, 8, 9, 10. */
    for(int i = 0; i < 4; i++)
    {
        CHECK_NEAR(7 + i, ecg[i], 1e-12);
        CHECK_NEAR(-(7 + i), ppg[i], 1e-12);
    }

    window_buffer_free(&wb);
}

static void test_reset_discards_history(void)
{
    window_buffer_t wb;
    double ecg[4], ppg[4];

    CHECK(window_buffer_init(&wb, 4) == 0);

    for(int i = 0; i < 6; i++)
    {
        window_buffer_push(&wb, i, i);
    }

    window_buffer_reset(&wb);

    CHECK_EQ_INT(0, (int)wb.count);
    CHECK(window_buffer_copy(&wb, ecg, ppg) != 0);

    /* And it refills correctly afterwards -- a sensor reconnect must not
     * splice the previous patient's samples onto the new ones. */
    for(int i = 0; i < 4; i++)
    {
        window_buffer_push(&wb, 100 + i, 0.0);
    }

    CHECK(window_buffer_copy(&wb, ecg, ppg) == 0);
    CHECK_NEAR(100.0, ecg[0], 1e-12);
    CHECK_NEAR(103.0, ecg[3], 1e-12);

    window_buffer_free(&wb);
}

static void test_full_model_window(void)
{
    window_buffer_t wb;

    /* The real geometry: one request to the model. */
    CHECK(window_buffer_init(&wb, BP_WINDOW_SAMPLES) == 0);

    static double ecg[BP_WINDOW_SAMPLES];
    static double ppg[BP_WINDOW_SAMPLES];

    for(int i = 0; i < BP_WINDOW_SAMPLES * 3; i++)
    {
        window_buffer_push(&wb, i, i);
    }

    CHECK(window_buffer_copy(&wb, ecg, ppg) == 0);
    CHECK_NEAR(BP_WINDOW_SAMPLES * 2, ecg[0], 1e-9);
    CHECK_NEAR(BP_WINDOW_SAMPLES * 3 - 1, ecg[BP_WINDOW_SAMPLES - 1], 1e-9);

    window_buffer_free(&wb);
}

int main(void)
{
    RUN(test_init_and_free);
    RUN(test_partial_window_is_rejected);
    RUN(test_copy_is_oldest_first);
    RUN(test_wraparound_preserves_order);
    RUN(test_reset_discards_history);
    RUN(test_full_model_window);

    return test_summary("window_buffer");
}
