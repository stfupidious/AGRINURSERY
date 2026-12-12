"""Train and evaluate the AgriNursery dual Random Forest pipelines."""
from __future__ import annotations

import json
import math
from datetime import datetime
import hashlib
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    cohen_kappa_score,
    confusion_matrix,
    f1_score,
    matthews_corrcoef,
    mean_absolute_error,
    mean_absolute_percentage_error,
    median_absolute_error,
    precision_score,
    r2_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import (
    KFold,
    StratifiedKFold,
    cross_validate,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from .artifacts import save_verified_artifact

from .config import (
    BATCH_FEATURES,
    BATCH_MODEL_PATH,
    CATEGORICAL_BATCH_FEATURES,
    CATEGORICAL_CROP_FEATURES,
    CROP_FEATURES,
    CROP_MODEL_PATH,
    DATASET_PATH,
    EXPECTED_CROPS,
    EXPECTED_ROWS,
    EXPECTED_ROWS_PER_CROP,
    EXPECTED_TRAY,
    FORBIDDEN_RAW_FEATURES,
    METRICS_JSON_PATH,
    METRICS_MARKDOWN_PATH,
    NUMERIC_BATCH_FEATURES,
    NUMERIC_CROP_FEATURES,
    REPORT_DIR,
    REQUIRED_COLUMNS,
    MODEL_DIR,
)


def _make_one_hot_encoder() -> OneHotEncoder:
    """Support both current sklearn sparse_output and older sparse argument."""
    try:
        return OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    except TypeError:  # scikit-learn < 1.2
        return OneHotEncoder(handle_unknown="ignore", sparse=False)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (np.ndarray,)):
        return _json_safe(value.tolist())
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def load_and_validate_dataset(dataset_path: Path = DATASET_PATH) -> pd.DataFrame:
    """Load the canonical CSV and enforce the requested dataset invariants."""
    dataset_path = Path(dataset_path)
    if not dataset_path.is_file():
        raise FileNotFoundError(
            f"Dataset not found: {dataset_path}. Place the real dataset at "
            f"data/{dataset_path.name}; no synthetic data is generated."
        )

    df = pd.read_csv(dataset_path)
    if tuple(df.columns) != REQUIRED_COLUMNS:
        raise ValueError(
            "Dataset columns must exactly match the required 15-column schema; "
            f"found {list(df.columns)}"
        )
    assert len(df) == EXPECTED_ROWS, (
        f"Expected exactly {EXPECTED_ROWS} rows; found {len(df)}"
    )

    crop_counts = df["seed_type"].value_counts(dropna=False).to_dict()
    assert set(crop_counts) == set(EXPECTED_CROPS), (
        f"Expected exactly these crop labels {EXPECTED_CROPS}; found {crop_counts}"
    )
    for crop in EXPECTED_CROPS:
        assert crop_counts.get(crop, 0) == EXPECTED_ROWS_PER_CROP, (
            f"Expected {EXPECTED_ROWS_PER_CROP} rows for {crop}; "
            f"found {crop_counts.get(crop, 0)}"
        )

    if df.isna().any().any():
        raise ValueError(f"Dataset contains missing values: {df.isna().sum()[df.isna().sum() > 0].to_dict()}")
    string_columns = [
        "seed_id", "seed_type", "variety", "batch_id", "monitoring_area",
        "tray", "recorded_environment", "data_status",
    ]
    for column in string_columns:
        if df[column].astype(str).str.strip().eq("").any():
            raise ValueError(f"{column} contains blank values")
    if set(df["tray"].astype(str).unique()) != {EXPECTED_TRAY}:
        raise ValueError(
        f'All tray values must equal "{EXPECTED_TRAY}"; found '
        f'{sorted(df["tray"].astype(str).unique().tolist())}'
        )

    # Parse all required date columns exactly as specified.
    for column in ("planting_date", "germination_date", "observation_date"):
        df[column] = pd.to_datetime(df[column], errors="coerce")
        assert df[column].notna().all(), (
            f"{column} has missing or invalid dates after pd.to_datetime"
        )

    # Make numeric model inputs explicit and fail fast on invalid values.
    numeric_columns = [
        "days_since_planting", "temperature", "air_humidity", "soil_moisture"
    ]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["days_to_germinate"] = (
        df["germination_date"] - df["planting_date"]
    ).dt.days
    assert df["days_to_germinate"].notna().all(), "days_to_germinate contains null values"
    assert (df["days_to_germinate"] > 0).all(), (
        "days_to_germinate must be strictly positive for every row"
    )
    observed_days = (df["observation_date"] - df["planting_date"]).dt.days
    if not np.array_equal(observed_days.to_numpy(), df["days_since_planting"].to_numpy()):
        raise ValueError("days_since_planting does not match observation_date minus planting_date")

    # Parse provenance JSON for validation and warnings. It is never a model feature.
    parsed_environment = []
    for index, raw_value in df["recorded_environment"].items():
        try:
            value = json.loads(raw_value)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"recorded_environment row {index} is not valid JSON") from exc
        if not isinstance(value, dict):
            raise ValueError(f"recorded_environment row {index} must be a JSON object")
        parsed_environment.append(value)
    df.attrs["recorded_environment_metadata"] = parsed_environment

    # Confirm all inputs and targets used by either model are complete.
    model_required = sorted(set(BATCH_FEATURES + CROP_FEATURES + ["days_to_germinate"]))
    null_counts = df[model_required].isna().sum()
    bad_nulls = null_counts[null_counts > 0].to_dict()
    assert not bad_nulls, f"Null/NaN values found in model features or targets: {bad_nulls}"

    for column in CATEGORICAL_BATCH_FEATURES + CATEGORICAL_CROP_FEATURES:
        df[column] = df[column].astype(str)
    for column in NUMERIC_BATCH_FEATURES + NUMERIC_CROP_FEATURES:
        df[column] = pd.to_numeric(df[column], errors="coerce")
    assert np.isfinite(df[NUMERIC_BATCH_FEATURES + NUMERIC_CROP_FEATURES].to_numpy(dtype=float)).all(), (
        "Numeric model features contain non-finite values"
    )

    # Leakage prevention: raw identifiers and date/JSON metadata are never inputs.
    for feature_list, label in ((BATCH_FEATURES, "batch regressor"), (CROP_FEATURES, "crop classifier")):
        forbidden_used = FORBIDDEN_RAW_FEATURES.intersection(feature_list)
        assert not forbidden_used, f"{label} contains forbidden raw features: {forbidden_used}"

    return df


