"""Turn unfiltered 125 Hz ECG/PPG into the model input. Needs only numpy and scipy.

The filters were identified from the training data: applied to PulseDB *_Record signals they reproduce *_Record_F, and
per-window min-max of that equals ECG_F / PPG_F (see tests/test_deploy.py):
  ECG: 4th-order Butterworth band-pass 0.5-40 Hz, zero phase
  PPG: 4th-order Chebyshev II band-pass 0.5-8 Hz, 20 dB, zero phase
Zero-phase filtering needs samples after the window to be exact near its right edge, so the device filters a longer
buffer [past context | 10 s window | look-ahead] and cuts the window out afterwards.
"""
from __future__ import annotations

from fractions import Fraction

import numpy as np
from scipy import signal

FS = 125
WIN = 1250
PAST_S = 10.0
LOOKAHEAD_S = 1.0          # experiment 37: mean change of SBP prediction 0.35 mmHg (p95 1.12); 5 s gives 0.01

SOS_ECG = signal.butter(4, [0.5, 40.0], "bandpass", fs=FS, output="sos")
SOS_PPG = signal.cheby2(4, 20, [0.5, 8.0], "bandpass", fs=FS, output="sos")


def resample_to_fs(x: np.ndarray, fs_in: float) -> np.ndarray:
    """Resample a raw sensor signal to 125 Hz (polyphase, with anti-aliasing)."""
    if fs_in == FS:
        return np.asarray(x, np.float64)
    r = Fraction(FS / fs_in).limit_denominator(1000)
    return signal.resample_poly(np.asarray(x, np.float64), r.numerator, r.denominator)


def minmax(x: np.ndarray) -> np.ndarray | None:
    lo, hi = float(x.min()), float(x.max())
    if not np.isfinite(lo + hi) or hi - lo <= 1e-12:
        return None
    return (x - lo) / (hi - lo)


def make_input(ecg_raw: np.ndarray, ppg_raw: np.ndarray, lookahead: int = int(LOOKAHEAD_S * FS)) -> np.ndarray | None:
    """Buffers are 125 Hz, equal length >= WIN + lookahead; the window ends `lookahead` samples before the buffer end.

    Returns float32 (1, 2, 1250) or None if a channel is unusable (non-finite samples or flat line).
    """
    n = len(ecg_raw)
    if len(ppg_raw) != n or n < WIN + lookahead:
        raise ValueError(f"need two equal buffers of at least {WIN + lookahead} samples")
    out = []
    for x, sos in ((ecg_raw, SOS_ECG), (ppg_raw, SOS_PPG)):
        x = np.asarray(x, np.float64)
        if not np.isfinite(x).all() or np.ptp(x) <= 0:
            return None
        w = minmax(signal.sosfiltfilt(sos, x)[n - lookahead - WIN:n - lookahead])
        if w is None:
            return None
        out.append(w)
    return np.stack(out)[None].astype(np.float32)
