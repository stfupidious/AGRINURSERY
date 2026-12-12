"""Load and run the supplied Colab germination model package."""
from __future__ import annotations

import hashlib
import json
import math
import warnings
from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd

from .config import MODEL_DIR, DATA_DIR

MODEL_DIR = MODEL_DIR / "seed_germination_ai"
SOURCE_DATASET_PATH = DATA_DIR / "model_sources" / "agrinursery-observations.csv"
COUNT_SOURCE_DATASET_PATH = DATA_DIR / "model_sources" / "agrinursery-observations-updated-batch-ids-trays.csv"
COUNT_PREPARED_DATASET_PATH = DATA_DIR / "model_sources" / "agrinursery-observations-updated-batch-ids-trays-count-training.csv"
UPDATED_STATUS_FILENAME = "random_forest_germination_status_updated_batches.joblib"
UPDATED_STATUS_METADATA_FILENAME = "germination_status_updated_batches_metadata.json"
REGRESSOR_FILENAME = "random_forest_days_to_germination.joblib"
CLASSIFIER_FILENAME = "random_forest_germination_status.joblib"
COUNT_REGRESSOR_FILENAME = "random_forest_germinated_count_updated_batches.joblib"
METADATA_FILENAME = "model_metadata.json"
METRICS_FILENAME = "validation_metrics.json"
MANIFEST_FILENAME = "deployment_manifest.json"
COUNT_METADATA_FILENAME = "germination_count_updated_batches_metadata.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_package() -> tuple[dict, dict, dict]:
    paths = {
        "regressor": MODEL_DIR / REGRESSOR_FILENAME,
        "classifier": MODEL_DIR / CLASSIFIER_FILENAME,
        "metadata": MODEL_DIR / METADATA_FILENAME,
        "metrics": MODEL_DIR / METRICS_FILENAME,
        "manifest": MODEL_DIR / MANIFEST_FILENAME,
    }
    missing = [name for name, path in paths.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Germination model package files are missing: " + ", ".join(missing))

    manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    metadata = json.loads(paths["metadata"].read_text(encoding="utf-8"))
    metrics = json.loads(paths["metrics"].read_text(encoding="utf-8"))
    for name in (REGRESSOR_FILENAME, CLASSIFIER_FILENAME, METADATA_FILENAME, METRICS_FILENAME):
        if manifest.get("artifact_sha256", {}).get(name) != _sha256(MODEL_DIR / name):
            raise ValueError(f"Germination model package integrity check failed: {name}")
    if not SOURCE_DATASET_PATH.is_file():
        raise FileNotFoundError("The model's source dataset is missing.")
    if manifest.get("source_dataset_sha256") != _sha256(SOURCE_DATASET_PATH):
        raise ValueError("The germination model source dataset does not match its deployment manifest.")
    if metadata.get("model_version") != manifest.get("model_version"):
        raise ValueError("The germination model package version is inconsistent.")
    return metadata, metrics, manifest


@lru_cache(maxsize=1)
def load_models() -> tuple[object, object, dict, dict, dict, list[str]]:
    metadata, metrics, manifest = _read_package()
    regressor_path = MODEL_DIR / REGRESSOR_FILENAME
    classifier_path = MODEL_DIR / CLASSIFIER_FILENAME
    compatibility_warnings = []

    import sklearn

    trained_version = metadata.get("scikit_learn_version")
    if trained_version != sklearn.__version__:
        compatibility_warnings.append(
            f"Artifacts were saved with scikit-learn {trained_version}; runtime is {sklearn.__version__}. "
            "Inference loaded successfully, but cross-version compatibility is not guaranteed."
        )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        regressor = joblib.load(regressor_path)
        classifier = joblib.load(classifier_path)
    if caught and not compatibility_warnings:
        compatibility_warnings.extend(sorted({str(item.message) for item in caught}))

    expected_features = metadata.get("feature_columns", [])
    for label, model in (("regression", regressor), ("classification", classifier)):
        if list(getattr(model, "feature_names_in_", [])) != expected_features:
            raise ValueError(f"The imported {label} artifact does not match its recorded feature contract.")
    return regressor, classifier, metadata, metrics, manifest, compatibility_warnings


@lru_cache(maxsize=1)
def load_count_model() -> tuple[object, dict]:
    """Load the separate count RF and verify it against its source and metadata."""
    count_model_path = MODEL_DIR / COUNT_REGRESSOR_FILENAME
    count_metadata_path = MODEL_DIR / COUNT_METADATA_FILENAME
    if not count_model_path.is_file() or not count_metadata_path.is_file():
        raise FileNotFoundError("The germinated-count Random Forest artifact is unavailable.")
    metadata = json.loads(count_metadata_path.read_text(encoding="utf-8"))
    if not COUNT_SOURCE_DATASET_PATH.is_file():
        raise FileNotFoundError("The germinated-count model source CSV is unavailable.")
    if metadata.get("source_sha256") != _sha256(COUNT_SOURCE_DATASET_PATH):
        raise ValueError("The germinated-count model source CSV does not match its recorded hash.")
    if not COUNT_PREPARED_DATASET_PATH.is_file():
        raise FileNotFoundError("The prepared batch/tray count training CSV is unavailable.")
    if metadata.get("prepared_sha256") != _sha256(COUNT_PREPARED_DATASET_PATH):
        raise ValueError("The prepared count training CSV does not match the count model metadata.")
    if metadata.get("artifact_sha256") != _sha256(count_model_path):
        raise ValueError("The germinated-count model artifact does not match its recorded hash.")
    model = joblib.load(count_model_path)
    if list(getattr(model, "feature_names_in_", [])) != metadata.get("feature_columns"):
        raise ValueError("The germinated-count artifact does not match its recorded feature contract.")
    return model, metadata


@lru_cache(maxsize=1)
def load_updated_status_model() -> tuple[object, dict]:
    """Load the status RF trained with date-derived labels and verified source hashes."""
    model_path = MODEL_DIR / UPDATED_STATUS_FILENAME
    metadata_path = MODEL_DIR / UPDATED_STATUS_METADATA_FILENAME
    if not model_path.is_file() or not metadata_path.is_file():
        raise FileNotFoundError("The updated batch/tray germination-status model is unavailable.")
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if not COUNT_SOURCE_DATASET_PATH.is_file() or not COUNT_PREPARED_DATASET_PATH.is_file():
        raise FileNotFoundError("The updated status model source or prepared CSV is unavailable.")
    if metadata.get("source_sha256") != _sha256(COUNT_SOURCE_DATASET_PATH):
        raise ValueError("The updated status model source CSV does not match its metadata.")
    if metadata.get("prepared_sha256") != _sha256(COUNT_PREPARED_DATASET_PATH):
        raise ValueError("The prepared status training CSV does not match its metadata.")
    if metadata.get("artifact_sha256") != _sha256(model_path):
        raise ValueError("The updated status model artifact does not match its metadata.")
    model = joblib.load(model_path)
    if list(getattr(model, "feature_names_in_", [])) != metadata.get("feature_columns"):
        raise ValueError("The updated status model does not match its feature contract.")
    return model, metadata


def predict_germinated_count(payload: dict) -> dict:
    """Predict the count target from the separate count Random Forest."""
    model, metadata = load_count_model()
    required = metadata.get("feature_columns", [])
    values = {
        "elapsed_days_from_dates": payload.get("elapsed_days_from_dates", payload.get("days_since_planting")),
        "temperature": payload.get("temperature"),
        "air_humidity": payload.get("air_humidity"),
        "soil_moisture": payload.get("soil_moisture"),
        "seed_type": payload.get("seed_type", payload.get("crop_name")),
        "variety": payload.get("variety", payload.get("seed_variety")),
        "tray": payload.get("tray", payload.get("tray_identifier", "A1")),
    }
    missing = [name for name in required if values.get(name) is None]
    if missing:
        raise ValueError("Missing count-model inputs: " + ", ".join(missing))
    numeric = ["elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture"]
    row = {}
    for name in numeric:
        try:
            number = float(values[name])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Count-model input {name} must be numeric.") from exc
        if not math.isfinite(number):
            raise ValueError(f"Count-model input {name} must be finite.")
        row[name] = number
    row["seed_type"] = str(values["seed_type"]).strip().casefold()
    if row["seed_type"] == "pechay":
        row["seed_type"] = "petchay"
    row["variety"] = str(values["variety"]).strip().casefold()
    if row["variety"] == "native pechay":
        row["variety"] = "native petchay"
    row["tray"] = str(values["tray"]).strip().upper()
    frame = pd.DataFrame([row], columns=required)
    return {
        "estimated_germinated_count": round(max(0.0, float(model.predict(frame)[0])), 2),
        "model_version": metadata.get("model_version"),
    }


def model_details() -> dict:
    regressor, classifier, metadata, metrics, manifest, compatibility_warnings = load_models()
    count_model, count_metadata = load_count_model()
    status_model, status_metadata = load_updated_status_model()
    del regressor, classifier, count_model, status_model
    dataset = {
        "file": metadata.get("source_file"),
        "sha256": manifest.get("source_dataset_sha256"),
        "rows": metadata.get("training_rows"),
        "rows_per_crop": manifest.get("rows_per_crop", {}),
        "batch_groups": metadata.get("batch_groups"),
        "batches_per_crop": metadata.get("batches_per_crop", {}),
        "provenance": "supplied research dataset; source labels not independently verified",
    }
    artifacts = {
        "germination_timing": {
            "available": True,
            "filename": REGRESSOR_FILENAME,
            "model_version": metadata.get("model_version"),
            "task": "regression",
            "target": metadata.get("regression", {}).get("target"),
            "artifact_sha256": manifest.get("artifact_sha256", {}).get(REGRESSOR_FILENAME),
        },
        "germination_status": {
            "available": True,
            "filename": UPDATED_STATUS_FILENAME,
            "model_version": status_metadata.get("model_version"),
            "task": "classification",
            "target": status_metadata.get("target"),
            "artifact_sha256": status_metadata.get("artifact_sha256"),
            "metrics": status_metadata.get("metrics"),
            "training_data_provenance": status_metadata.get("training_data_provenance"),
        },
        "germination_count": {
            "available": True,
            "filename": COUNT_REGRESSOR_FILENAME,
            "model_version": count_metadata.get("model_version"),
            "task": "germinated_count_regression",
            "target": count_metadata.get("target"),
            "artifact_sha256": count_metadata.get("artifact_sha256"),
            "training_data_provenance": count_metadata.get("training_data_provenance"),
            "training_data_file": count_metadata.get("source_file"),
            "training_data_rows": count_metadata.get("training_rows"),
            "metrics": count_metadata.get("metrics"),
            "data_quality_warnings": count_metadata.get("data_quality_warnings", []),
        },
    }
    return {
        "available": True,
        "model_version": metadata.get("model_version"),
        "artifacts": artifacts,
        "training_dataset": dataset,
        "status_training_dataset": {
            "file": status_metadata.get("source_file"),
            "sha256": status_metadata.get("source_sha256"),
            "prepared_file": status_metadata.get("prepared_file"),
            "prepared_sha256": status_metadata.get("prepared_sha256"),
            "source_rows": status_metadata.get("source_rows"),
            "rows": status_metadata.get("training_rows"),
            "excluded_source_rows": status_metadata.get("excluded_source_rows"),
            "batch_groups": status_metadata.get("batch_groups"),
            "batches_per_crop": status_metadata.get("batches_per_crop", {}),
            "target_definition": status_metadata.get("target_definition"),
            "target_source_disagreements_corrected": status_metadata.get("target_source_disagreements_corrected"),
            "provenance": status_metadata.get("training_data_provenance"),
            "metrics": status_metadata.get("metrics"),
            "warnings": status_metadata.get("data_quality_warnings", []),
        },
        "count_training_dataset": {
            "file": count_metadata.get("source_file"),
            "sha256": count_metadata.get("source_sha256"),
            "prepared_file": count_metadata.get("prepared_file"),
            "prepared_sha256": count_metadata.get("prepared_sha256"),
            "source_rows": count_metadata.get("source_rows"),
            "rows": count_metadata.get("training_rows"),
            "excluded_source_rows": count_metadata.get("excluded_source_rows"),
            "rows_per_crop": count_metadata.get("rows_per_crop", {}),
            "batch_groups": count_metadata.get("batch_groups"),
            "batches_per_crop": count_metadata.get("batches_per_crop", {}),
            "unique_seed_ids": count_metadata.get("unique_seed_ids"),
            "tray_values": count_metadata.get("tray_values", []),
            "provenance": count_metadata.get("training_data_provenance"),
            "denominator_note": count_metadata.get("denominator_note"),
            "metrics": count_metadata.get("metrics"),
            "warnings": count_metadata.get("data_quality_warnings", []),
        },
        "features": metadata.get("feature_columns", []),
        "numeric_training_ranges": metadata.get("numeric_training_ranges", {}),
        "environment_sensor_units": metadata.get("environment_sensor_units", {}),
        "metrics": metrics,
        "limitations": metadata.get("limitations", []),
        "count_model_limitations": count_metadata.get("data_quality_warnings", []),
        "status_model_limitations": status_metadata.get("data_quality_warnings", []),
        "status_metrics": status_metadata.get("metrics"),
        "compatibility_warnings": compatibility_warnings,
        "production_eligible": False,
        "real_world_validated": False,
    }


def predict(payload: dict) -> dict:
    required = (
        "seed_type", "variety", "elapsed_days_from_dates", "temperature",
        "air_humidity", "soil_moisture",
    )
    missing = [name for name in required if payload.get(name) is None]
    if missing:
        raise ValueError("Missing model inputs: " + ", ".join(missing))
    numeric = {}
    for name in required[2:]:
        try:
            numeric[name] = float(payload[name])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Model input {name} must be numeric.") from exc
        if not math.isfinite(numeric[name]):
            raise ValueError(f"Model input {name} must be a finite number.")

    display_crop = str(payload["seed_type"]).strip()
    model_crop = "Petchay" if display_crop.casefold() == "pechay" else display_crop
    variety = str(payload["variety"]).strip()
    regressor, _legacy_classifier, metadata, _metrics, manifest, _warnings = load_models()
    classifier, status_metadata = load_updated_status_model()
    category_values = manifest.get("categorical_training_values", {})
    matched_categories = {}
    for name, value in (("seed_type", model_crop), ("variety", variety)):
        trained_values = category_values.get(name, [])
        match = next((str(item) for item in trained_values if str(item).casefold() == value.casefold()), None)
        matched_categories[name] = match if match is not None else value
    row = pd.DataFrame([{
        "elapsed_days_from_dates": numeric["elapsed_days_from_dates"],
        "temperature": numeric["temperature"],
        "air_humidity": numeric["air_humidity"],
        "soil_moisture": numeric["soil_moisture"],
        "seed_type": matched_categories["seed_type"],
        "variety": matched_categories["variety"],
    }])
    estimated_days = float(regressor.predict(row)[0])
    status_categories = status_metadata.get("categorical_training_values", {})
    status_values = {
        "seed_type": next((str(item) for item in status_categories.get("seed_type", []) if str(item).casefold() == model_crop.casefold()), model_crop),
        "variety": next((str(item) for item in status_categories.get("variety", []) if str(item).casefold() == variety.casefold()), variety),
        "tray": str(payload.get("tray", "A1")).strip().upper(),
    }
    status_row_values = {
        **row.iloc[0].to_dict(),
        **status_values,
    }
    status_row = pd.DataFrame(
        [{name: status_row_values[name] for name in status_metadata.get("feature_columns", [])}],
        columns=status_metadata.get("feature_columns", []),
    )
    probabilities = classifier.predict_proba(status_row)[0]
    classes = list(classifier.named_steps["model"].classes_)
    germinated_probability = float(probabilities[classes.index(1)]) if 1 in classes else 0.0

    range_warnings = []
    for name in required[2:]:
        bounds = metadata.get("numeric_training_ranges", {}).get(name)
        value = numeric[name]
        if bounds and not float(bounds["min"]) <= value <= float(bounds["max"]):
            range_warnings.append(
                f"{name}={value:g} is outside the training range "
                f"[{bounds['min']:g}, {bounds['max']:g}]. Prediction may be unreliable."
            )
    for name, value in (("seed_type", model_crop), ("variety", variety)):
        trained_values = category_values.get(name, [])
        if trained_values and matched_categories[name] == value and value not in trained_values:
            range_warnings.append(
                f"{name}={value!r} was not present in training data; its category may not be represented."
            )

    return {
        "seed_type": display_crop,
        "variety": variety,
        "estimated_total_days_to_germination": round(estimated_days, 2),
        "estimated_days_remaining": round(max(0.0, estimated_days - numeric["elapsed_days_from_dates"]), 2),
        "probability_germinated_by_observation_date": round(germinated_probability, 4),
        "predicted_status": (
            "Germinated by observation date"
            if germinated_probability >= 0.5
            else "Not yet germinated by observation date"
        ),
        "range_warnings": range_warnings,
        "model_version": metadata.get("model_version"),
        "status_model_version": status_metadata.get("model_version"),
        "limitations": metadata.get("limitations", []),
        "status_model_limitations": status_metadata.get("data_quality_warnings", []),
    }