def dataset_quality_warnings(df: pd.DataFrame) -> list[str]:
    metadata = df.attrs.get("recorded_environment_metadata", [])
    warnings = []
    if metadata and any(item.get("measurement_scope") == "shared_nursery" for item in metadata):
        warnings.append(
            "Sensor values are shared nursery readings assigned to batches, not batch-specific measurements."
        )
    if (df["observation_date"] > df["germination_date"]).all():
        warnings.append("Every sensor observation was recorded after the listed germination date.")
    association_sources = {item.get("association_source") for item in metadata}
    if "nursery_assignment_to_seed_batch" in association_sources:
        warnings.append("Sensor-to-batch links are nursery assignments rather than measurements from each batch.")
    warnings.append(
        "This dataset supports experimental estimates only; it does not validate prospective germination forecasts."
    )
    return warnings


def _make_preprocessor(numeric_features: list[str], categorical_features: list[str]) -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("numeric", "passthrough", numeric_features),
            ("categorical", _make_one_hot_encoder(), categorical_features),
        ],
        remainder="drop",
        verbose_feature_names_out=False,
    )


def _regression_cv_metrics(pipeline: Pipeline, X: pd.DataFrame, y: pd.Series) -> dict[str, Any]:
    cv = KFold(n_splits=5, shuffle=True, random_state=42)
    scoring = {
        "mae": "neg_mean_absolute_error",
        "rmse": "neg_root_mean_squared_error",
        "r2": "r2",
    }
    scores = cross_validate(pipeline, X, y, cv=cv, scoring=scoring, n_jobs=1, error_score="raise")
    return {
        "folds": 5,
        "mean_mae_days": float((-scores["test_mae"]).mean()),
        "mean_rmse_days": float((-scores["test_rmse"]).mean()),
        "mean_r2": float(scores["test_r2"].mean()),
        "std_mae_days": float((-scores["test_mae"]).std(ddof=1)),
        "std_rmse_days": float((-scores["test_rmse"]).std(ddof=1)),
        "std_r2": float(scores["test_r2"].std(ddof=1)),
    }


