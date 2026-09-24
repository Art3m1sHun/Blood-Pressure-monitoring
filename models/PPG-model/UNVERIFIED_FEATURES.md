# Unverified features in this model's extractor

`models/PPG-model` needs 59 features (`feature_order.json`). The
extractor that computes them is `src/bpmon_ml/features/ppg_only.py`
(`extract_ppg_signal_features`) + `src/bpmon_ml/features/demographics.py`
(`extract_demographic_features`). 42 of the
59 reuse building blocks already validated by the ECG+PPG model
(`PPG-ECG-model`): PPG/dPPG/d2PPG statistics, `hr_ppg`, `pw25/50/75`,
`area_mean`, `slope_up_mean`, `pp_mean/std/rmssd`.

**The other 17 have no reference implementation anywhere in this repo.**
The original training script (`export_final_model.py`, referenced in
`calib_residual.py`'s own docstring) is not present in this checkout,
and no notebook or other source of the exact training-time formula exists
here either. What ships instead is a **best-effort implementation using
standard PPG-literature conventions**, explicitly not verified against this
model's actual training pipeline. If this model's real-world accuracy looks
worse than `eval_summary.json` reports (SBP MAE 9.64 mmHg / DBP MAE 5.31
mmHg — measured on the *original* training features, not these), **start
here**.

## Signal features (10)

| Feature | Convention used | Where |
|---|---|---|
| `apg_ba`, `apg_ca`, `apg_da`, `apg_ea` | Takazawa et al. (1998) five-wave (a/b/c/d/e) labeling of the PPG second derivative; ratios to wave `a`. Peak-picking is a simplified heuristic (first prominent peak in the early ~40% of the pulse for `a`, alternating trough/peak search after it). | `features/morphology.py: apg_wave_ratios()` |
| `crest_time_mean`, `crest_time_ratio_mean` | Standard PPG crest time: pulse-foot to systolic-peak interval, and that as a fraction of the pulse duration. | `features/morphology.py: crest_time_features()` |
| `reflection_idx_mean` | Standard reflection index: diastolic (reflected) peak amplitude over systolic peak amplitude, on a pulse normalized to [0, 1]. | `features/morphology.py: reflection_index()` |
| `dom_freq`, `harmonic_ratio`, `spectral_entropy` | FFT-based: dominant frequency in the 0.5-3.5 Hz band, power ratio of the first harmonic to the fundamental, Shannon entropy of the normalized power spectrum. | `features/spectral.py: spectral_features()` |

## Demographic features (7)

| Feature | Convention used | Where |
|---|---|---|
| `age_z`, `bmi_z`, `height_z`, `weight_z` | z-scored against this model's own `demo_*_mu`/`demo_*_sd` (real values, read from `preprocessing_stats.npz` -- not invented). Missing value -> `0.0` (the population mean in z-score terms), matching the median-impute-before-z-score convention already used for signal features. | `extract_demographic_features()` |
| `has_age` | `1.0` if age was supplied, else `0.0`. | same |
| `has_body` | `1.0` only if **both** height and weight were supplied (BMI computable), else `0.0`. | same |
| `gender` | **Invented convention, no documentation existed anywhere in this repo**: `1.0` = Male, `0.0` = Female, `0.5` = Other/unknown. | same |

## What every reading from this model carries

`infer_service.py` appends `_unverified` to the status of every estimate
from this model (e.g. `population_unverified`, `calibrated_unverified_lowq`).
`bpmon_gui/core.py`'s `Estimate.unverified`/`.warnings()` surface this in
the GUI and exported CSVs. Do not remove that tag without first replacing
the formulas above with ones verified against the real training pipeline.
