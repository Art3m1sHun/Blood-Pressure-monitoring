#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <sys/socket.h>

#include "bpmon/config.h"
#include "bpmon/sensor_client_common.h"

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

int sensor_send_all(int sock, const char *buffer, size_t len)
{
    size_t sent = 0;

    while(sent < len)
    {
        ssize_t n = send(sock,
                         buffer + sent,
                         len - sent,
                         MSG_NOSIGNAL);

        if(n > 0)
        {
            sent += (size_t)n;
            continue;
        }

        if(n < 0 && errno == EINTR)
        {
            continue;
        }

        return -1;
    }

    return 0;
}

int sensor_connect_to_gateway(const char *ip, int port)
{
    int sock = socket(AF_INET, SOCK_STREAM, 0);

    if(sock < 0)
    {
        perror("socket");
        return -1;
    }

    struct sockaddr_in server_addr;

    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family = AF_INET;
    server_addr.sin_port   = htons(port);

    if(inet_pton(AF_INET, ip, &server_addr.sin_addr) != 1)
    {
        fprintf(stderr, "Invalid server IP: %s\n", ip);
        close(sock);
        return -1;
    }

    if(connect(sock,
               (struct sockaddr*)&server_addr,
               sizeof(server_addr)) < 0)
    {
        perror("connect");
        close(sock);
        return -1;
    }

    /* One short line per sample: without this, Nagle holds a line back while
     * the previous one is unacknowledged (measured up to 5 ms on loopback). */
    int one = 1;

    if(setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, &one, sizeof(one)) < 0)
    {
        perror("setsockopt TCP_NODELAY");
    }

    return sock;
}

int sensor_pace_wait(struct timespec *deadline, long period_ns)
{
    deadline->tv_nsec += period_ns;

    if(deadline->tv_nsec >= 1000000000L)
    {
        deadline->tv_nsec -= 1000000000L;
        deadline->tv_sec++;
    }

    /* If a conversion overran the period, clock_nanosleep would return
     * immediately; check explicitly instead so the caller can count it and a
     * chronically slow source is visible rather than silently producing an
     * off-spec sample rate.
     *
     * Restarting the schedule on every overrun, as this used to do, dropped
     * the lost milliseconds from the timeline each time: recorded sessions ran
     * at 124.4-124.8 Hz while labelled 125. */
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);

    long long late_ns = (long long)(now.tv_sec - deadline->tv_sec) * 1000000000LL
                      + (now.tv_nsec - deadline->tv_nsec);

    if(late_ns > (long long)period_ns * BP_STALL_LIMIT_SAMPLES)
    {
        *deadline = now;
        return SENSOR_PACE_LOST;
    }

    if(late_ns > 0)
    {
        return SENSOR_PACE_LATE;
    }

    while(clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, deadline, NULL) == EINTR)
    {
        /* retry on signal */
    }

    return SENSOR_PACE_ON_TIME;
}
