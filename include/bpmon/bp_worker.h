#ifndef BPMON_BP_WORKER_H
#define BPMON_BP_WORKER_H

#include <stddef.h>
#include <sys/types.h>

/*
 * Bridge to the ONNX blood-pressure model.
 *
 * The model ships as ONNX files (model_ai/) whose front-end (band-pass,
 * signal-quality gate, R-peak channel, cuff anchoring) lives in
 * Python/NumPy/SciPy (model_ai/stream.py and the modules it imports).  Rather
 * than reimplement -- and inevitably diverge from -- that front-end in C, the
 * gateway forks model_ai/bp_infer_service.py once and talks to it over a pair
 * of pipes.  One process, one loaded InferenceSession, reused for every
 * window.
 *
 * Wire format, little-endian (peer: bp_infer_service.py):
 *   request : 4 bytes "BPW2", uint32 sample count N, float64 time of the last
 *             sample (CLOCK_MONOTONIC seconds), N float64 ECG, N float64 PPG.
 *             Raw volts, unfiltered, contiguous (BP_WINDOW_SAMPLES, config.h).
 *   response: one text line "<sbp> <dbp> <sbp_pm> <dbp_pm> <status>\n", where
 *             the _pm values are the half-widths of the model's 90 % interval,
 *             or "ERR <message>\n".
 *
 * The tag is there because the two ends are built separately: a gateway left
 * over from before a format change must be told so, not read out of step.
 */

#define BP_REQUEST_TAG "BPW2"

/* Long enough for the refusal reasons, which are logged. */
#define BP_STATUS_LEN 256

typedef struct
{
    double sbp;         /* mmHg */
    double dbp;
    double sbp_pm;      /* half-width of the 90 % interval, mmHg */
    double dbp_pm;

} bp_estimate_t;

typedef struct
{
    pid_t pid;
    int   req_fd;       /* gateway -> python */
    int   resp_fd;      /* python -> gateway */
    int   alive;

} bp_worker_t;

/* Forks the inference service.  `python` and `script` may be NULL to take the
 * BP_PYTHON / BP_SERVICE environment defaults.  Returns 0 on success. */
int  bp_worker_start(bp_worker_t *w, const char *python, const char *script);

/* Sends one stretch of n samples, whose last one was taken at t_end
 * (CLOCK_MONOTONIC seconds), and blocks until the model answers.  Returns 0 on
 * success and fills `est` plus a short status ("calibrated", or
 * "calibrated_lowq"); -1 if the worker died or refused the window, in which
 * case `status` carries the reason and `est` is untouched. */
int  bp_worker_predict(bp_worker_t *w,
                       const double *ecg,
                       const double *ppg,
                       size_t n,
                       double t_end,
                       bp_estimate_t *est,
                       char *status,
                       size_t status_len);

void bp_worker_stop(bp_worker_t *w);

#endif
