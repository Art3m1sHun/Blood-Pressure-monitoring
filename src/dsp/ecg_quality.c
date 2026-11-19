#include <math.h>

#include "bpmon/config.h"
#include "bpmon/ecg_quality.h"

static void begin_block(ecg_quality_t *q)
{
    q->n       = 0;
    q->at_rail = 0;
    q->min     = INFINITY;
    q->max     = -INFINITY;
}

void ecg_quality_init(ecg_quality_t *q)
{
    q->reported         = ECG_Q_OK;
    q->candidate        = ECG_Q_OK;
    q->candidate_blocks = 0;
    begin_block(q);
}

static ecg_quality_state_t classify(const ecg_quality_t *q)
{
    /* Flat first: a constant 0.0 (the IIO sensor sends no ECG) or a value
     * stuck at a rail is "no signal", whichever level it sits at. */
    if(q->max - q->min < ECG_FLAT_RANGE_V)
    {
        return ECG_Q_FLAT;
    }

    /* A real ECG rides near mid-supply and never lives at the rails. */
    if((double)q->at_rail >= ECG_RAIL_FRACTION * (double)q->n)
    {
        return ECG_Q_RAILED;
    }

    return ECG_Q_OK;
}

int ecg_quality_push(ecg_quality_t *q, double ecg)
{
    if(!isfinite(ecg))
    {
        return 0;
    }

    if(ecg < q->min) q->min = ecg;
    if(ecg > q->max) q->max = ecg;

    if(ecg >= ECG_RAIL_HI_V || ecg <= ECG_RAIL_LO_V)
    {
        q->at_rail++;
    }

    if(++q->n < ECG_QUALITY_BLOCK)
    {
        return 0;
    }

    ecg_quality_state_t now = classify(q);
    begin_block(q);

    if(now == q->reported)
    {
        q->candidate        = now;
        q->candidate_blocks = 0;
        return 0;
    }

    if(now == q->candidate)
    {
        q->candidate_blocks++;
    }
    else
    {
        q->candidate        = now;
        q->candidate_blocks = 1;
    }

    if(q->candidate_blocks >= ECG_QUALITY_CONFIRM_BLOCKS)
    {
        q->reported         = now;
        q->candidate_blocks = 0;
        return 1;
    }

    return 0;
}

ecg_quality_state_t ecg_quality_state(const ecg_quality_t *q)
{
    return q->reported;
}

const char *ecg_quality_describe(ecg_quality_state_t state)
{
    switch(state)
    {
        case ECG_Q_FLAT:
            return "ECG has no signal (flat): electrodes off or ECG not connected";
        case ECG_Q_RAILED:
            return "ECG is saturating at the supply rail: electrodes off or poor contact";
        default:
            return "ECG signal looks normal";
    }
}
