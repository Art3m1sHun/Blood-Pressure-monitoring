"""Signal quality index (SQI): scores each window and rejects bad ones BEFORE
the model runs.

detect_rpeaks() thresholds at mean + 0.5*std with no fallback. On a noisy or
detached ECG lead it locks onto noise and P/T waves instead of the R wave,
which does not produce NaN -- it produces a plausible-looking peak train.
The PAT and HRV features are then simply wrong, the model still returns a
confident number, and nothing anywhere says so.

Observed on real hardware 2026-08-13: the ECG lead carried 82% of its power
above 15 Hz and the two channels disagreed on heart rate by a factor of
~2.9 (ECG 139 bpm, PPG 48 bpm), yet the service happily reported 118-125/78.

Rate agreement alone does not catch pure noise: with a 0.3 s refractory
distance the peak detectors find ~120-140 "beats" per minute in noise on
either channel, so two noise channels agree. A heartbeat is periodic and
noise is not, so each channel the model uses must also show a clear
autocorrelation peak at a heart-rate lag (periodicity()).

Scoring. Every check is a sub-index mapped piecewise-linearly onto [0, 1]
with its rejection threshold at exactly 0.5 (PPG skewness 0.0 -> 0.5). A
channel's SQI is the minimum of its sub-indices, the window's SQI the minimum
over the channels the model uses plus the cross-channel check. So
"SQI >= 0.5" means "every check passed", and the reason given for a rejected
window is its worst sub-index. Since 2026-09-25 a rejected window is not fed to
the model at all (infer_service replies "REJ ..."), so no number exists that
could be mistaken for a measurement. Every threshold below was measured with
scripts/measure_sqi_thresholds.py; re-run it before moving one.
"""

from dataclasses import dataclass, field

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

# Heart rates outside this range are a detector artefact, not a pulse.
HR_RANGE_BPM = (40.0, 200.0)

# Minimum PPG skewness (Elgendi 2016's S-SQI): a pulse rises fast and decays
# slowly, so it skews positive; an inverted or symmetric wave does not.
# Measured 2026-09-25: PulseDB training windows min 0.15 / median 0.72, sim
# 0.92-1.55, hardware windows that pass periodicity negative in 0.8% of 473.
# Noise straddles 0 (white p10/p90 -0.61/+0.53), so skewness does NOT separate
# noise from pulses -- periodicity does that. This only catches an upside-down
# or sinusoidal waveform, which would feed the model wrong pulse morphology.
PPG_SKEW_MIN = 0.0

# Minimum Pearson kurtosis of the ECG (Li & Clifford's kSQI; they use 5).
# Measured 2026-09-25: noise 2.2-4.9 (1500 windows), a sinusoid 1.5, the
# 50 Hz-dominated hardware session 1.7-2.1, simulated ECG 8-19, and the only
# real hardware ECG windows that pass every other check 5.2-6.2 -- too close
# to 5 to use it. 4.0 still separates smooth periodic waves (<3) from QRS
# spikes; noise is left to periodicity.
ECG_KURTOSIS_MIN = 4.0

# Maximum share of raw samples at the window's own min/max (flat line or ADC
# saturation). Measured 2026-09-25: 0.00 on noise, PulseDB and sim; stored
# hardware windows that pass periodicity p99 0.15 (C-filtered, so indicative).
RAIL_FRACTION_MAX = 0.20

# Two ADS1115 LSBs at the +-4.096 V range the sensor uses.
RAIL_TOLERANCE_V = 2 * 4.096 / 32768.0

# A window is accepted when its SQI reaches this, i.e. every check passed.
SQI_ACCEPT = 0.5

# (worst, threshold, good) anchors mapping each sub-index to 0 / 0.5 / 1.
# "good" is roughly the PulseDB/simulated median, so 1.0 means "as clean as
# the training data", not merely "passed".
_ANCHORS = {
    "periodicity": (0.0, PERIODICITY_MIN, 0.85),
    "ppg_skew": (-0.5, PPG_SKEW_MIN, 0.70),
    "ecg_kurtosis": (1.5, ECG_KURTOSIS_MIN, 8.0),
    "ecg_hf": (1.0, ECG_HF_POWER_LIMIT, 0.30),
    "rail": (1.0, RAIL_FRACTION_MAX, 0.02),
    "hr_agreement": (1.0, HR_AGREEMENT_TOLERANCE, 0.05),
}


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


