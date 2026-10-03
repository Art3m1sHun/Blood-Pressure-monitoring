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
 *   response: one text line, one of
 *               "<sbp> <dbp> <status> <sqi> <sqi_ecg> <sqi_ppg>\n"
 *               "REJ <sqi> <sqi_ecg> <sqi_ppg> <reason>\n"
 *               "ERR <message>\n"
 *
 * REJ means the signal quality index (bpmon_ml/preprocessing/quality.py) was
 * below 0.5 and the model was NOT run: there is no estimate for that window.
 * SQIs are in [0, 1]; sqi_ecg is NaN for a model that does not use ECG.
 */

#define BP_STATUS_LEN 64

/* Holds a rejection reason or error message, not just a status word. */
#define BP_REASON_LEN 192

typedef struct
{
    double sqi;         /* whole window: minimum over every check */
    double sqi_ecg;     /* NaN when the model does not use ECG */
    double sqi_ppg;

} bp_sqi_t;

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

/* Sends one window and blocks until the model answers.
 *
 * Returns
 *    0  estimate made: sbp/dbp (mmHg), `sqi` and a short `status`
 *       ("calibrated" or "population") are filled;
 *    1  window rejected by the signal quality index before the model ran:
 *       `sqi` is filled and `status` carries the reason, sbp/dbp untouched;
 *   -1  the worker died or could not use the window: `status` says why.
 * Size `status` with BP_REASON_LEN so a reason is not truncated. */
int  bp_worker_predict(bp_worker_t *w,
                       const double *ecg,
                       const double *ppg,
                       size_t n,
                       double *sbp,
                       double *dbp,
                       bp_sqi_t *sqi,
                       char *status,
                       size_t status_len);

void bp_worker_stop(bp_worker_t *w);

#endif
