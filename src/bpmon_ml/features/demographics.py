"""Patient demographic block for models with demographic inputs
(models/PPG-model and models/PPG-ECG-model).

Mirrors transform_demo() / gender_to_float() in the training repo's
demo_features.py (model_ai_bp; same logic inline in PPG/train_export_model.py
at the export commit 3e15205; identical demo_features.py at 3d0e6f8, the
PPG-ECG-model export).

Training semantics that are easy to get wrong:
  - gender is 1.0 for male, 0.0 for female; anything else is "missing".
  - has_age needs BOTH age and gender. Age without a known gender is dropped,
    because the training data never contained that combination.
  - has_body needs BMI, height and weight. Training read BMI from the
    dataset; here it is computed from height and weight.
  - Every missing value is 0.0, including gender, and arithmetic is float32
    as at training time.
"""

import numpy as np

KNOWN_DEMO_FEATURES = frozenset(
    ["age_z", "has_age", "gender", "bmi_z", "height_z", "weight_z", "has_body"]
)


def gender_to_float(gender_text):
    """GUI/env gender string -> 1.0 (male), 0.0 (female), NaN otherwise."""
    g = (gender_text or "").strip().lower()
    if g in ("male", "m"):
        return 1.0
    if g in ("female", "f"):
        return 0.0
    return np.nan


def compute_bmi(height_cm, weight_kg):
    if not height_cm or not weight_kg or height_cm <= 0 or weight_kg <= 0:
        return None
    height_m = height_cm / 100.0
    return weight_kg / (height_m * height_m)


def extract_demographic_features(patient, demo_stats):
    """The 7 demo_feature_names for models/PPG-model.

    `patient` is None or a dict with optional "age"/"height_cm"/"weight_kg"/
    "gender" keys (matches bpmon_gui.core.PatientInfo's fields). Missing
    fields never block a prediction; they give has_*=0 and zeros, as in
    training. `demo_stats` holds the demo_*_mu/sd values from
    preprocessing_stats.npz as Python floats.
    """
    patient = patient or {}

    def raw(value):
        return np.float32(np.nan if value is None else value)

    height_cm = patient.get("height_cm")
    weight_kg = patient.get("weight_kg")
    bmi = compute_bmi(height_cm, weight_kg) if height_cm is not None and weight_kg is not None else None

    age = raw(patient.get("age"))
    gender = np.float32(gender_to_float(patient.get("gender")))
    bmi = raw(bmi)
    height = raw(height_cm)
    weight = raw(weight_kg)

    out = {name: np.float32(0.0) for name in
           ("age_z", "has_age", "gender", "bmi_z", "height_z", "weight_z", "has_body")}

    if np.isfinite(age) and np.isfinite(gender):
        out["age_z"] = np.float32((age - demo_stats["demo_age_mu"]) / demo_stats["demo_age_sd"])
        out["has_age"] = np.float32(1.0)
        out["gender"] = gender

    if np.isfinite(bmi) and np.isfinite(height) and np.isfinite(weight):
        out["bmi_z"] = np.float32((bmi - demo_stats["demo_bmi_mu"]) / demo_stats["demo_bmi_sd"])
        out["height_z"] = np.float32((height - demo_stats["demo_height_mu"]) / demo_stats["demo_height_sd"])
        out["weight_z"] = np.float32((weight - demo_stats["demo_weight_mu"]) / demo_stats["demo_weight_sd"])
        out["has_body"] = np.float32(1.0)

    return out
