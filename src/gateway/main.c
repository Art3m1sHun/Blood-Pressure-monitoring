#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <stdlib.h>
#include <pthread.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <time.h>
#include <signal.h>
#include <sys/wait.h>
#include <limits.h>
#include <math.h>
#include <errno.h>

#include "bpmon/bp_worker.h"
#include "bpmon/config.h"
#include "bpmon/connection.h"
#include "bpmon/database.h"
#include "bpmon/log.h"
#include "bpmon/sensor_list.h"
#include "bpmon/signal_filter.h"
#include "bpmon/util.h"
#include "bpmon/window_buffer.h"


pthread_mutex_t log_mutex = PTHREAD_MUTEX_INITIALIZER;

sensor_list_t *global_list;
sensor_list_t shared_list;
sensor_list_t filtered_list;

struct timespec start_time;
struct timespec log_start_time;

volatile sig_atomic_t running = 1;
volatile sig_atomic_t logger_running = 1;
static volatile sig_atomic_t data_finished = 0;
static pthread_mutex_t shutdown_mutex = PTHREAD_MUTEX_INITIALIZER;

int global_server_fd = -1;
int acquisition_started = 0;

static void wake_workers(void)
{
    pthread_mutex_lock(&shared_list.mutex);
    pthread_cond_broadcast(&shared_list.cond);
    pthread_mutex_unlock(&shared_list.mutex);

    pthread_mutex_lock(&filtered_list.mutex);
    pthread_cond_broadcast(&filtered_list.cond);
    pthread_mutex_unlock(&filtered_list.mutex);
}

static void request_shutdown(void)
{
    int server_fd;

    pthread_mutex_lock(&shutdown_mutex);

    if(!running)
    {
        pthread_mutex_unlock(&shutdown_mutex);
        return;
    }

    running = 0;
    server_fd = global_server_fd;
    global_server_fd = -1;

    if(server_fd >= 0)
    {
        shutdown(server_fd, SHUT_RDWR);
        close(server_fd);
    }

    wake_workers();

    pthread_mutex_unlock(&shutdown_mutex);
}

static void *shutdown_signal_thread(void *args)
{
    sigset_t *set = (sigset_t*)args;
    int sig;

    if(sigwait(set, &sig) == 0)
    {
        (void)sig;
        request_shutdown();
    }

    return NULL;
}

/*
 * Signal conditioning.
 *
 * Previously these were first-order EMAs (y = 0.95y + 0.05x).  An EMA is a
 * low-pass with unity gain at DC, so it preserved the electrode half-cell
 * offset -- hundreds of millivolts of baseline the ADC sees -- while rolling
 * off the QRS complex the model actually keys on.  They are now proper
 * 4th-order Butterworth band-passes on the same corners the model applies
 * internally (ECG 0.5-40 Hz, PPG 0.5-8 Hz), so the stored and plotted traces
 * match what the model consumes.
 */
static filter_chain_t ecg_filter;
static filter_chain_t ppg_filter;

/* Rolling 10 s of RAW samples feeding the model.  Raw, not filtered: the
 * Python front-end applies the exact zero-phase band-pass it was trained
 * with, and conditioning here as well would filter twice. */
static window_buffer_t bp_window;

/* Single-slot hand-off from the data thread to the inference thread.  If the
 * model is still busy when the next window is ready the pending one is
 * overwritten -- a stale estimate is worth less than a fresh one, and
 * queueing would let latency grow without bound. */
typedef struct
{
    pthread_mutex_t mutex;
    pthread_cond_t  cond;

    double ecg[BP_WINDOW_SAMPLES];
    double ppg[BP_WINDOW_SAMPLES];

    int ready;
    int finished;
    unsigned long dropped;

} bp_mailbox_t;

static bp_mailbox_t bp_mailbox;

