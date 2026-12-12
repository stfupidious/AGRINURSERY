"""Application adapter for the active experimental dual Random Forest."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from agrinursery_ml.imported_germination import (
    CLASSIFIER_FILENAME,
    predict_germinated_count,
    REGRESSOR_FILENAME,
    model_details as imported_model_details,
    predict as predict_imported_germination,
)
from agrinursery_ml.artifacts import load_verified_artifact, verify_artifact_metadata
from agrinursery_ml.config import (
    CROP_MODEL_PATH,
    MODEL_CONTRACTS,
)
from ..config import settings

CROPS = ("Tomato", "Lettuce", "Eggplant", "Pechay")
MODEL_PATHS = {
    CROP_MODEL_PATH.name: CROP_MODEL_PATH,
}
NOTICE = (
    "Germination timing uses the existing 800-row research model. Status and count use the updated "
    "batch/tray dataset after date-derived label correction and exclusion of repeated BATCH02 records; "
    "the training subset is marked synthetic. Treat outputs as experimental decision support, not "
    "validated real-world accuracy."
)


def predict_saved_count(input_features: dict) -> dict:
    """Apply the count regressor to inputs saved with an older prediction."""
    return predict_germinated_count(input_features)


def _artifact_path(filename: str):
    try:
        return MODEL_PATHS[filename]
    except KeyError as exc:
        raise ValueError("Unknown dual Random Forest artifact.") from exc


def _verified_metadata(artifact):
    return verify_artifact_metadata(artifact)


def _load_model(filename: str):
    model, _metadata = load_verified_artifact(_artifact_path(filename))
    return model


def dual_rf_status() -> dict:
    """Report active germination artifacts and the separate crop-type model."""
    errors = []
    try:
        package = imported_model_details()
        artifacts = dict(package["artifacts"])
        warnings = [*package.get("limitations", []), *package.get("compatibility_warnings", [])]
        warnings.extend(package.get("count_model_limitations", []))
        warnings.extend(package.get("status_model_limitations", []))
        dataset = package["training_dataset"]
        status_dataset = package.get("status_training_dataset")
        count_dataset = package.get("count_training_dataset")
        metrics = package.get("metrics")
        if metrics is not None:
            metrics = dict(metrics)
            metrics["germination_count"] = artifacts.get("germination_count", {}).get("metrics")
            metrics["germination_status"] = package.get("status_metrics")
    except Exception as exc:
        package = None
        artifacts = {
            "germination_timing": {"available": False, "filename": REGRESSOR_FILENAME},
            "germination_status": {"available": False, "filename": CLASSIFIER_FILENAME},
        }
        warnings = [f"germination model package unavailable: {type(exc).__name__}"]
        dataset = None
        count_dataset = None
        status_dataset = None
        metrics = None

    try:
        metadata = _verified_metadata(CROP_MODEL_PATH)
        artifacts["crop_type"] = {
            "available": True,
            "filename": CROP_MODEL_PATH.name,
            "model_version": metadata["model_version"],
            "task": metadata.get("task"),
            "target": metadata.get("target"),
            "dataset_sha256": metadata.get("dataset_sha256"),
            "artifact_sha256": metadata.get("artifact_sha256"),
            "training_data_provenance": metadata.get("training_data_provenance"),
        }
    except Exception as exc:
        artifacts["crop_type"] = {"available": False, "filename": CROP_MODEL_PATH.name}
        errors.append(f"crop_type: {type(exc).__name__}")
    available = all(item.get("available") for item in artifacts.values())
    warnings.extend(errors)
    return {
        "available": available and bool(settings.ai_enabled),
        "artifacts_available": available,
        "enabled": bool(settings.ai_enabled),
        "status": "active_experimental" if available and settings.ai_enabled else "disabled" if not settings.ai_enabled else "artifacts_unavailable",
        "deployment_status": "active_experimental" if available and settings.ai_enabled else "disabled",
        "production_eligible": False,
        "real_world_validated": False,
        "training_data_provenance": (dataset or {}).get("provenance"),
        "dataset": (dataset or {}).get("file"),
        "training_dataset": dataset,
        "status_training_dataset": status_dataset,
        "count_training_dataset": count_dataset,
        "artifacts": artifacts,
        "metrics": metrics,
        "notice": NOTICE,
        "warnings": warnings,
        "limitations": (package or {}).get("limitations", []),
        "numeric_training_ranges": (package or {}).get("numeric_training_ranges", {}),
        "environment_sensor_units": (package or {}).get("environment_sensor_units", {}),
    }


def predict_batch_germination(
    seed_type: str,
    variety: str,
    planting_date: date | str,
    temperature: float,
    air_humidity: float,
    soil_moisture: float,
    tray: str = "A1",
    monitoring_area: str = "Main Nursery",
    elapsed_days_from_dates: float | None = None,
) -> dict:
    """Estimate total germination days and recorded status with the supplied model."""
    planted = date.fromisoformat(planting_date) if isinstance(planting_date, str) else planting_date
    elapsed = elapsed_days_from_dates
    if elapsed is None:
        elapsed = (datetime.now(ZoneInfo(settings.data_source_timezone)).date() - planted).days
    if elapsed < 0:
        raise ValueError("The planting date cannot be in the future.")
    estimate = predict_imported_germination({
        "seed_type": seed_type,
        "variety": variety,
        "elapsed_days_from_dates": elapsed,
        "temperature": temperature,
        "air_humidity": air_humidity,
        "soil_moisture": soil_moisture,
        "tray": tray,
    })
    count_estimate = predict_germinated_count({
        "seed_type": seed_type,
        "variety": variety,
        "elapsed_days_from_dates": elapsed,
        "temperature": temperature,
        "air_humidity": air_humidity,
        "soil_moisture": soil_moisture,
        "tray": tray,
    })
    days = max(1, int(round(estimate["estimated_total_days_to_germination"])))
    estimated_date = planted + timedelta(days=days)
    elapsed_days = int(round(elapsed))
    timing_status = "upcoming" if days > elapsed_days else "due_today" if days == elapsed_days else "window_passed"
    return {
        "crop": seed_type,
        "variety": variety,
        "tray": tray,
        "monitoring_area": monitoring_area,
        "planting_date": planted.isoformat(),
        "days_since_planting": elapsed_days,
        "estimated_days_to_germinate": days,
        "estimated_germination_date": estimated_date.isoformat(),
        "estimated_days_remaining": days - elapsed_days if timing_status == "upcoming" else None,
        "timing_status": timing_status,
        "predicted_germination_status": estimate["predicted_status"],
        "probability_germinated_by_observation_date": estimate["probability_germinated_by_observation_date"],
        "estimated_germinated_count": count_estimate["estimated_germinated_count"],
        "count_model_version": count_estimate["model_version"],
        "range_warnings": estimate["range_warnings"],
        "model_version": estimate["model_version"],
        "training_data_limitations": estimate["limitations"],
        "status_model_version": estimate.get("status_model_version"),
        "status_model_limitations": estimate.get("status_model_limitations", []),
        "production_eligible": False,
        "notice": NOTICE,
    }


def predict_crop_type(
    days_to_germinate: int,
    days_since_planting: int,
    temperature: float,
    air_humidity: float,
    soil_moisture: float,
    data_status: str,
    tray: str = "A1",
    monitoring_area: str = "Main Nursery",
) -> dict:
    """Estimate crop type from the prototype classifier."""
    row = pd.DataFrame([{
        "days_to_germinate": int(days_to_germinate),
        "days_since_planting": int(days_since_planting),
        "temperature": float(temperature),
        "air_humidity": float(air_humidity),
        "soil_moisture": float(soil_moisture),
        "monitoring_area": monitoring_area,
        "tray": tray,
        "data_status": data_status,
    }], columns=MODEL_CONTRACTS[CROP_MODEL_PATH.name]["features"])
    model = _load_model(CROP_MODEL_PATH.name)
    predicted = str(model.predict(row)[0])
    scores = model.predict_proba(row)[0]
    probabilities = {str(label): float(score) for label, score in zip(model.classes_, scores)}
    return {
        "predicted_crop": predicted,
        "class_probabilities": probabilities,
        "production_eligible": False,
        "notice": NOTICE,
    }
