#define _POSIX_C_SOURCE 200809L

#include <ctype.h>
#include <errno.h>
#include <stdlib.h>

#include "bpmon/util.h"

int parse_port(const char *value, int *port)
{
    char *end = NULL;
    long parsed;

    if(value == NULL || port == NULL)
    {
        return -1;
    }

    /* strtol silently skips leading whitespace, which would make " 1234"
     * valid while "1234 " is rejected.  Reject both. */
    if(isspace((unsigned char)value[0]))
    {
        return -1;
    }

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
