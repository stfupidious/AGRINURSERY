"""Inspect the supplied germination models and separate crop classifier for all crops."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from app.config import DATASET_PATH  # noqa: E402
from app.routers.dual_rf import router as dual_rf_router  # noqa: E402
from app.services.dual_random_forest import CROPS, _load_model, dual_rf_status, predict_batch_germination, predict_crop_type  # noqa: E402
from agrinursery_ml.imported_germination import SOURCE_DATASET_PATH, model_details  # noqa: E402


def main() -> None:
    routes = {
        (method, route.path)
        for route in dual_rf_router.routes
        for method in route.methods
    }
    assert {("GET", "/api/ai/dual-rf/status"), ("POST", "/api/ai/dual-rf/predict-batch-germination"), ("POST", "/api/ai/dual-rf/predict-crop-type")} <= routes
    status = dual_rf_status()
    assert status["available"] and status["production_eligible"] is False
    details = model_details()
    assert details["training_dataset"]["rows"] == 800
    _load_model("rf_crop_estimator.joblib")
    rows = pd.read_csv(SOURCE_DATASET_PATH)
    crop_rows = pd.read_csv(DATASET_PATH)
    results = []
    for source_crop, crop in (("Tomato", "Tomato"), ("Lettuce", "Lettuce"), ("Eggplant", "Eggplant"), ("Petchay", "Pechay")):
        sample = rows.loc[rows["seed_type"] == source_crop].iloc[0]
        batch_result = predict_batch_germination(
            seed_type=crop,
            variety=str(sample["variety"]),
            planting_date=str(sample["planting_date"]),
            temperature=float(sample["temperature"]),
            air_humidity=float(sample["air_humidity"]),
            soil_moisture=float(sample["soil_moisture"]),
            elapsed_days_from_dates=float(sample["elapsed_days_from_dates"]),
            tray=str(sample["tray"]),
            monitoring_area=str(sample["monitoring_area"]),
        )
        assert batch_result["crop"] == crop
        assert batch_result["estimated_days_to_germinate"] > 0
        assert batch_result["predicted_germination_status"]
        assert date.fromisoformat(batch_result["estimated_germination_date"]).isoformat() == batch_result["estimated_germination_date"]

        crop_sample = crop_rows.loc[crop_rows["seed_type"] == crop].iloc[0]
        crop_result = predict_crop_type(
            days_to_germinate=max(1, int((pd.Timestamp(crop_sample["germination_date"]) - pd.Timestamp(crop_sample["planting_date"])).days)),
            days_since_planting=int(crop_sample["days_since_planting"]),
            temperature=float(crop_sample["temperature"]),
            air_humidity=float(crop_sample["air_humidity"]),
            soil_moisture=float(crop_sample["soil_moisture"]),
            data_status=str(crop_sample["data_status"]),
            tray=str(crop_sample["tray"]),
            monitoring_area=str(crop_sample["monitoring_area"]),
        )
        assert crop_result["predicted_crop"] in CROPS
        assert abs(sum(crop_result["class_probabilities"].values()) - 1.0) < 1e-6
        json.dumps({"germination": batch_result, "crop_type": crop_result}, allow_nan=False)
        results.append({"sample_crop": crop, "germination": batch_result, "crop_type": crop_result})
    print(json.dumps({"status": "ok", "sample_inferences": results}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
