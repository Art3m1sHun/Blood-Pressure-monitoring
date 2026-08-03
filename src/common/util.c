#define _POSIX_C_SOURCE 200809L

#include <errno.h>
#include <stdlib.h>

#include "util.h"

int parse_port(const char *value, int *port)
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
