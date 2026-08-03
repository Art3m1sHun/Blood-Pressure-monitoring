#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <string.h>
#include <errno.h>

#include <arpa/inet.h>
#include <sys/socket.h>

#include <linux/i2c-dev.h>
#include <sys/ioctl.h>
#include <time.h>

#include "util.h"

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

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

static int i2c_fd;

static int send_all(int sock, const char *buffer, size_t len)
{
    size_t sent = 0;

    while(sent < len)
    {
        ssize_t n = send(sock,
                         buffer + sent,
                         len - sent,
                         MSG_NOSIGNAL);

        if(n > 0)
        {
            sent += (size_t)n;
            continue;
        }

        if(n < 0 && errno == EINTR)
        {
            continue;
        }

        return -1;
    }

    return 0;
}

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

    int sock = socket(AF_INET, SOCK_STREAM, 0);

    if(sock < 0)
    {
        perror("socket");
        close(i2c_fd);
        return 1;
    }

    struct sockaddr_in server_addr;

    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family = AF_INET;
    server_addr.sin_port   = htons(port);

    if(inet_pton(AF_INET, argv[1], &server_addr.sin_addr) != 1)
    {
        fprintf(stderr, "Invalid server IP: %s\n", argv[1]);
        close(sock);
        close(i2c_fd);
        return 1;
    }

    if(connect(sock,
               (struct sockaddr*)&server_addr,
               sizeof(server_addr)) < 0)
    {
        perror("connect");
        close(sock);
        close(i2c_fd);
        return 1;
    }

    printf("Connected to gateway\n");

    while(1)
    {
        double ecg, ppg;

        if(ads1115_read_channel(MUX_AIN0_GND, &ecg) < 0 ||
           ads1115_read_channel(MUX_AIN1_GND, &ppg) < 0)
        {
            perror("ads1115 read");
            break;
        }

        char buffer[128];

        snprintf(buffer,
                 sizeof(buffer),
                 "%.6f %.6f\n",
                 ecg,
                 ppg);

        if(send_all(sock, buffer, strlen(buffer)) < 0)
        {
            perror("send");
            break;
        }
    }

    close(sock);
    close(i2c_fd);

    return 0;
}
