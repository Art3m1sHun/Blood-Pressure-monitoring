#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <sys/socket.h>
#include <netinet/in.h>

#include "bpmon/bp_worker.h"
#include "bpmon/connection.h"
#include "bpmon/database.h"
#include "bpmon/ecg_quality.h"
#include "bpmon/log.h"
#include "bpmon/zero_phase.h"

#include "gateway_internal.h"

static pthread_mutex_t shutdown_mutex = PTHREAD_MUTEX_INITIALIZER;
static volatile sig_atomic_t data_finished = 0;

/*
 * Signal conditioning for storage and the plot.
 *
 * Previously these were first-order EMAs (y = 0.95y + 0.05x).  An EMA is a
 * low-pass with unity gain at DC, so it preserved the electrode half-cell
 * offset -- hundreds of millivolts of baseline the ADC sees -- while rolling
 * off the QRS complex the model actually keys on.  They are now 4th-order
 * Butterworth band-passes (ECG 0.67-30 Hz, PPG 0.7-10 Hz; see config.h), run
 * forward and backward in blocks so ECG and PPG keep the timing they were
 * sampled with (bpmon/zero_phase.h).  A one-way filter left PPG 60-80 ms
 * behind ECG.
 *
 * The model does not see these traces: it gets raw samples and filters them
 * itself (model_ai/preprocess.py), so the stored signals differ from its input.
 */
zp_stream_t *store_stream;

/* Receives samples once the zero-phase block they belong to is finished. */
static void store_emit(void *ctx, double ecg_f, double ppg_f, const char *timestamp)
{
    sensor_list_insert_with_timestamp((sensor_list_t *)ctx, ecg_f, ppg_f, timestamp);
}

/* See gateway_internal.h. */
window_buffer_t bp_window;

bp_mailbox_t bp_mailbox;

bp_result_t bp_result = {
    PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER,
    0.0, 0.0, {0}, 0, 0
};

void wake_workers(void)
{
    pthread_mutex_lock(&shared_list.mutex);
    pthread_cond_broadcast(&shared_list.cond);
    pthread_mutex_unlock(&shared_list.mutex);

    pthread_mutex_lock(&filtered_list.mutex);
    pthread_cond_broadcast(&filtered_list.cond);
    pthread_mutex_unlock(&filtered_list.mutex);
}

void request_shutdown(void)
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

void *shutdown_signal_thread(void *args)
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

void bp_result_set_finished(void)
{
    pthread_mutex_lock(&bp_result.mutex);
    bp_result.finished = 1;
    pthread_cond_broadcast(&bp_result.cond);
    pthread_mutex_unlock(&bp_result.mutex);
}

/* Blocks until the inference thread is done, or the deadline passes.  Bounded
 * so a model wedged inside onnxruntime cannot stop the gateway shutting down. */
void bp_result_wait_finished(int timeout_seconds)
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

void bp_result_publish(double sbp, double dbp, const char *status)
{
    pthread_mutex_lock(&bp_result.mutex);

    bp_result.sbp = sbp;
    bp_result.dbp = dbp;
    snprintf(bp_result.status, sizeof(bp_result.status), "%s", status);
    bp_result.pending = 1;

    pthread_mutex_unlock(&bp_result.mutex);
}

