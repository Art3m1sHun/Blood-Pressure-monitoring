"""Zero-phase band-pass filtering, exactly as at training time.

The model sees RAW samples from the gateway and filters them here. The C
band-pass (src/dsp/signal_filter.c) is for storage and the plot only; feeding
its output in here would filter twice and distort amplitude and phase.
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
