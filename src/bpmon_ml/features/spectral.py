"""PPG spectral features for the PPG-only model.

BEST-EFFORT, not verified against that model's training pipeline -- see
models/PPG-model/UNVERIFIED_FEATURES.md.
"""

import numpy as np


def spectral_features(ppg, fs, lo_hz=0.5, hi_hz=3.5):
    """BEST-EFFORT: dominant frequency, first-harmonic power ratio, and
    spectral entropy of the PPG spectrum within a plausible heart-rate band.
    NOT verified against this model's training-time formula. Same
    rfft-based approach as preprocessing.quality.hf_power_fraction, for
    consistency of style.
    """
    x = np.asarray(ppg, dtype=np.float64)
    x = x - x.mean()

    freqs = np.fft.rfftfreq(x.size, 1.0 / fs)
    power = np.abs(np.fft.rfft(x)) ** 2

    in_band = (freqs >= lo_hz) & (freqs <= hi_hz)
    if not np.any(in_band) or power[in_band].sum() <= 0:
        return np.nan, np.nan, np.nan

    band_freqs = freqs[in_band]
    band_power = power[in_band]

    dom_idx = int(np.argmax(band_power))
    dom_freq = float(band_freqs[dom_idx])

    harmonic_freq = 2.0 * dom_freq
    harmonic_idx = int(np.argmin(np.abs(freqs - harmonic_freq)))
    fundamental_power = float(band_power[dom_idx])
    harmonic_power = float(power[harmonic_idx]) if freqs[-1] >= harmonic_freq else np.nan
    harmonic_ratio = (
        harmonic_power / fundamental_power
        if np.isfinite(harmonic_power) and fundamental_power > 1e-12
        else np.nan
    )

    p = band_power / band_power.sum()
    p = p[p > 0]
    spectral_entropy = float(-np.sum(p * np.log(p)) / np.log(p.size)) if p.size > 1 else np.nan

    return dom_freq, harmonic_ratio, spectral_entropy
