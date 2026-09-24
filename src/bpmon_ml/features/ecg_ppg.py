"""The 83 ECG+PPG signal features of models/PPG-ECG-model (which adds 7
demographic features on top, see features/demographics.py).

PHAI khop chinh xac voi luc train (xem export_final_model.py /
ECG_PPG_Calibrated_Model_FINAL.ipynb, khong co trong repo nay).
tests/python/test_feature_parity.py pins the output bit for bit.
"""

import numpy as np

from bpmon_ml.features.hrv import compute_hrv_features
from bpmon_ml.features.morphology import extract_ppg_morphology
from bpmon_ml.features.pat import compute_pat_features
from bpmon_ml.features.statistics import stats_block, stats_feature_names

# The exact, ordered feature list extract_handcrafted_for_sample() below
# produces. Generated from the same building blocks as that function (rather
# than transcribed by hand) so the two cannot silently drift apart.
SUPPORTED_FEATURE_NAMES = (
    stats_feature_names("ecg")
    + stats_feature_names("ppg")
    + stats_feature_names("decg")
    + stats_feature_names("dppg")
    + stats_feature_names("d2ecg")
    + stats_feature_names("d2ppg")
    + [
        "pat_mean", "pat_std", "pat_median", "num_pat",
        "hr_ppg", "pw25", "pw50", "pw75", "area_mean", "slope_up_mean",
        "rr_mean", "rr_std", "rmssd", "rr_cv",
        "pp_mean", "pp_std", "pp_rmssd",
    ]
)


def extract_handcrafted_for_sample(ecg_f, ppg_f, fs):
    ecg = np.asarray(ecg_f, dtype=np.float32)
    ppg = np.asarray(ppg_f, dtype=np.float32)
    decg = np.gradient(ecg)
    dppg = np.gradient(ppg)
    d2ecg = np.gradient(decg)
    d2ppg = np.gradient(dppg)

    feats = (stats_block(ecg) + stats_block(ppg) + stats_block(decg) + stats_block(dppg) +
             stats_block(d2ecg) + stats_block(d2ppg))
    pat = compute_pat_features(ecg, ppg, fs)
    morph = extract_ppg_morphology(ppg, fs)
    hrv = compute_hrv_features(ecg, ppg, fs)
    feats += [pat["pat_mean"], pat["pat_std"], pat["pat_median"], pat["num_pat"],
              morph["hr_ppg"], morph["pw25"], morph["pw50"], morph["pw75"],
              morph["area_mean"], morph["slope_up_mean"],
              hrv["rr_mean"], hrv["rr_std"], hrv["rmssd"], hrv["rr_cv"],
              hrv["pp_mean"], hrv["pp_std"], hrv["pp_rmssd"]]
    return np.asarray(feats, dtype=np.float32)
