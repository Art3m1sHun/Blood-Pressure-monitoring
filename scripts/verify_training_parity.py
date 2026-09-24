#!/usr/bin/env python3
"""Check that bpmon_ml computes features exactly as the models' training code.

Loads the feature functions from the training repo (model_ai_bp) at the
commits that exported the deployed models, runs them and bpmon_ml on the same
windows, and compares bit for bit (NaN == NaN).

    python scripts/verify_training_parity.py --train-repo ../model_ai_bp

Run it whenever a model in models/ is replaced or a feature function changes.
Exit status is non-zero on any mismatch.
"""

import argparse
import ast
import glob
import json
import os
import sqlite3
import subprocess
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))
sys.path.insert(0, os.path.join(REPO_ROOT, "tests", "python"))

FS = 125.0

# Commits in model_ai_bp that exported the artifacts in models/ (see
# models/PPG-model/FEATURE_PROVENANCE.md).
PPG_EXPORT_REV = "3e15205"
ECG_PPG_EXPORT_REV = "295a853"


def git_show(repo, rev, path):
    return subprocess.run(["git", "-C", repo, "show", f"{rev}:{path}"],
                          check=True, capture_output=True, text=True).stdout


def load_functions(src):
    """Execute only the top-level function definitions of a training script,
    so its data loading and training never run. Helpers whose default
    arguments need training-only globals are skipped; calling one then fails
    loudly with NameError."""
    ns = {"np": np, "FS": FS}
    exec("from scipy.signal import butter, filtfilt, find_peaks, welch", ns)
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef):
            try:
                exec(ast.get_source_segment(src, node), ns)
            except NameError:
                pass
    return ns


def notebook_code(src):
    cells = json.loads(src)["cells"]
    parts = []
    for cell in cells:
        if cell["cell_type"] != "code":
            continue
        code = "".join(cell["source"])
        try:
            ast.parse(code)
        except SyntaxError:
            continue  # shell magics etc.
        parts.append(code)
    return "\n\n".join(parts)


def windows(train_repo):
    """(name, ecg or None, ppg) raw windows."""
    out = []
    pulsedb = np.load(os.path.join(train_repo, "data-validate", "ppg_signals.npy"))
    for i, ppg in enumerate(pulsedb):
        out.append((f"pulsedb{i}", None, ppg.astype(np.float64)))

    import test_feature_parity
    for i, (ecg, ppg) in enumerate(test_feature_parity.windows()):
        out.append((f"synthetic{i}", ecg, ppg))

    for db in sorted(glob.glob(os.path.join(REPO_ROOT, "data", "raw", "sessions", "*.db"))):
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            rows = con.execute("SELECT ecg, ppg FROM sensor_data ORDER BY id").fetchall()
            con.close()
        except sqlite3.Error as exc:
            print(f"skip {os.path.basename(db)}: {exc}")
            continue
        arr = np.asarray(rows, dtype=np.float64)
        for start in list(range(0, max(0, len(arr) - 1250), 1250 * 6))[:8]:
            w = arr[start:start + 1250]
            if len(w) == 1250 and np.all(np.isfinite(w)) and np.ptp(w[:, 1]) > 1e-6:
                out.append((f"{os.path.basename(db)}@{start}", w[:, 0], w[:, 1]))
    return out


