#ifndef BPMON_BP_WORKER_H
#define BPMON_BP_WORKER_H

#include <stddef.h>
#include <sys/types.h>

/*
 * Bridge to the ONNX blood-pressure model.
 *
 * The model ships as two .onnx files whose feature front-end (band-pass +
 * 83 hand-crafted features) lives in Python/NumPy/SciPy.  Rather than
 * reimplement -- and inevitably diverge from -- that front-end in C, the
 * gateway forks src/bpmon_ml/serving/infer_service.py once and talks to it over a pair
 * of pipes.  One process, one loaded InferenceSession, reused for every
 * window.
 *
 * Wire format (see infer_service.py for the peer implementation):
 *   request : uint32 little-endian sample count, then N float64 ECG,
 *             then N float64 PPG -- all raw, unfiltered.
 *   response: one text line "<sbp> <dbp> <status>\n", or "ERR <message>\n".
 */

#define BP_STATUS_LEN 64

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

/* Sends one window and blocks until the model answers.  Returns 0 on success
 * and fills the sbp/dbp out-params (mmHg) plus a short status ("calibrated" or
 * "population"); -1 if the worker died or rejected the window, in which case
 * `status` carries the reason. */
int  bp_worker_predict(bp_worker_t *w,
                       const double *ecg,
                       const double *ppg,
                       size_t n,
                       double *sbp,
                       double *dbp,
                       char *status,
                       size_t status_len);

void bp_worker_stop(bp_worker_t *w);

#endif
