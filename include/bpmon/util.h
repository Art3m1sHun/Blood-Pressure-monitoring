#ifndef UTIL_H
#define UTIL_H

/* Returns 0 and writes validated port to *port, or -1 on invalid input. */
int parse_port(const char *value, int *port);

#endif
