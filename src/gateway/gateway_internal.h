#ifndef GATEWAY_INTERNAL_H
#define GATEWAY_INTERNAL_H

/*
 * Declarations shared between the translation units that make up the
 * gateway executable (main.c, worker_threads.c, sample_protocol.c,
 * child_logger.c). Private to src/gateway/ -- not installed, not part of
 * the public bpmon/ API.
 */

#include <pthread.h>
#include <signal.h>
#include <time.h>

#include "bpmon/bp_worker.h"
#include "bpmon/config.h"
#include "bpmon/database.h"
#include "bpmon/sensor_list.h"
#include "bpmon/signal_filter.h"
#include "bpmon/zero_phase.h"
#include "bpmon/window_buffer.h"

/* -- Acquisition lists ------------------------------------------------------ */

extern sensor_list_t *global_list;
extern sensor_list_t shared_list;
extern sensor_list_t filtered_list;

/* -- Process-wide run state -------------------------------------------------- */

extern volatile sig_atomic_t running;
extern volatile sig_atomic_t logger_running;
extern int global_server_fd;

/* Reference clock for the log FIFO's elapsed-time column; set once in
 * main() before the logger process is forked. */
extern struct timespec log_start_time;

void wake_workers(void);
void request_shutdown(void);

/* -- Signal conditioning ------------------------------------------------------ */

extern zp_stream_t *store_stream;

/* Rolling BP_WINDOW_SAMPLES of RAW samples feeding the model.  Raw, not
 * filtered: the Python front-end applies the exact zero-phase band-pass it was
 * trained with, and conditioning here as well would filter twice. */
extern window_buffer_t bp_window;

/* -- Mailbox: data thread -> inference thread -------------------------------- */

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

    /* When the last sample arrived (CLOCK_MONOTONIC, s).  The model is told how
     * long ago the cuff was read, and a window can wait here while the model is
     * loading, so the time it is picked up is not the time it was measured. */
    double t_end;

    int ready;
    int finished;
    unsigned long dropped;

} bp_mailbox_t;

extern bp_mailbox_t bp_mailbox;

/* -- Result hand-off: inference thread -> storage thread --------------------- */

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

    double sbp;
    double dbp;
    char   status[BP_STATUS_LEN];
    int    pending;

    /* Set when the inference thread will publish nothing more.  The storage
     * thread waits for it before its final drain: otherwise it could export
     * the session and delete the database while an estimate is still being
     * computed, and that estimate would be printed but stored nowhere. */
    int    finished;

} bp_result_t;

extern bp_result_t bp_result;

void bp_result_set_finished(void);
void bp_result_wait_finished(int timeout_seconds);
void bp_result_publish(double sbp, double dbp, const char *status);
void bp_result_drain(sqlite3 *db);

/* -- Sample-line protocol (sample_protocol.c) -------------------------------- */

void process_sample_line(sensor_list_t *list, const char *line);

/* -- Thread bodies (worker_threads.c) ----------------------------------------- */

void *shutdown_signal_thread(void *args);
void *data(void *args);
void *bp_estimator(void *args);
void *storage(void *args);

/* -- Forked child logger process (child_logger.c) ----------------------------- */

/* Runs the log-FIFO-draining child process body. Never returns: every path
 * through it ends in exit(). shutdown_signals is the set main() blocks for
 * its own shutdown thread, unblocked here so the child can still receive
 * SIGTERM. */
void run_child_logger(const sigset_t *shutdown_signals);

#endif
