"""Real-batch readiness validation and source-preserving sensor imports."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import settings
from ..db import utc_now
from .sensors import calculate_soil_moisture_percentage

SUPPORTED_CROPS = ("Tomato", "Pechay", "Lettuce", "Eggplant")
REQUIRED_REAL_BATCHES_PER_CROP = 200
FEATURES = ["seed_type", "seed_variety", "days_since_planting", "temperature", "humidity", "soil_state"]
TARGET = "remaining_days_to_germination"
RF_SOIL_STATE_SOURCE = "rf_adc_thresholds_v1"
OPERATOR_SOIL_STATE_SOURCE = "operator_selected_category_v1"
SOIL_STATE_VALUES = {"WET", "MODERATE", "DRY"}
TRAINING_EXPORT_COLUMNS = [
    "seed_id", "seed_type", "observation_date", "days_since_planting", "temperature",
    "air_humidity", "soil_moisture", "germination_date", "variety", "batch_id",
    "planting_date", "monitoring_area", "tray", "recorded_environment", "data_status",
]


def classify_rf_soil_adc(raw: int | None) -> str | None:
    """Categorical RF feature from verified raw ADC, independent of percent units."""
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 4095:
        return None
    if raw <= 1900:
        return "WET"
    if raw <= 2600:
        return "MODERATE"
    return "DRY"


def normalize_rf_soil_category(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().upper().replace(" ", "_").replace("-", "_")
    if normalized in {"MODERATE", "MODERATELY_MOIST", "NORMAL"}:
        return "MODERATE"
    return normalized if normalized in SOIL_STATE_VALUES else None


def _date(value: Any) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _number(value: Any, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and low <= number <= high else None


def _is_simulated(*values: Any) -> bool:
    joined = " ".join(str(value or "") for value in values).casefold()
    return any(marker in joined for marker in ("simulation", "simulated", "synthetic", "prototype_generated", "dry_run"))


def _validated_training_observation(batch: dict, outcome: dict | None, observation: dict) -> tuple[dict | None, list[str]]:
    issues: list[str] = []
    if batch.get("dataset_mode") != "production" or observation.get("dataset_mode") != "production":
        return None, ["Simulation observations are not eligible for production training."]
    if _is_simulated(batch.get("data_source"), observation.get("data_status"), observation.get("source_note")):
        return None, ["Generated or simulation provenance is not eligible for production training."]
    if observation.get("data_status") != "REAL_SENSOR_AND_OBSERVATION_DATA":
        return None, ["Observation is not marked as actual production data."]
    if observation.get("measurement_scope") != "batch_specific":
        return None, ["Observation is not a verified batch-specific measurement."]
    if not observation.get("association_source") or not observation.get("associated_at"):
        return None, ["Batch association source and timestamp are missing."]
    source_note = str(observation.get("source_note") or "").strip()
    if not source_note:
        return None, ["Actual sensor source or observation method is missing."]

    planting = _date(batch.get("planting_date"))
    germination = _date((outcome or {}).get("actual_first_germination_date"))
    observed = _date(observation.get("observation_date"))
    if not planting or not germination or not observed:
        return None, ["Planting, observation, or verified first-germination date is invalid or missing."]
    if (outcome or {}).get("verification_status") != "verified":
        return None, ["The batch has no verified first-germination outcome."]
    if germination < planting:
        return None, ["First germination precedes planting."]
    if observed < planting:
        return None, ["Observation precedes planting."]
    if observed > germination:
        return None, ["Post-germination observation is excluded from the remaining-days target."]
    days = (observed - planting).days
    target = (germination - observed).days
    if days < 0 or target < 0 or target > 365:
        return None, ["Date-derived training values are outside valid bounds."]

    temperature = _number(observation.get("temperature"), -40, 80)
    humidity = _number(observation.get("air_humidity"), 0, 100)
    raw = observation.get("soil_raw")
    soil_source = observation.get("soil_state_source")
    if raw is not None:
        if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 4095:
            return None, ["Raw soil ADC is invalid."]
        if soil_source != RF_SOIL_STATE_SOURCE:
            return None, ["Soil-state conversion source is not the documented raw-ADC conversion."]
        soil_state = classify_rf_soil_adc(raw)
    elif soil_source == OPERATOR_SOIL_STATE_SOURCE:
        soil_state = normalize_rf_soil_category(observation.get("soil_state"))
    else:
        return None, ["Choose a measured soil category or provide a verified raw ADC reading."]
    if soil_state not in SOIL_STATE_VALUES:
        return None, ["Soil condition is missing or invalid."]
    if temperature is None or humidity is None:
        return None, ["A required temperature or humidity measurement is missing or invalid."]
    return {
        "seed_type": batch["crop_name"],
        "seed_variety": batch["seed_variety"],
        "days_since_planting": days,
        "temperature": temperature,
        "humidity": humidity,
        "soil_state": soil_state,
        "soil_state_source": soil_source,
        TARGET: target,
        "batch_id": int(batch["batch_id"]),
        "seed_id": str(batch["seed_id"]),
        "observation_date": observed.isoformat(),
        "source_record_id": observation.get("source_record_id"),
    }, issues


def production_training_data(db) -> tuple[list[dict], dict]:
    """Return only complete, verified, real batch-specific observations plus readiness detail."""
    batches = db.execute(
        "SELECT b.*,c.crop_name FROM seedling_batches b JOIN crops c USING(crop_id) "
        "WHERE b.dataset_mode='production' ORDER BY b.batch_id"
    ).fetchall()
    batch_rows = [dict(row) for row in batches]
    outcome_rows = {
        row["batch_id"]: dict(row)
        for row in db.execute("SELECT * FROM batch_germination_outcomes").fetchall()
    }
    observations_by_batch: dict[int, list[dict]] = {}
    for row in db.execute("SELECT * FROM growth_records ORDER BY batch_id,observation_date,growth_record_id").fetchall():
        item = dict(row)
        observations_by_batch.setdefault(item["batch_id"], []).append(item)

    per_crop: dict[str, dict] = {
        crop: {
            "registered_batch_count": 0,
            "verified_outcome_count": 0,
            "eligible_batch_count": 0,
            "eligible_observation_count": 0,
            "required_batch_count": REQUIRED_REAL_BATCHES_PER_CROP,
            "remaining_eligible_batches": REQUIRED_REAL_BATCHES_PER_CROP,
            "missing_outcome_batches": 0,
            "missing_observation_batches": 0,
        }
        for crop in SUPPORTED_CROPS
    }
    issues: list[dict] = []
    valid_rows: list[dict] = []
    fatal_issue_count = 0
    seen_observations: set[tuple] = set()
    eligible_batches: dict[str, set[int]] = {crop: set() for crop in SUPPORTED_CROPS}
    for batch in batch_rows:
        crop = batch["crop_name"]
        if crop not in per_crop:
            issues.append({"batch_id": batch["batch_id"], "crop": crop, "issue": "Unsupported crop is excluded from the four-crop model."})
            continue
        stats = per_crop[crop]
        stats["registered_batch_count"] += 1
        outcome = outcome_rows.get(batch["batch_id"])
        if outcome and outcome.get("verification_status") == "verified":
            stats["verified_outcome_count"] += 1
        else:
            stats["missing_outcome_batches"] += 1
            issues.append({"batch_id": batch["batch_id"], "crop": crop, "issue": "Verified first-germination date is missing."})
        observations = observations_by_batch.get(batch["batch_id"], [])
        if not observations:
            stats["missing_observation_batches"] += 1
            issues.append({"batch_id": batch["batch_id"], "crop": crop, "issue": "No batch-linked environmental observations are recorded."})
        batch_valid_rows = []
        for observation in observations:
            row, row_issues = _validated_training_observation(batch, outcome, observation)
            if row is None:
                for issue in row_issues:
                    issues.append({"batch_id": batch["batch_id"], "crop": crop, "observation_date": observation.get("observation_date"), "issue": issue})
                continue
            duplicate_key = (
                batch["batch_id"], observation.get("source_record_id") or observation.get("observation_date"),
                row["temperature"], row["humidity"], observation.get("soil_raw"), row["soil_state"],
            )
            if duplicate_key in seen_observations:
                fatal_issue_count += 1
                issues.append({"batch_id": batch["batch_id"], "crop": crop, "observation_date": observation.get("observation_date"), "issue": "Duplicate training observation."})
                continue
            seen_observations.add(duplicate_key)
            batch_valid_rows.append(row)
        if batch_valid_rows:
            eligible_batches[crop].add(batch["batch_id"])
            stats["eligible_observation_count"] += len(batch_valid_rows)
            valid_rows.extend(batch_valid_rows)

    for crop in SUPPORTED_CROPS:
        stats = per_crop[crop]
        stats["eligible_batch_count"] = len(eligible_batches[crop])
        stats["remaining_eligible_batches"] = max(0, REQUIRED_REAL_BATCHES_PER_CROP - stats["eligible_batch_count"])
    eligible = all(
        per_crop[crop]["eligible_batch_count"] >= REQUIRED_REAL_BATCHES_PER_CROP
        for crop in SUPPORTED_CROPS
    ) and fatal_issue_count == 0
    missing_requirements = []
    for crop in SUPPORTED_CROPS:
        stats = per_crop[crop]
        if stats["eligible_batch_count"] < REQUIRED_REAL_BATCHES_PER_CROP:
            missing_requirements.append(
                f"{crop}: {stats['eligible_batch_count']}/{REQUIRED_REAL_BATCHES_PER_CROP} eligible independent batches"
            )
        if stats["missing_outcome_batches"]:
            missing_requirements.append(f"{crop}: {stats['missing_outcome_batches']} batch outcomes need verification")
        if stats["missing_observation_batches"]:
            missing_requirements.append(f"{crop}: {stats['missing_observation_batches']} batches have no observations")
    if fatal_issue_count:
        missing_requirements.append(f"Resolve {fatal_issue_count} duplicate training observation(s).")
    return valid_rows, {
        "production_eligible": eligible,
        "dataset_mode": "production",
        "required_batches_per_crop": REQUIRED_REAL_BATCHES_PER_CROP,
        "per_crop": per_crop,
        "eligible_observation_count": len(valid_rows),
        "issue_count": len(issues),
        "issues": issues[:200],
        "missing_requirements": missing_requirements,
        "feature_names": FEATURES.copy(),
        "target": TARGET,
    }


def _parse_environment_metadata(value: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else None
    except (TypeError, json.JSONDecodeError):
        return None


def validate_production_csv(csv_text: str) -> tuple[list[dict], dict]:
    """Validate the exact 15-column export without trusting free-text labels."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    columns = [str(value or "").strip() for value in (reader.fieldnames or [])]
    issues: list[str] = []
    if columns != TRAINING_EXPORT_COLUMNS:
        return [], {
            "production_eligible": False,
            "issue_count": 1,
            "issues": ["CSV headers must match the documented 15-column order exactly."],
            "missing_requirements": ["Correct the CSV schema before training."],
            "per_crop": {},
        }
    records = list(reader)
    rows: list[dict] = []
    batch_identity: dict[str, tuple] = {}
    observation_keys: set[tuple] = set()
    batch_crop: dict[str, str] = {}
    batch_outcomes: dict[str, set[str]] = {}
    batch_seed: dict[str, str] = {}
    batch_counts: dict[str, set[str]] = {crop: set() for crop in SUPPORTED_CROPS}
    crop_registered_batches: dict[str, set[str]] = {crop: set() for crop in SUPPORTED_CROPS}
    for index, raw in enumerate(records, start=2):
        row = {str(key).strip(): str(value or "").strip() for key, value in raw.items() if key is not None}
        status = row.get("data_status", "").upper()
        environment = row.get("recorded_environment", "")
        metadata = _parse_environment_metadata(environment)
        if "SIMULATED" in status or _is_simulated(status, environment):
            issues.append(f"Row {index}: simulation or generated data is not eligible for production training.")
            continue
        if status != "REAL_SENSOR_AND_OBSERVATION_DATA":
            issues.append(f"Row {index}: observation is not marked as real production data.")
            continue
        if not metadata or metadata.get("measurement_scope") != "batch_specific":
            issues.append(f"Row {index}: verifiable batch-specific provenance is missing.")
            continue
        if not metadata.get("association_source") or not metadata.get("associated_at"):
            issues.append(f"Row {index}: batch association source or timestamp is missing.")
            continue
        batch_id, seed_id, crop, variety = row.get("batch_id"), row.get("seed_id"), row.get("seed_type"), row.get("variety")
        if not batch_id or not seed_id or not crop or crop not in SUPPORTED_CROPS or not variety:
            issues.append(f"Row {index}: registered batch identity, supported crop, or variety is missing.")
            continue
        planting, observed, germination = _date(row.get("planting_date")), _date(row.get("observation_date")), _date(row.get("germination_date"))
        if not planting or not observed or not germination:
            issues.append(f"Row {index}: actual planting, observation, and verified germination dates are required.")
            continue
        if germination < planting or observed < planting or observed > germination:
            issues.append(f"Row {index}: planting, observation, and germination dates are inconsistent.")
            continue
        try:
            entered_days = int(row["days_since_planting"])
        except (KeyError, TypeError, ValueError):
            entered_days = -1
        observed_days = (observed - planting).days
        target = (germination - observed).days
        if entered_days != observed_days or target < 0 or target > 365:
            issues.append(f"Row {index}: days-since-planting or target calculation is invalid.")
            continue
        temp = _number(row.get("temperature"), -40, 80)
        humidity = _number(row.get("air_humidity"), 0, 100)
        raw_adc = metadata.get("soil_raw_adc")
        soil_source = metadata.get("soil_state_source")
        if raw_adc is not None:
            if isinstance(raw_adc, bool) or not isinstance(raw_adc, int) or not 0 <= raw_adc <= 4095:
                issues.append(f"Row {index}: raw soil ADC is invalid.")
                continue
            soil_state = classify_rf_soil_adc(raw_adc)
            if soil_source != RF_SOIL_STATE_SOURCE or metadata.get("soil_state") != soil_state:
                issues.append(f"Row {index}: soil-state conversion does not match the validated raw-ADC mapping.")
                continue
        elif soil_source == OPERATOR_SOIL_STATE_SOURCE:
            soil_state = normalize_rf_soil_category(metadata.get("soil_state"))
        else:
            issues.append(f"Row {index}: soil unit is unverified; include a verified raw ADC or an operator-selected measured soil category.")
            continue
        if soil_state not in SOIL_STATE_VALUES:
            issues.append(f"Row {index}: soil condition is missing or invalid.")
            continue
        if temp is None or humidity is None:
            issues.append(f"Row {index}: a required environmental feature is missing or invalid.")
            continue
        if not row.get("monitoring_area") or not row.get("tray") or not metadata.get("source_note"):
            issues.append(f"Row {index}: actual monitoring area, tray, and observation source are required.")
            continue
        identity = (seed_id, crop, variety, planting.isoformat(), germination.isoformat(), row.get("monitoring_area"), row.get("tray"))
        previous = batch_identity.setdefault(batch_id, identity)
        if previous != identity:
            issues.append(f"Row {index}: batch ID {batch_id} maps to inconsistent registered identity or dates.")
            continue
        if batch_id in batch_crop and batch_crop[batch_id] != crop:
            issues.append(f"Row {index}: batch ID {batch_id} is reused by more than one crop.")
            continue
        if seed_id in batch_seed and batch_seed[seed_id] != crop:
            issues.append(f"Row {index}: seed ID {seed_id} maps to more than one crop.")
            continue
        batch_crop[batch_id] = crop
        batch_seed[seed_id] = crop
        batch_outcomes.setdefault(batch_id, set()).add(germination.isoformat())
        crop_registered_batches[crop].add(batch_id)
        source_record_id = str(metadata.get("source_record_id") or "").strip()
        duplicate_key = (batch_id, source_record_id or observed.isoformat(), temp, humidity, raw_adc, soil_state)
        if duplicate_key in observation_keys:
            issues.append(f"Row {index}: duplicate batch observation detected.")
            continue
        observation_keys.add(duplicate_key)
        rows.append({
            "seed_type": crop, "seed_variety": variety, "days_since_planting": observed_days,
            "temperature": temp, "humidity": humidity, "soil_state": soil_state,
            "soil_state_source": soil_source,
            TARGET: target, "batch_id": batch_id, "seed_id": seed_id,
            "observation_date": observed.isoformat(), "source_record_id": source_record_id or None,
        })
    per_crop = {}
    for crop in SUPPORTED_CROPS:
        ids = {batch_id for batch_id, value in batch_crop.items() if value == crop}
        per_crop[crop] = {
            "independent_batches": len(ids),
            "required_batches": REQUIRED_REAL_BATCHES_PER_CROP,
            "remaining_batches": max(0, REQUIRED_REAL_BATCHES_PER_CROP - len(ids)),
            "observation_rows": sum(1 for row in rows if row["seed_type"] == crop),
        }
    repeated_outcomes = [batch for batch, outcomes in batch_outcomes.items() if len(outcomes) != 1]
    if repeated_outcomes:
        issues.append(f"Conflicting germination outcomes exist for {len(repeated_outcomes)} batch(es).")
    enough = all(per_crop[crop]["independent_batches"] >= REQUIRED_REAL_BATCHES_PER_CROP for crop in SUPPORTED_CROPS)
    eligible = enough and not issues and len(rows) == len(records)
    missing = []
    for crop in SUPPORTED_CROPS:
        if per_crop[crop]["independent_batches"] < REQUIRED_REAL_BATCHES_PER_CROP:
            missing.append(f"{crop}: {per_crop[crop]['independent_batches']}/{REQUIRED_REAL_BATCHES_PER_CROP} independent real batches")
    if issues:
        missing.extend(issues[:50])
    return rows, {
        "production_eligible": eligible,
        "dataset_mode": "production",
        "rows": len(records),
        "valid_rows": len(rows),
        "issue_count": len(issues),
        "issues": issues[:200],
        "per_crop": per_crop,
        "missing_requirements": missing,
        "feature_names": FEATURES.copy(),
        "target": TARGET,
    }


