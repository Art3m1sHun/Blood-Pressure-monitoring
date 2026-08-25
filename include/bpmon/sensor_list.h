#ifndef SENSOR_LIST_H
#define SENSOR_LIST_H

#include <pthread.h>
#include <time.h>

extern struct timespec start_time;
extern int acquisition_started;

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
