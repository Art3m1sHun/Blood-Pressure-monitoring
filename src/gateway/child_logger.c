#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "bpmon/log.h"

#include "gateway_internal.h"

static void logger_sigterm(int sig)
{
    (void)sig;
    logger_running = 0;
}

void run_child_logger(const sigset_t *shutdown_signals)
{
    pthread_sigmask(SIG_UNBLOCK, shutdown_signals, NULL);

    struct sigaction logger_action;
    memset(&logger_action, 0, sizeof(logger_action));
    logger_action.sa_handler = logger_sigterm;
    sigemptyset(&logger_action.sa_mask);
    sigaction(SIGTERM, &logger_action, NULL);
    signal(SIGINT, SIG_IGN);

    FILE *logfile = fopen("gateway.log", "w");

    if(logfile == NULL)
    {
        perror("fopen");
        exit(1);
    }

    int fd = open(FIFO_NAME, O_RDONLY | O_NONBLOCK);

    if(fd < 0)
    {
        perror("open fifo");
        fclose(logfile);
        exit(1);
    }

    char buffer[512];
    int sequence = 1;
    struct timespec idle_delay = { .tv_sec = 0, .tv_nsec = 100000000L };

    while(logger_running)
    {
        ssize_t n = read(fd, buffer, sizeof(buffer) - 1);

        if(n > 0)
        {
            buffer[n] = '\0';

            char *line = strtok(buffer, "\n");

            while(line != NULL)
            {
                if(strlen(line) > 0)
                {
                    struct timespec now;
                    clock_gettime(CLOCK_MONOTONIC, &now);

                    time_t sec  = now.tv_sec  - log_start_time.tv_sec;
                    long   nsec = now.tv_nsec - log_start_time.tv_nsec;

                    if(nsec < 0)
                    {
                        sec--;
                        nsec += 1000000000L;
                    }

                    double elapsed = sec + nsec / 1e9;

                    fprintf(logfile, "%d %.9f %s\n", sequence, elapsed, line);
                    fflush(logfile);

                    sequence++;
                }

                line = strtok(NULL, "\n");
            }
        }
        else if(n == 0 || (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)))
        {
            nanosleep(&idle_delay, NULL);
        }
        else if(n < 0 && errno != EINTR)
        {
            perror("read fifo");
            break;
        }
    }

    fclose(logfile);
    close(fd);
    exit(0);
}
