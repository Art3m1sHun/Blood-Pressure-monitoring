"""PPG-only signal features (models/PPG-model, 52 signal + 7 demographic).

Mirrors extract_ppg_only_features() in the model's training script
(model_ai_bp PPG/train_export_model.py; the feature functions are identical
at the export commit 3e15205 and later revisions). Verified bit for bit
against that code on 30 PulseDB training windows, synthetic windows and
recorded sessions; tests/python/test_feature_parity.py pins the result.
"""

import numpy as np

from bpmon_ml.features.hrv import compute_ppg_hrv_features
from bpmon_ml.features.morphology import (
    compute_apg_ratios,
    extract_ppg_morphology,
    extract_ppg_morphology_ext,
)
from bpmon_ml.features.spectral import compute_spectral_features
from bpmon_ml.features.statistics import STATS_SUFFIXES, stats_block, stats_feature_names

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
    """The 52 signal_feature_names for models/PPG-model, keyed by name.
    PPG only; no ECG is involved anywhere in this function."""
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

    feats.update(compute_apg_ratios(ppg, fs))

    morph = extract_ppg_morphology(ppg, fs)
    for key in ("hr_ppg", "pw25", "pw50", "pw75", "area_mean", "slope_up_mean"):
        feats[key] = morph[key]

    feats.update(extract_ppg_morphology_ext(ppg, fs))
    feats.update(compute_ppg_hrv_features(ppg, fs))
    feats.update(compute_spectral_features(ppg, fs))

    return feats
