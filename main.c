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

#include "log.h"
#include "sensor_list.h"
#include "connection.h"
#include "database.h"

#include <errno.h>


pthread_mutex_t log_mutex = PTHREAD_MUTEX_INITIALIZER;

sensor_list_t *global_list;
sensor_list_t shared_list;
sensor_list_t filtered_list;    // data sau khi filter

struct timespec start_time;
struct timespec log_start_time;

volatile sig_atomic_t running = 1;
volatile sig_atomic_t logger_running = 1;
static volatile sig_atomic_t data_finished = 0;
static pthread_mutex_t shutdown_mutex = PTHREAD_MUTEX_INITIALIZER;

int global_server_fd = -1;
int acquisition_started = 0;

static int parse_port(const char *value, int *port)
{
    char *end = NULL;
    long parsed;

    errno = 0;
    parsed = strtol(value, &end, 10);

    if(errno != 0 || end == value || *end != '\0' ||
       parsed < 1 || parsed > 65535)
    {
        return -1;
    }

    *port = (int)parsed;
    return 0;
}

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

double filter_ecg(double x)
{
    static double y = 0;

    y = 0.95 * y + 0.05 * x;

    return y;
}

double filter_ppg(double x)
{
    static double y = 0;

    y = 0.90 * y + 0.10 * x;

    return y;
}

void logger_sigterm(int sig)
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

    if(sscanf(line, " %lf %lf %c", &ecg, &ppg, &extra) == 2)
    {
        sensor_list_insert(list, ecg, ppg);

        printf("ECG: %.2f PPG: %.2f\n", ecg, ppg);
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

            printf("%s\n", disconnect_msg);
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

    sensor_list_t *shared_list = conn->shared_list;

    while(running)
    {
        printf("Waiting for sensor...\n");

        struct sockaddr_in client_addr;

        socklen_t client_len =
            sizeof(client_addr);

        int client_fd =
            accept(server_fd,
                   (struct sockaddr*)&client_addr,
                   &client_len);

        if(client_fd < 0){
            if(running)
            {
                perror("accept");
            }
            break;
        }

        printf("New sensor connected!\n");

        write_log("New sensor connected");

        //--------------------------------
        // CREATE CLIENT THREAD
        //--------------------------------

        pthread_t sensor_thread;

        sensor_client_arg_t *client_arg = malloc(sizeof(sensor_client_arg_t));
        if(client_arg == NULL)
        {
            perror("malloc");
            close(client_fd);
            continue;
        }

        client_arg->client_fd = client_fd;

        client_arg->list = shared_list;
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

static void *data(void *args)
{
    sensor_list_t *raw    = ((sensor_list_t**)args)[0];
    sensor_list_t *filtered = ((sensor_list_t**)args)[1];

    double ecg, ppg;
    char timestamp[32];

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

        if(sensor_list_pop(raw, &ecg, &ppg, timestamp))
        {
            double ecg_f = filter_ecg(ecg);
            double ppg_f = filter_ppg(ppg);

            printf("Filtered → ECG: %.2f PPG: %.2f\n", ecg_f, ppg_f);

            sensor_list_insert_with_timestamp(filtered, ecg_f, ppg_f, timestamp);
        }
    }

    pthread_mutex_lock(&filtered->mutex);
    data_finished = 1;
    pthread_cond_broadcast(&filtered->cond);
    pthread_mutex_unlock(&filtered->mutex);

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

    //--------------------------------
    // CONNECT DATABASE
    //--------------------------------

    while(retry < 3)
    {
        db = db_connect();

        if(db != NULL)
        {
            printf("Database connected\n");

            write_log("Database connected");

            break;
        }

        retry++;

        printf("DB connect failed. Retry %d\n",
               retry);

        write_log("DB connect failed");

        sleep(3);
    }

    //--------------------------------
    // FAIL AFTER 3 ATTEMPTS
    //--------------------------------

    if(db == NULL)
    {
        printf("Gateway shutting down\n");

        write_log("Gateway shutting down");

        request_shutdown();
        return NULL;
    }

    //--------------------------------
    // STORAGE LOOP
    //--------------------------------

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
    }

    if(db_export_session(db) == 0)
    {
        write_log("Session database exported");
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
    pthread_t signal_thread;
    sigset_t shutdown_signals;

    global_list = &shared_list;

    sensor_list_init(&shared_list);
    sensor_list_init(&filtered_list);

    clock_gettime(CLOCK_MONOTONIC, &start_time);
    clock_gettime(CLOCK_MONOTONIC, &log_start_time);

    int ret;
    int port;

    /*thiet lap giao thuc tcp giao tiep*/

    if(argc != 2)
    {
        printf("Usage: %s <port>\n",
               argv[0]);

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

    //----------------------------------
    // CREATE SOCKET
    //----------------------------------

    int server_fd =
        socket(AF_INET,
               SOCK_STREAM,
               0);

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

    //----------------------------------
    // SERVER ADDRESS
    //----------------------------------

    struct sockaddr_in server_addr;

    memset(&server_addr, 0, sizeof(server_addr));

    server_addr.sin_family = AF_INET;

    server_addr.sin_addr.s_addr =
        INADDR_ANY;

    server_addr.sin_port =
        htons(port);

    //----------------------------------
    // BIND
    //----------------------------------

    if(bind(server_fd,
            (struct sockaddr*)&server_addr,
            sizeof(server_addr)) < 0)
    {
        perror("bind");
        close(server_fd);
        return 1;
    }

    //----------------------------------
    // LISTEN
    //----------------------------------

    if(listen(server_fd, 5) < 0)
    {
        perror("listen");
        close(server_fd);
        return 1;
    }

    printf("Server listening on port %d\n", port);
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

        FILE *logfile =
            fopen("gateway.log", "w");

        if(logfile == NULL)
        {
            perror("fopen");
            exit(1);
        }

        int fd =
            open(FIFO_NAME, O_RDONLY | O_NONBLOCK);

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
            ssize_t n =
                read(fd,
                     buffer,
                     sizeof(buffer)-1);

            if(n > 0)
            {
                buffer[n] = '\0';

                char *line =
                    strtok(buffer, "\n");

                while(line != NULL)
                {
                    if(strlen(line) > 0)
                    {
                        struct timespec now;

                        clock_gettime(CLOCK_MONOTONIC,
                                    &now);

                        time_t sec =
                            now.tv_sec - log_start_time.tv_sec;

                        long nsec =
                            now.tv_nsec - log_start_time.tv_nsec;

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
    conn_arg.server_fd = server_fd;
    conn_arg.shared_list = &shared_list;

    sensor_list_t *data_args[2] = { &shared_list, &filtered_list };
    int exit_status = 0;
    int signal_started = 0;
    int connect_started = 0;
    int data_started = 0;
    int storage_started = 0;

    ret = pthread_create(&signal_thread,
                         NULL,
                         shutdown_signal_thread,
                         &shutdown_signals);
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

parent_shutdown:
    if(connect_started)
    {
        pthread_join(connect_thread, NULL);
    }

    if(data_started)
    {
        pthread_join(data_thread, NULL);
    }

    if(storage_started)
    {
        pthread_join(storage_thread, NULL);
    }

    if(signal_started)
    {
        pthread_cancel(signal_thread);
        pthread_join(signal_thread, NULL);
    }

    printf("Graceful shutdown...\n");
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

    return exit_status;
}
