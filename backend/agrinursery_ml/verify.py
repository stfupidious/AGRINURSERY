"""Load both artifacts and smoke-test inference for all four real dataset crops."""
from __future__ import annotations

import json
import re

import pandas as pd

from .config import DATASET_PATH, EXPECTED_CROPS
from .inference import predict_batch_germination, predict_crop_type
from .train import load_and_validate_dataset


def main() -> None:
    # This also validates that the source rows used for smoke tests are genuine CSV rows.
    df = load_and_validate_dataset(DATASET_PATH)
    results = []
    for crop in EXPECTED_CROPS:
        row = df.loc[df["seed_type"] == crop].iloc[0]
        batch = predict_batch_germination(
            seed_type=str(row["seed_type"]),
            variety=str(row["variety"]),
            planting_date=row["planting_date"].date().isoformat(),
            temperature=float(row["temperature"]),
            air_humidity=float(row["air_humidity"]),
            soil_moisture=float(row["soil_moisture"]),
            tray=str(row["tray"]),
            monitoring_area=str(row["monitoring_area"]),
        )
        crop_result = predict_crop_type(
            days_to_germinate=float(row["days_to_germinate"]),
            days_since_planting=float(row["days_since_planting"]),
            temperature=float(row["temperature"]),
            air_humidity=float(row["air_humidity"]),
            soil_moisture=float(row["soil_moisture"]),
            data_status=str(row["data_status"]),
            tray=str(row["tray"]),
            monitoring_area=str(row["monitoring_area"]),
        )
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", batch["planting_date"])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", batch["estimated_germination_date"])
        assert isinstance(batch["estimated_days_to_germinate"], int)
        assert crop_result["predicted_crop"] in EXPECTED_CROPS
        assert set(crop_result["class_probabilities"]) == set(EXPECTED_CROPS)
        assert abs(sum(crop_result["class_probabilities"].values()) - 1.0) < 1e-6
        # Fails if outputs cannot be serialized as standards-compliant JSON.
        json.dumps({"batch": batch, "crop": crop_result}, allow_nan=False)
        results.append({"sample_crop": crop, "batch_prediction": batch, "crop_prediction": crop_result})

    print("PASS: both model artifacts loaded and JSON/date smoke tests passed for all 4 crops.")
    print(json.dumps(results, indent=2, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
