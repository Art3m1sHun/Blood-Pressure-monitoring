#ifndef SIGNAL_FILTER_H
#define SIGNAL_FILTER_H

/*
 * Butterworth band-pass built as a cascade of transposed-direct-form-II
 * biquads: a 4th-order high-pass followed by a 4th-order low-pass.
 *
 * This replaces the first-order exponential-moving-average "filters" the
 * gateway used to apply.  An EMA is a low-pass with unity DC gain, so it
 * passed the multi-hundred-millivolt electrode DC offset straight through
 * while attenuating the QRS complex -- the opposite of what ECG/PPG feature
 * extraction needs.
 */

#define SF_MAX_SECTIONS 5

typedef struct
{
    double b0, b1, b2;      /* numerator, normalised by a0   */
    double a1, a2;          /* denominator, normalised by a0 */

    double z1, z2;          /* transposed DF-II state        */

} biquad_t;

typedef struct
{
    biquad_t sections[SF_MAX_SECTIONS];
    int      count;

} filter_chain_t;

void   biquad_reset(biquad_t *bq);
double biquad_process(biquad_t *bq, double x);

/* Designs a 4th-order Butterworth band-pass for the given sample rate.
 * Returns 0 on success, -1 if the corners are not 0 < lo < hi < fs/2. */
int    filter_chain_init_bandpass(filter_chain_t *chain,
                                  double fs_hz,
                                  double lo_hz,
                                  double hi_hz);

/* Appends a second-order notch (RBJ biquad, unity gain away from f0) to a
 * chain.  Used on ECG to remove mains pickup, which on a dry-electrode
 * single-lead front end is often larger than the QRS itself.  Returns 0 on
 * success, -1 if 0 < f0 < fs/2 or q > 0 does not hold or the chain is full. */
int    filter_chain_append_notch(filter_chain_t *chain,
                                 double fs_hz,
                                 double f0_hz,
                                 double q);

void   filter_chain_reset(filter_chain_t *chain);
double filter_chain_process(filter_chain_t *chain, double x);

#endif
