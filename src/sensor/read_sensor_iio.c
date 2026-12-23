#define _POSIX_C_SOURCE 200809L

#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "bpmon/config.h"
#include "bpmon/iio_scan.h"
#include "bpmon/sensor_client_common.h"
#include "bpmon/util.h"

/*
 * Sensor client that reads the ADS1115 through the kernel IIO subsystem
 * instead of doing I2C from user space (read_sensor.c).
 *
 * The kernel side is the mainline ti-ads1015 driver in triggered-buffer mode,
 * fired by an iio-trig-hrtimer trigger at BP_FS_HZ.  The trigger's timer runs
 * in the kernel, so the sample instant no longer depends on this process being
 * scheduled; records queue in the IIO buffer (BP_IIO_BUFFER_LEN of them) and
 * a stall here delays delivery, not sampling.  Each record carries its own
 * timestamp, which is what gap detection uses.
 *
 * Note this is NOT interrupt-driven by the ADC: the mainline driver does not
 * use the ALERT/RDY pin as a data-ready trigger, and this board does not wire
 * it (docs/gpio_calib_filter_review.md).  The hrtimer is the clock.
 *
 * PPG ONLY.  The driver buffers a single channel (iio_validate_scan_mask_onehot
 * in ti-ads1015.c), so ECG cannot be captured alongside.  The ECG slot of every
 * line is sent as a constant 0.0 to keep the "<ecg> <ppg>" protocol.  The model
 * needs ECG and PPG, so this mode records only: every window is refused with
 * "ecg_flat" and no SBP/DBP is produced.
 *
 * Privileged setup (modules, trigger, permissions) is done once per boot by
 * scripts/iio_setup.sh; this program only configures attributes the setup
 * script made writable and fails with a pointer to it otherwise.
 *
 * Environment (all optional):
 *   BP_IIO_DEVICE      IIO device name to look for            (ads1115)
 *   BP_IIO_PPG_CH      in_voltageN carrying PPG               (1 = AIN1-GND)
 *   BP_IIO_TRIGGER     hrtimer trigger name                   (bpmon-hrtimer)
 *   BP_IIO_BUFFER_LEN  kernel buffer depth in records         (256, ~2 s)
 *   BP_IIO_SYSFS       sysfs IIO directory      (/sys/bus/iio/devices)
 *   BP_IIO_DEVDIR      where /dev/iio:deviceN lives           (/dev)
 * The last two exist so the program can be tested against a fake tree.
 */

#define DEFAULT_DEVICE_NAME   "ads1115"
#define DEFAULT_TRIGGER_NAME  "bpmon-hrtimer"
#define DEFAULT_PPG_CH        1
#define DEFAULT_BUFFER_LEN    256

/* The kernel timer fires every 8 ms; seeing nothing for this long means the
 * driver stopped producing (persistent I2C failure) rather than that we are
 * slow, since the buffer holds ~2 s. */
#define STALL_TIMEOUT_MS      3000

/* While the buffer runs, the driver keeps the ADC in continuous mode on the
 * one channel and each trigger reads the latest finished conversion.  That
 * value is up to one conversion period old, so the data rate bounds the
 * timing error: 860 SPS -> <= 1.2 ms.  At the driver default (128 SPS, used
 * when the overlay sets no rate) it would be up to 7.8 ms, nearly a whole
 * 8 ms sample period, and consecutive triggers could return the same
 * conversion twice. */
#define MIN_DATA_RATE_SPS     475

/* Sent in place of a sample when one is missing; see read_sensor.c. */
#define GAP_MARKER "GAP\n"

#define READ_RECORDS          32

static volatile sig_atomic_t g_stop;

static const char *g_sysfs = "/sys/bus/iio/devices";
static char g_dev_dir[512];
static char g_trig_dir[512];
static int  g_buffer_armed;

static void on_signal(int sig)
{
    (void)sig;
    g_stop = 1;
}

