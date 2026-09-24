"""Pulse arrival time: R-peak to the next PPG systolic peak."""

import numpy as np

from bpmon_ml.preprocessing.peaks import detect_ppg_peaks, detect_rpeaks


def compute_pat_features(ecg, ppg, fs):
    rpeaks = detect_rpeaks(ecg, fs)
    ppeaks = detect_ppg_peaks(ppg, fs)
    pats = []
    j = 0
    for pp in ppeaks:
        while j + 1 < len(rpeaks) and rpeaks[j + 1] < pp:
            j += 1
        if j < len(rpeaks) and rpeaks[j] < pp:
            pats.append((pp - rpeaks[j]) / fs)
    if not pats:
        return {"pat_mean": np.nan, "pat_std": np.nan, "pat_median": np.nan, "num_pat": 0.0}
    pats = np.asarray(pats, dtype=np.float32)
    return {"pat_mean": float(np.mean(pats)), "pat_std": float(np.std(pats)),
            "pat_median": float(np.median(pats)), "num_pat": float(len(pats))}
