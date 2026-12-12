"""Train the optional count Random Forest from the supplied observation file."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from .prepare_updated_count_dataset import (
    PREPARED_PATH,
    SOURCE_PATH,
    prepare_updated_count_dataset,
)

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "seed_germination_ai"
MODEL_PATH = MODEL_DIR / "random_forest_germinated_count_updated_batches.joblib"
METADATA_PATH = MODEL_DIR / "germination_count_updated_batches_metadata.json"
FEATURES = [
    "elapsed_days_from_dates", "temperature", "air_humidity", "soil_moisture",
    "seed_type", "variety", "tray",
]
NUMERIC_FEATURES = FEATURES[:4]
CATEGORICAL_FEATURES = FEATURES[4:]
TARGET = "germinated_count_target"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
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
        ("model", RandomForestRegressor(
            n_estimators=300, max_depth=10, min_samples_leaf=2,
            random_state=42, n_jobs=-1,
        )),
    ])


def _metrics(actual, predicted) -> dict[str, float]:
    return {
        "mae_count": float(mean_absolute_error(actual, predicted)),
        "rmse_count": float(np.sqrt(mean_squared_error(actual, predicted))),
        "r2": float(r2_score(actual, predicted)),
    }


def load_count_training_data(path: Path = SOURCE_PATH) -> tuple[pd.DataFrame, pd.Series]:
    if not path.is_file():
        raise FileNotFoundError(f"Count training data not found: {path}")
    preparation = prepare_updated_count_dataset(path, PREPARED_PATH)
    df = pd.read_csv(PREPARED_PATH)
    required = {
        "seed_type", "variety", "observation_date", "planting_date", "temperature",
        "air_humidity", "soil_moisture", "batch_id", "seed_id", "tray",
        "seeds_germinated", TARGET, "elapsed_days_from_dates", "data_status",
    }
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError("Count dataset is missing required columns: " + ", ".join(missing))
    if len(df) != 1200:
        raise ValueError(f"Expected 1,200 prepared count records; found {len(df)}.")
    if set(df["data_status"].astype(str)) != {"SYNTHETIC_SIMULATED_NOT_REAL"}:
        raise ValueError("Prepared count rows must be explicitly marked synthetic, not real-world observations.")

    target = pd.to_numeric(df[TARGET], errors="coerce")
    duplicate_target = pd.to_numeric(df["seeds_germinated"], errors="coerce")
    if target.isna().any() or not np.isfinite(target.to_numpy(dtype=float)).all():
        raise ValueError("germinated_count_target must contain finite numeric labels.")
    if not target.equals(duplicate_target):
        raise ValueError("germinated_count_target does not match seeds_germinated in every row.")
    if (target < 0).any() or (target % 1 != 0).any():
        raise ValueError("Germinated count labels must be non-negative whole counts.")

    counts = df["seed_type"].value_counts().to_dict()
    if len(counts) != 4 or any(value != 300 for value in counts.values()):
        raise ValueError(f"Expected 300 prepared records for each of four crops; found {counts}.")
    if df["batch_id"].nunique() != 200:
        raise ValueError("Expected 200 updated batch groups for count-model training.")
    if df.groupby("seed_type")["batch_id"].nunique().ne(50).any():
        raise ValueError("Expected 50 batch groups per crop for count-model training.")
    if "seeds_planted" not in df.columns:
        # Count training remains possible, but the target percentage cannot be
        # inferred from this file; prediction uses the registered batch size.
        denominator_note = "The source file has no seeds_planted field."
    else:
        denominator_note = "The source file includes seeds_planted."

    X = pd.DataFrame({
        "elapsed_days_from_dates": pd.to_numeric(df["elapsed_days_from_dates"], errors="coerce"),
        "temperature": pd.to_numeric(df["temperature"], errors="coerce"),
        "air_humidity": pd.to_numeric(df["air_humidity"], errors="coerce"),
        "soil_moisture": pd.to_numeric(df["soil_moisture"], errors="coerce"),
        "seed_type": df["seed_type"].astype(str).str.strip().str.casefold(),
        "variety": df["variety"].astype(str).str.strip().str.casefold(),
        "tray": df["tray"].astype(str).str.strip().str.upper(),
    })
    if X.isna().any().any() or not np.isfinite(X[NUMERIC_FEATURES].to_numpy(dtype=float)).all():
        raise ValueError("Count-model features contain missing or non-finite values.")
    X["seed_type"] = X["seed_type"].replace({"pechay": "petchay"})
    X["variety"] = X["variety"].replace({"native pechay": "native petchay"})
    X.attrs["denominator_note"] = denominator_note
    X.attrs["preparation"] = preparation
    X.attrs["prepared_sha256"] = _sha256(PREPARED_PATH)
    X.attrs["seed_id_unique"] = bool(df["seed_id"].astype(str).is_unique)
    X.attrs["zero_count_rows"] = int((target == 0).sum())
    return X, target.astype(float)


def train_count_model() -> dict[str, Any]:
    X, y = load_count_training_data()
    df = pd.read_csv(PREPARED_PATH)
    group_ids = df["batch_id"].astype(str)
    # Hold out whole batches within each crop. No observations from one batch
    # can appear on both sides of the reported holdout metric.
    rng = np.random.RandomState(42)
    test_groups: set[str] = set()
    for _crop, crop_rows in df.groupby("seed_type"):
        groups = np.array(sorted(crop_rows["batch_id"].astype(str).unique()))
        test_groups.update(rng.choice(groups, size=10, replace=False).tolist())
    test_mask = group_ids.isin(test_groups).to_numpy()
    train_index = np.flatnonzero(~test_mask)
    test_index = np.flatnonzero(test_mask)
    holdout_model = _make_model().fit(X.iloc[train_index], y.iloc[train_index])
    holdout_metrics = _metrics(y.iloc[test_index], holdout_model.predict(X.iloc[test_index]))

    grouped_scores = []
    for train_rows, test_rows in GroupKFold(n_splits=5).split(X, y, groups=group_ids):
        fold_model = _make_model().fit(X.iloc[train_rows], y.iloc[train_rows])
        grouped_scores.append(_metrics(y.iloc[test_rows], fold_model.predict(X.iloc[test_rows])))
    grouped_metrics = {
        "folds": len(grouped_scores),
        "grouping": "batch_id (folds retain all six rows from each batch together)",
        "mean_mae_count": float(np.mean([score["mae_count"] for score in grouped_scores])),
        "mean_rmse_count": float(np.mean([score["rmse_count"] for score in grouped_scores])),
        "mean_r2": float(np.mean([score["r2"] for score in grouped_scores])),
        "per_fold": grouped_scores,
    }

    final_model = _make_model().fit(X, y)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(final_model, MODEL_PATH)
    raw = pd.read_csv(SOURCE_PATH)
    prepared = pd.read_csv(PREPARED_PATH)
    preparation = X.attrs["preparation"]
    metadata: dict[str, Any] = {
        "model_version": "agrinursery-germinated-count-rf-v2-updated-batches",
        "trained_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "artifact": MODEL_PATH.name,
        "artifact_sha256": _sha256(MODEL_PATH),
        "source_file": SOURCE_PATH.name,
        "source_sha256": _sha256(SOURCE_PATH),
        "prepared_file": PREPARED_PATH.name,
        "prepared_sha256": _sha256(PREPARED_PATH),
        "source_rows": int(len(raw)),
        "training_rows": len(X),
        "excluded_source_rows": preparation["excluded_rows"],
        "excluded_batch_ids": preparation["excluded_batch_ids"],
        "rows_per_crop": {str(crop): int(count) for crop, count in prepared["seed_type"].value_counts().sort_index().items()},
        "batch_groups": int(group_ids.nunique()),
        "batches_per_crop": {str(crop): int(group["batch_id"].nunique()) for crop, group in prepared.groupby("seed_type")},
        "unique_seed_ids": int(prepared["seed_id"].nunique()),
        "tray_values": sorted(prepared["tray"].astype(str).unique().tolist()),
        "feature_columns": FEATURES,
        "numeric_features": NUMERIC_FEATURES,
        "categorical_features": CATEGORICAL_FEATURES,
        "target": TARGET,
        "target_meaning": "Supplied germinated_count_target, corrected to zero when germination_date is after observation_date; original labels are retained in source columns.",
        "target_min": int(y.min()),
        "target_max": int(y.max()),
        "target_has_zero_examples": bool((y == 0).any()),
        "zero_count_training_rows": X.attrs["zero_count_rows"],
        "count_labels_corrected_for_pre_germination_rows": preparation["count_labels_corrected_for_pre_germination_rows"],
        "source_has_seeds_planted_denominator": "seeds_planted" in prepared.columns,
        "metrics": {"batch_group_holdout": holdout_metrics, "grouped_cross_validation": grouped_metrics},
        "training_data_provenance": "user-provided updated batch/tray CSV; model subset explicitly marked SYNTHETIC_SIMULATED_NOT_REAL",
        "production_eligible": False,
        "real_world_validated": False,
        "data_quality_warnings": [
            "This model is trained on 1,200 synthetic rows in 200 updated batch groups (50 per crop), with tray included as a feature.",
            "The 800 BATCH02 rows were excluded because each crop repeats one seed_id across many planting histories; they are retained unchanged in the source CSV.",
            "The source labels every row as real, but the model-ready subset is explicitly marked SYNTHETIC_SIMULATED_NOT_REAL because the source provenance is not independently established.",
            "The by-observation status target in the prepared dataset is recalculated from germination_date <= observation_date; the supplied target column is not trusted.",
            f"{preparation['count_labels_corrected_for_pre_germination_rows']} positive count labels conflicted with later germination dates; corrected to zero in the prepared copy while source labels remain preserved.",
            "The source has no seeds_planted denominator, so percentage must use the registered batch size at inference.",
            f"{preparation['elapsed_mismatch_rows_corrected']} selected rows disagreed with date-derived elapsed days; corrected values are used in the prepared copy.",
            "The source dates for timing span implausibly long durations; this count model must not be used as evidence that the timing model is validated.",
            "Metrics use batch-grouped holdout and cross-validation, but remain exploratory because the underlying rows are synthetic/curated.",
        ],
        "scikit_learn_version": sklearn.__version__,
        "denominator_note": X.attrs["denominator_note"],
    }
    METADATA_PATH.write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return metadata


if __name__ == "__main__":
    print(json.dumps(train_count_model(), indent=2))
