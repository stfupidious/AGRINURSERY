"""Save and load dataset-matched experimental model artifacts."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib

from .config import (
    DATASET_PATH,
    METADATA_VERSION,
    MODEL_CONTRACTS,
    MODEL_VERSION,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def metadata_path(artifact: Path) -> Path:
    return Path(f"{artifact}.metadata.json")


def save_verified_artifact(
    model: Any,
    artifact: Path,
    *,
    task: str,
    feature_columns: list[str],
    target: str,
    dataset_sha256: str,
    data_quality_warnings: list[str],
    metrics: dict[str, Any],
) -> dict[str, Any]:
    artifact = Path(artifact)
    contract = MODEL_CONTRACTS.get(artifact.name)
    if not contract or contract["task"] != task or contract["features"] != feature_columns:
        raise ValueError("Refusing to save a model outside the registered task and feature contract.")
    artifact.parent.mkdir(parents=True, exist_ok=True)
    temporary = artifact.with_name(artifact.name + ".tmp")
    joblib.dump(model, temporary)
    temporary.replace(artifact)

    metadata = {
        "metadata_version": METADATA_VERSION,
        "model_version": MODEL_VERSION,
        "task": task,
        "feature_columns": feature_columns,
        "dataset_file": DATASET_PATH.name,
        "dataset_sha256": dataset_sha256,
        "artifact_sha256": sha256_file(artifact),
        "scikit_learn_version": __import__("sklearn").__version__,
        "production_eligible": False,
        "deployment_status": "active_experimental",
        "training_data_provenance": "synthetic_or_curated_research_dataset",
        "real_world_validated": False,
        "target": target,
        "metrics": metrics,
        "data_quality_warnings": data_quality_warnings,
        "leakage_excluded": sorted({
            "seed_id", "batch_id", "planting_date", "germination_date",
            "observation_date", "recorded_environment",
        }),
        "interpretation": (
            "Active for experimental estimates only. The supplied synthetic/curated dataset has "
            "shared nursery sensor readings recorded after germination and does not establish "
            "prospective batch prediction validity."
        ),
    }
    metadata_path(artifact).write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    return metadata


def verify_artifact_metadata(artifact: Path) -> dict[str, Any]:
    artifact = Path(artifact)
    sidecar = metadata_path(artifact)
    if not artifact.is_file() or not sidecar.is_file():
        raise FileNotFoundError(f"Model artifact or metadata is missing: {artifact.name}")
    if not DATASET_PATH.is_file():
        raise FileNotFoundError(f"Training dataset is missing: {DATASET_PATH}")
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Model metadata is unreadable or invalid JSON.") from exc

    contract = MODEL_CONTRACTS.get(artifact.name)
    if not contract:
        raise ValueError("Unknown model artifact name.")
    if metadata.get("metadata_version") != METADATA_VERSION:
        raise ValueError("Unsupported model metadata version.")
    if metadata.get("model_version") != MODEL_VERSION:
        raise ValueError("Model version does not match the application.")
    if metadata.get("task") != contract["task"]:
        raise ValueError("Model task does not match the artifact contract.")
    if metadata.get("feature_columns") != contract["features"]:
        raise ValueError("Model feature columns do not match the application contract.")
    if metadata.get("dataset_sha256") != sha256_file(DATASET_PATH):
        raise ValueError("Model was trained from a different dataset file.")
    if metadata.get("artifact_sha256") != sha256_file(artifact):
        raise ValueError("Model artifact hash does not match its metadata.")
    if metadata.get("production_eligible") is not False:
        raise ValueError("Synthetic-data Random Forest artifacts cannot be marked production eligible.")
    if metadata.get("deployment_status") != "active_experimental":
        raise ValueError("Model artifact is not marked for experimental use.")
    if metadata.get("real_world_validated") is not False:
        raise ValueError("Synthetic-data model cannot claim real-world validation.")

    import sklearn

    if metadata.get("scikit_learn_version") != sklearn.__version__:
        raise ValueError("Model scikit-learn version differs from this runtime.")
    return metadata


def load_verified_artifact(artifact: Path):
    artifact = Path(artifact)
    metadata = verify_artifact_metadata(artifact)
    contract = MODEL_CONTRACTS[artifact.name]
    model = joblib.load(artifact)
    estimator = getattr(model, "named_steps", {}).get("model")
    if (
        list(getattr(model, "feature_names_in_", [])) != contract["features"]
        or type(estimator).__name__ != contract["estimator"]
    ):
        raise ValueError("Loaded model object does not match the expected pipeline contract.")
    return model, metadata
