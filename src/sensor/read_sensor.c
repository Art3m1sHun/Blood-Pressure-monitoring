#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <string.h>

#include <linux/i2c-dev.h>
#include <sys/ioctl.h>
#include <time.h>

#include "bpmon/config.h"
#include "bpmon/sensor_client_common.h"
#include "bpmon/util.h"

#define ADS1115_ADDR    0x48
#define CONFIG_REG      0x01
#define CONVERSION_REG  0x00

#define OS_SINGLE       (1 << 15)
#define MUX_AIN0_GND    (4 << 12)
#define MUX_AIN1_GND    (5 << 12)
#define PGA_4_096V      (1 << 9)
#define MODE_SINGLE     (1 << 8)
#define DR_860SPS       (7 << 5)
#define COMP_DISABLE    (3)

/* Consecutive I2C failures tolerated before giving up.  A single NACK from a
 * momentarily busy bus is not a reason to abort a recording; a persistently
 * dead bus is. */
#define I2C_MAX_CONSECUTIVE_ERRORS 10

/* Sent in place of a sample when one could not be read.  The gateway treats
 * it as a discontinuity and throws away the window in progress. */
#define GAP_MARKER "GAP\n"

static int i2c_fd;

static int ads1115_write_config(uint16_t config)
{
    uint8_t buffer[3];

    buffer[0] = CONFIG_REG;
    buffer[1] = (config >> 8) & 0xFF;
    buffer[2] = config & 0xFF;

    return write(i2c_fd, buffer, 3) != 3 ? -1 : 0;
}

static int ads1115_read_conversion(int16_t *result)
{
    uint8_t reg = CONVERSION_REG;

    if(write(i2c_fd, &reg, 1) != 1)
    {
        return -1;
    }

    uint8_t data[2];

    if(read(i2c_fd, data, 2) != 2)
    {
        return -1;
    }

    *result = (int16_t)((uint16_t)data[0] << 8 | (uint16_t)data[1]);
    return 0;
}

static int ads1115_read_channel(uint16_t mux, double *voltage)
{
    uint16_t config =
        OS_SINGLE |
        mux       |
        PGA_4_096V |
        MODE_SINGLE |
        DR_860SPS |
        COMP_DISABLE;

    if(ads1115_write_config(config) < 0)
    {
        return -1;
    }

    struct timespec ts = { .tv_sec = 0, .tv_nsec = 1500000 };
    nanosleep(&ts, NULL);

    int16_t raw;
    if(ads1115_read_conversion(&raw) < 0)
    {
        return -1;
    }

    *voltage = raw * 4.096 / 32768.0;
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

    i2c_fd = open("/dev/i2c-1", O_RDWR);

    if(i2c_fd < 0)
    {
        perror("open i2c");
        return 1;
    }

    if(ioctl(i2c_fd, I2C_SLAVE, ADS1115_ADDR) < 0)
    {
        perror("ioctl");
        close(i2c_fd);
        return 1;
    }

    int sock = sensor_connect_to_gateway(argv[1], port);

    if(sock < 0)
    {
        close(i2c_fd);
        return 1;
    }

    printf("Connected to gateway, sampling at %.0f Hz\n", BP_FS_HZ);
    fflush(stdout);

    /*
     * Absolute-deadline pacing.
     *
     * The loop used to free-run: each iteration cost two single-shot
     * conversions plus two 1.5 ms sleeps, so it produced roughly 250-300
     * pairs/s with whatever jitter the I2C bus contributed.  The model is
     * specified for exactly 125 Hz and its front-end rejects any window whose
     * length differs, so the rate has to be held rather than observed.
     *
     * Sleeping to an absolute deadline (rather than for a fixed interval)
     * keeps the error from accumulating: time spent on I2C and on the socket
     * is absorbed by the next wait instead of being added to it.
     */
    const long period_ns = (long)(1e9 / BP_FS_HZ);

    struct timespec deadline;
    clock_gettime(CLOCK_MONOTONIC, &deadline);

    int consecutive_errors = 0;
    unsigned long overruns = 0;
    unsigned long gaps     = 0;
    unsigned long samples  = 0;

    while(1)
    {
        double ecg, ppg;
        int pace;

        /* Keep this order (ECG, then PPG ~2.5 ms later): the PPG delay in
         * model_ai/device.json was measured with it. */
        if(ads1115_read_channel(MUX_AIN0_GND, &ecg) < 0 ||
           ads1115_read_channel(MUX_AIN1_GND, &ppg) < 0)
        {
            if(++consecutive_errors >= I2C_MAX_CONSECUTIVE_ERRORS)
            {
                perror("ads1115 read");
                fprintf(stderr, "Giving up after %d consecutive I2C errors\n",
                        consecutive_errors);
                break;
            }

            /* Tell the gateway a sample is missing rather than just skipping
             * it.  The gateway counts samples, not elapsed time, so a silent
             * hole would leave it handing the model 1250 samples labelled
             * "10 s at 125 Hz" whose real span is longer -- and PAT, heart
             * rate and HRV would all be computed against a timeline that no
             * longer matches reality, for a confident wrong answer.  One
             * marker per gap is enough; the gateway discards the window. */
            if(consecutive_errors == 1)
            {
                gaps++;

                if(sensor_send_all(sock, GAP_MARKER, strlen(GAP_MARKER)) < 0)
                {
                    perror("send");
                    break;
                }
            }

            goto next_deadline;
        }

        consecutive_errors = 0;

        char buffer[128];

        int len = snprintf(buffer,
                           sizeof(buffer),
                           "%.6f %.6f\n",
                           ecg,
                           ppg);

        if(len < 0 || (size_t)len >= sizeof(buffer))
        {
            fprintf(stderr, "Sample formatting failed\n");
            break;
        }

        if(sensor_send_all(sock, buffer, (size_t)len) < 0)
        {
            perror("send");
            break;
        }

        samples++;

    next_deadline:
        pace = sensor_pace_wait(&deadline, period_ns);

        if(pace != SENSOR_PACE_ON_TIME)
        {
            overruns++;
        }

        /* This process was held up long enough to miss samples.  The model
         * reads the ECG-to-PPG delay off this timeline, so mark the hole. */
        if(pace == SENSOR_PACE_LOST)
        {
            gaps++;

            if(sensor_send_all(sock, GAP_MARKER, strlen(GAP_MARKER)) < 0)
            {
                perror("send");
                break;
            }
        }
    }

    if(gaps > 0)
    {
        fprintf(stderr, "Warning: %lu sample gap(s) from I2C errors or stalls; "
                        "the affected windows were discarded\n", gaps);
    }

    if(overruns > 0)
    {
        fprintf(stderr,
                "Note: %lu of %lu samples were taken late (the schedule was "
                "caught up afterwards)\n",
                overruns, samples);
    }

    close(sock);
    close(i2c_fd);

    return 0;
}
