#ifndef BP_CONFIG_H
#define BP_CONFIG_H

/*
 * Acquisition / inference constants.
 *
 * The model scores one 10 s window of raw ECG + PPG at 125 Hz, but its
 * zero-phase filters also need the signal around that window.  Each request is
 * therefore one contiguous, self-contained 22 s stretch:
 *
 *     10 s past context | 10 s window | 1 s look-ahead
 *     + up to 1 s more history, for the PPG delay in model_ai/device.json
 *
 * These MUST cover what the Python front-end asks for (model_ai/stream.py:
 * PAST, WIN, AHEAD); it refuses anything shorter, so a mismatch means every
 * window is refused.  tests/python/test_bp_model.py compares the two.
 */
#define BP_FS_HZ            125.0
#define BP_WINDOW_SAMPLES   2750    /* 22 s at BP_FS_HZ: one request */

/* How often a stretch is handed to the model, in samples.  10 s, so the scored
 * windows are consecutive and do not overlap, although the stretches do. */
#define BP_INFER_STRIDE     1250

/* How far the sensor may fall behind its 8 ms schedule before the missing time
 * is reported as a GAP.  Below this it catches up, so the stream stays at
 * BP_FS_HZ on average.  Measured with the OLED on the same 100 kHz I2C bus:
 * 68 ms at worst over 9 min, so 200 ms does not fire in normal running. */
#define BP_STALL_LIMIT_SAMPLES 25

/* Band-pass corners used to condition the signals for storage/plotting only.
 * PPG uses the 4th-order Butterworth 0.7-10 Hz of the model's quality check
 * (model_ai/sqi.py); the model input itself is filtered differently, by
 * model_ai/preprocess.py.  Like there it is zero-phase (bpmon/zero_phase.h),
 * so ECG and PPG keep their relative timing.  The model receives RAW samples,
 * never this output. */
/* ECG corners chosen on real ECG (PulseDB window set, 60 windows of one
 * subject, 125 Hz) with baseline wander, 50 Hz hum, EMG and aliased 25 Hz hum
 * added: 0.67-30 Hz left ~40 % less noise than 0.5-40 Hz and found the R peaks
 * far more reliably (F1 0.995 vs 0.915) for ~1 % distortion of a clean ECG.
 * 0.67 Hz is the AHA monitoring high-pass; 25 Hz cut more noise but distorted
 * twice as much.  Validated on ICU ECG plus synthetic noise, NOT on this
 * sensor's own noise (no electrodes were attached yet) -- re-check once real
 * ECG is available. */
#define ECG_BAND_LO_HZ      0.67
#define ECG_BAND_HI_HZ      30.0

/* Mains notch on the stored ECG.  Vietnam is 50 Hz (60 Hz in the Americas);
 * set 0 to disable.  The 40 Hz low-pass already takes ~46 dB off 50 Hz after
 * the forward-backward pass (bilinear warping puts 50 Hz at twice the corner
 * in analogue terms at fs = 125 Hz), so this notch is a safety margin for
 * strong hum, not a fix for a visible problem.  Q = 30 gives a ~1.7 Hz wide
 * notch, narrow enough not to touch QRS energy.  Storage/plot only: the model
 * gets raw samples.  Harmonics (100 Hz) alias into the band at 125 Hz sampling
 * and cannot be removed here; that needs an analogue anti-alias stage. */
#define ECG_NOTCH_HZ        50.0
#define ECG_NOTCH_Q         30.0

/* ECG lead-off / saturation detector (bpmon/ecg_quality.h).  Raw volts from
 * the ADS1115 at +/-4.096 V; the AD8232 output swings 0 V to ~3.2 V, a real
 * ECG sits near mid-supply (~1.6 V).  Measured with the electrodes off: rails
 * at 0 V and 3.208 V. */
#define ECG_RAIL_HI_V               3.15
#define ECG_RAIL_LO_V               0.05
#define ECG_RAIL_FRACTION           0.5    /* share of a block at the rails */
#define ECG_FLAT_RANGE_V            0.02   /* peak-to-peak below this = flat */
#define ECG_QUALITY_BLOCK           125    /* samples per decision (1 s)     */
#define ECG_QUALITY_CONFIRM_BLOCKS  3      /* identical blocks before a report */
#define PPG_BAND_LO_HZ      0.7
#define PPG_BAND_HI_HZ      10.0

/* Zero-phase conditioning of the stored traces (see bpmon/zero_phase.h).
 * Each block is filtered forward and backward and only its middle is kept.
 * PAD is the context discarded on each side: the first PAD samples of a
 * stream carry the 0.5 Hz high-pass start-up transient (~4 s), and the same
 * length at the block end absorbs the backward pass's transient.  A block is
 * emitted every HOP samples, so stored and plotted data run PAD to PAD + HOP
 * samples (4-5 s) behind live. */
#define BP_STORE_PAD_SAMPLES 500
#define BP_STORE_HOP_SAMPLES 125

/* Defaults overridable through the environment (see README). */
#define BP_PYTHON_ENV       "BP_PYTHON"
#define BP_PYTHON_DEFAULT   "python3"
#define BP_SERVICE_ENV      "BP_SERVICE"
#define BP_SERVICE_DEFAULT  "model_ai/bp_infer_service.py"

#endif
