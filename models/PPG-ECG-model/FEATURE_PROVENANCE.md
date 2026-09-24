# Feature provenance for this model

`models/PPG-ECG-model` takes 90 inputs (`feature_order.json`): 83 ECG+PPG
signal features and 7 optional demographic features. Deployed 2026-09-24,
replacing the 83-feature model exported at `model_ai_bp@295a853` (still in
this repo's git history).

## Source of truth

| Artifact | Training source (`../model_ai_bp`) |
|---|---|
| `sbp_delta_model.onnx`, `dbp_delta_model.onnx`, `feature_order.json`, `preprocessing_stats.npz` | exported at commit `3d0e6f8`; byte-identical to `PPG-ECG/export_board/` there and at HEAD `cc6d313` |
| `eval_summary.json`, `window_averaging_curve.json` | same export |
| Signal features | `PPG-ECG/train_export_model.py`: `extract_handcrafted_for_sample()` and helpers. Identical source at `3d0e6f8` and HEAD (only the training-side `find_best_n` changed afterwards) |
| Demographic features | `demo_features.py`: `transform_demo()`, `gender_to_float()`; identical at `3d0e6f8` and HEAD |

The model input is `transform_features(signal)` (median impute + z-score
with `feat_med/feat_mu/feat_std`, 83 values) followed by `transform_demo()`
(7 values). The XGBoost models predict SBP/DBP deltas against the personal
cuff calibration point.

## Where it lives here

| Part | bpmon_ml |
|---|---|
| 83 signal features | `features/ecg_ppg.py: extract_handcrafted_for_sample` |
| 7 demographic features | `features/demographics.py: extract_demographic_features` |
| Full 90-value input | `models/calib_residual.py: CalibResidualBPPredictor.build_input` (mode `ecg_ppg_demo`) |

## Verification

`python scripts/verify_training_parity.py` rebuilds the training input from
the training functions at `3d0e6f8` and compares it with `build_input()`.
Result on 2026-09-24: 83/83 signal features identical on 57/57 ECG+PPG
windows; full 90-value input identical on 342/342 (window, patient) pairs.
The training script also asserts ONNX vs XGBoost agreement.

## Reported accuracy (`eval_summary.json`)

PulseDB CalBased test subset, 1840 subjects: SBP MAE 9.64 mmHg (Bland-Altman
+0.15 ± 12.68), DBP MAE 5.31 mmHg (+0.02 ± 7.14); per subject SBP 7.67 / DBP
4.19 mmHg. SBP fails AAMI/ISO 81060-2 on both mean error and SD. Research and
education only. The demographic inputs gave a small gain in training
(previous model: SBP MAE 9.70); the test split also changed (2156 → 1840
subjects), so the two numbers are not a strict comparison.
