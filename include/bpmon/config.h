#ifndef BP_CONFIG_H
#define BP_CONFIG_H

/*
 * Acquisition / inference constants.
 *
 * These MUST stay in sync with model_ai/bp_infer.py (FS, BLOCK).  The ONNX
 * model was trained on 10 s blocks sampled at 125 Hz and its Python front-end
 * rejects any window with a different length, so the sensor client paces
 * itself to exactly BP_FS_HZ.
 */
#define BP_FS_HZ            125.0
#define BP_WINDOW_SECONDS   10
#define BP_WINDOW_SAMPLES   1250    /* BP_FS_HZ * BP_WINDOW_SECONDS */

/* How often a new window is handed to the model, in samples.  The model takes
 * consecutive, NON-overlapping 10 s blocks (model_ai/README.md): its
 * calibration anchor averages the 3 clean blocks nearest the cuff reading, and
 * overlapping windows would make those 3 mostly the same seconds of signal.
 * So one estimate every 10 s. */
#define BP_INFER_STRIDE     BP_WINDOW_SAMPLES

/* Band-pass corners used to condition the signals for storage/plotting only.
 * PPG uses the same 4th-order Butterworth 0.7-10 Hz as the model
 * (model_ai/bp_infer.py), so the stored trace and the model share one spec.
 * The C filter is causal (phase lag); the model's sosfiltfilt is zero-phase,
 * and the model still receives RAW samples, never this output. */
#define ECG_BAND_LO_HZ      0.5
#define ECG_BAND_HI_HZ      40.0
#define PPG_BAND_LO_HZ      0.7
#define PPG_BAND_HI_HZ      10.0

/* Samples discarded while the 0.5 Hz high-pass settles (~4 s).  Without this
 * the first seconds carry a large decaying DC transient from the electrode
 * half-cell potential. */
#define BP_FILTER_WARMUP_SAMPLES 500

/* Defaults overridable through the environment (see README). */
#define BP_PYTHON_ENV       "BP_PYTHON"
#define BP_PYTHON_DEFAULT   "python3"
#define BP_SERVICE_ENV      "BP_SERVICE"
#define BP_SERVICE_DEFAULT  "model_ai/bp_infer_service.py"

#endif
