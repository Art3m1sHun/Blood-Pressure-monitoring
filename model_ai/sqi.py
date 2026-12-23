"""Signal quality checks for one 10 s window of raw 125 Hz ECG and PPG. Needs numpy and scipy only.

The PPG part (filter, indices and thresholds) is inherited from Blood-pressure-estimate/PPG-only (preprocessing/sqi.py,
deploy/bp_infer.py); the R-peak detector comes from its ECG-v2 package. The ECG checks and the rail check are new here.
The checks only decide whether a window is usable: they do not change the model input.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt, welch
from scipy.stats import skew

FS = 125
WIN = 1250
SOS_PPG_SQI = butter(4, (0.7, 10.0), btype="band", fs=FS, output="sos")
SOS_ECG = butter(4, (0.5, 40.0), btype="band", fs=FS, output="sos")
SOS_QRS = butter(4, (5.0, 25.0), btype="band", fs=FS, output="sos")
TH = dict(rail_max=0.05, ppg_skew_min=0.0, ppg_tsqi_min=0.8, ppg_snr_min=0.3, hr=(40.0, 180.0),
          ecg_tsqi_min=0.6, hr_diff_max=15.0)


def rail_fraction(x: np.ndarray) -> float:
    """Share of samples sitting exactly at the window minimum or maximum (clipping, stuck sensor)."""
    return float(np.mean((x == x.max()) | (x == x.min())))


def ppg_indices(w: np.ndarray) -> dict:
    """w: filtered PPG window."""
    amp = np.percentile(w, 95) - np.percentile(w, 5)
    peaks, _ = find_peaks(w, distance=int(0.3 * FS), prominence=0.3 * amp)
    hr = float(60.0 * FS / np.median(np.diff(peaks))) if len(peaks) >= 2 else 0.0
    ts = 0.0
    if len(peaks) >= 3:
        half = int(np.median(np.diff(peaks)) // 2)
        beats = np.array([w[p - half:p + half] for p in peaks if p - half >= 0 and p + half <= len(w)])
        if len(beats) >= 2:
            tmpl = beats.mean(0)
            ts = float(np.nanmean([np.corrcoef(b, tmpl)[0, 1] for b in beats]))
    snr = 0.0
    if hr > 0:
        f, p = welch(w, fs=FS, nperseg=min(len(w), 512))
        band = (f >= 0.5) & (f <= 10)
        sig = np.zeros_like(f, bool)
        for k in (1, 2, 3):
            sig |= np.abs(f - k * hr / 60.0) <= 0.2
        tot = p[band].sum()
        snr = float(p[band & sig].sum() / tot) if tot > 0 else 0.0
    return dict(ppg_skew=float(skew(w)), ppg_tsqi=ts, ppg_snr=snr, ppg_hr=hr)


def r_peaks(e: np.ndarray) -> np.ndarray:
    """e: filtered ECG with positive R waves."""
    energy = np.convolve(sosfiltfilt(SOS_QRS, e) ** 2, np.ones(19) / 19, "same")
    pk, _ = find_peaks(energy, distance=int(0.3 * FS), height=0.35 * np.percentile(energy, 98))
    return np.array([max(p - 10, 0) + int(np.argmax(e[max(p - 10, 0):p + 11])) for p in pk], int)


def ecg_indices(w: np.ndarray) -> dict:
    """w: filtered ECG window."""
    sd = w.std()
    if sd < 1e-12:
        return dict(ecg_tsqi=0.0, ecg_hr=0.0)
    e = (w - w.mean()) / sd
    if np.mean(e ** 3) < 0:
        e = -e
    r = r_peaks(e)
    hr = float(60.0 * FS / np.median(np.diff(r))) if len(r) >= 2 else 0.0
    half = int(0.1 * FS)
    beats = np.array([e[p - half:p + half] for p in r if p - half >= 0 and p + half <= len(e)])
    ts = 0.0
    if len(beats) >= 3:
        tmpl = np.median(beats, 0)
        ts = float(np.nanmean([np.corrcoef(b, tmpl)[0, 1] for b in beats]))
    return dict(ecg_tsqi=ts, ecg_hr=hr)


def assess(ecg_buf: np.ndarray, ppg_buf: np.ndarray, lookahead: int) -> tuple[list[str], dict]:
    """Buffers as for preprocess.make_input. Returns (list of failed checks, indices); empty list means usable."""
    n = len(ecg_buf)
    cut = slice(n - lookahead - WIN, n - lookahead)
    info: dict = {}
    for name, x in (("ecg", ecg_buf), ("ppg", ppg_buf)):
        x = np.asarray(x, np.float64)
        if not np.isfinite(x).all():
            return [f"{name}_missing_samples"], info
        if np.ptp(x[cut]) <= 0:
            return [f"{name}_flat"], info
        info[f"{name}_rail"] = rail_fraction(x[cut])
    info.update(ppg_indices(sosfiltfilt(SOS_PPG_SQI, np.asarray(ppg_buf, np.float64))[cut]))
    info.update(ecg_indices(sosfiltfilt(SOS_ECG, np.asarray(ecg_buf, np.float64))[cut]))
    lo, hi = TH["hr"]
    bad = []
    if info["ecg_rail"] >= TH["rail_max"]:
        bad.append("ecg_clipped")
    if info["ppg_rail"] >= TH["rail_max"]:
        bad.append("ppg_clipped")
    if not info["ppg_skew"] > TH["ppg_skew_min"]:
        bad.append("ppg_shape_or_inverted")
    if not info["ppg_tsqi"] >= TH["ppg_tsqi_min"]:
        bad.append("ppg_beats_inconsistent")
    if not info["ppg_snr"] >= TH["ppg_snr_min"]:
        bad.append("ppg_noisy")
    if not lo <= info["ppg_hr"] <= hi:
        bad.append("ppg_heart_rate")
    if not lo <= info["ecg_hr"] <= hi:
        bad.append("ecg_heart_rate")
    if not info["ecg_tsqi"] >= TH["ecg_tsqi_min"]:
        bad.append("ecg_beats_inconsistent")
    if abs(info["ecg_hr"] - info["ppg_hr"]) > TH["hr_diff_max"]:
        bad.append("heart_rate_mismatch")
    return bad, info
