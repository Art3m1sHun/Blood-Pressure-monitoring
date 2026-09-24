"""Pins every intermediate the estimation path produces against a golden file.

The golden file (fixtures/feature_golden.npz) was generated from the code as
it stood *before* board_infer_example.py was split into bpmon_ml.preprocessing
/ features / models. Any difference here means a refactor changed numbers --
the confident-wrong-number failure mode CLAUDE.md warns about -- so the
comparison is bit-for-bit (NaN == NaN) whenever numpy/scipy/onnxruntime are
the versions the golden file was made with.

Run directly:
    python tests/python/test_feature_parity.py
    python tests/python/test_feature_parity.py --regenerate   # deliberate change only
"""

import os
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC_DIR = os.path.join(REPO_ROOT, "src")
MODELS_DIR = os.path.join(REPO_ROOT, "models")
GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "feature_golden.npz")

sys.path.insert(0, SRC_DIR)

FS = 125.0
N = 1250

# Loose tolerance used only when a dependency version differs from the one the
# golden file recorded: float summation order can legitimately change then.
CROSS_VERSION_RTOL = 1e-5
CROSS_VERSION_ATOL = 1e-6

PATIENTS = [
    None,
    {"age": 45.0, "height_cm": 172.0, "weight_kg": 70.0, "gender": "Male"},
    {"age": 30.0, "height_cm": None, "weight_kg": None, "gender": "Female"},
    {"age": None, "height_cm": 160.0, "weight_kg": None, "gender": "Other"},
]


def _api():
    """Every function the parity check exercises, from wherever it lives."""
    from bpmon_ml.features.demographics import extract_demographic_features
    from bpmon_ml.features.ecg_ppg import extract_handcrafted_for_sample
    from bpmon_ml.features.ppg_only import extract_ppg_signal_features
    from bpmon_ml.models.calib_residual import CalibResidualBPPredictor
    from bpmon_ml.preprocessing.filters import preprocess_signals
    from bpmon_ml.preprocessing.peaks import (
        compute_hr_from_peaks,
        detect_ppg_peaks,
        detect_rpeaks,
    )
    from bpmon_ml.preprocessing.quality import (
        assess_ppg_only_signal_quality,
        assess_signal_quality,
        hf_power_fraction,
    )
    from bpmon_ml.serving.infer_service import BPInferenceService

    return dict(locals())


def _pulse_train(fs, n, bpm, pat_s, noise, seed):
    t = np.arange(n) / fs
    period = 60.0 / bpm
    phase = np.mod(t / period, 1.0)
    ppg_phase = np.mod((t - pat_s) / period, 1.0)

    def bump(p, centre, width):
        return np.exp(-((p - centre) ** 2) / (2 * width**2))

    rng = np.random.default_rng(seed)
    ecg = bump(phase, 0.17, 0.010) - 0.18 * bump(phase, 0.20, 0.014)
    ecg = ecg + 0.28 * bump(phase, 0.40, 0.045) + noise * rng.standard_normal(n)
    ppg = bump(ppg_phase, 0.18, 0.055) + 0.32 * bump(ppg_phase, 0.38, 0.070)
    ppg = ppg + noise * rng.standard_normal(n)
    return ecg + 1.62, ppg + 1.62


def windows():
    """Deterministic inputs covering the normal path and the NaN/lowq paths."""
    rng = np.random.default_rng(99)
    t = np.arange(N) / FS

    out = [
        _pulse_train(FS, N, 72.0, 0.22, 0.01, 1),
        _pulse_train(FS, N, 55.0, 0.28, 0.01, 2),
        _pulse_train(FS, N, 110.0, 0.16, 0.05, 3),
        # Pure noise on both channels: spurious peaks, quality gate trips.
        (rng.standard_normal(N), rng.standard_normal(N)),
        # The service's own --selftest input shape.
        (np.sin(2 * np.pi * 1.2 * t) + 0.05 * rng.standard_normal(N),
         np.sin(2 * np.pi * 1.2 * t - 0.3) + 0.05 * rng.standard_normal(N)),
    ]

    # Good PPG, ECG buried in high-frequency noise (the 2026-08-13 dead lead).
    ecg, ppg = _pulse_train(FS, N, 68.0, 0.24, 0.01, 4)
    out.append((ecg + 0.8 * np.sin(2 * np.pi * 30.0 * t) + 0.3 * rng.standard_normal(N), ppg))

    # Almost-flat PPG: no pulses, so the per-pulse features take the NaN path.
    ecg, _ = _pulse_train(FS, N, 80.0, 0.20, 0.01, 5)
    out.append((ecg, 1.62 + 1e-3 * rng.standard_normal(N)))

    return [(np.asarray(e, dtype=np.float64), np.asarray(p, dtype=np.float64)) for e, p in out]