/*
 * Estimates travel back to the storage thread rather than being written by
 * the inference thread directly.
 *
 * A second sqlite3 connection looks harmless in WAL mode, but the storage
 * thread keeps a batch transaction open almost permanently at 125 Hz, so the
 * second connection could not even complete its CREATE TABLE -- and unlike a
 * plain INSERT, those statements do not wait on the busy handler.  One
 * connection, one writer, no contention.
 */
typedef struct
{
    pthread_mutex_t mutex;
    pthread_cond_t  cond;

    /* One assessed window: always a quality verdict, and an estimate only
     * when the window was accepted (a rejected one never reached the model). */
    int      accepted;
    bp_sqi_t sqi;
    double   sbp;
    double   dbp;
    char     status[BP_STATUS_LEN];
    char     reason[BP_REASON_LEN];
    int      pending;

    /* Set when the inference thread will publish nothing more.  The storage
     * thread waits for it before its final drain: otherwise it could export
     * the session and delete the database while an estimate is still being
     * computed, and that estimate would be printed but stored nowhere. */
    int    finished;

} bp_result_t;

static bp_result_t bp_result = {
    PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER,
    0, {0.0, 0.0, 0.0}, 0.0, 0.0, {0}, {0}, 0, 0
};

static void bp_result_set_finished(void)
{
    pthread_mutex_lock(&bp_result.mutex);
    bp_result.finished = 1;
    pthread_cond_broadcast(&bp_result.cond);
    pthread_mutex_unlock(&bp_result.mutex);
}

/* Blocks until the inference thread is done, or the deadline passes.  Bounded
 * so a model wedged inside onnxruntime cannot stop the gateway shutting down. */
static void bp_result_wait_finished(int timeout_seconds)
{
    struct timespec deadline;

    clock_gettime(CLOCK_REALTIME, &deadline);
    deadline.tv_sec += timeout_seconds;

    pthread_mutex_lock(&bp_result.mutex);

    while(!bp_result.finished)
    {
        if(pthread_cond_timedwait(&bp_result.cond, &bp_result.mutex,
                                  &deadline) == ETIMEDOUT)
        {
            break;
        }
    }

    pthread_mutex_unlock(&bp_result.mutex);
}

/* `status` is the estimate's status when accepted, the reason when not. */
static void bp_result_publish(int accepted, const bp_sqi_t *sqi,
                              double sbp, double dbp, const char *status)
{
    pthread_mutex_lock(&bp_result.mutex);

    bp_result.accepted = accepted;
    bp_result.sqi      = *sqi;
    bp_result.sbp      = sbp;
    bp_result.dbp      = dbp;
    /* An accepted status is one short word ("calibrated"); bounded
     * explicitly because the caller's buffer is sized for a reason. */
    snprintf(bp_result.status, sizeof(bp_result.status), "%.*s",
             (int)sizeof(bp_result.status) - 1, accepted ? status : "");
    snprintf(bp_result.reason, sizeof(bp_result.reason), "%s",
             accepted ? "" : status);
    bp_result.pending = 1;

    pthread_mutex_unlock(&bp_result.mutex);
}

/* Called by the storage thread, which owns the database handle. */
static void bp_result_drain(sqlite3 *db)
{
    int      accepted = 0;
    bp_sqi_t sqi;
    double   sbp = 0.0, dbp = 0.0;
    char     status[BP_STATUS_LEN];
    char     reason[BP_REASON_LEN];

    pthread_mutex_lock(&bp_result.mutex);

    int pending = bp_result.pending;

    if(pending)
    {
        accepted = bp_result.accepted;
        sqi      = bp_result.sqi;
        sbp      = bp_result.sbp;
        dbp      = bp_result.dbp;
        memcpy(status, bp_result.status, sizeof(status));
        memcpy(reason, bp_result.reason, sizeof(reason));
        bp_result.pending = 0;
    }

    pthread_mutex_unlock(&bp_result.mutex);

    if(pending)
    {
        db_insert_quality(db, sqi.sqi, sqi.sqi_ecg, sqi.sqi_ppg, accepted, reason);

        if(accepted)
        {
            db_insert_bp(db, sbp, dbp, status, sqi.sqi);
        }

        /* Commit immediately.  The sample batch may not close for another
         * second, and an estimate -- or the news that there is none -- is
         * the row an operator (or the plotter) goes looking for the moment
         * it appears on screen. */
        db_flush(db);
    }
}

