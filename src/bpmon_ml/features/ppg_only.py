"""PPG-only signal features (models/PPG-model, 52 signal + 7 demographic).

features.ecg_ppg always computes the fixed 83-feature ECG+PPG set. A model
trained on a different feature set (this one) needs its own extractor. 42 of
the 59 features reuse building blocks already validated by the ECG+PPG path
(stats_block, extract_ppg_morphology, compute_ppg_hrv_features). The other
17 -- apg_ba/ca/da/ea, crest_time_*, reflection_idx_mean, dom_freq,
harmonic_ratio, spectral_entropy, and the whole demographic block
(age_z/has_age/gender/bmi_z/height_z/weight_z/has_body) -- have NO reference
implementation anywhere in this repo: the training script
(export_final_model.py) does not exist in this checkout. Those 17 are a
BEST-EFFORT implementation using standard PPG-literature conventions
(Takazawa et al. 1998 for the APG a/b/c/d/e waves; textbook crest-time/
reflection-index/spectral-entropy definitions), NOT verified against this
model's actual training-time formula. See
models/PPG-model/UNVERIFIED_FEATURES.md. Every prediction produced via this
path is tagged "_unverified" (see serving/infer_service.py) so it is never
mistaken for a value as trustworthy as the ECG+PPG model's.
"""

import numpy as np

from bpmon_ml.features.hrv import compute_ppg_hrv_features
from bpmon_ml.features.morphology import (
    apg_wave_ratios,
    crest_time_features,
    extract_ppg_morphology,
    reflection_index,
)
from bpmon_ml.features.spectral import spectral_features
from bpmon_ml.features.statistics import STATS_SUFFIXES, stats_block, stats_feature_names
from bpmon_ml.preprocessing.segmentation import segment_pulses

KNOWN_PPG_SIGNAL_FEATURES = frozenset(
    stats_feature_names("ppg")
    + stats_feature_names("dppg")
    + stats_feature_names("d2ppg")
    + [
        "apg_ba", "apg_ca", "apg_da", "apg_ea",
        "hr_ppg", "pw25", "pw50", "pw75", "area_mean", "slope_up_mean",
        "crest_time_mean", "crest_time_ratio_mean", "reflection_idx_mean",
        "pp_mean", "pp_std", "pp_rmssd",
        "dom_freq", "harmonic_ratio", "spectral_entropy",
    ]
)


def extract_ppg_signal_features(ppg_f, fs):
    """The 52 signal_feature_names for models/PPG-model. PPG-only, no ECG
    involved anywhere in this function -- see the module comment above for
    which parts are validated reuse vs. best-effort/unverified."""
    ppg = np.asarray(ppg_f, dtype=np.float32)
    dppg = np.gradient(ppg)
    d2ppg = np.gradient(dppg)

    feats = {}
    for name, block in zip(
        ("ppg", "dppg", "d2ppg"),
        (stats_block(ppg), stats_block(dppg), stats_block(d2ppg)),
    ):
        for suffix, value in zip(STATS_SUFFIXES, block):
            feats[f"{name}_{suffix}"] = value

    pulses = segment_pulses(ppg, fs)

    def safe_mean(values):
        values = np.asarray(values, dtype=np.float64)
        return float(np.nanmean(values)) if values.size and np.any(np.isfinite(values)) else np.nan

    if pulses:
        ba, ca, da, ea = zip(*(apg_wave_ratios(p, fs) for p in pulses))
        crest_pairs = [crest_time_features(p, fs) for p in pulses]
        crest_times, crest_ratios = zip(*crest_pairs)
        reflection_idxs = [reflection_index(p) for p in pulses]
    else:
        ba = ca = da = ea = crest_times = crest_ratios = reflection_idxs = [np.nan]

    feats["apg_ba"] = safe_mean(ba)
    feats["apg_ca"] = safe_mean(ca)
    feats["apg_da"] = safe_mean(da)
    feats["apg_ea"] = safe_mean(ea)
    feats["crest_time_mean"] = safe_mean(crest_times)
    feats["crest_time_ratio_mean"] = safe_mean(crest_ratios)
    feats["reflection_idx_mean"] = safe_mean(reflection_idxs)

    morph = extract_ppg_morphology(ppg, fs)
    feats["hr_ppg"] = morph["hr_ppg"]
    feats["pw25"] = morph["pw25"]
    feats["pw50"] = morph["pw50"]
    feats["pw75"] = morph["pw75"]
    feats["area_mean"] = morph["area_mean"]
    feats["slope_up_mean"] = morph["slope_up_mean"]

    hrv = compute_ppg_hrv_features(ppg, fs)
    feats["pp_mean"] = hrv["pp_mean"]
    feats["pp_std"] = hrv["pp_std"]
    feats["pp_rmssd"] = hrv["pp_rmssd"]

    dom_freq, harmonic_ratio, spectral_entropy = spectral_features(ppg, fs)
    feats["dom_freq"] = dom_freq
    feats["harmonic_ratio"] = harmonic_ratio
    feats["spectral_entropy"] = spectral_entropy

    return feats
