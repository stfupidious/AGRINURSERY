"""Train the date-derived status Random Forest from updated batch/tray data."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from .prepare_updated_count_dataset import (
    PREPARED_PATH,
    SOURCE_PATH,
    prepare_updated_count_dataset,
)

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "seed_germination_ai"
MODEL_PATH = MODEL_DIR / "random_forest_germination_status_updated_batches.joblib"
METADATA_PATH = MODEL_DIR / "germination_status_updated_batches_metadata.json"
FEATURES = [
    "elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture",
    "seed_type", "variety", "tray",
]
NUMERIC_FEATURES = FEATURES[:4]
CATEGORICAL_FEATURES = FEATURES[4:]
TARGET = "germinated_by_observation_target"


def _sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _make_model() -> Pipeline:
    preprocessor = ColumnTransformer(
        transformers=[
            ("numeric", "passthrough", NUMERIC_FEATURES),
            ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL_FEATURES),
        ],
        remainder="drop",
    )
    return Pipeline([
        ("preprocessor", preprocessor),
        ("model", RandomForestClassifier(
            n_estimators=300,
            max_depth=12,
            min_samples_leaf=2,
            class_weight="balanced_subsample",
            random_state=42,
            n_jobs=-1,
        )),
    ])


def _metrics(actual, predicted, probabilities) -> dict[str, float]:
    return {
        "accuracy": float(accuracy_score(actual, predicted)),
        "balanced_accuracy": float(balanced_accuracy_score(actual, predicted)),
        "precision": float(precision_score(actual, predicted, zero_division=0)),
        "recall": float(recall_score(actual, predicted, zero_division=0)),
        "f1": float(f1_score(actual, predicted, zero_division=0)),
        "roc_auc": float(roc_auc_score(actual, probabilities)) if len(np.unique(actual)) == 2 else 0.0,
    }


def train_updated_status_model() -> dict[str, Any]:
    preparation = prepare_updated_count_dataset(SOURCE_PATH, PREPARED_PATH)
    frame = pd.read_csv(PREPARED_PATH)
    X = frame[FEATURES].copy()
    for name in NUMERIC_FEATURES:
        X[name] = pd.to_numeric(X[name], errors="coerce")
    X["seed_type"] = X["seed_type"].astype(str).str.strip().str.casefold().replace({"pechay": "petchay"})
    X["variety"] = X["variety"].astype(str).str.strip().str.casefold().replace({"native pechay": "native petchay"})
    X["tray"] = X["tray"].astype(str).str.strip().str.upper()
    if X.isna().any().any() or not np.isfinite(X[NUMERIC_FEATURES].to_numpy(dtype=float)).all():
        raise ValueError("Updated status model features contain missing or non-finite values.")
    y = pd.to_numeric(frame[TARGET], errors="coerce").astype(int)
    if set(y.unique()) != {0, 1}:
        raise ValueError("Date-derived status training requires both germinated and not-yet-germinated rows.")

    groups = frame["batch_id"].astype(str)
    grouped_scores = []
    for train_index, test_index in GroupKFold(n_splits=5).split(X, y, groups=groups):
        model = _make_model().fit(X.iloc[train_index], y.iloc[train_index])
        predicted = model.predict(X.iloc[test_index])
        probability = model.predict_proba(X.iloc[test_index])[:, 1]
        grouped_scores.append(_metrics(y.iloc[test_index], predicted, probability))

    final_model = _make_model().fit(X, y)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(final_model, MODEL_PATH)
    source = pd.read_csv(SOURCE_PATH)
    source_status_label = pd.to_numeric(frame["germinated_by_observation_target_source"], errors="coerce")
    mismatch_count = int((source_status_label != y).sum())
    per_crop_status = {
        str(crop): {str(label): int(count) for label, count in rows[TARGET].value_counts().sort_index().items()}
        for crop, rows in frame.groupby("seed_type")
    }
    metadata: dict[str, Any] = {
        "model_version": "agrinursery-germination-status-rf-v2-updated-batches",
        "trained_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artifact": MODEL_PATH.name,
        "artifact_sha256": _sha256(MODEL_PATH),
        "source_file": SOURCE_PATH.name,
        "source_sha256": _sha256(SOURCE_PATH),
        "prepared_file": PREPARED_PATH.name,
        "prepared_sha256": _sha256(PREPARED_PATH),
        "source_rows": int(len(source)),
        "training_rows": int(len(frame)),
        "excluded_source_rows": preparation["excluded_rows"],
        "rows_per_crop": {str(crop): int(count) for crop, count in frame["seed_type"].value_counts().sort_index().items()},
        "batch_groups": int(groups.nunique()),
        "batches_per_crop": {str(crop): int(rows["batch_id"].nunique()) for crop, rows in frame.groupby("seed_type")},
        "unique_seed_ids": int(frame["seed_id"].nunique()),
        "feature_columns": FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "categorical_training_values": {
            name: sorted(X[name].astype(str).unique().tolist())
            for name in CATEGORICAL_FEATURES
        },
        "target": TARGET,
        "target_definition": "germination_date <= observation_date, recalculated from parsed dates",
        "target_source_disagreements_corrected": mismatch_count,
        "count_labels_corrected_for_pre_germination_rows": preparation["count_labels_corrected_for_pre_germination_rows"],
        "target_counts": {str(label): int(count) for label, count in y.value_counts().sort_index().items()},
        "target_counts_per_crop": per_crop_status,
        "metrics": {
            "grouped_cross_validation": {
                "folds": len(grouped_scores),
                "grouping": "batch_id; all rows for a batch stay in one fold",
                "mean": {
                    metric: float(np.mean([score[metric] for score in grouped_scores]))
                    for metric in grouped_scores[0]
                },
                "per_fold": grouped_scores,
            }
        },
        "training_data_provenance": "user-provided updated batch/tray CSV; prepared subset explicitly marked SYNTHETIC_SIMULATED_NOT_REAL",
        "production_eligible": False,
        "real_world_validated": False,
        "data_quality_warnings": [
            "The model-ready subset contains 1,200 synthetic rows in 200 batch groups; the 800 BATCH02 rows were excluded because their seed IDs and planting histories are inconsistent.",
            "The supplied REAL_SENSOR_AND_OBSERVATION_DATA status was not trusted; prepared rows are explicitly labeled SYNTHETIC_SIMULATED_NOT_REAL.",
            f"The source germinated_by_observation_target disagreed with date-derived labels in {mismatch_count} selected rows; dates are the label source.",
            f"{preparation['count_labels_corrected_for_pre_germination_rows']} positive germinated-count labels conflicted with later germination dates; corrected to zero in the prepared copy.",
            "Metrics are batch-grouped but remain exploratory and do not establish real nursery performance.",
        ],
        "scikit_learn_version": sklearn.__version__,
    }
    METADATA_PATH.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return metadata


if __name__ == "__main__":
    print(json.dumps(train_updated_status_model(), indent=2))