static void logger_sigterm(int sig)
{
    (void)sig;
    logger_running = 0;
}

static void log_sample_parse_error(const char *line)
{
    if(line[0] != '\0')
    {
        write_log_format("Invalid sensor sample: %s", line);
    }
}

static void process_sample_line(sensor_list_t *list, const char *line)
{
    double ecg;
    double ppg;
    char extra;

    /* Discontinuity marker from the sensor: it could not read a sample, so
     * the stream has a hole in it.  Queued as a NaN sentinel so it keeps its
     * place in the sequence -- the processing thread needs to know exactly
     * where the gap fell, not merely that one happened. */
    if(strcmp(line, "GAP") == 0)
    {
        sensor_list_insert(list, NAN, NAN);
        return;
    }

    if(sscanf(line, " %lf %lf %c", &ecg, &ppg, &extra) == 2)
    {
        sensor_list_insert(list, ecg, ppg);
    }
    else
    {
        log_sample_parse_error(line);
    }
}

static void *sensor_client(void *args)
{
    sensor_client_arg_t *client =
        (sensor_client_arg_t*) args;

    int client_fd =
        client->client_fd;

    sensor_list_t *list =
        client->list;

    free(client);

    char buffer[128];
    char line[256];
    size_t line_len = 0;

    while(running)
    {
        ssize_t n = recv(client_fd,
                         buffer,
                         sizeof(buffer),
                         0);

        if(n <= 0)
        {
            char disconnect_msg[64];

            if(line_len > 0)
            {
                line[line_len] = '\0';
                process_sample_line(list, line);
            }

            snprintf(disconnect_msg,
                     sizeof(disconnect_msg),
                     "Sensor disconnected (fd: %d)",
                     client_fd);

            write_log(disconnect_msg);
            break;
        }

        for(ssize_t i = 0; i < n; i++)
        {
            if(buffer[i] == '\r')
            {
                continue;
            }

            if(buffer[i] == '\n')
            {
                line[line_len] = '\0';
                process_sample_line(list, line);
                line_len = 0;
                continue;
            }

            if(line_len + 1 >= sizeof(line))
            {
                write_log("Sensor sample too long, dropped");
                line_len = 0;
                continue;
            }

            line[line_len++] = buffer[i];
        }
    }

    close(client_fd);

    return NULL;
}

void* connection(void *args)
{
    connection_arg_t *conn = (connection_arg_t*) args;

    int server_fd = conn->server_fd;

    sensor_list_t *list = conn->shared_list;

    while(running)
    {
        struct sockaddr_in client_addr;

        socklen_t client_len =
            sizeof(client_addr);

        int client_fd =
            accept(server_fd,
                   (struct sockaddr*)&client_addr,
                   &client_len);

        if(client_fd < 0)
        {
            if(!running)
            {
                break;
            }

            /* Transient: a client that resets between the SYN and the accept,
             * a signal, or a momentary fd/memory shortage.  Treating these as
             * fatal used to retire the acceptor for good -- the gateway kept
             * running but would never take another sensor. */
            if(errno == ECONNABORTED || errno == EINTR ||
               errno == EMFILE || errno == ENFILE ||
               errno == ENOBUFS || errno == ENOMEM)
            {
                write_log_format("accept: %s (retrying)", strerror(errno));
                continue;
            }

            perror("accept");
            break;
        }

        write_log("New sensor connected");

        sensor_client_arg_t *client_arg = malloc(sizeof(sensor_client_arg_t));
        if(client_arg == NULL)
        {
            perror("malloc");
            close(client_fd);
            continue;
        }

        client_arg->client_fd = client_fd;
        client_arg->list = list;

        pthread_t sensor_thread;
        int ret = pthread_create(&sensor_thread,
                                 NULL,
                                 sensor_client,
                                 client_arg);

        if(ret != 0)
        {
            write_log_format("pthread_create(sensor) error: %d", ret);
            close(client_fd);
            free(client_arg);
            continue;
        }

        pthread_detach(sensor_thread);
    }

    return NULL;
}

