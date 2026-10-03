#define _POSIX_C_SOURCE 200809L

#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#include <stdio.h>
#include <pthread.h>
#include <stdarg.h>
#include <errno.h>

#include "bpmon/log.h"

static pthread_mutex_t log_mutex = PTHREAD_MUTEX_INITIALIZER;

static int log_fd = -1;

static int get_log_fd(void)
{
    if(log_fd == -1)
    {
        log_fd = open(FIFO_NAME, O_WRONLY | O_NONBLOCK);

        if(log_fd < 0 && errno != ENXIO && errno != ENOENT)
        {
            perror("open fifo");
        }
    }

    return log_fd;
}

static void reset_log_fd(void)
{
    if(log_fd >= 0)
    {
        close(log_fd);
        log_fd = -1;
    }
}

static void write_log_line_unlocked(const char *msg)
{
    int fd = get_log_fd();

    if(fd >= 0)
    {
        char buffer[640];
        int len = snprintf(buffer,
                           sizeof(buffer),
                           "%s\n",
                           msg);

        if(len < 0)
        {
            return;
        }

        if((size_t)len >= sizeof(buffer))
        {
            len = (int)sizeof(buffer) - 1;
            buffer[len - 1] = '\n';
        }

        const char *cursor = buffer;
        size_t remaining = (size_t)len;

        while(remaining > 0)
        {
            ssize_t written = write(fd, cursor, remaining);

            if(written > 0)
            {
                cursor += written;
                remaining -= (size_t)written;
                continue;
            }

            if(written < 0 && errno == EINTR)
            {
                continue;
            }

            if(written < 0 && (errno == EPIPE || errno == ENXIO))
            {
                reset_log_fd();
            }

            break;
        }
    }
}

void write_log(const char *msg)
{
    pthread_mutex_lock(&log_mutex);

    write_log_line_unlocked(msg);

    pthread_mutex_unlock(&log_mutex);
}

void write_log_format(const char *fmt, ...)
{
    pthread_mutex_lock(&log_mutex);

    char buffer[512];

    va_list args;

    va_start(args, fmt);

    vsnprintf(buffer,
              sizeof(buffer),
              fmt,
              args);

    va_end(args);

    write_log_line_unlocked(buffer);

    pthread_mutex_unlock(&log_mutex);
}
