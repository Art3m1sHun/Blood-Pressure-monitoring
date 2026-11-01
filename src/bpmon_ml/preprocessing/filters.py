"""Zero-phase band-pass filtering for the ECG+PPG calib_residual model.

These corners (ECG 0.5-40 Hz, PPG 0.5-8 Hz) belong to
bpmon_ml.models.calib_residual. The gateway's model does not use this module:
it is PPG-only and filters at 0.7-10 Hz in model_ai/bp_infer.py.

Input must be RAW samples. The C band-pass (src/dsp/signal_filter.c) is for
storage and the plot only; feeding its output in here would filter twice and
distort amplitude and phase.
"""

import numpy as np
from scipy.signal import butter, filtfilt


def butter_bandpass_filter(x, lowcut, highcut, fs, order=4):
    x = np.asarray(x, dtype=np.float64)
    nyq = 0.5 * fs
    b, a = butter(order, [lowcut / nyq, highcut / nyq], btype="band")
    return filtfilt(b, a, x)


def preprocess_signals(ecg, ppg, fs):
    ecg_f = butter_bandpass_filter(ecg, 0.5, 40.0, fs=fs)
    ppg_f = butter_bandpass_filter(ppg, 0.5, 8.0, fs=fs)
    return ecg_f.astype(np.float32), ppg_f.astype(np.float32)
