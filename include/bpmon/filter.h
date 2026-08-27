#ifndef FILTER_H
#define FILTER_H

#define FILTER_SAMPLE_RATE_HZ 250.0
#define FILTER_STATUS_ECG_SPIKE 0x01
#define FILTER_STATUS_PPG_SPIKE 0x02

typedef struct
{
    double b0;
    double b1;
    double b2;
    double a1;
    double a2;
    double z1;
    double z2;
} biquad_t;

typedef struct
{
    double history[5];
    int count;
    int index;
} despike_filter_t;

typedef struct
{
    biquad_t ecg_notch[2];
    biquad_t ppg_notch[2];
    biquad_t ecg[7];
    biquad_t ppg[5];
    despike_filter_t ecg_despike;
    despike_filter_t ppg_despike;
} signal_filter_t;

void signal_filter_init(signal_filter_t *filter);

void signal_filter_reset(signal_filter_t *filter);

int signal_filter_apply(signal_filter_t *filter,
                        double *ecg,
                        double *ppg);

#endif
