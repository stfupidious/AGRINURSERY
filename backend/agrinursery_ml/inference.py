"""JSON-friendly inference helpers for the dual Random Forest models."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from .artifacts import load_verified_artifact
from .config import CROP_MODEL_PATH
from .imported_germination import predict as predict_imported_germination

PROTOTYPE_NOTICE = (
    "Random Forest timing estimate from the supplied 800-row research dataset. The source labels "
    "and sensor units are not independently verified; results are decision support, not validated "
    "real-world accuracy. Record actual emergence separately."
)


def _load_pipeline(path: Path):
    model, _metadata = load_verified_artifact(Path(path))
    return model


def predict_batch_germination(
    seed_type: str,
    variety: str,
    planting_date: str,
    temperature: float,
    air_humidity: float,
    soil_moisture: float,
    tray: str = "A1",
    monitoring_area: str = "Main Nursery",
    elapsed_days_from_dates: float | None = None,
) -> dict[str, Any]:
    """Estimate germination duration and status with the supplied package."""
    try:
        planted = date.fromisoformat(str(planting_date)[:10])
    except (TypeError, ValueError):
        raise ValueError("planting_date must be a valid date string (YYYY-MM-DD).")
    elapsed = elapsed_days_from_dates
    if elapsed is None:
        elapsed = (datetime.now(ZoneInfo("Asia/Manila")).date() - planted).days
    if elapsed < 0:
        raise ValueError("planting_date cannot be in the future.")
    estimate = predict_imported_germination({
        "seed_type": str(seed_type), "variety": str(variety),
        "elapsed_days_from_dates": elapsed, "temperature": temperature,
        "air_humidity": air_humidity, "soil_moisture": soil_moisture,
    })
    estimated_days = max(1, int(np.rint(estimate["estimated_total_days_to_germination"])))
    estimated_date = (planted + timedelta(days=estimated_days)).isoformat()
    return {
        "crop": str(seed_type),
        "variety": str(variety),
        "tray": str(tray),
        "planting_date": planted.isoformat(),
        "days_since_planting": int(round(elapsed)),
        "estimated_days_to_germinate": estimated_days,
        "estimated_germination_date": estimated_date,
        "estimated_days_remaining": max(0, estimated_days - int(round(elapsed))),
        "predicted_germination_status": estimate["predicted_status"],
        "probability_germinated_by_observation_date": estimate["probability_germinated_by_observation_date"],
        "range_warnings": estimate["range_warnings"],
        "model_version": estimate["model_version"],
        "production_eligible": False,
        "notice": PROTOTYPE_NOTICE,
    }


def predict_crop_type(
    days_to_germinate: float,
    days_since_planting: float,
    temperature: float,
    air_humidity: float,
    soil_moisture: float,
    data_status: str,
    tray: str = "A1",
    monitoring_area: str = "Main Nursery",
) -> dict[str, Any]:
    """Predict crop species from germination timing and observation inputs."""
    pipeline = _load_pipeline(CROP_MODEL_PATH)
    row = pd.DataFrame([{
        "days_to_germinate": float(days_to_germinate),
        "days_since_planting": float(days_since_planting),
        "temperature": float(temperature),
        "air_humidity": float(air_humidity),
        "soil_moisture": float(soil_moisture),
        "monitoring_area": str(monitoring_area),
        "tray": str(tray),
        "data_status": str(data_status),
    }])
    predicted = str(pipeline.predict(row)[0])
    probabilities = pipeline.predict_proba(row)[0]
    classes = pipeline.named_steps["model"].classes_
    return {
        "predicted_crop": predicted,
        "class_probabilities": {
            str(label): float(probability)
            for label, probability in zip(classes, probabilities)
        },
        "production_eligible": False,
        "notice": PROTOTYPE_NOTICE,
    }
