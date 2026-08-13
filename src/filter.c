#include <stdlib.h>
#include <string.h>

#include "filter.h"

#define ARRAY_LEN(x) (sizeof(x) / sizeof((x)[0]))

#define ECG_SPIKE_THRESHOLD 0.35
#define PPG_SPIKE_THRESHOLD 0.25
#define MAD_SCALE           1.4826
#define SPIKE_SIGMA_LIMIT   6.0

static const biquad_t mains_notch_template[] =
{
    { 0.9843963899782295, -0.6083904274092423, 0.9843963899782295, -0.6083904274092423, 0.9687927799564593, 0.0, 0.0 },
    { 0.9836383768138661, -0.12352632941822664, 0.9836383768138661, -0.12352632941822664, 0.9672767536277321, 0.0, 0.0 }
};

static const biquad_t ecg_template[] =
{
    { 0.037332233278449249, 0.037324999155803666, 0.037332233278449256, -0.24948173808445803, 0.12701977145509086, 0.0, 0.0 },
    { 1.0, -0.072144361110935029, 0.99999999999999956, -0.55415199395244552, 0.41769434890620788, 0.0, 0.0 },
    { 1.0, -0.4972649409787181, 1.0, -0.85315889182485838, 0.78038291744167809, 0.0, 0.0 },
    { 1.0, 0.0, -1.0, -1.0435248679947648, 0.053666927845268643, 0.0, 0.0 },
    { 1.0, -1.9999688094100569, 1.0000000000000002, -1.9807951438700018, 0.98094047955847874, 0.0, 0.0 },
    { 1.0, -1.999899452654234, 1.0, -1.9868288569724846, 0.98704107345490422, 0.0, 0.0 },
    { 1.0, -1.9998445461965511, 1.0, -1.9951639703429913, 0.99542904549390232, 0.0, 0.0 }
};

static const biquad_t ppg_template[] =
{
    { 0.0066137509009008, -0.011145413781403836, 0.0066137509009007991, -1.6606252691772627, 0.71066029686594867, 0.0, 0.0 },
    { 1.0, -1.8707062830539163, 0.99999999999999978, -1.8571055461968078, 0.9047499976197807, 0.0, 0.0 },
    { 1.0, 0.0, -1.0, -1.7610505657254931, 0.76328428772445767, 0.0, 0.0 },
    { 1.0, -1.9999811908027341, 1.0000000000000002, -1.9853391986040072, 0.9854466721993711, 0.0, 0.0 },
    { 1.0, -1.9999518970757657, 1.0, -1.9948181008410208, 0.99494464461066889, 0.0, 0.0 }
};

static double abs_double(double value)
{
    return value < 0.0 ? -value : value;
}

static void sort_values(double *values, size_t count)
{
    for(size_t i = 1; i < count; i++)
    {
        double value = values[i];
        size_t j = i;

        while(j > 0 && values[j - 1] > value)
        {
            values[j] = values[j - 1];
            j--;
        }

        values[j] = value;
    }
}

static double median(const double *values, size_t count)
{
    double copy[5];

    memcpy(copy, values, count * sizeof(copy[0]));
    sort_values(copy, count);

    return copy[count / 2];
}

static double max_double(double a, double b)
{
    return a > b ? a : b;
}

static double despike_process(despike_filter_t *filter,
                              double input,
                              double min_threshold,
                              int *spike_detected)
{
    double output = input;

    *spike_detected = 0;

    if(filter->count == (int)ARRAY_LEN(filter->history))
    {
        double med =
            median(filter->history, ARRAY_LEN(filter->history));
        double deviation[5];

        for(size_t i = 0; i < ARRAY_LEN(filter->history); i++)
        {
            deviation[i] = abs_double(filter->history[i] - med);
        }

        double mad =
            median(deviation, ARRAY_LEN(deviation));
        double threshold =
            max_double(min_threshold, SPIKE_SIGMA_LIMIT * MAD_SCALE * mad);
        double delta = input - med;

        if(abs_double(delta) > threshold)
        {
            output = med + (delta < 0.0 ? -threshold : threshold);
            *spike_detected = 1;
        }
    }

    filter->history[filter->index] = output;
    filter->index =
        (filter->index + 1) % (int)ARRAY_LEN(filter->history);

    if(filter->count < (int)ARRAY_LEN(filter->history))
    {
        filter->count++;
    }

    return output;
}

static double biquad_process(biquad_t *section, double input)
{
    double output = section->b0 * input + section->z1;

    section->z1 =
        section->b1 * input - section->a1 * output + section->z2;

    section->z2 =
        section->b2 * input - section->a2 * output;

    return output;
}

static double cascade_process(biquad_t *sections,
                              size_t section_count,
                              double input)
{
    double output = input;

    for(size_t i = 0; i < section_count; i++)
    {
        output = biquad_process(&sections[i], output);
    }

    return output;
}

void signal_filter_init(signal_filter_t *filter)
{
    memset(filter, 0, sizeof(*filter));

    memcpy(filter->ecg_notch,
           mains_notch_template,
           sizeof(mains_notch_template));
    memcpy(filter->ppg_notch,
           mains_notch_template,
           sizeof(mains_notch_template));
    memcpy(filter->ecg, ecg_template, sizeof(ecg_template));
    memcpy(filter->ppg, ppg_template, sizeof(ppg_template));
}

void signal_filter_reset(signal_filter_t *filter)
{
    signal_filter_init(filter);
}

int signal_filter_apply(signal_filter_t *filter,
                        double *ecg,
                        double *ppg)
{
    int status = 0;
    int spike_detected = 0;
    double ecg_value =
        despike_process(&filter->ecg_despike,
                        *ecg,
                        ECG_SPIKE_THRESHOLD,
                        &spike_detected);

    if(spike_detected)
    {
        status |= FILTER_STATUS_ECG_SPIKE;
    }

    double ppg_value =
        despike_process(&filter->ppg_despike,
                        *ppg,
                        PPG_SPIKE_THRESHOLD,
                        &spike_detected);

    if(spike_detected)
    {
        status |= FILTER_STATUS_PPG_SPIKE;
    }

    ecg_value =
        cascade_process(filter->ecg_notch,
                        ARRAY_LEN(filter->ecg_notch),
                        ecg_value);
    ppg_value =
        cascade_process(filter->ppg_notch,
                        ARRAY_LEN(filter->ppg_notch),
                        ppg_value);

    *ecg =
        cascade_process(filter->ecg, ARRAY_LEN(filter->ecg), ecg_value);
    *ppg =
        cascade_process(filter->ppg, ARRAY_LEN(filter->ppg), ppg_value);

    return status;
}
