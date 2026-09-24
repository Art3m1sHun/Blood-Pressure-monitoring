# Feature provenance for this model

`models/PPG-model` takes 59 inputs (`feature_order.json`): 52 PPG signal
features and 7 demographic features. Since 2026-09-24 all 59 are computed
exactly as in the model's training code.

## Source of truth

The training repo `model_ai_bp` (sibling of this repo on the Pi):

| Artifact | Training source |
|---|---|
| `sbp_delta_model.onnx`, `dbp_delta_model.onnx`, `feature_order.json`, `preprocessing_stats.npz` | exported at commit `3e15205` (2026-08-29); byte-identical to `PPG/export_board/` there |
| Signal features | `PPG/train_export_model.py`: `extract_ppg_only_features()` and helpers. Identical source at `3e15205` and at the later HEAD `cc6d313` |
| Demographic features | `demo_features.py`: `transform_demo()`, `gender_to_float()` (inline in `PPG/train_export_model.py` at `3e15205`, same logic) |

## Where each feature lives here (`src/bpmon_ml/features/`)

| Features | Function | Training function |
|---|---|---|
| `ppg_*`, `dppg_*`, `d2ppg_*` (33) | `statistics.stats_block` | `stats_block` in `extract_ppg_only_features` |
| `apg_ba/ca/da/ea` | `morphology.compute_apg_ratios` | `compute_apg_ratios` |
| `hr_ppg`, `pw25/50/75`, `area_mean`, `slope_up_mean` | `morphology.extract_ppg_morphology` | `extract_ppg_morphology` |
| `crest_time_mean`, `crest_time_ratio_mean`, `reflection_idx_mean` | `morphology.extract_ppg_morphology_ext` | `extract_ppg_morphology_ext` |
| `pp_mean/std/rmssd` | `hrv.compute_ppg_hrv_features` | `compute_ppg_hrv_features` |
| `dom_freq`, `harmonic_ratio`, `spectral_entropy` | `spectral.compute_spectral_features` | `compute_spectral_features` |
| `age_z`, `has_age`, `gender`, `bmi_z`, `height_z`, `weight_z`, `has_body` | `demographics.extract_demographic_features` | `transform_demo` |

## Verification

`scripts/verify_training_parity.py --train-repo ../model_ai_bp` loads the
training functions at the export commits and compares them with this repo
on 30 PulseDB training windows (`data-validate/ppg_signals.npy`), the
synthetic windows of `tests/python/test_feature_parity.py`, and any recorded
sessions in `data/raw/sessions/`. Result on 2026-09-24: 52/52 signal
features bit-identical on 87/87 windows, demographics identical in 6/6 cases
(the ECG+PPG model's 83 features were also identical on 57/57 windows).
`tests/python/test_feature_parity.py` then pins the output in CI.

## Semantics carried over from training

- `gender`: 1.0 male, 0.0 female. Anything else ("Other", unset) is
  *missing*, not 0.5.
- `has_age` needs both age and gender. Age with unknown gender is dropped,
  because training never saw that combination.
- `has_body` needs BMI, height and weight. Training read BMI from PulseDB;
  here it is computed from height and weight.

## History

Before 2026-09-24 the training script was not available here, and 10 signal
features (`apg_*`, `crest_time_*`, `reflection_idx_mean`, `dom_freq`,
`harmonic_ratio`, `spectral_entropy`) plus the demographic block used
best-effort formulas that differed from training on every window checked.
Those readings were tagged `_unverified`. `bpmon_gui/core.py` still flags
stored readings with that tag as untrustworthy.

This fixes a feature mismatch; it does not make the model accurate. Training
reports SBP MAE 9.64 mmHg (`eval_summary.json`) against the 5 mmHg that
AAMI/ISO 81060-2 requires, and domain shift from our sensor to PulseDB is
unmeasured. Research and education only.