/* Called by the storage thread, which owns the database handle. */
void bp_result_drain(sqlite3 *db)
{
    double sbp, dbp;
    char status[BP_STATUS_LEN];

    pthread_mutex_lock(&bp_result.mutex);

    int pending = bp_result.pending;

    if(pending)
    {
        sbp = bp_result.sbp;
        dbp = bp_result.dbp;
        memcpy(status, bp_result.status, sizeof(status));
        bp_result.pending = 0;
    }

    pthread_mutex_unlock(&bp_result.mutex);

    if(pending)
    {
        db_insert_bp(db, sbp, dbp, status);

        /* Commit immediately.  The sample batch may not close for another two
         * seconds, and an estimate is the one row the display is waiting for. */
        db_flush(db);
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
    int has_sent = 0;

    while(running)
    {
        ssize_t n = recv(client_fd,
                         buffer,
                         sizeof(buffer),
                         0);

        if(n <= 0)
        {
            char disconnect_msg[64];

            /* Whatever is left in `line` never got its newline, so its last
             * number may be cut short and still parse.  Drop it. */
            snprintf(disconnect_msg,
                     sizeof(disconnect_msg),
                     "Sensor disconnected (fd: %d)",
                     client_fd);

            write_log(disconnect_msg);
            break;
        }

        /* Samples from this connection do not follow on from the previous
         * one's: the sensor may have been down for seconds.  Without this mark
         * a restarted sensor's samples were appended to the window in progress
         * as if no time had passed.  Not done at accept(), because something
         * that only probes the port must not cost a window. */
        if(!has_sent)
        {
            has_sent = 1;
            process_sample_line(list, "GAP");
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
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);

    pthread_mutex_lock(&bp_mailbox.mutex);

    if(bp_mailbox.ready)
    {
        bp_mailbox.dropped++;
    }

    if(window_buffer_copy(&bp_window, bp_mailbox.ecg, bp_mailbox.ppg) == 0)
    {
        bp_mailbox.t_end = (double)now.tv_sec + (double)now.tv_nsec / 1e9;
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

void *data(void *args)
{
    sensor_list_t *raw      = ((sensor_list_t**)args)[0];
    sensor_list_t *filtered = ((sensor_list_t**)args)[1];

    double ecg, ppg;
    char timestamp[32];

    unsigned long seen           = 0;
    unsigned long since_last_run = 0;

    ecg_quality_t ecg_q;
    ecg_quality_init(&ecg_q);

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
         * window in progress no longer spans the time the model is told it
         * does.  Throw it away and start over rather than hand the model a
         * distorted timeline it cannot detect. */
        if(isnan(ecg) || isnan(ppg))
        {
            /* The first connection also starts with one; nothing is lost then. */
            if(bp_window.count > 0)
            {
                write_log("Sample gap: inference window discarded");
            }

            window_buffer_reset(&bp_window);
            zp_stream_reset(store_stream);

            seen           = 0;
            since_last_run = 0;
            continue;
        }

        /* Say so when the ECG channel carries no ECG, instead of letting the
         * filtered trace in storage look fine.  Logs only on a change. */
        if(ecg_quality_push(&ecg_q, ecg))
        {
            write_log(ecg_quality_describe(ecg_quality_state(&ecg_q)));
        }

        /* Raw sample feeds the model... */
        window_buffer_push(&bp_window, ecg, ppg);

        /* ...conditioned sample feeds storage and the plotter. */
        zp_stream_push(store_stream, ecg, ppg, timestamp, store_emit, filtered);

        seen++;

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
void *bp_estimator(void *args)
{
    (void)args;

    bp_worker_t worker;
    char status[BP_STATUS_LEN];

    if(bp_worker_start(&worker, NULL, NULL) != 0)
    {
        write_log("BP model worker failed to start; estimation disabled");
        bp_result_set_finished();
        return NULL;
    }

    write_log("BP model worker started");

    double ecg[BP_WINDOW_SAMPLES];
    double ppg[BP_WINDOW_SAMPLES];
    double t_end;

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
        t_end = bp_mailbox.t_end;
        bp_mailbox.ready = 0;

        pthread_mutex_unlock(&bp_mailbox.mutex);

        bp_estimate_t est;

        if(bp_worker_predict(&worker, ecg, ppg, BP_WINDOW_SAMPLES, t_end,
                             &est, status, sizeof(status)) == 0)
        {
            /* The service appends "_lowq" when the model package itself warns
             * about the estimate (a cuff reading over 30 min old).  Say so
             * plainly: the number is still printed, but nobody should read it
             * as a measurement.  (Windows failing the signal-quality gate get
             * no number at all and arrive here as errors.) */
            const char *warn = strstr(status, "_lowq") != NULL
                             ? "   <-- MODEL WARNING, do not trust"
                             : "";

            /* The interval is printed with every estimate because it is wide:
             * about +/-20 mmHg SBP even right after the cuff reading. */
            printf("SBP: %.1f mmHg   DBP: %.1f mmHg   (%s)"
                   "   90%% range: SBP %.0f-%.0f, DBP %.0f-%.0f%s\n",
                   est.sbp, est.dbp, status,
                   est.sbp - est.sbp_pm, est.sbp + est.sbp_pm,
                   est.dbp - est.dbp_pm, est.dbp + est.dbp_pm, warn);
            fflush(stdout);

            write_log_format("BP estimate SBP=%.1f+/-%.1f DBP=%.1f+/-%.1f (%s)",
                             est.sbp, est.sbp_pm, est.dbp, est.dbp_pm, status);

            bp_result_publish(est.sbp, est.dbp, status);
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

void *storage(void *args)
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
