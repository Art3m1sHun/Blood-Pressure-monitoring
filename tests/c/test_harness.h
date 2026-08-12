#ifndef BPMON_TEST_HARNESS_H
#define BPMON_TEST_HARNESS_H

/*
 * Minimal assertion harness.
 *
 * Deliberately header-only and dependency-free: the point of these tests is
 * to verify the acquisition path on the target board, where pulling in a unit
 * test framework is more friction than the tests are worth.
 */

#include <math.h>
#include <stdio.h>
#include <string.h>

static int bpmon_failures = 0;
static int bpmon_checks   = 0;

#define CHECK(cond)                                                          \
    do {                                                                     \
        bpmon_checks++;                                                      \
        if(!(cond)) {                                                        \
            bpmon_failures++;                                                \
            printf("    FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);       \
        }                                                                    \
    } while(0)

#define CHECK_EQ_INT(expected, actual)                                       \
    do {                                                                     \
        bpmon_checks++;                                                      \
        long long e_ = (long long)(expected);                                \
        long long a_ = (long long)(actual);                                  \
        if(e_ != a_) {                                                       \
            bpmon_failures++;                                                \
            printf("    FAIL %s:%d: %s == %s (expected %lld, got %lld)\n",   \
                   __FILE__, __LINE__, #expected, #actual, e_, a_);          \
        }                                                                    \
    } while(0)

#define CHECK_NEAR(expected, actual, tol)                                    \
    do {                                                                     \
        bpmon_checks++;                                                      \
        double e_ = (double)(expected);                                      \
        double a_ = (double)(actual);                                        \
        if(!(fabs(e_ - a_) <= (tol))) {                                      \
            bpmon_failures++;                                                \
            printf("    FAIL %s:%d: %s ~= %s (expected %g, got %g, tol %g)\n",\
                   __FILE__, __LINE__, #expected, #actual, e_, a_,           \
                   (double)(tol));                                           \
        }                                                                    \
    } while(0)

#define RUN(fn)                                                              \
    do {                                                                     \
        printf("  %s\n", #fn);                                               \
        fn();                                                                \
    } while(0)

static inline int test_summary(const char *suite)
{
    if(bpmon_failures == 0)
    {
        printf("PASS %s (%d checks)\n", suite, bpmon_checks);
        return 0;
    }

    printf("FAIL %s (%d/%d checks failed)\n", suite, bpmon_failures, bpmon_checks);
    return 1;
}

#endif