def ppg_skewness(x):
    """Sample skewness of a band-passed PPG window (Elgendi 2016's S-SQI):
    a pulse rises fast and decays slowly, noise is symmetric."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    sd = x.std()
    if sd <= 0:
        return 0.0
    return float(np.mean(x ** 3) / sd ** 3)


def ecg_kurtosis(x):
    """Pearson (not excess) kurtosis of a band-passed ECG window: narrow R
    spikes on a quiet baseline are heavy-tailed, Gaussian noise gives 3."""
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    var = x.var()
    if var <= 0:
        return 0.0
    return float(np.mean(x ** 4) / var ** 2)


def rail_fraction(raw, tol=RAIL_TOLERANCE_V):
    """Share of RAW samples sitting at the window's own minimum or maximum.
    A flat line gives 1.0, a clipped (saturated) signal a large plateau; a
    real waveform touches its extremes only briefly."""
    raw = np.asarray(raw, dtype=np.float64)
    if raw.size == 0:
        return 1.0
    lo, hi = raw.min(), raw.max()
    if hi - lo <= tol:
        return 1.0
    return float(np.mean((raw <= lo + tol) | (raw >= hi - tol)))


def _score(name, value):
    """Map a raw sub-index onto [0, 1], 0.5 exactly at its threshold."""
    worst, threshold, good = _ANCHORS[name]
    if not np.isfinite(value):
        return 0.0
    if worst > good:
        # Lower is better: mirror so np.interp sees increasing x.
        worst, threshold, good, value = -worst, -threshold, -good, -value
    return float(np.interp(value, [worst, threshold, good], [0.0, 0.5, 1.0]))


@dataclass
class QualityReport:
    sqi: float
    sqi_ecg: float  # NaN when the model does not use ECG
    sqi_ppg: float
    accepted: bool
    reason: str  # "" when accepted
    subscores: dict = field(default_factory=dict)  # name -> (score, raw value)


class _Channel:
    """Collects (score, raw value, reason) per check; min score wins."""

    def __init__(self):
        self.checks = []

    def add(self, name, score, value, reason):
        self.checks.append((name, score, value, reason))

    def sqi(self):
        return min(c[1] for c in self.checks) if self.checks else float("nan")


def _hr_check(ch, prefix, peaks, fs, missing_reason):
    hr = compute_hr_from_peaks(peaks, fs)
    lo, hi = HR_RANGE_BPM
    if not np.isfinite(hr):
        ch.add(f"{prefix}_beats", 0.0, hr, missing_reason)
    elif not lo <= hr <= hi:
        ch.add(f"{prefix}_beats", 0.0, hr,
               f"{prefix.upper()} heart rate {hr:.0f} bpm is outside "
               f"{lo:.0f}-{hi:.0f} bpm (detector locked onto noise)")
    else:
        ch.add(f"{prefix}_beats", 1.0, hr, "")
    return hr


def _ppg_channel(ppg_raw, ppg_f, fs):
    ch = _Channel()
    rail = rail_fraction(ppg_raw)
    ch.add("ppg_rail", _score("rail", rail), rail,
           f"PPG is flat or saturated ({100 * rail:.0f}% of samples at the rail; "
           "check the PPG sensor)")
    hr = _hr_check(ch, "ppg", detect_ppg_peaks(ppg_f, fs), fs,
                   "no PPG pulses detected (check the PPG sensor)")
    p = periodicity(ppg_f, fs)
    ch.add("ppg_periodicity", _score("periodicity", p), p,
           f"PPG shows no regular heartbeat (periodicity {p:.2f} < "
           f"{PERIODICITY_MIN:.2f}; check the PPG sensor)")
    s = ppg_skewness(ppg_f)
    ch.add("ppg_skew", _score("ppg_skew", s), s,
           f"PPG pulse shape is inverted or symmetric (skewness {s:.2f} < "
           f"{PPG_SKEW_MIN:.2f}; check the PPG sensor)")
    return ch, hr


def _ecg_channel(ecg_raw, ecg_f, fs):
    ch = _Channel()
    rail = rail_fraction(ecg_raw)
    ch.add("ecg_rail", _score("rail", rail), rail,
           f"ECG is flat or saturated ({100 * rail:.0f}% of samples at the rail; "
           "check ECG electrodes)")
    hr = _hr_check(ch, "ecg", detect_rpeaks(ecg_f, fs), fs,
                   "no R-peaks detected (check ECG electrodes)")
    hf = hf_power_fraction(ecg_f, fs)
    ch.add("ecg_hf", _score("ecg_hf", hf), hf,
           f"ECG is {100 * hf:.0f}% high-frequency noise (check the lead)")
    p = periodicity(ecg_f, fs)
    ch.add("ecg_periodicity", _score("periodicity", p), p,
           f"ECG shows no regular heartbeat (periodicity {p:.2f} < "
           f"{PERIODICITY_MIN:.2f}; check ECG electrodes)")
    k = ecg_kurtosis(ecg_f)
    ch.add("ecg_kurtosis", _score("ecg_kurtosis", k), k,
           f"ECG has no sharp QRS complexes (kurtosis {k:.1f} < "
           f"{ECG_KURTOSIS_MIN:.1f}; check ECG electrodes)")
    return ch, hr


def assess_window(ecg_raw, ppg_raw, ecg_f, ppg_f, fs, use_ecg=True):
    """Score one window. Raw signals feed only the rail check; everything
    else looks at the same band-passed signals the model sees. With
    use_ecg=False (the PPG-only model) the ECG channel is not assessed at
    all: a dead ECG lead must not block a model that never reads it."""
    ppg_ch, hr_ppg = _ppg_channel(ppg_raw, ppg_f, fs)
    channels = [ppg_ch]
    sqi_ecg = float("nan")

    if use_ecg:
        ecg_ch, hr_ecg = _ecg_channel(ecg_raw, ecg_f, fs)
        # Beat/rail/noise problems on ECG are more specific than any PPG
        # one, so ECG goes first when scores tie (both 0.0, typically).
        channels.insert(0, ecg_ch)
        sqi_ecg = ecg_ch.sqi()

        cross = _Channel()
        if np.isfinite(hr_ecg) and np.isfinite(hr_ppg):
            d = abs(hr_ecg - hr_ppg) / max(hr_ppg, 1e-6)
            cross.add("hr_agreement", _score("hr_agreement", d), d,
                      f"ECG and PPG disagree on heart rate "
                      f"({hr_ecg:.0f} vs {hr_ppg:.0f} bpm)")
        channels.append(cross)

    checks = [c for ch in channels for c in ch.checks]
    sqi = min(c[1] for c in checks)
    accepted = sqi >= SQI_ACCEPT

    # The reason names the worst failing check, but a failure on one channel
    # beats the cross-channel one: "ECG is 89% noise, check the lead" tells
    # the operator what to fix, "the channels disagree" does not.
    failed = [c for c in checks if c[1] < SQI_ACCEPT]
    own = [c for c in failed if c[0] != "hr_agreement"]
    reason = min(own or failed, key=lambda c: c[1])[3] if failed else ""

    return QualityReport(
        sqi=sqi,
        sqi_ecg=sqi_ecg,
        sqi_ppg=ppg_ch.sqi(),
        accepted=accepted,
        reason=reason,
        subscores={c[0]: (c[1], c[2]) for c in checks},
    )


def assess_signal_quality(ecg_f, ppg_f, fs):
    """(ok, reason) for band-passed ECG+PPG. Kept for callers without the raw
    window: the rail check then sees the filtered signal, which never sits
    at a rail, so it cannot fire here."""
    r = assess_window(ecg_f, ppg_f, ecg_f, ppg_f, fs, use_ecg=True)
    return r.accepted, r.reason


def assess_ppg_only_signal_quality(ppg_f, fs):
    """Same as assess_signal_quality for models/PPG-model: PPG only."""
    r = assess_window(None, ppg_f, None, ppg_f, fs, use_ecg=False)
    return r.accepted, r.reason