/* Hands a full window to the inference thread, replacing any window that has
 * not been picked up yet. */
static void bp_mailbox_publish(void)
{
    pthread_mutex_lock(&bp_mailbox.mutex);

    if(bp_mailbox.ready)
    {
        bp_mailbox.dropped++;
    }

    if(window_buffer_copy(&bp_window, bp_mailbox.ecg, bp_mailbox.ppg) == 0)
    {
        bp_mailbox.ready = 1;
        pthread_cond_signal(&bp_mailbox.cond);
    }

    pthread_mutex_unlock(&bp_mailbox.mutex);
}

static void bp_mailbox_finish(void)
{
    pthread_mutex_lock(&bp_mailbox.mutex);
    bp_mailbox.finished = 1;
    pthread_cond_broadcast(&bp_mailbox.cond);
    pthread_mutex_unlock(&bp_mailbox.mutex);
}

static void *data(void *args)
{
    sensor_list_t *raw      = ((sensor_list_t**)args)[0];
    sensor_list_t *filtered = ((sensor_list_t**)args)[1];

    double ecg, ppg;
    char timestamp[32];

    unsigned long seen           = 0;
    unsigned long since_last_run = 0;

    while(1)
    {
        pthread_mutex_lock(&raw->mutex);
        while(raw->head == NULL && running)
        {
            pthread_cond_wait(&raw->cond, &raw->mutex);
        }

        if(raw->head == NULL && !running)
        {
            pthread_mutex_unlock(&raw->mutex);
            break;
        }

        pthread_mutex_unlock(&raw->mutex);

        if(!sensor_list_pop(raw, &ecg, &ppg, timestamp))
        {
            continue;
        }

        /* Gap sentinel: the sample stream is no longer contiguous, so the
         * window in progress no longer spans the 10 s the model is told it
         * does.  Throw it away and start over rather than hand the model a
         * distorted timeline it cannot detect. */
        if(isnan(ecg) || isnan(ppg))
        {
            window_buffer_reset(&bp_window);
            filter_chain_reset(&ecg_filter);
            filter_chain_reset(&ppg_filter);

            seen           = 0;
            since_last_run = 0;

            write_log("Sample gap: inference window discarded");
            continue;
        }

        /* Raw sample feeds the model... */
        window_buffer_push(&bp_window, ecg, ppg);

        /* ...conditioned sample feeds storage and the plotter. */
        double ecg_f = filter_chain_process(&ecg_filter, ecg);
        double ppg_f = filter_chain_process(&ppg_filter, ppg);

        seen++;

        /* Drop the high-pass settling transient rather than storing a large
         * decaying baseline that looks like a real signal. */
        if(seen > BP_FILTER_WARMUP_SAMPLES)
        {
            sensor_list_insert_with_timestamp(filtered, ecg_f, ppg_f, timestamp);
        }

        since_last_run++;

        if(window_buffer_is_full(&bp_window) && since_last_run >= BP_INFER_STRIDE)
        {
            since_last_run = 0;
            bp_mailbox_publish();
        }
    }

    bp_mailbox_finish();

    pthread_mutex_lock(&filtered->mutex);
    data_finished = 1;
    pthread_cond_broadcast(&filtered->cond);
    pthread_mutex_unlock(&filtered->mutex);

    return NULL;
}

