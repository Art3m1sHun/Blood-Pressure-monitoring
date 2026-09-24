"""Signal quality gate, applied to band-passed windows before trusting a reading.

detect_rpeaks() thresholds at mean + 0.5*std with no fallback. On a noisy or
detached ECG lead it locks onto noise and P/T waves instead of the R wave,
which does not produce NaN -- it produces a plausible-looking peak train.
The PAT and HRV features are then simply wrong, the model still returns a
confident number, and nothing anywhere says so.

Observed on real hardware 2026-08-13: the ECG lead carried 82% of its power
above 15 Hz and the two channels disagreed on heart rate by a factor of
~2.9 (ECG 139 bpm, PPG 48 bpm), yet the service happily reported 118-125/78.

Both channels watch the same heart, so their rates must agree. When they do
not, the estimate is reported with a "_lowq" status rather than suppressed:
the operator decides, but is never left thinking a bad reading was a good one.

Rate agreement alone does not catch pure noise: with a 0.3 s refractory
distance the peak detectors find ~120-140 "beats" per minute in noise on
either channel, so two noise channels agree. A heartbeat is periodic and
noise is not, so each channel the model uses must also show a clear
autocorrelation peak at a heart-rate lag (periodicity()).
"""

import numpy as np

from bpmon_ml.preprocessing.peaks import (
    compute_hr_from_peaks,
    detect_ppg_peaks,
    detect_rpeaks,
)

# Fractional disagreement between the two channel rates that we accept.
HR_AGREEMENT_TOLERANCE = 0.25

# Share of 0.5-40 Hz power above 15 Hz beyond which an ECG lead is noise, not
# signal. A clean lead puts most of its energy in the 4-15 Hz QRS band.
ECG_HF_POWER_LIMIT = 0.60

# Minimum normalized autocorrelation peak at a 40-200 bpm lag. Measured
# 2026-09-24 on band-passed windows: white/pink/brown noise reach at most
# 0.14/0.24/0.54 on ECG and 0.27/0.36/0.54 on PPG (500 windows each); the 30
# PulseDB training PPG windows have median 0.88, 10th percentile 0.80 (one
# irregular-rhythm window at 0.37 is flagged, which is acceptable: its beat
# features are unreliable too); clean synthetic/simulated signals 0.75-0.93.
PERIODICITY_MIN = 0.60
PERIODICITY_BPM = (40.0, 200.0)


def hf_power_fraction(x, fs, split_hz=15.0, lo_hz=0.5, hi_hz=40.0):
    """Fraction of in-band power sitting above split_hz."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()

    freqs = np.fft.rfftfreq(x.size, 1.0 / fs)
    power = np.abs(np.fft.rfft(x)) ** 2

    in_band = (freqs >= lo_hz) & (freqs <= hi_hz)
    total = power[in_band].sum()

    if total <= 0:
        return 1.0

    return float(power[in_band & (freqs > split_hz)].sum() / total)


def periodicity(x, fs, lo_bpm=PERIODICITY_BPM[0], hi_bpm=PERIODICITY_BPM[1]):
    """Highest normalized autocorrelation at a lag between 60/hi_bpm and
    60/lo_bpm seconds: ~1 for a regular pulse train, near 0 for noise."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    energy = float(np.dot(x, x))
    if energy <= 0:
        return 0.0
    lo = max(1, int(fs * 60.0 / hi_bpm))
    hi = min(x.size - 1, int(fs * 60.0 / lo_bpm))
    if hi < lo:
        return 0.0
    ac = np.correlate(x, x, mode="full")[x.size - 1:] / energy
    return float(np.max(ac[lo:hi + 1]))


def _periodicity_problem(x, fs, channel, hint):
    p = periodicity(x, fs)
    if p < PERIODICITY_MIN:
        return (f"{channel} shows no regular heartbeat "
                f"(periodicity {p:.2f} < {PERIODICITY_MIN:.2f}; {hint})")
    return None


def assess_signal_quality(ecg_f, ppg_f, fs):
    """Returns (ok, reason) for a pair of already band-passed signals."""
    hr_ecg = compute_hr_from_peaks(detect_rpeaks(ecg_f, fs), fs)
    hr_ppg = compute_hr_from_peaks(detect_ppg_peaks(ppg_f, fs), fs)

    if not np.isfinite(hr_ecg):
        return False, "no R-peaks detected (check ECG electrodes)"

    if not np.isfinite(hr_ppg):
        return False, "no PPG pulses detected (check the PPG sensor)"

    hf = hf_power_fraction(ecg_f, fs)
    if hf > ECG_HF_POWER_LIMIT:
        return False, f"ECG is {100 * hf:.0f}% high-frequency noise (check the lead)"

    for problem in (_periodicity_problem(ecg_f, fs, "ECG", "check ECG electrodes"),
                    _periodicity_problem(ppg_f, fs, "PPG", "check the PPG sensor")):
        if problem:
            return False, problem

    disagreement = abs(hr_ecg - hr_ppg) / max(hr_ppg, 1e-6)
    if disagreement > HR_AGREEMENT_TOLERANCE:
        return False, (
            f"ECG and PPG disagree on heart rate "
            f"({hr_ecg:.0f} vs {hr_ppg:.0f} bpm)"
        )

    return True, ""


def assess_ppg_only_signal_quality(ppg_f, fs):
    """Same idea as assess_signal_quality, but for models/PPG-model: no ECG
    is used by that model, so requiring working ECG electrodes to pass this
    gate would defeat the point of a PPG-only model. Checks PPG pulses only.
    """
    hr_ppg = compute_hr_from_peaks(detect_ppg_peaks(ppg_f, fs), fs)

    if not np.isfinite(hr_ppg):
        return False, "no PPG pulses detected (check the PPG sensor)"

    problem = _periodicity_problem(ppg_f, fs, "PPG", "check the PPG sensor")
    if problem:
        return False, problem

    return True, ""
