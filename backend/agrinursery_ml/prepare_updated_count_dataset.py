"""Prepare the updated tray/batch CSV for exploratory count-model training.

The uploaded CSV is preserved unchanged. The BATCH02 history is excluded from
this count model because it repeats one seed_id per crop across many planting
dates. The 200 newly keyed groups are retained, explicitly marked synthetic,
and their date-derived fields are recomputed for a reproducible training file.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .config import DATA_DIR

SOURCE_PATH = DATA_DIR / "model_sources" / "agrinursery-observations-updated-batch-ids-trays.csv"
PREPARED_PATH = DATA_DIR / "model_sources" / "agrinursery-observations-updated-batch-ids-trays-count-training.csv"

_PREFIXES = {
    "Tomato": "TOMATO-",
    "Lettuce": "LETTUCE-",
    "Eggplant": "EGGPLANT-",
    "Petchay": "PECHAY-",
}
_REQUIRED = {
    "seed_id", "seed_type", "observation_date", "days_since_planting",
    "temperature", "air_humidity", "soil_moisture", "germination_date",
    "variety", "batch_id", "planting_date", "monitoring_area", "tray",
    "data_status", "seeds_germinated", "germinated_count_target",
    "germinated_by_observation_target",
}


def prepare_updated_count_dataset(
    source_path: Path = SOURCE_PATH,
    prepared_path: Path = PREPARED_PATH,
) -> dict:
    source_path = Path(source_path)
    prepared_path = Path(prepared_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Updated observation CSV not found: {source_path}")

    raw = pd.read_csv(source_path)
    missing = sorted(_REQUIRED - set(raw.columns))
    if missing:
        raise ValueError("Updated observation CSV is missing columns: " + ", ".join(missing))

    crop_prefix = raw["seed_type"].map(_PREFIXES)
    batch_ids = raw["batch_id"].astype(str).str.strip()
    eligible = crop_prefix.notna() & pd.Series(
        [bool(prefix) and batch_id.startswith(prefix) for prefix, batch_id in zip(crop_prefix, batch_ids)],
        index=raw.index,
    )
    # Do not use BATCH02 rows as individual training examples. Their four
    # seed IDs repeat across 800 records with inconsistent planting histories.
    selected = raw.loc[eligible].copy()
    if len(selected) != 1200:
        raise ValueError(f"Expected 1,200 newly keyed rows after excluding BATCH02 history; found {len(selected)}.")

    batch_counts = selected.groupby("seed_type")["batch_id"].nunique().to_dict()
    if set(batch_counts) != set(_PREFIXES) or any(int(value) != 50 for value in batch_counts.values()):
        raise ValueError(f"Expected 50 updated batch IDs per crop; found {batch_counts}.")
    if selected["batch_id"].nunique() != 200:
        raise ValueError("The prepared dataset must contain exactly 200 batch groups.")
    rows_per_batch = selected.groupby("batch_id").size()
    if not rows_per_batch.eq(6).all():
        raise ValueError("Each updated batch ID must have six observation rows.")
    if selected["seed_id"].astype(str).duplicated().any():
        raise ValueError("A seed_id is repeated in the updated batch groups.")
    if not set(selected["tray"].dropna().astype(str)).issubset({"A1", "A2", "A3"}):
        raise ValueError("Updated tray values must be A1, A2, or A3.")

    planting = pd.to_datetime(selected["planting_date"], errors="coerce")
    observed = pd.to_datetime(selected["observation_date"], errors="coerce")
    germination = pd.to_datetime(selected["germination_date"], errors="coerce")
    if planting.isna().any() or observed.isna().any() or germination.isna().any():
        raise ValueError("Planting, observation, and germination dates must parse for every selected row.")
    if (observed < planting).any():
        raise ValueError("An updated batch observation predates planting.")
    if (germination < planting).any():
        raise ValueError("An updated batch germination date predates planting.")

    target = pd.to_numeric(selected["germinated_count_target"], errors="coerce")
    count = pd.to_numeric(selected["seeds_germinated"], errors="coerce")
    if target.isna().any() or count.isna().any() or not np.array_equal(target.to_numpy(), count.to_numpy()):
        raise ValueError("germinated_count_target must match seeds_germinated for every selected row.")
    if (target < 0).any() or (target % 1 != 0).any():
        raise ValueError("Germination count labels must be non-negative whole numbers.")

    prepared = selected.copy()
    germinated_by_observation = (germination <= observed).astype(int)
    prepared["source_data_status"] = prepared["data_status"].astype(str)
    prepared["data_status"] = "SYNTHETIC_SIMULATED_NOT_REAL"
    prepared["seeds_germinated_source"] = count.astype(int)
    prepared["germinated_count_target_source"] = target.astype(int)
    # A positive cumulative count cannot precede the recorded first-germination
    # date. Preserve the supplied value separately and correct this contradiction
    # in the model-ready copy only.
    corrected_count = target.where(germinated_by_observation.eq(1), 0).astype(int)
    prepared["seeds_germinated"] = corrected_count
    prepared["germinated_count_target"] = corrected_count
    prepared["days_since_planting_source"] = pd.to_numeric(
        prepared["days_since_planting"], errors="coerce"
    )
    elapsed = (observed - planting).dt.days.astype(int)
    prepared["days_since_planting"] = elapsed
    prepared["elapsed_days_from_dates"] = elapsed
    prepared["days_to_germination"] = (germination - planting).dt.days.astype(int)
    prepared["germinated_by_observation_target_source"] = pd.to_numeric(
        prepared["germinated_by_observation_target"], errors="coerce"
    )
    prepared["germinated_by_observation_target"] = germinated_by_observation
    prepared["germination_status_label_source"] = "derived_from_germination_and_observation_dates"
    prepared["provenance_class"] = "synthetic_simulated_not_real"
    prepared["source_file"] = source_path.name

    prepared_path.parent.mkdir(parents=True, exist_ok=True)
    prepared.to_csv(prepared_path, index=False)
    return {
        "source_rows": int(len(raw)),
        "training_rows": int(len(prepared)),
        "excluded_rows": int(len(raw) - len(prepared)),
        "excluded_batch_ids": sorted(set(batch_ids.loc[~eligible])),
        "batch_groups": int(prepared["batch_id"].nunique()),
        "batches_per_crop": {str(crop): int(count) for crop, count in prepared.groupby("seed_type")["batch_id"].nunique().items()},
        "rows_per_crop": {str(crop): int(count) for crop, count in prepared["seed_type"].value_counts().sort_index().items()},
        "source_status_values": sorted(raw["data_status"].dropna().astype(str).unique()),
        "derived_status_counts": {str(label): int(count) for label, count in prepared["germinated_by_observation_target"].value_counts().sort_index().items()},
        "count_labels_corrected_for_pre_germination_rows": int(
            (prepared["germinated_count_target_source"] != prepared["germinated_count_target"]).sum()
        ),
        "corrected_count_distribution": {str(label): int(count) for label, count in prepared["germinated_count_target"].value_counts().sort_index().items()},
        "elapsed_mismatch_rows_corrected": int(
            (prepared["days_since_planting_source"] != prepared["elapsed_days_from_dates"]).sum()
        ),
        "prepared_file": prepared_path.name,
        "tray_values": sorted(prepared["tray"].dropna().astype(str).unique()),
    }
