#define _POSIX_C_SOURCE 200809L
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

#include "bpmon/sensor_list.h"

void sensor_list_init(sensor_list_t *list)
{
    list->head = NULL;
    list->tail = NULL;
    list->free_head = NULL;

    list->acquisition_started = 0;

    pthread_mutex_init(&list->mutex, NULL);

    pthread_cond_init(&list->cond, NULL);
}

/* Caller holds list->mutex. Pops a node off the free-list if one is sitting
 * there from a previous sensor_list_pop(), otherwise falls back to malloc --
 * the only place this ever allocates once the free-list has warmed up. */
static sensor_node_t *sensor_list_take_node(sensor_list_t *list)
{
    sensor_node_t *node = list->free_head;

    if(node != NULL)
    {
        list->free_head = node->next;
        return node;
    }

    return malloc(sizeof(sensor_node_t));
}

static void sensor_list_insert_node(sensor_list_t *list,
                                    double ecg,
                                    double ppg,
                                    const char *timestamp)
{
    pthread_mutex_lock(&list->mutex);

    sensor_node_t *node =
        sensor_list_take_node(list);

    if(node == NULL)
    {
        pthread_mutex_unlock(&list->mutex);
        return;
    }

    node->ecg = ecg;
    node->ppg = ppg;

    if(timestamp != NULL)
    {
        snprintf(node->timestamp,
                 sizeof(node->timestamp),
                 "%s",
                 timestamp);
    }
    else
    {
        if(!list->acquisition_started)
        {
            clock_gettime(CLOCK_MONOTONIC, &list->start_time);

            list->acquisition_started = 1;
        }

        struct timespec now;

        clock_gettime(CLOCK_MONOTONIC,
                    &now);

        long sec =
            now.tv_sec - list->start_time.tv_sec;

        long nsec =
            now.tv_nsec - list->start_time.tv_nsec;

        if(nsec < 0)
        {
            sec--;
            nsec += 1000000000L;
        }

        snprintf(node->timestamp,
                sizeof(node->timestamp),
                "%ld.%09ld",
                sec,
                nsec);
    }

    node->next = NULL;

    if(list->tail == NULL)
    {
        list->head = node;
        list->tail = node;
    }
    else
    {
        list->tail->next = node;
        list->tail = node;
    }

    pthread_cond_signal(&list->cond);

    pthread_mutex_unlock(&list->mutex);
}

void sensor_list_insert(sensor_list_t *list,
                        double ecg,
                        double ppg)
{
    sensor_list_insert_node(list, ecg, ppg, NULL);
}

void sensor_list_insert_with_timestamp(sensor_list_t *list,
                                       double ecg,
                                       double ppg,
                                       const char *timestamp)
{
    sensor_list_insert_node(list, ecg, ppg, timestamp);
}

int sensor_list_pop(sensor_list_t *list, double *ecg, double *ppg, char *timestamp)
{
    pthread_mutex_lock(&list->mutex);

    if(list->head == NULL)
    {
        pthread_mutex_unlock(&list->mutex);
        return 0;
    }

    sensor_node_t *node = list->head;

    list->head = node->next;
    if(list->head == NULL)
    {
        list->tail = NULL;
    }

    *ecg = node->ecg;
    *ppg = node->ppg;

    strcpy(timestamp,
           node->timestamp);

    /* Recycle rather than free(): the next insert on this list will take it
     * straight back off free_head instead of going to the allocator. */
    node->next = list->free_head;
    list->free_head = node;

    pthread_mutex_unlock(&list->mutex);

    return 1;
}
