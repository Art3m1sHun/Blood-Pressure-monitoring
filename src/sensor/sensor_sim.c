#define _POSIX_C_SOURCE 200809L

/*
 * Synthetic sensor client.
 *
 * Speaks the exact wire protocol of read_sensor.c but generates the samples
 * instead of reading an ADS1115, so the full gateway -> filter -> model path
 * can be exercised on a machine with no hardware attached.  This is what the
 * end-to-end test drives, and what `./blood_pressure --sim` runs.
 *
 * The waveform is deliberately crude but has the properties the feature
 * extractor needs: a sharp ECG R-peak, a smoother PPG pulse delayed behind it
 * by a realistic pulse arrival time, and a DC offset plus mains hum so the
 * gateway's band-pass has something real to remove.
 */

#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <arpa/inet.h>
#include <sys/socket.h>

#include "bpmon/config.h"
#include "bpmon/util.h"

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

/* glibc only exposes M_PI under _DEFAULT_SOURCE, which _POSIX_C_SOURCE alone
 * does not enable. */
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define DEFAULT_HEART_RATE_BPM 72.0
#define PULSE_ARRIVAL_TIME_S   0.22    /* R-peak to PPG foot */
#define DC_OFFSET_V            1.62    /* mid-rail, as a real AFE would sit */
#define MAINS_HUM_V            0.004

static int send_all(int sock, const char *buffer, size_t len)
{
    size_t sent = 0;

    while(sent < len)
    {
        ssize_t n = send(sock, buffer + sent, len - sent, MSG_NOSIGNAL);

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

/* Gaussian bump, used to shape both the R-peak and the PPG systolic peak. */
static double bump(double phase, double centre, double width)
{
    double d = phase - centre;
    return exp(-(d * d) / (2.0 * width * width));
}

static double ecg_sample(double phase)
{
    /* Phase runs 0..1 across one cardiac cycle. */
    return  -0.10 * bump(phase, 0.14, 0.012)   /* Q */
          +  1.00 * bump(phase, 0.17, 0.010)   /* R */
          -  0.18 * bump(phase, 0.20, 0.014)   /* S */
          +  0.16 * bump(phase, 0.06, 0.030)   /* P */
          +  0.28 * bump(phase, 0.40, 0.045);  /* T */
}

static double ppg_sample(double phase)
{
    double systolic = bump(phase, 0.18, 0.055);
    double dicrotic = 0.32 * bump(phase, 0.38, 0.070);

    return systolic + dicrotic;
}

int main(int argc, char *argv[])
{
    int port;
    double bpm = DEFAULT_HEART_RATE_BPM;

    if(argc < 3 || argc > 4)
    {
        fprintf(stderr, "Usage: %s <server_ip> <port> [heart_rate_bpm]\n", argv[0]);
        return 1;
    }

    if(parse_port(argv[2], &port) < 0)
    {
        fprintf(stderr, "Invalid port: %s\n", argv[2]);
        return 1;
    }

    if(argc == 4)
    {
        bpm = atof(argv[3]);

        if(!(bpm >= 30.0 && bpm <= 220.0))
        {
            fprintf(stderr, "Heart rate out of range (30-220 bpm): %s\n", argv[3]);
            return 1;
        }
    }

    /* BP_SIM_BURST=N sends the first N samples unpaced, then falls back to
     * real time.  The gateway counts samples rather than seconds, so a test
     * gets its first window without waiting 10 s of wall clock.  Stored
     * timestamps for the burst are compressed, so this is for tests only. */
    unsigned long burst = 0;
    const char *burst_env = getenv("BP_SIM_BURST");

    if(burst_env != NULL && burst_env[0] != '\0')
    {
        char *end;

        errno = 0;
        burst = strtoul(burst_env, &end, 10);

        if(errno != 0 || *end != '\0' || burst_env[0] == '-')
        {
            fprintf(stderr, "Invalid BP_SIM_BURST: %s\n", burst_env);
            return 1;
        }
    }

    int sock = socket(AF_INET, SOCK_STREAM, 0);

    if(sock < 0)
    {
        perror("socket");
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
        return 1;
    }

    if(connect(sock, (struct sockaddr*)&server_addr, sizeof(server_addr)) < 0)
    {
        perror("connect");
        close(sock);
        return 1;
    }

    printf("Simulated sensor connected, %.0f bpm at %.0f Hz\n", bpm, BP_FS_HZ);
    fflush(stdout);

    const double period_s   = 60.0 / bpm;
    const double pat_phase  = PULSE_ARRIVAL_TIME_S / period_s;
    const long   period_ns  = (long)(1e9 / BP_FS_HZ);

    struct timespec deadline;
    clock_gettime(CLOCK_MONOTONIC, &deadline);

    unsigned long n = 0;
    unsigned seed = (unsigned)time(NULL);

    while(1)
    {
        double t     = (double)n / BP_FS_HZ;
        double phase = fmod(t / period_s, 1.0);

        double ppg_phase = phase - pat_phase;
        if(ppg_phase < 0.0)
        {
            ppg_phase += 1.0;
        }

        /* Small deterministic-ish noise; rand_r keeps this reentrant-safe. */
        double noise_ecg = ((double)rand_r(&seed) / RAND_MAX - 0.5) * 0.02;
        double noise_ppg = ((double)rand_r(&seed) / RAND_MAX - 0.5) * 0.02;

        double hum = MAINS_HUM_V * sin(2.0 * M_PI * 50.0 * t);

        double ecg = DC_OFFSET_V + 0.9 * ecg_sample(phase)     + noise_ecg + hum;
        double ppg = DC_OFFSET_V + 0.4 * ppg_sample(ppg_phase) + noise_ppg + hum;

        char buffer[128];
        int len = snprintf(buffer, sizeof(buffer), "%.6f %.6f\n", ecg, ppg);

        if(len < 0 || send_all(sock, buffer, (size_t)len) < 0)
        {
            perror("send");
            break;
        }

        n++;

        if(n < burst)
        {
            continue;
        }

        if(n == burst)
        {
            /* Burst over: pace from now, not from when it started, or the
             * loop would skip its sleeps until it caught up. */
            clock_gettime(CLOCK_MONOTONIC, &deadline);
        }

        deadline.tv_nsec += period_ns;
        if(deadline.tv_nsec >= 1000000000L)
        {
            deadline.tv_nsec -= 1000000000L;
            deadline.tv_sec++;
        }

        while(clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL) == EINTR)
        {
            /* retry on signal */
        }
    }

    close(sock);

    return 0;
}