static int sysfs_write(const char *dir, const char *attr, const char *value)
{
    char path[640];

    snprintf(path, sizeof(path), "%s/%s", dir, attr);

    int fd = open(path, O_WRONLY | O_TRUNC);

    if(fd < 0)
    {
        return -1;
    }

    size_t len = strlen(value);
    ssize_t n = write(fd, value, len);
    int saved = errno;

    close(fd);
    errno = saved;

    return n == (ssize_t)len ? 0 : -1;
}

static int sysfs_read(const char *dir, const char *attr, char *out, size_t size)
{
    char path[640];

    snprintf(path, sizeof(path), "%s/%s", dir, attr);

    int fd = open(path, O_RDONLY);

    if(fd < 0)
    {
        return -1;
    }

    ssize_t n = read(fd, out, size - 1);
    int saved = errno;

    close(fd);
    errno = saved;

    if(n < 0)
    {
        return -1;
    }

    out[n] = '\0';

    while(n > 0 && (out[n - 1] == '\n' || out[n - 1] == ' '))
    {
        out[--n] = '\0';
    }

    return 0;
}

static int sysfs_write_fmt(const char *dir, const char *attr, const char *fmt, ...)
    __attribute__((format(printf, 3, 4)));

static int sysfs_write_fmt(const char *dir, const char *attr, const char *fmt, ...)
{
    char value[64];
    va_list ap;

    va_start(ap, fmt);
    vsnprintf(value, sizeof(value), fmt, ap);
    va_end(ap);

    return sysfs_write(dir, attr, value);
}

/* Finds <g_sysfs>/<prefix>N whose "name" attribute equals `name`.  Fills
 * `dir` with the full path and returns N, or -1. */
static int find_by_name(const char *prefix, const char *name,
                        char *dir, size_t dir_size)
{
    DIR *d = opendir(g_sysfs);

    if(d == NULL)
    {
        return -1;
    }

    size_t plen = strlen(prefix);
    int found = -1;
    struct dirent *e;

    while(found < 0 && (e = readdir(d)) != NULL)
    {
        char *end;

        if(strncmp(e->d_name, prefix, plen) != 0)
        {
            continue;
        }

        long num = strtol(e->d_name + plen, &end, 10);

        if(end == e->d_name + plen || *end != '\0')
        {
            continue;
        }

        char candidate[512];
        char value[64];

        snprintf(candidate, sizeof(candidate), "%s/%s", g_sysfs, e->d_name);

        if(sysfs_read(candidate, "name", value, sizeof(value)) == 0 &&
           strcmp(value, name) == 0)
        {
            snprintf(dir, dir_size, "%s", candidate);
            found = (int)num;
        }
    }

    closedir(d);
    return found;
}

static int env_int(const char *name, int fallback)
{
    const char *v = getenv(name);

    if(v == NULL || *v == '\0')
    {
        return fallback;
    }

    char *end;
    long n = strtol(v, &end, 10);

    if(*end != '\0' || n < 0 || n > 100000)
    {
        fprintf(stderr, "Ignoring invalid %s='%s'\n", name, v);
        return fallback;
    }

    return (int)n;
}

static void disarm(void)
{
    if(g_buffer_armed)
    {
        sysfs_write(g_dev_dir, "buffer/enable", "0");
        sysfs_write(g_dev_dir, "trigger/current_trigger", "\n");
        g_buffer_armed = 0;
    }
}

/* Checks that a scan element has the layout iio_record_decode() assumes and
 * returns its scan index, or -1 after printing why not. */
static int scan_index(const char *base, const char *expected_type)
{
    char attr[96];
    char value[64];
    char dir[640];

    snprintf(dir, sizeof(dir), "%s/scan_elements", g_dev_dir);

    snprintf(attr, sizeof(attr), "%s_type", base);
    if(sysfs_read(dir, attr, value, sizeof(value)) < 0)
    {
        fprintf(stderr, "Cannot read %s/%s: %s\n", dir, attr, strerror(errno));
        return -1;
    }

    if(strcmp(value, expected_type) != 0)
    {
        fprintf(stderr, "%s is '%s', expected '%s'\n", attr, value, expected_type);
        return -1;
    }

    snprintf(attr, sizeof(attr), "%s_index", base);
    if(sysfs_read(dir, attr, value, sizeof(value)) < 0)
    {
        fprintf(stderr, "Cannot read %s/%s: %s\n", dir, attr, strerror(errno));
        return -1;
    }

    return atoi(value);
}

