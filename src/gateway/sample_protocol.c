#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "bpmon/log.h"
#include "bpmon/sensor_list.h"

#include "gateway_internal.h"

static void log_sample_parse_error(const char *line)
{
    if(line[0] != '\0')
    {
        write_log_format("Invalid sensor sample: %s", line);
    }
}

void process_sample_line(sensor_list_t *list, const char *line)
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