def _classification_cv_metrics(pipeline: Pipeline, X: pd.DataFrame, y: pd.Series) -> dict[str, Any]:
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scoring = {
        "accuracy": "accuracy",
        "macro_f1": "f1_macro",
        "roc_auc_ovr": "roc_auc_ovr",
    }
    scores = cross_validate(pipeline, X, y, cv=cv, scoring=scoring, n_jobs=1, error_score="raise")
    return {
        "folds": 5,
        "mean_accuracy": float(scores["test_accuracy"].mean()),
        "mean_macro_f1": float(scores["test_macro_f1"].mean()),
        "mean_roc_auc_ovr": float(scores["test_roc_auc_ovr"].mean()),
        "std_accuracy": float(scores["test_accuracy"].std(ddof=1)),
        "std_macro_f1": float(scores["test_macro_f1"].std(ddof=1)),
        "std_roc_auc_ovr": float(scores["test_roc_auc_ovr"].std(ddof=1)),
    }


def train_models() -> dict[str, Any]:
    df = load_and_validate_dataset(DATASET_PATH)
    data_warnings = dataset_quality_warnings(df)
    dataset_digest = hashlib.sha256(DATASET_PATH.read_bytes()).hexdigest()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    # ---------------- Model 1: Batch germination estimator ----------------
    X_reg = df[BATCH_FEATURES].copy()
    y_reg = df["days_to_germinate"].astype(float)
    X_reg_train, X_reg_test, y_reg_train, y_reg_test = train_test_split(
        X_reg, y_reg, test_size=0.20, random_state=42, stratify=df["seed_type"]
    )
    reg_pipeline = Pipeline(
        steps=[
            ("preprocessor", _make_preprocessor(NUMERIC_BATCH_FEATURES, CATEGORICAL_BATCH_FEATURES)),
            ("model", RandomForestRegressor(
                n_estimators=200, max_depth=10, random_state=42, n_jobs=-1
            )),
        ]
    )
    reg_cv = _regression_cv_metrics(reg_pipeline, X_reg_train, y_reg_train)
    reg_pipeline.fit(X_reg_train, y_reg_train)
    reg_predictions = reg_pipeline.predict(X_reg_test)
    reg_abs_errors = np.abs(y_reg_test.to_numpy() - reg_predictions)
    reg_test_metrics = {
        "mae_days": float(mean_absolute_error(y_reg_test, reg_predictions)),
        "median_absolute_error_days": float(median_absolute_error(y_reg_test, reg_predictions)),
        "rmse_days": float(np.sqrt(np.mean((y_reg_test.to_numpy() - reg_predictions) ** 2))),
        "mape_percent": float(mean_absolute_percentage_error(y_reg_test, reg_predictions) * 100.0),
        "r2": float(r2_score(y_reg_test, reg_predictions)),
        "within_plus_minus_1_day_accuracy_percent": float((reg_abs_errors <= 1.0).mean() * 100.0),
        "per_crop_mae_days": {},
    }
    test_crop_labels = X_reg_test["seed_type"].astype(str).to_numpy()
    y_reg_test_array = y_reg_test.to_numpy()
    for crop in EXPECTED_CROPS:
        mask = test_crop_labels == crop
        reg_test_metrics["per_crop_mae_days"][crop] = (
            float(mean_absolute_error(y_reg_test_array[mask], reg_predictions[mask]))
            if mask.any() else None
        )
    reg_metadata = save_verified_artifact(
        reg_pipeline, BATCH_MODEL_PATH,
        task="batch_germination_regression",
        feature_columns=BATCH_FEATURES,
        target="days_to_germinate",
        dataset_sha256=dataset_digest,
        data_quality_warnings=data_warnings,
        metrics={"cross_validation": reg_cv, "holdout_test": reg_test_metrics},
    )

    # ---------------- Model 2: Crop type classifier ----------------
    X_crop = df[CROP_FEATURES].copy()
    y_crop = df["seed_type"].astype(str)
    X_crop_train, X_crop_test, y_crop_train, y_crop_test = train_test_split(
        X_crop, y_crop, test_size=0.20, random_state=42, stratify=df["seed_type"]
    )
    crop_pipeline = Pipeline(
        steps=[
            ("preprocessor", _make_preprocessor(NUMERIC_CROP_FEATURES, CATEGORICAL_CROP_FEATURES)),
            ("model", RandomForestClassifier(
                n_estimators=200, random_state=42, n_jobs=-1
            )),
        ]
    )
    crop_cv = _classification_cv_metrics(crop_pipeline, X_crop_train, y_crop_train)
    crop_pipeline.fit(X_crop_train, y_crop_train)
    crop_predictions = crop_pipeline.predict(X_crop_test)
    crop_probabilities = crop_pipeline.predict_proba(X_crop_test)
    class_order = crop_pipeline.named_steps["model"].classes_
    crop_test_metrics = {
        "accuracy": float(accuracy_score(y_crop_test, crop_predictions)),
        "macro_precision": float(precision_score(y_crop_test, crop_predictions, average="macro", zero_division=0)),
        "macro_recall": float(recall_score(y_crop_test, crop_predictions, average="macro", zero_division=0)),
        "macro_f1": float(f1_score(y_crop_test, crop_predictions, average="macro", zero_division=0)),
        "roc_auc_ovr_macro": float(roc_auc_score(
            y_crop_test, crop_probabilities, labels=class_order, multi_class="ovr", average="macro"
        )),
        "cohen_kappa": float(cohen_kappa_score(y_crop_test, crop_predictions)),
        "matthews_correlation_coefficient": float(matthews_corrcoef(y_crop_test, crop_predictions)),
        "class_order": [str(value) for value in class_order],
        "classification_report": classification_report(
            y_crop_test, crop_predictions, labels=class_order,
            output_dict=True, zero_division=0
        ),
        "confusion_matrix_raw": confusion_matrix(
            y_crop_test, crop_predictions, labels=class_order
        ).tolist(),
        "confusion_matrix_normalized": confusion_matrix(
            y_crop_test, crop_predictions, labels=class_order, normalize="true"
        ).tolist(),
    }
    crop_metadata = save_verified_artifact(
        crop_pipeline, CROP_MODEL_PATH,
        task="crop_type_classification",
        feature_columns=CROP_FEATURES,
        target="seed_type",
        dataset_sha256=dataset_digest,
        data_quality_warnings=data_warnings,
        metrics={"cross_validation": crop_cv, "holdout_test": crop_test_metrics},
    )

    metrics = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": {
            "path": str(DATASET_PATH),
            "sha256": dataset_digest,
            "rows": int(len(df)),
            "rows_per_crop": {crop: int((df["seed_type"] == crop).sum()) for crop in EXPECTED_CROPS},
            "tray_values": sorted(df["tray"].astype(str).unique().tolist()),
            "feature_leakage_exclusions": sorted(FORBIDDEN_RAW_FEATURES),
            "sklearn_version": sklearn.__version__,
            "training_split_percent": 80,
            "holdout_split_percent": 20,
        },
        "data_quality_warnings": data_warnings,
        "production_eligible": False,
        "model_mode": "active_experimental",
        "training_data_provenance": "synthetic_or_curated_research_dataset",
        "real_world_validated": False,
        "batch_germination_regressor": {
            "artifact": str(BATCH_MODEL_PATH),
            "metadata": str(BATCH_MODEL_PATH.with_name(BATCH_MODEL_PATH.name + ".metadata.json")),
            "production_eligible": reg_metadata["production_eligible"],
            "features": BATCH_FEATURES,
            "cross_validation": reg_cv,
            "holdout_test": reg_test_metrics,
        },
        "crop_type_classifier": {
            "artifact": str(CROP_MODEL_PATH),
            "metadata": str(CROP_MODEL_PATH.with_name(CROP_MODEL_PATH.name + ".metadata.json")),
            "production_eligible": crop_metadata["production_eligible"],
            "features": CROP_FEATURES,
            "cross_validation": crop_cv,
            "holdout_test": crop_test_metrics,
        },
    }
    metrics = _json_safe(metrics)
    METRICS_JSON_PATH.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    METRICS_MARKDOWN_PATH.write_text(build_markdown_report(metrics), encoding="utf-8")
    print_metrics(metrics)
    print(f"\nSaved batch model: {BATCH_MODEL_PATH}")
    print(f"Saved crop model:  {CROP_MODEL_PATH}")
    print(f"Saved metrics:     {METRICS_JSON_PATH}")
    print(f"Saved report:      {METRICS_MARKDOWN_PATH}")
    return metrics


