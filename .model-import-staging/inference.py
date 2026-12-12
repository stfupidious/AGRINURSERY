"""Reusable inference helpers for the AgriNursery model package."""
from pathlib import Path
import json
import joblib
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
ARTIFACT_DIR = BASE_DIR / "model_artifacts"
FEATURES = [
    "elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture",
    "seed_type", "variety"
]
ENVIRONMENT_REFERENCES = {
    "Tomato": {"temperature_low_c": 18.3, "temperature_high_c": 29.4, "temperature_basis": "Optimum soil temperature for germination (65–85 °F)."},
    "Lettuce": {"temperature_low_c": 15.6, "temperature_high_c": 23.9, "temperature_basis": "Optimum soil temperature for germination (60–75 °F)."},
    "Eggplant": {"temperature_low_c": 23.9, "temperature_high_c": 29.4, "temperature_basis": "Optimum soil temperature for germination (75–85 °F)."},
    "Petchay": {"temperature_low_c": 18.0, "temperature_high_c": 22.0, "temperature_basis": "General growing-environment range; not specifically a soil-temperature range."},
    "Pechay": {"temperature_low_c": 18.0, "temperature_high_c": 22.0, "temperature_basis": "General growing-environment range; not specifically a soil-temperature range."}
}


def load_models():
    reg_path = ARTIFACT_DIR / "random_forest_days_to_germination.joblib"
    clf_path = ARTIFACT_DIR / "random_forest_germination_status.joblib"
    meta_path = ARTIFACT_DIR / "model_metadata.json"
    for path in (reg_path, clf_path, meta_path):
        if not path.exists():
            raise FileNotFoundError(f"Required model artifact not found: {path}")
    regressor = joblib.load(reg_path)
    classifier = joblib.load(clf_path)
    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    return regressor, classifier, metadata


def predict(payload: dict) -> dict:
    """Predict total germination days and recorded status from one observation.

    Numeric sensor values must use the same scale as the training CSV. The CSV
    does not define physical units, so this function does not convert units.
    """
    required = ["seed_type", "variety", "elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture"]
    missing = [key for key in required if key not in payload or payload[key] is None]
    if missing:
        raise ValueError(f"Missing required fields: {missing}")
    row = pd.DataFrame([{
        "elapsed_days_from_dates": float(payload["elapsed_days_from_dates"]),
        "temperature": float(payload["temperature"]),
        "air_humidity": float(payload["air_humidity"]),
        "soil_moisture": float(payload["soil_moisture"]),
        "seed_type": str(payload["seed_type"]),
        "variety": str(payload["variety"])
    }], columns=FEATURES)
    if row.select_dtypes(include="number").isna().any().any():
        raise ValueError("Numeric input values must be valid numbers.")
    regressor, classifier, metadata = load_models()
    estimated_total_days = float(regressor.predict(row)[0])
    probability_values = classifier.predict_proba(row)[0]
    classes = list(classifier.named_steps["model"].classes_)
    germinated_probability = float(probability_values[classes.index(1)]) if 1 in classes else 0.0
    elapsed = float(payload["elapsed_days_from_dates"])
    ranges = metadata.get("numeric_training_ranges", {})
    range_warnings = []
    for name in ["elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture"]:
        bounds = ranges.get(name)
        val = float(payload[name])
        if bounds and (val < bounds["min"] or val > bounds["max"]):
            range_warnings.append(f"{name}={val:g} is outside the training range [{bounds['min']:g}, {bounds['max']:g}]. Prediction may be unreliable.")
    return {
        "seed_type": str(payload["seed_type"]),
        "variety": str(payload["variety"]),
        "estimated_total_days_to_germination": round(estimated_total_days, 2),
        "estimated_days_remaining": round(max(0.0, estimated_total_days - elapsed), 2),
        "probability_germinated_by_observation_date": round(germinated_probability, 4),
        "predicted_status": "Germinated by observation date" if germinated_probability >= 0.5 else "Not yet germinated by observation date",
        "range_warnings": range_warnings,
        "model_version": metadata.get("model_version"),
        "limitations": metadata.get("limitations", [])
    }


def recommend_environment(crop: str) -> dict:
    """Return reference growing-condition guidance; not a learned model output."""
    if crop not in ENVIRONMENT_REFERENCES:
        raise ValueError(f"No environmental reference is available for {crop!r}.")
    ref = ENVIRONMENT_REFERENCES[crop]
    return {
        "crop": crop,
        "temperature_reference": f"{ref['temperature_low_c']:.1f}–{ref['temperature_high_c']:.1f} °C",
        "temperature_basis": ref["temperature_basis"],
        "air_humidity_reference": "50–70% RH as a general seedling/greenhouse starting reference; maintain a humid seed-tray microclimate during germination and ventilate after emergence.",
        "soil_moisture_guidance": "Keep the growing medium evenly moist and well-drained; do not allow waterlogging. No numeric sensor threshold is assigned until the sensor is calibrated.",
        "warning": "These are starting references, not personalized predictions. Confirm the temperature sensor measures soil temperature and confirm sensor units/calibration before applying targets."
    }