def compute_outputs():
    api = _api()
    pred_ecg = api["CalibResidualBPPredictor"](os.path.join(MODELS_DIR, "PPG-ECG-model"))
    pred_ppg = api["CalibResidualBPPredictor"](os.path.join(MODELS_DIR, "PPG-model"))

    for var in ("BP_CALIB_SBP", "BP_CALIB_DBP", "BP_MODEL_DIR", "BP_PATIENT_AGE",
                "BP_PATIENT_HEIGHT", "BP_PATIENT_WEIGHT", "BP_PATIENT_GENDER"):
        os.environ.pop(var, None)
    svc_ecg = api["BPInferenceService"](os.path.join(MODELS_DIR, "PPG-ECG-model"))
    svc_ppg = api["BPInferenceService"](os.path.join(MODELS_DIR, "PPG-model"))

    out = {}
    ppg_names = None

    for i, (ecg, ppg) in enumerate(windows()):
        k = f"w{i}_"
        ecg_f, ppg_f = api["preprocess_signals"](ecg, ppg, FS)
        out[k + "ecg_f"] = ecg_f
        out[k + "ppg_f"] = ppg_f

        rpeaks = api["detect_rpeaks"](ecg_f, FS)
        ppeaks = api["detect_ppg_peaks"](ppg_f, FS)
        out[k + "rpeaks"] = np.asarray(rpeaks)
        out[k + "ppeaks"] = np.asarray(ppeaks)
        out[k + "hr"] = np.array([api["compute_hr_from_peaks"](rpeaks, FS),
                                  api["compute_hr_from_peaks"](ppeaks, FS)])

        out[k + "feat83"] = api["extract_handcrafted_for_sample"](ecg_f, ppg_f, FS)

        ppg_feats = api["extract_ppg_signal_features"](ppg_f, FS)
        if ppg_names is None:
            ppg_names = sorted(ppg_feats)
        out[k + "feat52"] = np.array([ppg_feats[name] for name in ppg_names], dtype=np.float64)

        ok, reason = api["assess_signal_quality"](ecg_f, ppg_f, FS)
        ok_p, reason_p = api["assess_ppg_only_signal_quality"](ppg_f, FS)
        out[k + "quality"] = np.array([str(ok), reason, str(ok_p), reason_p])
        out[k + "hf"] = np.array([api["hf_power_fraction"](ecg_f, FS)])

        # Both shipped models take demographics, so run every patient through
        # each: [model][calib][patient] -> (sbp, dbp).
        preds = []
        for predictor in (pred_ecg, pred_ppg):
            for calib in ((False, None, None), (True, 118.0, 76.0)):
                for patient in PATIENTS:
                    r = predictor.predict(ecg, ppg, *calib, patient=patient)
                    preds += [r["sbp"], r["dbp"]]
        out[k + "pred"] = np.array(preds)
        out[k + "input_ecg"] = pred_ecg.build_input(ecg, ppg, PATIENTS[1])

        out[k + "service"] = np.array([svc_ecg.predict_window(ecg, ppg),
                                       svc_ppg.predict_window(ecg, ppg)])

    out["ppg_feature_names"] = np.array(ppg_names)

    for j, patient in enumerate(PATIENTS):
        demo = api["extract_demographic_features"](patient, pred_ppg.demo_stats)
        out[f"demo{j}_names"] = np.array(sorted(demo))
        out[f"demo{j}"] = np.array([demo[name] for name in sorted(demo)])

    return out


def _versions():
    import onnxruntime
    import scipy

    return {"numpy": np.__version__, "scipy": scipy.__version__,
            "onnxruntime": onnxruntime.__version__}


def regenerate():
    out = compute_outputs()
    for name, version in _versions().items():
        out["version_" + name] = np.array(version)
    os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
    np.savez_compressed(GOLDEN, **out)
    print(f"wrote {GOLDEN} ({len(out)} arrays)")
    return 0


def main():
    golden = np.load(GOLDEN)
    actual = compute_outputs()

    recorded = {n: str(golden["version_" + n]) for n in _versions()}
    exact = recorded == _versions()
    if not exact:
        print(f"note: golden made with {recorded}, running {_versions()}; "
              f"comparing with rtol={CROSS_VERSION_RTOL}")

    failures = []
    expected_keys = {k for k in golden.files if not k.startswith("version_")}
    if expected_keys != set(actual):
        failures.append(f"key mismatch: missing {sorted(expected_keys - set(actual))}, "
                        f"extra {sorted(set(actual) - expected_keys)}")

    for key in sorted(expected_keys & set(actual)):
        want, got = golden[key], np.asarray(actual[key])
        if want.dtype.kind in "US" or got.dtype.kind in "US":
            same = want.shape == got.shape and bool(np.all(want == got))
        elif want.shape != got.shape:
            same = False
        elif exact:
            same = want.dtype == got.dtype and np.array_equal(want, got, equal_nan=True)
        else:
            same = np.allclose(want, got, rtol=CROSS_VERSION_RTOL,
                               atol=CROSS_VERSION_ATOL, equal_nan=True)
        if not same:
            failures.append(f"{key}: expected {want!r}, got {got!r}")

    print(f"feature parity: {len(expected_keys)} arrays compared "
          f"({'bit-exact' if exact else 'tolerance'})")
    for f in failures:
        print("    FAIL " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(regenerate() if "--regenerate" in sys.argv[1:] else main())