/*
 * Inference thread: pulls a window off the mailbox, asks the ONNX model for
 * SBP/DBP, and reports it.  Kept off the acquisition path because a single
 * inference takes tens of milliseconds -- several samples' worth at 125 Hz.
 */
static void *bp_estimator(void *args)
{
    (void)args;

    bp_worker_t worker;
    char status[BP_REASON_LEN];
    bp_sqi_t sqi;

    if(bp_worker_start(&worker, NULL, NULL) != 0)
    {
        write_log("BP model worker failed to start; estimation disabled");
        bp_result_set_finished();
        return NULL;
    }

    write_log("BP model worker started");

    double ecg[BP_WINDOW_SAMPLES];
    double ppg[BP_WINDOW_SAMPLES];

    while(1)
    {
        pthread_mutex_lock(&bp_mailbox.mutex);

        while(!bp_mailbox.ready && !bp_mailbox.finished)
        {
            pthread_cond_wait(&bp_mailbox.cond, &bp_mailbox.mutex);
        }

        if(!bp_mailbox.ready && bp_mailbox.finished)
        {
            pthread_mutex_unlock(&bp_mailbox.mutex);
            break;
        }

        memcpy(ecg, bp_mailbox.ecg, sizeof(ecg));
        memcpy(ppg, bp_mailbox.ppg, sizeof(ppg));
        bp_mailbox.ready = 0;

        pthread_mutex_unlock(&bp_mailbox.mutex);

        double sbp = 0.0;
        double dbp = 0.0;

        int rc = bp_worker_predict(&worker, ecg, ppg, BP_WINDOW_SAMPLES,
                                   &sbp, &dbp, &sqi, status, sizeof(status));

        if(rc == 0)
        {
            printf("SBP: %.1f mmHg   DBP: %.1f mmHg   (%s, SQI %.2f)\n",
                   sbp, dbp, status, sqi.sqi);
            fflush(stdout);

            write_log_format("BP estimate SBP=%.1f DBP=%.1f (%s, SQI %.2f)",
                             sbp, dbp, status, sqi.sqi);

            bp_result_publish(1, &sqi, sbp, dbp, status);
        }
        else if(rc == 1)
        {
            /* The quality index rejected the window before the model ran.
             * Say so on every window: silence here would leave the previous
             * reading on screen looking current. */
            printf("REJECTED (SQI %.2f): %s -- no estimate for this window\n",
                   sqi.sqi, status);
            fflush(stdout);

            write_log_format("BP window rejected (SQI %.2f): %s", sqi.sqi, status);

            bp_result_publish(0, &sqi, 0.0, 0.0, status);
        }
        else
        {
            write_log_format("BP estimate failed: %s", status);

            if(!worker.alive)
            {
                write_log("BP model worker died; estimation disabled");
                break;
            }
        }
    }

    pthread_mutex_lock(&bp_mailbox.mutex);
    unsigned long dropped = bp_mailbox.dropped;
    pthread_mutex_unlock(&bp_mailbox.mutex);

    if(dropped > 0)
    {
        write_log_format("BP windows dropped while model was busy: %lu", dropped);
    }

    bp_worker_stop(&worker);
    bp_result_set_finished();

    return NULL;
}

