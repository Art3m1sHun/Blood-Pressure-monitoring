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
#include <errno.h>

#include "bpmon/connection.h"
#include "bpmon/config.h"
#include "bpmon/log.h"
#include "bpmon/sensor_list.h"
#include "bpmon/signal_filter.h"
#include "bpmon/util.h"
#include "bpmon/window_buffer.h"

#include "gateway_internal.h"


sensor_list_t *global_list;
sensor_list_t shared_list;
sensor_list_t filtered_list;

struct timespec log_start_time;

volatile sig_atomic_t running = 1;
volatile sig_atomic_t logger_running = 1;

int global_server_fd = -1;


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

    store_stream = zp_stream_create(BP_FS_HZ,
                                    ECG_BAND_LO_HZ, ECG_BAND_HI_HZ,
                                    ECG_NOTCH_HZ,
                                    PPG_BAND_LO_HZ, PPG_BAND_HI_HZ,
                                    BP_STORE_PAD_SAMPLES, BP_STORE_HOP_SAMPLES);
    if(store_stream == NULL)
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
        run_child_logger(&shutdown_signals);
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