def _source_datetime(value: str, timezone_name: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Source observation timestamp is invalid.") from exc
    if parsed.tzinfo is None:
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Source timezone is not recognized.") from exc
    return parsed.astimezone(timezone.utc)


def _source_sensor_record(raw: dict[str, str], timezone_name: str) -> dict:
    environment = raw.get("recorded_environment", "")
    source_id = str(raw.get("esp32_record_id") or "").strip()
    if not source_id:
        match = re.search(r"(?:^|;)ESP32_RECORD_ID=([^;]+)", environment)
        source_id = match.group(1).strip() if match else ""
    if not source_id:
        raise ValueError("Each source reading needs its original ESP32 record ID.")
    timestamp = raw.get("observation_timestamp_local") or raw.get("observation_date") or raw.get("Timestamp")
    if not timestamp:
        match = re.search(r"(?:^|;)SOURCE_TIMESTAMP=([^;]+)", environment)
        timestamp = match.group(1).strip() if match else ""
    if not timestamp:
        raise ValueError("Each source reading needs its original timestamp.")

    # The integrated training-shaped CSV has generated crop/date columns. Only
    # accept it as an environmental source when its own provenance explicitly
    # says the ESP32 values are original and shared; crop/batch/date fields are
    # intentionally ignored below.
    is_integrated = "temperature" in raw and "air_humidity" in raw and "soil_moisture" in raw
    if is_integrated:
        shared_marker = "SOURCE_SCOPE=SHARED_NURSERY_NOT_BATCH_LINKED" in environment
        source_marker = "SENSOR_VALUES=ORIGINAL_SOURCE_MEASUREMENTS" in environment
        source_id_marker = "ESP32_RECORD_ID=" + source_id in environment
        status_marker = "REAL_ESP32_SENSOR_VALUES" in (raw.get("data_status", "") or "")
        # The source package intentionally marks crop, batch, planting, and
        # germination labels as a dry-run. Accept its original sensor fields
        # and observation timestamp, while discarding every generated label.
        generated_labels = "SIMULATED_CROP_ASSOCIATION" in environment or "SIMULATED_DATES_DRY_RUN_ONLY" in (raw.get("data_status", "") or "")
        if not (shared_marker and source_marker and source_id_marker and status_marker):
            raise ValueError("Training-shaped source rows must prove original shared-nursery sensor provenance.")
        temperature, humidity, moisture = raw.get("temperature"), raw.get("air_humidity"), raw.get("soil_moisture")
        source_condition = re.search(r"SOURCE_SOIL_CONDITION=([^;]+)", environment)
        soil_condition = source_condition.group(1).strip() if source_condition else ""
        provenance = "ORIGINAL_USER_SUPPLIED_ESP32_EXPORT" + ("; GENERATED_CROP_DATE_FIELDS_IGNORED" if generated_labels else "")
        area = raw.get("monitoring_area") or "Main Nursery"
        line_number = raw.get("esp32_record_id", "").split("-")[-1]
    else:
        scope = (raw.get("record_scope") or "").upper()
        provenance = raw.get("source_provenance") or ""
        if "SHARED_NURSERY" not in scope or "NOT_LINKED" not in scope or "ORIGINAL" not in provenance.upper():
            raise ValueError("Source readings must be explicitly identified as original shared-nursery measurements.")
        temperature = raw.get("temperature_c") or raw.get("Air_Temperature_C") or raw.get("temperature")
        humidity = raw.get("air_humidity_pct") or raw.get("Air_Humidity_Pct") or raw.get("air_humidity")
        moisture = raw.get("soil_moisture_pct") or raw.get("Soil_Moisture_Pct") or raw.get("soil_moisture")
        soil_condition = raw.get("soil_condition") or raw.get("Soil_Condition") or ""
        area = raw.get("monitoring_area") or raw.get("Monitoring_Area") or "Main Nursery"
        line_number = raw.get("source_line_number") or raw.get("Source_Line_Number") or ""
    parsed_timestamp = _source_datetime(str(timestamp), timezone_name)
    temp = _number(temperature, -40, 80) if str(temperature or "").strip() else None
    humid = _number(humidity, 0, 100) if str(humidity or "").strip() else None
    soil = _number(moisture, 0, 100) if str(moisture or "").strip() else None
    if temp is None and humid is None and soil is None:
        raise ValueError("Source reading has no valid sensor measurement.")
    if str(temperature or "").strip() and temp is None:
        raise ValueError("Source temperature is outside its valid range.")
    if str(humidity or "").strip() and humid is None:
        raise ValueError("Source humidity is outside its valid range.")
    if str(moisture or "").strip() and soil is None:
        raise ValueError("Source soil moisture is outside its valid range.")
    try:
        line = int(line_number) if str(line_number).strip() else None
    except ValueError:
        line = None
    return {
        "source_record_id": source_id,
        "source_line_number": line,
        "observed_at": parsed_timestamp.isoformat(timespec="seconds").replace("+00:00", "Z"),
        "temperature": temp,
        "humidity": humid,
        "soil_moisture": soil,
        "source_soil_condition": str(soil_condition or ""),
        "monitoring_area": str(area or "Main Nursery"),
        "source_provenance": provenance,
        "record_scope": "shared_nursery",
        "measurement_completeness": "COMPLETE" if temp is not None and humid is not None else "PARTIAL",
    }


def _source_duplicate(db, device_id: str, item: dict) -> int | None:
    prior = db.execute(
        "SELECT reading_id FROM sensor_readings WHERE device_id=? AND source_record_id=?",
        (device_id, item["source_record_id"]),
    ).fetchone()
    if prior:
        return int(prior["reading_id"])
    timestamp = datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00"))
    lower = (timestamp - timedelta(seconds=60)).isoformat(timespec="seconds").replace("+00:00", "Z")
    upper = (timestamp + timedelta(seconds=60)).isoformat(timespec="seconds").replace("+00:00", "Z")
    candidates = db.execute(
        "SELECT reading_id,temperature,humidity,soil_moisture FROM sensor_readings "
        "WHERE device_id=? AND observed_at>=? AND observed_at<=? ORDER BY reading_id",
        (device_id, lower, upper),
    ).fetchall()
    for candidate in candidates:
        matches = True
        if item["temperature"] is not None:
            matches = matches and candidate["temperature"] is not None and abs(float(candidate["temperature"]) - item["temperature"]) <= 0.051
        if item["humidity"] is not None:
            matches = matches and candidate["humidity"] is not None and abs(float(candidate["humidity"]) - item["humidity"]) <= 0.051
        if item["temperature"] is None and item["humidity"] is None and item["soil_moisture"] is not None:
            matches = matches and candidate["soil_moisture"] is not None and abs(float(candidate["soil_moisture"]) - item["soil_moisture"]) <= 0.11
        if matches:
            return int(candidate["reading_id"])
    return None


def import_sensor_csv(
    db, *, source_file: str, csv_content: str, source_timezone: str,
    device_id: str, imported_by: str = "authorized_data_manager",
) -> dict:
    """Import source sensor fields only; preserve raw rows and never create crop links."""
    content_hash = hashlib.sha256(csv_content.encode("utf-8-sig")).hexdigest()
    previous = db.execute(
        "SELECT * FROM dataset_imports WHERE source_sha256=? AND dataset_mode='production'",
        (content_hash,),
    ).fetchone()
    if previous:
        return {"import_id": previous["import_id"], "inserted_rows": previous["inserted_rows"], "duplicate_rows": previous["duplicate_rows"], "partial_rows": previous["partial_rows"], "total_rows": previous["total_rows"], "already_imported": True}
    reader = csv.DictReader(io.StringIO(csv_content.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise ValueError("CSV has no header row.")
    reader.fieldnames = [str(field or "").strip() for field in reader.fieldnames]
    source_rows = list(reader)
    if not source_rows:
        raise ValueError("CSV contains no sensor records.")
    parsed: list[tuple[dict, dict]] = []
    seen: dict[str, dict] = {}
    for line_number, raw in enumerate(source_rows, start=2):
        try:
            record = _source_sensor_record(raw, source_timezone)
        except ValueError as exc:
            raise ValueError(f"CSV row {line_number}: {exc}") from exc
        if record["source_record_id"] in seen:
            if seen[record["source_record_id"]] != record:
                raise ValueError(f"CSV row {line_number}: source record ID is duplicated with conflicting values.")
            raise ValueError(f"CSV row {line_number}: duplicate source record ID.")
        seen[record["source_record_id"]] = record
        safe_raw = {
            "source_record_id": record["source_record_id"],
            "source_line_number": record["source_line_number"],
            "observed_at": record["observed_at"],
            "temperature": record["temperature"],
            "humidity": record["humidity"],
            "soil_moisture": record["soil_moisture"],
            "source_soil_condition": record["source_soil_condition"],
            "monitoring_area": record["monitoring_area"],
            "record_scope": record["record_scope"],
            "source_provenance": record["source_provenance"],
            "measurement_completeness": record["measurement_completeness"],
        }
        parsed.append((record, safe_raw))

    partial_count = sum(record["measurement_completeness"] != "COMPLETE" for record, _ in parsed)
    now = utc_now()
    cursor = db.execute(
        "INSERT INTO dataset_imports(source_file,source_sha256,dataset_mode,source_timezone,imported_by,imported_at,total_rows,inserted_rows,duplicate_rows,partial_rows) "
        "VALUES(?,?,'production',?,?,?,?,?,?,?)",
        (Path(source_file).name, content_hash, source_timezone, imported_by, now, len(parsed), 0, 0, partial_count),
    )
    import_id = cursor.lastrowid
    inserted = duplicate_count = 0
    for record, raw_json in parsed:
        existing_id = _source_duplicate(db, device_id, record)
        if existing_id is not None:
            duplicate_count += 1
            db.execute(
                "INSERT INTO dataset_import_records(import_id,source_record_id,source_line_number,import_status,sensor_reading_id,raw_record_json,detail) VALUES(?,?,?,'duplicate',?,?,'Matched existing device/timestamp/measurements.')",
                (import_id, record["source_record_id"], record["source_line_number"], existing_id, json.dumps(raw_json, separators=(",", ":"))),
            )
            continue
        message_id = f"source:{record['source_record_id']}"
        cursor = db.execute(
            "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_moisture_source,observed_at_source,soil_calibration_status,soil_sensor_status,soil_state,device_calibration_status,device_soil_state,dataset_mode,record_scope,source_record_id,source_provenance) "
            "VALUES(?,?,?,?,NULL,?,?,?,?,?,'imported_historical','not_configured','sensor_unavailable','unknown','unknown','unknown','production','shared_nursery',?,?)",
            (device_id, message_id, record["temperature"], record["humidity"], record["soil_moisture"], record["observed_at"], record["observed_at"], record["monitoring_area"], "imported_reported_percentage" if record["soil_moisture"] is not None else "unavailable", record["source_record_id"], record["source_provenance"]),
        )
        inserted += 1
        db.execute(
            "INSERT INTO dataset_import_records(import_id,source_record_id,source_line_number,import_status,sensor_reading_id,raw_record_json,detail) VALUES(?,?,?,'imported',?,?,'Stored as shared nursery history; no crop or batch association was created.')",
            (import_id, record["source_record_id"], record["source_line_number"], cursor.lastrowid, json.dumps(raw_json, separators=(",", ":"))),
        )
    db.execute(
        "UPDATE dataset_imports SET inserted_rows=?,duplicate_rows=? WHERE import_id=?",
        (inserted, duplicate_count, import_id),
    )
    return {
        "import_id": import_id,
        "source_file": Path(source_file).name,
        "total_rows": len(parsed),
        "inserted_rows": inserted,
        "duplicate_rows": duplicate_count,
        "partial_rows": partial_count,
        "already_imported": False,
        "batch_links_created": 0,
    }