static void *storage(void *args)
{
    sensor_list_t *list =
        (sensor_list_t*) args;

    int retry = 0;
    double ecg;
    double ppg;
    char timestamp[32];

    sqlite3 *db = NULL;

    while(retry < 3)
    {
        db = db_connect();

        if(db != NULL)
        {
            write_log("Database connected");
            break;
        }

        retry++;
        write_log("DB connect failed, retrying");
        sleep(3);
    }

    if(db == NULL)
    {
        write_log("Database unavailable, shutting down");
        request_shutdown();
        return NULL;
    }

    while(1)
    {
        pthread_mutex_lock(&list->mutex);

        while(list->head == NULL && running)
        {
            pthread_cond_wait(&list->cond, &list->mutex);
        }

        while(list->head == NULL && !running && !data_finished)
        {
            pthread_cond_wait(&list->cond, &list->mutex);
        }

        if(list->head == NULL && !running && data_finished)
        {
            pthread_mutex_unlock(&list->mutex);
            break;
        }

        pthread_mutex_unlock(&list->mutex);

        if(sensor_list_pop(list, &ecg, &ppg, timestamp))
        {
            db_insert(db, timestamp, ecg, ppg);
        }

        /* The inference thread leaves estimates here; this thread owns the
         * connection, so it does the writing. */
        bp_result_drain(db);
    }

    /* Wait for the inference thread to stop before the final drain, then
     * take whatever it left.  Without the wait, an estimate still in flight
     * here would be printed and logged but written to a database that is
     * about to be exported and deleted. */
    bp_result_wait_finished(5);
    bp_result_drain(db);
    db_flush(db);

    if(db_export_session(db) == 0)
    {
        write_log("Session exported");
    }

    sqlite3_close(db);
    db_remove_current_session_files();
    write_log("Database reset complete");

    return NULL;
}