def build_markdown_report(metrics: dict[str, Any]) -> str:
    reg = metrics["batch_germination_regressor"]
    clf = metrics["crop_type_classifier"]
    r = reg["holdout_test"]
    c = clf["holdout_test"]
    lines = [
        "# AgriNursery Active Experimental Random Forest Evaluation", "",
        f"Generated: {metrics['generated_at']}",
        f"Dataset: `{metrics['dataset']['path']}` ({metrics['dataset']['rows']} rows)", "",
        "**Mode:** active experimental model. **Production eligible:** `false`. **Real-world validated:** `false`.",
        "Training data provenance: synthetic or curated research dataset.",
        "Data quality notes: " + " ".join(metrics.get("data_quality_warnings", [])), "",
        "## Batch germination regressor", "",
        "### 5-fold cross-validation", "",
        "| Metric | Mean | Std. dev. |", "|---|---:|---:|",
        f"| MAE (days) | {reg['cross_validation']['mean_mae_days']:.4f} | {reg['cross_validation']['std_mae_days']:.4f} |",
        f"| RMSE (days) | {reg['cross_validation']['mean_rmse_days']:.4f} | {reg['cross_validation']['std_rmse_days']:.4f} |",
        f"| R² | {reg['cross_validation']['mean_r2']:.4f} | {reg['cross_validation']['std_r2']:.4f} |", "",
        "### Hold-out test set", "",
        "| Metric | Value |", "|---|---:|",
        f"| MAE (days) | {r['mae_days']:.4f} |",
        f"| Median absolute error (days) | {r['median_absolute_error_days']:.4f} |",
        f"| RMSE (days) | {r['rmse_days']:.4f} |",
        f"| MAPE | {r['mape_percent']:.2f}% |",
        f"| R² | {r['r2']:.4f} |",
        f"| Within ±1 day | {r['within_plus_minus_1_day_accuracy_percent']:.2f}% |", "",
        "| Crop | MAE (days) |", "|---|---:|",
    ]
    for crop, value in r["per_crop_mae_days"].items():
        lines.append(f"| {crop} | {value:.4f} |" if value is not None else f"| {crop} | n/a |")
    lines += ["", "## Crop type classifier", "", "### 5-fold cross-validation", "",
        "| Metric | Mean | Std. dev. |", "|---|---:|---:|",
        f"| Accuracy | {clf['cross_validation']['mean_accuracy']:.4f} | {clf['cross_validation']['std_accuracy']:.4f} |",
        f"| Macro F1 | {clf['cross_validation']['mean_macro_f1']:.4f} | {clf['cross_validation']['std_macro_f1']:.4f} |",
        f"| ROC-AUC (OvR) | {clf['cross_validation']['mean_roc_auc_ovr']:.4f} | {clf['cross_validation']['std_roc_auc_ovr']:.4f} |", "",
        "### Hold-out test set", "",
        "| Metric | Value |", "|---|---:|",
        f"| Accuracy | {c['accuracy']:.4f} |",
        f"| Macro precision | {c['macro_precision']:.4f} |",
        f"| Macro recall | {c['macro_recall']:.4f} |",
        f"| Macro F1 | {c['macro_f1']:.4f} |",
        f"| ROC-AUC (OvR, macro) | {c['roc_auc_ovr_macro']:.4f} |",
        f"| Cohen's kappa | {c['cohen_kappa']:.4f} |",
        f"| MCC | {c['matthews_correlation_coefficient']:.4f} |", "",
        "### Per-class report", "",
        "| Class | Precision | Recall | F1 | Support |", "|---|---:|---:|---:|---:|",
    ]
    for crop in c["class_order"]:
        item = c["classification_report"][crop]
        lines.append(f"| {crop} | {item['precision']:.4f} | {item['recall']:.4f} | {item['f1-score']:.4f} | {int(item['support'])} |")
    lines += ["", "### Confusion matrices", "", f"Label order: `{c['class_order']}`", "",
        "Raw counts:", "", "```text", str(c["confusion_matrix_raw"]), "```", "",
        "Row-normalized:", "", "```text", str(c["confusion_matrix_normalized"]), "```", ""]
    return "\n".join(lines)


