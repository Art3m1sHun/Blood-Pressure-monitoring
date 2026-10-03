#ifndef SENSOR_CLIENT_COMMON_H
#define SENSOR_CLIENT_COMMON_H

#include <stddef.h>
#include <time.h>

/* Sends the whole buffer over a stream socket, retrying on short writes and
 * on EINTR. Returns 0 once every byte is sent, -1 on any other send()
 * failure (errno left as send() set it). */
int sensor_send_all(int sock, const char *buffer, size_t len);

/* Opens a TCP socket and connects it to ip:port. Returns the connected fd on
 * success. On failure it has already printed a diagnostic (perror() or an
 * "Invalid server IP" message) and returns -1; the caller owns nothing to
 * clean up in that case. */
int sensor_connect_to_gateway(const char *ip, int port);

/*
 * Absolute-deadline pacing step.
 *
 * Advances *deadline by period_ns (carrying into tv_sec), then sleeps until
 * that deadline via clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, ...),
 * retrying the sleep on EINTR. Sleeping to an absolute deadline rather than
 * for a fixed interval keeps per-iteration jitter from accumulating: time
 * spent on I/O between calls is absorbed by the next wait instead of being
 * added to it.
 *
 * If the deadline (after advancing) has already passed by the time this is
 * called, no sleep happens, *deadline is reset to the current time, and the
 * function returns 1 to flag the overrun. Otherwise it sleeps and returns 0.
 */
int sensor_pace_wait(struct timespec *deadline, long period_ns);

#endif