def ppg_feature_names(train):
    names = []
    for prefix in ("ppg", "dppg", "d2ppg"):
        names += train["_stats_names"](prefix)
    return names + [
        "apg_ba", "apg_ca", "apg_da", "apg_ea",
        "hr_ppg", "pw25", "pw50", "pw75", "area_mean", "slope_up_mean",
        "crest_time_mean", "crest_time_ratio_mean", "reflection_idx_mean",
        "pp_mean", "pp_std", "pp_rmssd",
        "dom_freq", "harmonic_ratio", "spectral_entropy",
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--train-repo", default=os.path.join(os.path.dirname(REPO_ROOT), "model_ai_bp"))
    ap.add_argument("--ppg-rev", default=PPG_EXPORT_REV)
    ap.add_argument("--ecg-ppg-rev", default=ECG_PPG_EXPORT_REV)
    args = ap.parse_args()

    from bpmon_ml.features.demographics import extract_demographic_features
    from bpmon_ml.features.ecg_ppg import extract_handcrafted_for_sample
    from bpmon_ml.features.ppg_only import extract_ppg_signal_features
    from bpmon_ml.preprocessing.filters import butter_bandpass_filter, preprocess_signals

    t_ppg = load_functions(git_show(args.train_repo, args.ppg_rev, "PPG/train_export_model.py"))
    t_ecg = load_functions(notebook_code(
        git_show(args.train_repo, args.ecg_ppg_rev, "ECG_PPG_Calibrated_Model_FINAL.ipynb")))
    names = ppg_feature_names(t_ppg)
    failures = 0

    data = windows(args.train_repo)
    ppg_bad = {}
    for name, _, ppg in data:
        ppg_f = butter_bandpass_filter(ppg, 0.5, 8.0, fs=FS).astype(np.float32)
        d = extract_ppg_signal_features(ppg_f, FS)
        ours = np.asarray([d[n] for n in names], dtype=np.float32)
        theirs = t_ppg["extract_ppg_only_features"](t_ppg["preprocess_ppg"](ppg))
        for j, fname in enumerate(names):
            if not np.array_equal(ours[j:j + 1], theirs[j:j + 1], equal_nan=True):
                ppg_bad.setdefault(fname, []).append((name, float(ours[j]), float(theirs[j])))
    print(f"PPG-model signal features ({len(names)}) on {len(data)} windows: "
          f"{len(ppg_bad)} feature(s) differ")
    for fname, cases in ppg_bad.items():
        n, a, b = cases[0]
        print(f"  {fname:24} {len(cases)}/{len(data)}  e.g. {n}: ours={a:.6g} training={b:.6g}")
    failures += len(ppg_bad)

    ecg_windows = [(n, e, p) for n, e, p in data if e is not None]
    ecg_bad = 0
    for name, ecg, ppg in ecg_windows:
        e_f, p_f = preprocess_signals(ecg, ppg, FS)
        ours = extract_handcrafted_for_sample(e_f, p_f, FS)
        te, tp, _ = t_ecg["preprocess_signals"](ecg, ppg, np.zeros_like(ecg))
        theirs = np.asarray(t_ecg["extract_handcrafted_for_sample"](te, tp), dtype=np.float32)
        if not np.array_equal(ours, theirs, equal_nan=True):
            ecg_bad += 1
            print(f"  ECG+PPG mismatch in {name}")
    print(f"PPG-ECG-model features (83) on {len(ecg_windows)} windows: {ecg_bad} mismatching window(s)")
    failures += ecg_bad

    # Demographics: training transform_demo() is inline in the PPG script at
    # the export commit and takes fit_demo_stats()-style keys (Python floats).
    stats = np.load(os.path.join(REPO_ROOT, "models", "PPG-model", "preprocessing_stats.npz"))
    demo_stats = {k: float(stats[k]) for k in stats.files if k.startswith("demo_")}
    fit_style = {k[len("demo_"):]: v for k, v in demo_stats.items()}
    to_mf = {"Male": "M", "Female": "F"}
    cases = [
        None,
        {"age": 45.0, "height_cm": 172.0, "weight_kg": 70.0, "gender": "Male"},
        {"age": 30.0, "height_cm": None, "weight_kg": None, "gender": "Female"},
        {"age": 50.0, "height_cm": 160.0, "weight_kg": 55.0, "gender": "Other"},
        {"age": None, "height_cm": 160.0, "weight_kg": 60.0, "gender": "Female"},
        {"age": 61.0, "height_cm": None, "weight_kg": None, "gender": None},
    ]
    demo_names = ["age_z", "has_age", "gender", "bmi_z", "height_z", "weight_z", "has_body"]
    demo_bad = 0
    for case in cases:
        c = case or {}
        h, w = c.get("height_cm"), c.get("weight_kg")
        bmi = w / (h / 100.0) ** 2 if h and w else np.nan
        raw5 = np.array([[np.nan if c.get("age") is None else c["age"],
                          t_ppg["_gender_to_float"](to_mf.get(c.get("gender"))),
                          bmi,
                          np.nan if h is None else h,
                          np.nan if w is None else w]], dtype=np.float32)
        theirs = t_ppg["transform_demo"](raw5, fit_style)[0]
        d = extract_demographic_features(case, demo_stats)
        ours = np.asarray([d[n] for n in demo_names], dtype=np.float32)
        if not np.array_equal(ours, theirs):
            demo_bad += 1
            print(f"  demographics mismatch for {case}: ours={ours} training={theirs}")
    print(f"PPG-model demographics: {demo_bad}/{len(cases)} case(s) differ")
    failures += demo_bad

    print("OK: identical to training code" if not failures else "MISMATCH")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
