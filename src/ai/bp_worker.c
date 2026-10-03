#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <time.h>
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
 * -1 on EOF/error, or -2 if the line did not fit.
 *
 * Deliberately reads one byte at a time: the response is a single short line
 * and over-reading would swallow the next one.  An over-long line is drained
 * to its terminator before returning -- truncating and leaving the tail in
 * the pipe would desynchronise every later exchange, so each window would be
 * answered with the previous one's remainder.  Model error strings carry
 * Python exception text and can genuinely exceed the buffer. */
static ssize_t read_line(int fd, char *buf, size_t len)
{
    size_t used = 0;
    int overflow = 0;

    for(;;)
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
            if(overflow)
            {
                return -2;
            }

            buf[used] = '\0';
            return (ssize_t)used;
        }

        if(used + 1 < len)
        {
            buf[used++] = c;
        }
        else
        {
            overflow = 1;
        }
    }

    return -1;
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

    /* Close-on-exec pipe purely to report exec failure.  Without it fork()
     * succeeding is mistaken for the worker running, the gateway logs a
     * healthy start, and a missing interpreter only surfaces ten seconds
     * later as an unexplained "Broken pipe". */
    int exec_err[2];

    if(pipe(exec_err) < 0)
    {
        close(to_child[0]);
        close(to_child[1]);
        close(from_child[0]);
        close(from_child[1]);
        return -1;
    }

    fcntl(exec_err[1], F_SETFD, FD_CLOEXEC);

    pid_t pid = fork();

    if(pid < 0)
    {
        close(to_child[0]);
        close(to_child[1]);
        close(from_child[0]);
        close(from_child[1]);
        close(exec_err[0]);
        close(exec_err[1]);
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
        close(exec_err[0]);

        /* The gateway blocks SIGINT and SIGTERM process-wide so a dedicated
         * thread can sigwait() on them, and both fork() and execlp() preserve
         * the mask.  Left as-is the service would run with SIGTERM blocked,
         * which silently turns bp_worker_stop's kill() into a no-op and lets
         * waitpid() hang forever.  Restore the default mask first. */
        sigset_t empty;
        sigemptyset(&empty);
        sigprocmask(SIG_SETMASK, &empty, NULL);

        /* Ctrl-C reaches the whole process group; let the gateway drive
         * shutdown through stdin EOF rather than the service dying first. */
        signal(SIGINT, SIG_IGN);

        execlp(python, python, script, (char*)NULL);

        /* execlp only returns on failure. */
        int err = errno;
        ssize_t ignored = write(exec_err[1], &err, sizeof(err));
        (void)ignored;

        _exit(127);
    }

    close(to_child[0]);
    close(from_child[1]);
    close(exec_err[1]);

    /* Reads EOF when exec succeeded (the write end was close-on-exec), or an
     * errno when it did not. */
    int child_errno = 0;
    ssize_t got = read(exec_err[0], &child_errno, sizeof(child_errno));
    close(exec_err[0]);

    if(got == (ssize_t)sizeof(child_errno))
    {
        fprintf(stderr, "bp_worker: cannot run '%s %s': %s\n",
                python, script, strerror(child_errno));

        close(to_child[1]);
        close(from_child[0]);
        waitpid(pid, NULL, 0);

        return -1;
    }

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
                      bp_sqi_t *sqi,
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

    ssize_t got = read_line(w->resp_fd, line, sizeof(line));

    if(got == -2)
    {
        /* Line drained, so the stream is still in sync; keep serving. */
        snprintf(status, status_len, "model reply too long to parse");
        return -1;
    }

    if(got < 0)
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

    if(strncmp(line, "REJ ", 4) == 0)
    {
        int reason_at = 0;

        if(sscanf(line + 4, "%lf %lf %lf %n",
                  &sqi->sqi, &sqi->sqi_ecg, &sqi->sqi_ppg, &reason_at) != 3 ||
           reason_at == 0)
        {
            snprintf(status, status_len, "unparsable model reply: %s", line);
            return -1;
        }

        snprintf(status, status_len, "%s", line + 4 + reason_at);
        return 1;
    }

    char parsed_status[BP_STATUS_LEN];

    /* All six fields are required: a reply without SQIs comes from an older
     * service, and silently treating it as fully trusted is exactly the
     * "confident number, no warning" failure. */
    if(sscanf(line, "%lf %lf %63s %lf %lf %lf", sbp, dbp, parsed_status,
              &sqi->sqi, &sqi->sqi_ecg, &sqi->sqi_ppg) != 6)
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

    /* Closing stdin above is the normal exit path, and SIGTERM covers a
     * service stuck before its read loop.  A service wedged inside an
     * onnxruntime call answers neither, so escalate rather than block the
     * gateway's shutdown forever. */
    for(int waited_ms = 0; waited_ms < 2000; waited_ms += 20)
    {
        if(waitpid(w->pid, NULL, WNOHANG) == w->pid)
        {
            w->pid   = 0;
            w->alive = 0;
            return;
        }

        struct timespec tick = { .tv_sec = 0, .tv_nsec = 20000000L };
        nanosleep(&tick, NULL);
    }

    kill(w->pid, SIGKILL);
    waitpid(w->pid, NULL, 0);

    w->pid   = 0;
    w->alive = 0;
}
