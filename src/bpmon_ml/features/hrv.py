"""Inter-beat interval statistics from ECG R-peaks and PPG systolic peaks."""

import numpy as np

from bpmon_ml.preprocessing.peaks import detect_ppg_peaks, detect_rpeaks


def rr_stats(peaks, fs):
    """(mean, std, rmssd, cv) of the inter-beat intervals for one peak train.

    Shared by compute_hrv_features (ECG+PPG model) and
    compute_ppg_hrv_features (PPG-only model) -- same interval statistics,
    just applied to a different peak train.
    """
    if len(peaks) < 3:
        return np.nan, np.nan, np.nan, np.nan
    rr = np.diff(peaks) / fs
    rr = rr[(rr > 0.2) & (rr < 2.5)]
    if len(rr) < 2:
        return np.nan, np.nan, np.nan, np.nan
    rr_mean = float(np.mean(rr))
    rr_std = float(np.std(rr))
    rmssd = float(np.sqrt(np.mean(np.diff(rr) ** 2))) if len(rr) > 2 else np.nan
    cv = rr_std / rr_mean if rr_mean > 1e-6 else np.nan
    return rr_mean, rr_std, rmssd, cv


def compute_hrv_features(ecg, ppg, fs):
    rpeaks = detect_rpeaks(ecg, fs)
    ppeaks = detect_ppg_peaks(ppg, fs)

    rr_mean, rr_std, rmssd, rr_cv = rr_stats(rpeaks, fs)
    pp_mean, pp_std, pp_rmssd, _ = rr_stats(ppeaks, fs)
    return {"rr_mean": rr_mean, "rr_std": rr_std, "rmssd": rmssd, "rr_cv": rr_cv,
            "pp_mean": pp_mean, "pp_std": pp_std, "pp_rmssd": pp_rmssd}


def compute_ppg_hrv_features(ppg, fs):
    """pp_mean/pp_std/pp_rmssd without needing ECG -- the PPG-only model's
    HRV block. Same interval statistics as compute_hrv_features's PPG half."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    pp_mean, pp_std, pp_rmssd, _ = rr_stats(ppeaks, fs)
    return {"pp_mean": pp_mean, "pp_std": pp_std, "pp_rmssd": pp_rmssd}
