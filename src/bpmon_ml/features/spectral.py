"""PPG spectral features for the PPG-only model.

Copied from its training script (model_ai_bp PPG/train_export_model.py,
compute_spectral_features); tests/python/test_feature_parity.py pins it.
"""

import numpy as np
from scipy.signal import welch


def compute_spectral_features(ppg, fs):
    """Welch PSD over the whole spectrum: dominant frequency, energy ratio of
    the +/-0.15 Hz band around 2*f0 to the one around f0, normalized entropy."""
    f, psd = welch(ppg, fs=fs, nperseg=min(256, len(ppg)))
    if psd.sum() <= 0 or not np.isfinite(psd.sum()):
        return {"dom_freq": np.nan, "harmonic_ratio": np.nan, "spectral_entropy": np.nan}
    dom_idx = int(np.argmax(psd))
    dom_freq = float(f[dom_idx])
    band = 0.15

    def band_energy(center):
        m = (f >= center - band) & (f <= center + band)
        return float(psd[m].sum()) if m.any() else 0.0

    e1 = band_energy(dom_freq)
    e2 = band_energy(2 * dom_freq)
    harmonic_ratio = e2 / e1 if e1 > 1e-9 else np.nan
    p = psd / psd.sum()
    p = p[p > 0]
    spectral_entropy = float(-np.sum(p * np.log(p)) / np.log(len(p))) if len(p) > 1 else np.nan
    return {"dom_freq": dom_freq, "harmonic_ratio": harmonic_ratio, "spectral_entropy": spectral_entropy}
