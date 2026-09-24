"""PPG pulse-shape features.

extract_ppg_morphology() feeds both models. extract_ppg_morphology_ext() and
compute_apg_ratios() feed the PPG-only model and are copied from its training
script (model_ai_bp PPG/train_export_model.py, unchanged between the export
commit 3e15205 and later revisions). They must stay identical to it:
tests/python/test_feature_parity.py pins their output.
"""

import numpy as np

from scipy.signal import find_peaks

from bpmon_ml.preprocessing.peaks import compute_hr_from_peaks, detect_ppg_peaks

# np.trapezoid chi co tu NumPy >= 2.0; board co the chay numpy cu hon (VD Raspberry Pi
# OS mac dinh) chi co np.trapz (deprecated tu 2.0 nhung van con). Fallback de tuong thich
# ca 2 phia.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz


def normalize_01(x):
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    mn, mx = float(np.min(x)), float(np.max(x))
    if mx - mn < 1e-6:
        return np.zeros_like(x)
    return (x - mn) / (mx - mn)


def pulse_width_at_level(pulse, level, fs):
    x = normalize_01(pulse)
    idx = np.where(x >= level)[0]
    if idx.size < 2:
        return np.nan
    return float(idx[-1] - idx[0]) / fs


def extract_ppg_morphology(ppg, fs):
    ppeaks = detect_ppg_peaks(ppg, fs)
    hr_ppg = compute_hr_from_peaks(ppeaks, fs)
    empty = {"hr_ppg": hr_ppg, "pw25": np.nan, "pw50": np.nan, "pw75": np.nan,
             "area_mean": np.nan, "slope_up_mean": np.nan}
    if len(ppeaks) < 2:
        return empty
    pulses = [ppg[int(ppeaks[i]):int(ppeaks[i + 1])]
              for i in range(len(ppeaks) - 1) if ppeaks[i + 1] - ppeaks[i] > 5]
    if not pulses:
        return empty

    def safe_mean(arr):
        arr = np.asarray(arr, dtype=np.float32)
        return float(np.nanmean(arr)) if arr.size and np.any(np.isfinite(arr)) else np.nan

    pw25, pw50, pw75, areas, slopes = [], [], [], [], []
    for pulse in pulses:
        pw25.append(pulse_width_at_level(pulse, 0.25, fs))
        pw50.append(pulse_width_at_level(pulse, 0.50, fs))
        pw75.append(pulse_width_at_level(pulse, 0.75, fs))
        x_norm = normalize_01(pulse)
        areas.append(float(_trapezoid(x_norm)))
        if len(x_norm) > 3:
            slopes.append(float(np.max(np.gradient(x_norm))))
    return {"hr_ppg": hr_ppg, "pw25": safe_mean(pw25), "pw50": safe_mean(pw50),
            "pw75": safe_mean(pw75), "area_mean": safe_mean(areas),
            "slope_up_mean": safe_mean(slopes)}


def extract_ppg_morphology_ext(ppg, fs):
    """Crest time (pulse foot to the next systolic peak) and reflection index
    (peak of the late half of the foot-to-peak tail, normalized to [0, 1])."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    empty = {"crest_time_mean": np.nan, "crest_time_ratio_mean": np.nan, "reflection_idx_mean": np.nan}
    if len(ppeaks) < 2:
        return empty

    def safe_mean(a):
        a = np.asarray(a, dtype=np.float32)
        return float(np.nanmean(a)) if a.size and np.any(np.isfinite(a)) else np.nan

    crest_times, crest_ratios, refl_idxs = [], [], []
    for i in range(len(ppeaks) - 1):
        s, e = int(ppeaks[i]), int(ppeaks[i + 1])
        if e - s < 10:
            continue
        seg = ppg[s:e]
        foot_rel = int(np.argmin(seg))
        period = e - s
        if period - foot_rel <= 0:
            continue
        crest_time = (period - foot_rel) / fs
        crest_times.append(crest_time)
        crest_ratios.append(crest_time / (period / fs))
        tail = seg[foot_rel:]
        if len(tail) > 5:
            tail_norm = normalize_01(tail)
            late = tail_norm[int(len(tail_norm) * 0.5):]
            if late.size:
                refl_idxs.append(float(np.max(late)))
    return {"crest_time_mean": safe_mean(crest_times),
            "crest_time_ratio_mean": safe_mean(crest_ratios),
            "reflection_idx_mean": safe_mean(refl_idxs)}


def compute_apg_ratios(ppg, fs):
    """b/a, c/a, d/a, e/a of the PPG second derivative (Takazawa a-e waves),
    per pulse from its foot, averaged over the window. The derivative is taken
    over the whole window, not per pulse, exactly as at training time."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    empty = {"apg_ba": np.nan, "apg_ca": np.nan, "apg_da": np.nan, "apg_ea": np.nan}
    if len(ppeaks) < 2:
        return empty
    dppg = np.gradient(ppg)
    d2ppg = np.gradient(dppg)
    ratios = {"b": [], "c": [], "d": [], "e": []}
    labels = ["a", "b", "c", "d", "e"]
    for i in range(len(ppeaks) - 1):
        s, e = int(ppeaks[i]), int(ppeaks[i + 1])
        if e - s < 10:
            continue
        seg = ppg[s:e]
        foot_rel = int(np.argmin(seg))
        foot = s + foot_rel
        seg2 = d2ppg[foot:e]
        if len(seg2) < 8:
            continue
        pk_pos, _ = find_peaks(seg2)
        pk_neg, _ = find_peaks(-seg2)
        events = sorted([(int(idx), 1, float(seg2[idx])) for idx in pk_pos] +
                        [(int(idx), -1, float(seg2[idx])) for idx in pk_neg])
        if not events:
            continue
        # 'a' must be the first positive peak.
        start_i = next((k for k, ev in enumerate(events) if ev[1] == 1), None)
        if start_i is None:
            continue
        seq = events[start_i:start_i + 5]
        if len(seq) < 2:
            continue
        vals = [ev[2] for ev in seq]
        a_val = vals[0]
        if abs(a_val) < 1e-6:
            continue
        for lbl, v in zip(labels[1:1 + len(vals) - 1], vals[1:]):
            ratios[lbl].append(v / a_val)

    def safe_mean(a):
        a = np.asarray(a, dtype=np.float32)
        return float(np.nanmean(a)) if a.size and np.any(np.isfinite(a)) else np.nan

    return {"apg_ba": safe_mean(ratios["b"]), "apg_ca": safe_mean(ratios["c"]),
            "apg_da": safe_mean(ratios["d"]), "apg_ea": safe_mean(ratios["e"])}
