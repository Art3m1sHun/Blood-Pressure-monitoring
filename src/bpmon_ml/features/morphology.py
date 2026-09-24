"""PPG pulse-shape features.

extract_ppg_morphology() feeds both models and is validated by the ECG+PPG
path. apg_wave_ratios(), crest_time_features() and reflection_index() are
used by the PPG-only model only and are BEST-EFFORT formulas, not verified
against that model's training pipeline -- see
models/PPG-model/UNVERIFIED_FEATURES.md.
"""

import numpy as np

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


def apg_wave_ratios(pulse, fs):
    """BEST-EFFORT (Takazawa et al. 1998 convention): b/a, c/a, d/a, e/a
    amplitude ratios of the PPG second derivative's five waves within one
    pulse. NOT verified against this model's training-time formula.

    a = the first prominent peak in the early part of the pulse (systolic
    upstroke), b/c/d/e the alternating trough/peak/trough/peak that follow.
    Returns four NaN if fewer than five waves can be located (short/noisy
    pulse) -- the caller averages NaN-safely, matching the rest of this
    module's convention for unreliable per-pulse measurements.
    """
    pulse = np.asarray(pulse, dtype=np.float64)
    if pulse.size < 8:
        return np.nan, np.nan, np.nan, np.nan

    d2 = np.gradient(np.gradient(pulse))

    a_search_end = max(3, int(0.4 * pulse.size))
    a_idx = int(np.argmax(d2[:a_search_end]))
    a = d2[a_idx]
    if a_idx >= pulse.size - 3:
        return np.nan, np.nan, np.nan, np.nan

    def _next_extremum(start, want_max):
        tail = d2[start:]
        if tail.size < 2:
            return None
        idx = int(np.argmax(tail)) if want_max else int(np.argmin(tail))
        return start + idx

    b_idx = _next_extremum(a_idx + 1, want_max=False)
    c_idx = _next_extremum(b_idx + 1, want_max=True) if b_idx is not None else None
    d_idx = _next_extremum(c_idx + 1, want_max=False) if c_idx is not None else None
    e_idx = _next_extremum(d_idx + 1, want_max=True) if d_idx is not None else None

    if None in (b_idx, c_idx, d_idx, e_idx) or abs(a) < 1e-9:
        return np.nan, np.nan, np.nan, np.nan

    b, c, d, e = d2[b_idx], d2[c_idx], d2[d_idx], d2[e_idx]
    return b / a, c / a, d / a, e / a


def crest_time_features(pulse, fs):
    """BEST-EFFORT, standard PPG definition: time from the pulse foot (its
    first sample) to the systolic peak, and that time as a fraction of the
    whole pulse duration. NOT verified against this model's training-time
    formula."""
    pulse = np.asarray(pulse, dtype=np.float64)
    if pulse.size < 3:
        return np.nan, np.nan
    peak_idx = int(np.argmax(pulse))
    crest_time = peak_idx / fs
    duration = pulse.size / fs
    ratio = crest_time / duration if duration > 1e-9 else np.nan
    return crest_time, ratio


def reflection_index(pulse):
    """BEST-EFFORT, standard PPG definition: amplitude of the diastolic
    (reflected) peak relative to the systolic peak, on a pulse normalized to
    [0, 1]. NOT verified against this model's training-time formula.

    Looks for a local minimum (the dicrotic notch) after the systolic peak,
    then the highest point after that notch (the diastolic peak). NaN if no
    such secondary peak stands out (common on a noisy/damped PPG).
    """
    x = normalize_01(pulse)
    if x.size < 6:
        return np.nan
    systolic_idx = int(np.argmax(x))
    tail = x[systolic_idx:]
    if tail.size < 4:
        return np.nan
    notch_idx = systolic_idx + int(np.argmin(tail[1:-1])) + 1
    after_notch = x[notch_idx:]
    if after_notch.size < 2:
        return np.nan
    diastolic = float(np.max(after_notch))
    # A "reflection" that is not actually a local bump above the notch is not
    # a real dicrotic peak -- just the pulse trailing off.
    if diastolic <= x[notch_idx] + 1e-6:
        return np.nan
    return diastolic  # systolic peak is 1.0 after normalize_01, so this IS the ratio.