def print_metrics(metrics: dict[str, Any]) -> None:
    reg = metrics["batch_germination_regressor"]
    clf = metrics["crop_type_classifier"]
    print("\n=== BATCH GERMINATION REGRESSOR ===")
    print("5-fold CV: MAE={mean_mae_days:.4f} d | RMSE={mean_rmse_days:.4f} d | R2={mean_r2:.4f}".format(**reg["cross_validation"]))
    r = reg["holdout_test"]
    print("Holdout: MAE={mae_days:.4f} d | MedAE={median_absolute_error_days:.4f} d | RMSE={rmse_days:.4f} d | MAPE={mape_percent:.2f}% | R2={r2:.4f} | ±1d={within_plus_minus_1_day_accuracy_percent:.2f}%".format(**r))
    print("Per-crop MAE:")
    for crop, value in r["per_crop_mae_days"].items():
        print(f"  {crop}: {value:.4f} days" if value is not None else f"  {crop}: n/a")
    print("\n=== CROP TYPE CLASSIFIER ===")
    print("5-fold CV: Accuracy={mean_accuracy:.4f} | Macro-F1={mean_macro_f1:.4f} | ROC-AUC OvR={mean_roc_auc_ovr:.4f}".format(**clf["cross_validation"]))
    c = clf["holdout_test"]
    print("Holdout: Accuracy={accuracy:.4f} | Macro-P={macro_precision:.4f} | Macro-R={macro_recall:.4f} | Macro-F1={macro_f1:.4f} | ROC-AUC OvR={roc_auc_ovr_macro:.4f} | Kappa={cohen_kappa:.4f} | MCC={matthews_correlation_coefficient:.4f}".format(**c))
    print("Class order:", c["class_order"])
    print("Raw confusion matrix:", c["confusion_matrix_raw"])
    print("Normalized confusion matrix:", c["confusion_matrix_normalized"])


if __name__ == "__main__":
    train_models()
