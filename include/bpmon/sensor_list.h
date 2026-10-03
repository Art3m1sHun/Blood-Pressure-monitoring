#ifndef SENSOR_LIST_H
#define SENSOR_LIST_H

#include <pthread.h>
#include <time.h>

typedef struct sensor_node
{
    char timestamp[32];

    double ecg;
    double ppg;

    struct sensor_node *next;

} sensor_node_t;

typedef struct
{
    sensor_node_t *head;
    sensor_node_t *tail;

    /* Nodes freed by sensor_list_pop() land here instead of going back to the
     * allocator, and sensor_list_insert() draws from here before it ever
     * calls malloc().  At 125 Hz the list reaches a steady-state depth within
     * the first second and then recycles the same handful of nodes forever,
     * so after warmup this path never touches the heap. */
    sensor_node_t *free_head;

    pthread_mutex_t mutex;
    pthread_cond_t  cond;

    /* Monotonic reference point for the auto-generated timestamps
     * sensor_list_insert() synthesizes (see sensor_list.c). Set on the
     * first insert into this list, not at sensor_list_init() time, so the
     * relative timestamps start counting from the first real sample. */
    struct timespec start_time;
    int             acquisition_started;

} sensor_list_t;

void sensor_list_init(sensor_list_t *list);

void sensor_list_insert(sensor_list_t *list,
                        double ecg,
                        double ppg);

void sensor_list_insert_with_timestamp(sensor_list_t *list,
                                       double ecg,
                                       double ppg,
                                       const char *timestamp);

int sensor_list_pop(sensor_list_t *list,
                    double *ecg,
                    double *ppg,
                    char *timestamp);

#endif
