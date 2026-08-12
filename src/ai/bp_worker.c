#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#include "bpmon/bp_worker.h"
#include "bpmon/config.h"

static ssize_t write_all(int fd, const void *buf, size_t len)
{
    const char *cursor = (const char*)buf;
    size_t remaining = len;

    while(remaining > 0)
    {
        ssize_t n = write(fd, cursor, remaining);

        if(n > 0)
        {
            cursor    += n;
            remaining -= (size_t)n;
            continue;
        }

        if(n < 0 && errno == EINTR)
        {
            continue;
        }

        return -1;
    }

    return (ssize_t)len;
}

/* Reads one '\n'-terminated line.  Returns the length without the newline,
 * or -1 on EOF/error.  Deliberately reads one byte at a time: the response is
 * a single short line and over-reading would swallow the next one. */
static ssize_t read_line(int fd, char *buf, size_t len)
{
    size_t used = 0;

    while(used + 1 < len)
    {
        char c;
        ssize_t n = read(fd, &c, 1);

        if(n == 0)
        {
            break;
        }

        if(n < 0)
        {
            if(errno == EINTR)
            {
                continue;
            }
            return -1;
        }

        if(c == '\n')
        {
            buf[used] = '\0';
            return (ssize_t)used;
        }

        buf[used++] = c;
    }

    if(used == 0)
    {
        return -1;
    }

    buf[used] = '\0';
    return (ssize_t)used;
}

int bp_worker_start(bp_worker_t *w, const char *python, const char *script)
{
    int to_child[2];
    int from_child[2];

    if(w == NULL)
    {
        return -1;
    }

    memset(w, 0, sizeof(*w));
    w->req_fd  = -1;
    w->resp_fd = -1;

    if(python == NULL)
    {
        python = getenv(BP_PYTHON_ENV);
        if(python == NULL || python[0] == '\0')
        {
            python = BP_PYTHON_DEFAULT;
        }
    }

    if(script == NULL)
    {
        script = getenv(BP_SERVICE_ENV);
        if(script == NULL || script[0] == '\0')
        {
            script = BP_SERVICE_DEFAULT;
        }
    }

    if(pipe(to_child) < 0)
    {
        return -1;
    }

    if(pipe(from_child) < 0)
    {
        close(to_child[0]);
        close(to_child[1]);
        return -1;
    }

    pid_t pid = fork();

    if(pid < 0)
    {
        close(to_child[0]);
        close(to_child[1]);
        close(from_child[0]);
        close(from_child[1]);
        return -1;
    }

    if(pid == 0)
    {
        /* Child: wire the pipes to stdin/stdout and exec the service.
         * stderr is left attached so onnxruntime's own diagnostics still
         * reach the terminal without corrupting the response stream. */
        dup2(to_child[0], STDIN_FILENO);
        dup2(from_child[1], STDOUT_FILENO);

        close(to_child[0]);
        close(to_child[1]);
        close(from_child[0]);
        close(from_child[1]);

        signal(SIGINT, SIG_IGN);

        execlp(python, python, script, (char*)NULL);

        /* execlp only returns on failure. */
        fprintf(stderr, "bp_worker: cannot exec '%s %s': %s\n",
                python, script, strerror(errno));
        _exit(127);
    }

    close(to_child[0]);
    close(from_child[1]);

    w->pid     = pid;
    w->req_fd  = to_child[1];
    w->resp_fd = from_child[0];
    w->alive   = 1;

    return 0;
}

int bp_worker_predict(bp_worker_t *w,
                      const double *ecg,
                      const double *ppg,
                      size_t n,
                      double *sbp,
                      double *dbp,
                      char *status,
                      size_t status_len)
{
    if(w == NULL || !w->alive)
    {
        snprintf(status, status_len, "worker not running");
        return -1;
    }

    uint32_t count = (uint32_t)n;

    if(write_all(w->req_fd, &count, sizeof(count)) < 0 ||
       write_all(w->req_fd, ecg, n * sizeof(double)) < 0 ||
       write_all(w->req_fd, ppg, n * sizeof(double)) < 0)
    {
        w->alive = 0;
        snprintf(status, status_len, "write to model failed: %s", strerror(errno));
        return -1;
    }

    char line[256];

    if(read_line(w->resp_fd, line, sizeof(line)) < 0)
    {
        w->alive = 0;
        snprintf(status, status_len, "model closed the connection");
        return -1;
    }

    if(strncmp(line, "ERR ", 4) == 0)
    {
        snprintf(status, status_len, "%s", line + 4);
        return -1;
    }

    char parsed_status[BP_STATUS_LEN];

    if(sscanf(line, "%lf %lf %63s", sbp, dbp, parsed_status) != 3)
    {
        snprintf(status, status_len, "unparsable model reply: %s", line);
        return -1;
    }

    snprintf(status, status_len, "%s", parsed_status);

    return 0;
}

void bp_worker_stop(bp_worker_t *w)
{
    if(w == NULL || w->pid <= 0)
    {
        return;
    }

    /* Closing stdin makes the service's read loop hit EOF and exit cleanly. */
    if(w->req_fd >= 0)
    {
        close(w->req_fd);
        w->req_fd = -1;
    }

    if(w->resp_fd >= 0)
    {
        close(w->resp_fd);
        w->resp_fd = -1;
    }

    kill(w->pid, SIGTERM);
    waitpid(w->pid, NULL, 0);

    w->pid   = 0;
    w->alive = 0;
}
