"""Third model input: time since the latest R peak that is at least D_MIN samples old (experiments 60, 60c).

At the PPG upslope this value equals the pulse arrival time minus D_MIN. Peaks are found within the window; before the
first usable one they are extrapolated with the median RR interval.
"""
from __future__ import annotations

import numpy as np

from sqi import r_peaks

D_MIN, CAP = 50, 150


def peaks(ecg: np.ndarray) -> np.ndarray:
    """ecg: filtered (min-max scaled) 10 s window."""
    sd = ecg.std()
    if sd < 1e-9:
        return np.empty(0, int)
    e = (ecg - ecg.mean()) / sd
    if np.mean(e ** 3) < -0.5:
        e = -e
    return r_peaks(e)


def channel(r: np.ndarray, length: int) -> np.ndarray:
    """r: sorted peak positions, may lie outside [0, length)."""
    if len(r) < 2:
        return np.zeros(length, np.float32)
    rr = max(int(np.median(np.diff(r))), 30)
    first = int(r[0])
    before = np.arange(first - rr, first - D_MIN - length - rr, -rr)[::-1]
    p = np.concatenate([before, r])
    n = np.arange(length)
    i = np.searchsorted(p, n - D_MIN, side="right") - 1
    return np.clip((n - p[i] - D_MIN) / CAP, 0.0, 1.0).astype(np.float32)


def add_channel(x: np.ndarray) -> np.ndarray:
    """x: (1, 2, L) from preprocess.make_input -> (1, 3, L)."""
    c = channel(peaks(x[0, 0].astype(np.float64)), x.shape[2])
    return np.concatenate([x, c[None, None]], 1).astype(np.float32)
