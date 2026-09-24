#!/usr/bin/env python3
"""Measure every signal-quality sub-index on noise and on real pulses.

The thresholds in src/bpmon_ml/preprocessing/quality.py are read off this
table, not guessed. Re-run it after touching any sub-index or threshold:

    python scripts/measure_sqi_thresholds.py [--train-repo ../model_ai_bp]

Sources, all 10 s windows at 125 Hz:
  noise    white / pink / brown, 500 windows each, both channels
  pulsedb  30 PulseDB training PPG windows (../model_ai_bp/data-validate)
  sim      the waveform bin/sensor_sim streams, 6 heart rates
  session  data/raw/sessions/*.db -- already band-passed by the C filter and
           of unknown electrode state, so a cross-check only, never a baseline
"""

import argparse
import glob
import os
import sqlite3
import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

from bpmon_ml.preprocessing.filters import preprocess_signals  # noqa: E402
from bpmon_ml.preprocessing.quality import (  # noqa: E402
    ecg_kurtosis,
    hf_power_fraction,
    periodicity,
    ppg_skewness,
    rail_fraction,
)

FS = 125.0
N = 1250


def colored_noise(rng, alpha):
    f = np.fft.rfftfreq(N)
    s = rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size)
    s[1:] /= f[1:] ** (alpha / 2)
    s[0] = 0
    x = np.fft.irfft(s, N)
    return 1.62 + 0.3 * x / np.std(x)


def sim_window(bpm, seed):
    """Same waveform as src/sensor/sensor_sim.c."""
    rng = np.random.default_rng(seed)
    t = np.arange(N) / FS
    period = 60.0 / bpm
    phase = np.mod(t / period, 1.0)
    ppg_phase = np.mod(phase - 0.22 / period, 1.0)

    def bump(p, c, w):
        return np.exp(-((p - c) ** 2) / (2 * w * w))

    ecg = (-0.10 * bump(phase, 0.14, 0.012) + bump(phase, 0.17, 0.010)
           - 0.18 * bump(phase, 0.20, 0.014) + 0.16 * bump(phase, 0.06, 0.030)
           + 0.28 * bump(phase, 0.40, 0.045))
    ppg = bump(ppg_phase, 0.18, 0.055) + 0.32 * bump(ppg_phase, 0.38, 0.070)
    hum = 0.01 * np.sin(2 * np.pi * 50 * t)
    ecg = 1.65 + 0.9 * ecg + 0.02 * (rng.random(N) - 0.5) + hum
    ppg = 1.65 + 0.4 * ppg + 0.02 * (rng.random(N) - 0.5) + hum
    return ecg, ppg


def session_windows(max_per_session=40):
    for path in sorted(glob.glob(os.path.join(REPO, "data/raw/sessions/*.db"))):
        try:
            with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
                rows = conn.execute("SELECT ecg, ppg FROM sensor_data ORDER BY id").fetchall()
        except sqlite3.Error:
            continue
        if len(rows) < N:
            continue
        data = np.asarray(rows, dtype=np.float64)
        starts = range(0, len(data) - N + 1, N)
        for s in list(starts)[:max_per_session]:
            yield os.path.basename(path), data[s:s + N, 0], data[s:s + N, 1]


def ecg_metrics(raw, filt):
    return {
        "kurt": ecg_kurtosis(filt),
        "hf": hf_power_fraction(filt, FS),
        "period": periodicity(filt, FS),
        "rail": rail_fraction(raw),
    }


def ppg_metrics(raw, filt):
    return {
        "skew": ppg_skewness(filt),
        "period": periodicity(filt, FS),
        "rail": rail_fraction(raw),
    }


def summarize(label, rows):
    if not rows:
        return
    keys = rows[0].keys()
    cells = []
    for k in keys:
        v = np.array([r[k] for r in rows])
        cells.append(f"{k} p10/med/p90 {np.percentile(v, 10):6.2f} "
                     f"{np.median(v):6.2f} {np.percentile(v, 90):6.2f} "
                     f"(min {v.min():.2f} max {v.max():.2f})")
    print(f"{label:<22} n={len(rows)}")
    for c in cells:
        print("    " + c)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-repo", default=os.path.join(REPO, "..", "model_ai_bp"))
    args = ap.parse_args()

    rng = np.random.default_rng(2026)

    for kind, alpha in (("white", 0), ("pink", 1), ("brown", 2)):
        e_rows, p_rows = [], []
        for _ in range(500):
            e, p = colored_noise(rng, alpha), colored_noise(rng, alpha)
            ef, pf = preprocess_signals(e, p, FS)
            e_rows.append(ecg_metrics(e, ef))
            p_rows.append(ppg_metrics(p, pf))
        summarize(f"noise {kind} ECG", e_rows)
        summarize(f"noise {kind} PPG", p_rows)

    pulsedb = os.path.join(args.train_repo, "data-validate", "ppg_signals.npy")
    if os.path.exists(pulsedb):
        rows = []
        for ppg in np.load(pulsedb).astype(np.float64):
            _, pf = preprocess_signals(ppg, ppg, FS)
            rows.append(ppg_metrics(ppg, pf))
        summarize("pulsedb PPG", rows)
    else:
        print(f"(no PulseDB windows at {pulsedb})")

    e_rows, p_rows = [], []
    for i, bpm in enumerate((45, 60, 72, 90, 120, 160)):
        e, p = sim_window(bpm, i)
        ef, pf = preprocess_signals(e, p, FS)
        e_rows.append(ecg_metrics(e, ef))
        p_rows.append(ppg_metrics(p, pf))
    summarize("sim ECG", e_rows)
    summarize("sim PPG", p_rows)

    by_session = {}
    for name, e, p in session_windows():
        ef, pf = preprocess_signals(e, p, FS)
        by_session.setdefault(name, ([], []))
        by_session[name][0].append(ecg_metrics(e, ef))
        by_session[name][1].append(ppg_metrics(p, pf))
    for name, (e_rows, p_rows) in by_session.items():
        summarize(f"{name[8:23]} ECG", e_rows)
        summarize(f"{name[8:23]} PPG", p_rows)

    return 0


if __name__ == "__main__":
    sys.exit(main())
