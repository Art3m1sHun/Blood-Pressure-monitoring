"""Patient demographic block for the PPG-only model (models/PPG-model).

The whole block, including the gender encoding, is BEST-EFFORT and not
verified against that model's training pipeline -- see
models/PPG-model/UNVERIFIED_FEATURES.md. The ECG+PPG model never uses it.
"""

KNOWN_DEMO_FEATURES = frozenset(
    ["age_z", "has_age", "gender", "bmi_z", "height_z", "weight_z", "has_body"]
)


def extract_demographic_features(patient, demo_stats):
    """The 7 demo_feature_names for models/PPG-model.

    `patient` is None or a dict with optional "age"/"height_cm"/"weight_kg"/
    "gender" keys (matches bpmon_gui.core.PatientInfo's fields). Every
    field is independently optional: a missing value gets has_*=0.0 and its
    z-score set to 0.0 (the population mean, in z-score terms) rather than
    blocking the prediction -- context, not a requirement, matching
    parse_patient_info()'s own "never blocks acquisition" rule.

    `gender` numeric encoding (1.0=Male, 0.0=Female, 0.5=Other/unknown) is a
    BEST-EFFORT, INVENTED convention -- no encoding is documented anywhere
    in this repo for this model. NOT verified against the training pipeline.
    """
    patient = patient or {}
    age = patient.get("age")
    height_cm = patient.get("height_cm")
    weight_kg = patient.get("weight_kg")
    gender_text = patient.get("gender")

    def z(value, mu, sd):
        return (value - mu) / sd if sd > 1e-9 else 0.0

    has_age = 1.0 if age is not None else 0.0
    age_z = z(float(age), demo_stats["demo_age_mu"], demo_stats["demo_age_sd"]) if has_age else 0.0

    has_body = 1.0 if (height_cm is not None and weight_kg is not None) else 0.0
    if has_body:
        bmi = compute_bmi(float(height_cm), float(weight_kg))
        bmi_z = z(bmi, demo_stats["demo_bmi_mu"], demo_stats["demo_bmi_sd"]) if bmi is not None else 0.0
        height_z = z(float(height_cm), demo_stats["demo_height_mu"], demo_stats["demo_height_sd"])
        weight_z = z(float(weight_kg), demo_stats["demo_weight_mu"], demo_stats["demo_weight_sd"])
    else:
        bmi_z = height_z = weight_z = 0.0

    gender_norm = (gender_text or "").strip().lower()
    if gender_norm == "male":
        gender = 1.0
    elif gender_norm == "female":
        gender = 0.0
    else:
        gender = 0.5

    return {
        "age_z": age_z, "has_age": has_age, "gender": gender,
        "bmi_z": bmi_z, "height_z": height_z, "weight_z": weight_z,
        "has_body": has_body,
    }


def compute_bmi(height_cm, weight_kg):
    if not height_cm or not weight_kg or height_cm <= 0 or weight_kg <= 0:
        return None
    height_m = height_cm / 100.0
    return weight_kg / (height_m * height_m)
