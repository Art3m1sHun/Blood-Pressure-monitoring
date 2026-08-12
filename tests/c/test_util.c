#include "test_harness.h"

#include "bpmon/util.h"

static void test_valid_ports(void)
{
    int port = 0;

    CHECK(parse_port("1", &port) == 0);
    CHECK_EQ_INT(1, port);

    CHECK(parse_port("1234", &port) == 0);
    CHECK_EQ_INT(1234, port);

    CHECK(parse_port("65535", &port) == 0);
    CHECK_EQ_INT(65535, port);
}

static void test_rejects_out_of_range(void)
{
    int port = -1;

    CHECK(parse_port("0", &port) < 0);
    CHECK(parse_port("65536", &port) < 0);
    CHECK(parse_port("-1", &port) < 0);

    /* Well past LONG_MAX: strtol must set ERANGE and we must notice. */
    CHECK(parse_port("99999999999999999999", &port) < 0);
}

static void test_rejects_non_numeric(void)
{
    int port = -1;

    CHECK(parse_port("", &port) < 0);
    CHECK(parse_port("abc", &port) < 0);
    CHECK(parse_port("12ab", &port) < 0);
    CHECK(parse_port("12 ", &port) < 0);
    CHECK(parse_port(" 12", &port) < 0);   /* strtol skips leading space; the
                                            * end-pointer check must not let a
                                            * padded value through silently */
}

int main(void)
{
    RUN(test_valid_ports);
    RUN(test_rejects_out_of_range);
    RUN(test_rejects_non_numeric);

    return test_summary("util");
}
