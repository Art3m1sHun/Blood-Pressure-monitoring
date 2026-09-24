"""R-peak and PPG systolic-peak detection on band-passed signals.

Plain threshold detectors with no fallback: on a noisy lead they lock onto
noise and still return a plausible-looking peak train. That is why
preprocessing.quality exists -- see its module comment.
"""

import numpy as np
from scipy.signal import find_peaks


def detect_rpeaks(ecg, fs):
    distance = int(0.3 * fs)
    height = np.mean(ecg) + 0.5 * np.std(ecg)
    peaks, _ = find_peaks(ecg, distance=distance, height=height)
    return peaks


def detect_ppg_peaks(ppg, fs):
    distance = int(0.3 * fs)
    height = np.mean(ppg) + 0.3 * np.std(ppg)
    peaks, _ = find_peaks(ppg, distance=distance, height=height)
    return peaks


def compute_hr_from_peaks(peaks, fs):
    if len(peaks) < 2:
        return np.nan
    rr = np.diff(peaks) / fs
    if np.any(rr <= 0):
        return np.nan
    return float(60.0 / np.mean(rr))