static int enable_element(const char *base)
{
    char attr[96];
    char dir[640];

    snprintf(dir, sizeof(dir), "%s/scan_elements", g_dev_dir);
    snprintf(attr, sizeof(attr), "%s_en", base);

    if(sysfs_write(dir, attr, "1") < 0)
    {
        fprintf(stderr, "Cannot enable %s/%s: %s\n", dir, attr, strerror(errno));
        return -1;
    }

    return 0;
}

static int read_scale_volts(int channel, double *volts_per_lsb)
{
    char attr[64];
    char value[64];

    snprintf(attr, sizeof(attr), "in_voltage%d_scale", channel);

    if(sysfs_read(g_dev_dir, attr, value, sizeof(value)) < 0)
    {
        fprintf(stderr, "Cannot read %s/%s: %s\n", g_dev_dir, attr, strerror(errno));
        return -1;
    }

    char *end;
    double mv = strtod(value, &end);

    if(end == value || !(mv > 0.0))
    {
        fprintf(stderr, "Bad %s value '%s'\n", attr, value);
        return -1;
    }

    *volts_per_lsb = mv / 1000.0;    /* IIO voltage scale is in mV */
    return 0;
}

int main(int argc, char *argv[])
{
    int port;

    if(argc != 3)
    {
        fprintf(stderr, "Usage: %s <server_ip> <port>\n", argv[0]);
        return 1;
    }

    if(parse_port(argv[2], &port) < 0)
    {
        fprintf(stderr, "Invalid port: %s\n", argv[2]);
        return 1;
    }

    const char *e;

    if((e = getenv("BP_IIO_SYSFS")) != NULL && *e != '\0')
    {
        g_sysfs = e;
    }

    const char *devdir = (e = getenv("BP_IIO_DEVDIR")) != NULL && *e != '\0'
                         ? e : "/dev";
    const char *dev_name = (e = getenv("BP_IIO_DEVICE")) != NULL && *e != '\0'
                           ? e : DEFAULT_DEVICE_NAME;
    const char *trig_name = (e = getenv("BP_IIO_TRIGGER")) != NULL && *e != '\0'
                            ? e : DEFAULT_TRIGGER_NAME;

    int ppg_ch  = env_int("BP_IIO_PPG_CH", DEFAULT_PPG_CH);
    int buf_len = env_int("BP_IIO_BUFFER_LEN", DEFAULT_BUFFER_LEN);

    int dev_num = find_by_name("iio:device", dev_name, g_dev_dir, sizeof(g_dev_dir));

    if(dev_num < 0)
    {
        fprintf(stderr,
                "No IIO device named '%s' under %s.\n"
                "Is the ads1115 overlay loaded (dtoverlay=ads1115,cha_enable,"
                "cha_cfg=5) and the ADC wired?  Run scripts/iio_setup.sh.\n",
                dev_name, g_sysfs);
        return 1;
    }

    if(find_by_name("trigger", trig_name, g_trig_dir, sizeof(g_trig_dir)) < 0)
    {
        fprintf(stderr,
                "No IIO trigger named '%s'.  Run scripts/iio_setup.sh.\n",
                trig_name);
        return 1;
    }

    /* Sampling clock: the trigger's own timer. */
    if(sysfs_write_fmt(g_trig_dir, "sampling_frequency", "%d", (int)BP_FS_HZ) < 0)
    {
        fprintf(stderr, "Cannot set %s/sampling_frequency: %s\n"
                        "Run scripts/iio_setup.sh.\n", g_trig_dir, strerror(errno));
        return 1;
    }

    /* The buffer must be quiet while its layout is changed.  Failure here is
     * normal when it was already off. */
    sysfs_write(g_dev_dir, "buffer/enable", "0");
    sysfs_write(g_dev_dir, "trigger/current_trigger", "\n");

    char ppg_base[32];
    snprintf(ppg_base, sizeof(ppg_base), "in_voltage%d", ppg_ch);

    /* The driver accepts one channel at a time, so whatever an earlier run (or
     * another tool) left enabled must go before ours can be switched on. */
    char scan_dir[640];
    snprintf(scan_dir, sizeof(scan_dir), "%s/scan_elements", g_dev_dir);

    DIR *sd = opendir(scan_dir);

    if(sd == NULL)
    {
        fprintf(stderr, "Cannot open %s: %s\n", scan_dir, strerror(errno));
        return 1;
    }

    struct dirent *de;

    while((de = readdir(sd)) != NULL)
    {
        size_t len = strlen(de->d_name);

        if(len > 3 && strcmp(de->d_name + len - 3, "_en") == 0 &&
           strcmp(de->d_name, "in_timestamp_en") != 0)
        {
            sysfs_write(scan_dir, de->d_name, "0");
        }
    }

    closedir(sd);

    if(enable_element(ppg_base) < 0 || enable_element("in_timestamp") < 0)
    {
        fprintf(stderr, "Run scripts/iio_setup.sh.\n");
        return 1;
    }

    /* scan_index is the driver's mux address (AIN1-GND is 5, timestamp 8), not
     * a position.  With one channel enabled the record is that channel then
     * the timestamp, which is all that has to hold. */
    int idx_ppg = scan_index(ppg_base, "le:s16/16>>0");
    int idx_ts  = scan_index("in_timestamp", "le:s64/64>>0");

    if(idx_ppg < 0 || idx_ts < 0)
    {
        return 1;
    }

    if(idx_ppg >= idx_ts)
    {
        fprintf(stderr, "Unexpected scan order (%s %d, timestamp %d)\n",
                ppg_base, idx_ppg, idx_ts);
        return 1;
    }

    double scale_ppg;

    if(read_scale_volts(ppg_ch, &scale_ppg) < 0)
    {
        return 1;
    }

    char attr[64];
    char value[64];

    snprintf(attr, sizeof(attr), "%s_sampling_frequency", ppg_base);

    if(sysfs_read(g_dev_dir, attr, value, sizeof(value)) < 0)
    {
        fprintf(stderr, "Cannot read %s/%s: %s\n", g_dev_dir, attr, strerror(errno));
        return 1;
    }

    if(atoi(value) < MIN_DATA_RATE_SPS)
    {
        fprintf(stderr,
                "%s is %s SPS; need at least %d so each %.0f ms sample gets a "
                "fresh conversion.  Set it in the overlay (cha_datarate=7 for "
                "860 SPS) or write it to %s/%s.\n",
                attr, value, MIN_DATA_RATE_SPS, 1000.0 / BP_FS_HZ, g_dev_dir, attr);
        return 1;
    }

    /* Monotonic so a wall-clock step cannot look like a gap.  Best effort:
     * old kernels lack the attribute and then use realtime. */
    if(sysfs_write(g_dev_dir, "current_timestamp_clock", "monotonic") < 0)
    {
        fprintf(stderr, "Warning: cannot select the monotonic IIO timestamp clock; "
                        "a system clock step would look like a gap\n");
    }

    if(sysfs_write_fmt(g_dev_dir, "buffer/length", "%d", buf_len) < 0)
    {
        fprintf(stderr, "Warning: cannot set buffer/length to %d: %s\n",
                buf_len, strerror(errno));
    }

    char node[600];
    snprintf(node, sizeof(node), "%s/iio:device%d", devdir, dev_num);

    int iio_fd = open(node, O_RDONLY | O_NONBLOCK);

    if(iio_fd < 0)
    {
        fprintf(stderr, "open %s: %s\n", node, strerror(errno));
        return 1;
    }

    int sock = sensor_connect_to_gateway(argv[1], port);

    if(sock < 0)
    {
        close(iio_fd);
        return 1;
    }

    struct sigaction sa;

    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;      /* no SA_RESTART: poll()/read() must wake */
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);

    if(sysfs_write(g_dev_dir, "trigger/current_trigger", trig_name) < 0 ||
       sysfs_write(g_dev_dir, "buffer/enable", "1") < 0)
    {
        fprintf(stderr, "Cannot start the IIO buffer: %s\n", strerror(errno));
        sysfs_write(g_dev_dir, "trigger/current_trigger", "\n");
        close(iio_fd);
        close(sock);
        return 1;
    }

    g_buffer_armed = 1;

    printf("Connected to gateway, IIO %s %s (PPG only, ECG sent as 0) via "
           "trigger %s at %.0f Hz\n", dev_name, ppg_base, trig_name, BP_FS_HZ);
    fflush(stdout);

    struct iio_gap_tracker tracker;
    iio_gap_init(&tracker, (int64_t)(1e9 / BP_FS_HZ));

    uint8_t buf[IIO_RECORD_BYTES * READ_RECORDS];
    size_t have = 0;
    int status = 0;

    while(!g_stop)
    {
        struct pollfd pfd = { .fd = iio_fd, .events = POLLIN };
        int pr = poll(&pfd, 1, STALL_TIMEOUT_MS);

        if(pr < 0)
        {
            if(errno == EINTR)
            {
                continue;
            }

            perror("poll");
            status = 1;
            break;
        }

        if(pr == 0)
        {
            fprintf(stderr, "No IIO data for %d ms; the driver has stopped "
                            "producing samples (I2C failure?)\n",
                    STALL_TIMEOUT_MS);
            status = 1;
            break;
        }

        ssize_t n = read(iio_fd, buf + have, sizeof(buf) - have);

        if(n < 0)
        {
            if(errno == EINTR || errno == EAGAIN)
            {
                continue;
            }

            perror("read iio");
            status = 1;
            break;
        }

        if(n == 0)
        {
            break;          /* never on a real device; ends a test replay */
        }

        have += (size_t)n;

        size_t off = 0;

        while(have - off >= IIO_RECORD_BYTES)
        {
            int16_t raw_ppg;
            int64_t ts;

            iio_record_decode(buf + off, &raw_ppg, &ts);
            off += IIO_RECORD_BYTES;

            if(iio_gap_observe(&tracker, ts) > 0)
            {
                /* One marker per discontinuity, ahead of the sample that
                 * follows it; the gateway discards the window in progress. */
                if(sensor_send_all(sock, GAP_MARKER, strlen(GAP_MARKER)) < 0)
                {
                    perror("send");
                    status = 1;
                    goto done;
                }
            }

            char line[128];
            /* ECG slot is a placeholder in this mode; see the header. */
            int len = snprintf(line, sizeof(line), "%.6f %.6f\n",
                               0.0, raw_ppg * scale_ppg);

            if(len < 0 || (size_t)len >= sizeof(line))
            {
                fprintf(stderr, "Sample formatting failed\n");
                status = 1;
                goto done;
            }

            if(sensor_send_all(sock, line, (size_t)len) < 0)
            {
                perror("send");
                status = 1;
                goto done;
            }
        }

        have -= off;
        memmove(buf, buf + off, have);
    }

done:
    disarm();

    if(tracker.gap_events > 0)
    {
        fprintf(stderr, "Warning: %lu discontinuit%s (%lu sample%s lost) in the "
                        "IIO timestamps; the affected windows were discarded\n",
                tracker.gap_events, tracker.gap_events == 1 ? "y" : "ies",
                tracker.missed_samples, tracker.missed_samples == 1 ? "" : "s");
    }

    fprintf(stderr, "IIO sampling: %lu samples, worst interval error %.3f ms\n",
            tracker.samples, tracker.max_dev_ns / 1e6);

    close(iio_fd);
    close(sock);

    return status;
}
