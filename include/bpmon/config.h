#ifndef BP_CONFIG_H
#define BP_CONFIG_H

/*
 * Acquisition / inference constants.
 *
 * These MUST stay in sync with "fs_hz"/"window_seconds" in every
 * models/<model-dir>/feature_order.json (see BP_MODEL_DIR in
 * src/bpmon_ml/serving/infer_service.py) -- all shipped models share 125 Hz/10 s.
 * The ONNX model was trained on 10 s windows sampled at
 * 125 Hz and its Python front-end rejects any window with a different length,
 * so the sensor client paces itself to exactly BP_FS_HZ.
 */
#define BP_FS_HZ            125.0
#define BP_WINDOW_SECONDS   10
#define BP_WINDOW_SAMPLES   1250    /* BP_FS_HZ * BP_WINDOW_SECONDS */

/* How often a new window is handed to the model, in samples (250 = every 2 s).
 * Windows overlap; a full 10 s of history backs every estimate. */
#define BP_INFER_STRIDE     250

/* Band-pass corners used to condition the signals for storage/plotting.
 * Identical to the bands the model applies internally (see
 * src/bpmon_ml/preprocessing/filters.py::preprocess_signals) so what the operator
 * sees on screen matches what the model actually consumes. */
#define ECG_BAND_LO_HZ      0.5
#define ECG_BAND_HI_HZ      40.0
#define PPG_BAND_LO_HZ      0.5
#define PPG_BAND_HI_HZ      8.0

/* Samples discarded while the 0.5 Hz high-pass settles (~4 s).  Without this
 * the first seconds carry a large decaying DC transient from the electrode
 * half-cell potential. */
#define BP_FILTER_WARMUP_SAMPLES 500

/* Defaults overridable through the environment (see README). */
#define BP_PYTHON_ENV       "BP_PYTHON"
#define BP_PYTHON_DEFAULT   "python3"
#define BP_SERVICE_ENV      "BP_SERVICE"
#define BP_SERVICE_DEFAULT  "src/bpmon_ml/serving/infer_service.py"

#endif