int main(int argc, char *argv[])
{
    if(mkfifo(FIFO_NAME, 0666) < 0)
    {
        if(errno != EEXIST)
        {
            perror("mkfifo");
            exit(1);
        }
    }

    pthread_t connect_thread;
    pthread_t data_thread;
    pthread_t storage_thread;
    pthread_t bp_thread;
    pthread_t signal_thread;
    sigset_t shutdown_signals;

    global_list = &shared_list;

    sensor_list_init(&shared_list);
    sensor_list_init(&filtered_list);

    if(filter_chain_init_bandpass(&ecg_filter, BP_FS_HZ,
                                  ECG_BAND_LO_HZ, ECG_BAND_HI_HZ) != 0 ||
       filter_chain_init_bandpass(&ppg_filter, BP_FS_HZ,
                                  PPG_BAND_LO_HZ, PPG_BAND_HI_HZ) != 0)
    {
        fprintf(stderr, "Invalid filter configuration\n");
        return 1;
    }

    if(window_buffer_init(&bp_window, BP_WINDOW_SAMPLES) != 0)
    {
        perror("window_buffer_init");
        return 1;
    }

    pthread_mutex_init(&bp_mailbox.mutex, NULL);
    pthread_cond_init(&bp_mailbox.cond, NULL);

    clock_gettime(CLOCK_MONOTONIC, &start_time);
    clock_gettime(CLOCK_MONOTONIC, &log_start_time);

    int ret;
    int port;

    if(argc != 2)
    {
        fprintf(stderr, "Usage: %s <port>\n", argv[0]);
        return 1;
    }

    if(parse_port(argv[1], &port) < 0)
    {
        fprintf(stderr, "Invalid port: %s\n", argv[1]);
        return 1;
    }

    signal(SIGPIPE, SIG_IGN);

    sigemptyset(&shutdown_signals);
    sigaddset(&shutdown_signals, SIGINT);
    sigaddset(&shutdown_signals, SIGTERM);

    if(pthread_sigmask(SIG_BLOCK, &shutdown_signals, NULL) != 0)
    {
        perror("pthread_sigmask");
        return 1;
    }

    int server_fd =
        socket(AF_INET, SOCK_STREAM, 0);

    if(server_fd < 0)
    {
        perror("socket");
        return 1;
    }

    int opt = 1;

    if(setsockopt(server_fd,
                  SOL_SOCKET,
                  SO_REUSEADDR,
                  &opt,
                  sizeof(opt)) < 0)
    {
        perror("setsockopt");
        close(server_fd);
        return 1;
    }

    global_server_fd = server_fd;

    struct sockaddr_in server_addr;

    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family      = AF_INET;
    server_addr.sin_addr.s_addr = INADDR_ANY;
    server_addr.sin_port        = htons(port);

    if(bind(server_fd,
            (struct sockaddr*)&server_addr,
            sizeof(server_addr)) < 0)
    {
        perror("bind");
        close(server_fd);
        return 1;
    }

    if(listen(server_fd, 5) < 0)
    {
        perror("listen");
        close(server_fd);
        return 1;
    }

    printf("Gateway listening on port %d\n", port);
    fflush(stdout);

    pid_t pid_log = fork();

    if(pid_log < 0)
    {
        perror("fork");
        close(server_fd);
        unlink(FIFO_NAME);
        return 1;
    }

    if(pid_log == 0)
    {
        pthread_sigmask(SIG_UNBLOCK, &shutdown_signals, NULL);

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

    sleep(1);

    connection_arg_t conn_arg;
    conn_arg.server_fd   = server_fd;
    conn_arg.shared_list = &shared_list;

    sensor_list_t *data_args[2] = { &shared_list, &filtered_list };
    int exit_status     = 0;
    int signal_started  = 0;
    int connect_started = 0;
    int data_started    = 0;
    int storage_started = 0;
    int bp_started      = 0;

    ret = pthread_create(&signal_thread, NULL,
                         shutdown_signal_thread, &shutdown_signals);
    if(ret != 0)
    {
        write_log_format("pthread_create(signal) error: %d", ret);
        exit_status = 1;
        request_shutdown();
        goto parent_shutdown;
    }
    signal_started = 1;

    ret = pthread_create(&connect_thread, NULL, connection, &conn_arg);
    if(ret != 0)
    {
        write_log_format("pthread_create(connect) error: %d", ret);
        exit_status = 1;
        request_shutdown();
        goto parent_shutdown;
    }
    connect_started = 1;

    ret = pthread_create(&data_thread, NULL, data, data_args);
    if(ret != 0)
    {
        write_log_format("pthread_create(data) error: %d", ret);
        exit_status = 1;
        request_shutdown();
        goto parent_shutdown;
    }
    data_started = 1;

    ret = pthread_create(&storage_thread, NULL, storage, &filtered_list);
    if(ret != 0)
    {
        write_log_format("pthread_create(storage) error: %d", ret);
        exit_status = 1;
        request_shutdown();
        goto parent_shutdown;
    }
    storage_started = 1;

    ret = pthread_create(&bp_thread, NULL, bp_estimator, NULL);
    if(ret != 0)
    {
        /* Non-fatal: acquisition and storage are still useful without the
         * model, so log it and keep the gateway running.  Release the storage
         * thread, which would otherwise wait out its shutdown timeout for an
         * inference thread that never existed. */
        write_log_format("pthread_create(bp) error: %d", ret);
        bp_result_set_finished();
    }
    else
    {
        bp_started = 1;
    }

parent_shutdown:
    if(connect_started)  pthread_join(connect_thread,  NULL);
    if(data_started)     pthread_join(data_thread,     NULL);
    if(bp_started)       pthread_join(bp_thread,       NULL);
    if(storage_started)  pthread_join(storage_thread,  NULL);
    if(signal_started)
    {
        pthread_cancel(signal_thread);
        pthread_join(signal_thread, NULL);
    }

    write_log("Gateway shutting down");

    struct timespec flush_delay = { .tv_sec = 0, .tv_nsec = 200000000L };
    nanosleep(&flush_delay, NULL);

    kill(pid_log, SIGTERM);
    waitpid(pid_log, NULL, 0);

    unlink(FIFO_NAME);

    if(global_server_fd >= 0)
    {
        close(global_server_fd);
        global_server_fd = -1;
    }

    window_buffer_free(&bp_window);
    pthread_cond_destroy(&bp_mailbox.cond);
    pthread_mutex_destroy(&bp_mailbox.mutex);

    return exit_status;
}
