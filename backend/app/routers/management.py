from __future__ import annotations

import csv
import io
import json
import math
import sqlite3
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, HTTPException, Query, Response

from ..config import settings
from ..db import connection, get_settings, rows_as_dicts, utc_now
from ..schemas import BatchIn, BatchUpdateIn, CropIn, CropUpdateIn, GerminationOutcomeIn, GrowthIn
from ..services.sensors import (
    calculate_soil_moisture_percentage,
    classify_soil_adc,
    freshness_timeout_seconds,
    parse_timestamp,
    timestamp_age_seconds,
)

router = APIRouter(prefix="/api", tags=["crop and batch management"])
MANILA_TIMEZONE = timezone(timedelta(hours=8), name="Asia/Manila")


def _project(row, fields: tuple[str, ...]) -> dict:
    values = dict(row)
    return {key: values[key] for key in fields if key in values}


def public_crop(row: dict) -> dict:
    return _project(row, (
        "crop_id", "crop_name", "description", "supported_varieties",
        "germination_requirements", "requirements_source", "requirements_updated_at",
        "requirements_configured",
    ))


def _save_germination_requirements(db, crop_id: int, profile) -> None:
    if profile is None:
        db.execute("DELETE FROM plant_germination_requirements WHERE plant_id=?", (crop_id,))
        return

    requirements = profile.model_dump(exclude_none=True, exclude={"source_note"})
    has_profile = any(requirements.get(key) for key in (
        "temperature", "humidity", "soil_moisture", "germination_days_min",
        "germination_days_max", "additional_requirements",
    ))
    if not has_profile:
        db.execute("DELETE FROM plant_germination_requirements WHERE plant_id=?", (crop_id,))
        return

    db.execute(
        """INSERT INTO plant_germination_requirements(plant_id,requirements_json,source_note,updated_at)
        VALUES(?,?,?,?) ON CONFLICT(plant_id) DO UPDATE SET
        requirements_json=excluded.requirements_json,source_note=excluded.source_note,updated_at=excluded.updated_at""",
        (crop_id, json.dumps(requirements), profile.source_note, utc_now()),
    )


def public_batch(row: dict) -> dict:
    return _project(row, (
        "batch_id", "seed_id", "crop_id", "crop_name", "seed_variety",
        "planting_date", "monitoring_area", "tray_identifier", "seeds_planted", "status", "notes",
        "seeds_germinated", "seeds_remaining_unrecorded", "germination_percent", "days_since_planting",
        "data_source", "dataset_mode",
    ))


def public_growth(row: dict) -> dict:
    item = _project(row, (
        "seed_id", "crop_name", "observation_date",
        "measured_height", "actual_germination_date", "notes", "temperature",
        "air_humidity", "soil_moisture", "soil_state", "source_note", "soil_raw",
        "measurement_scope", "association_source", "associated_at", "source_record_id",
    ))
    if item.get("source_note") == "REAL_SENSOR_AND_OBSERVATION_DATA":
        item["source_note"] = "Recorded nursery observation"
    return item


@router.get("/crops")
def list_crops():
    with connection() as db:
        rows = rows_as_dicts(db.execute("SELECT * FROM crops ORDER BY crop_name").fetchall())
        for row in rows:
            row["supported_varieties"] = json.loads(row["supported_varieties"])
        return {"items": [public_crop(row) for row in rows]}


@router.post("/crops", status_code=201)
def create_crop(payload: CropIn):
    with connection() as db:
        duplicate = db.execute("SELECT crop_id FROM crops WHERE lower(crop_name)=lower(?)", (payload.crop_name,)).fetchone()
        if duplicate:
            raise HTTPException(409, "A crop with this name already exists.")
        try:
            cursor = db.execute("INSERT INTO crops(crop_name,description,supported_varieties,created_at) VALUES(?,?,?,?)", (payload.crop_name, payload.description, json.dumps(payload.supported_varieties), utc_now()))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "A crop with this name already exists.") from exc
        if payload.germination_requirements is not None:
            _save_germination_requirements(db, cursor.lastrowid, payload.germination_requirements)
        row = dict(db.execute("SELECT * FROM crops WHERE crop_id=?", (cursor.lastrowid,)).fetchone())
        row["supported_varieties"] = json.loads(row["supported_varieties"])
        profile = db.execute("SELECT requirements_json,source_note,updated_at FROM plant_germination_requirements WHERE plant_id=?", (cursor.lastrowid,)).fetchone()
        if profile:
            row["germination_requirements"] = json.loads(profile["requirements_json"])
            row["requirements_source"] = profile["source_note"]
            row["requirements_updated_at"] = profile["updated_at"]
            row["requirements_configured"] = any(row["germination_requirements"].get(key) for key in ("temperature", "humidity", "soil_moisture"))
        else:
            row["germination_requirements"] = None
            row["requirements_source"] = None
            row["requirements_updated_at"] = None
            row["requirements_configured"] = False
        return public_crop(row)


@router.put("/crops/{crop_id}")
def update_crop(crop_id: int, payload: CropUpdateIn):
    with connection() as db:
        if not db.execute("SELECT crop_id FROM crops WHERE crop_id=?", (crop_id,)).fetchone():
            raise HTTPException(404, "Crop was not found.")
        duplicate = db.execute(
            "SELECT crop_id FROM crops WHERE lower(crop_name)=lower(?) AND crop_id!=?",
            (payload.crop_name, crop_id),
        ).fetchone()
        if duplicate:
            raise HTTPException(409, "A crop with this name already exists.")
        try:
            db.execute(
                "UPDATE crops SET crop_name=?,supported_varieties=? WHERE crop_id=?",
                (payload.crop_name, json.dumps(payload.supported_varieties), crop_id),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "A crop with this name already exists.") from exc
        if "germination_requirements" in payload.model_fields_set:
            _save_germination_requirements(db, crop_id, payload.germination_requirements)
        row = dict(db.execute("SELECT * FROM crops WHERE crop_id=?", (crop_id,)).fetchone())
        row["supported_varieties"] = json.loads(row["supported_varieties"])
        profile = db.execute(
            "SELECT requirements_json,source_note,updated_at FROM plant_germination_requirements WHERE plant_id=?",
            (crop_id,),
        ).fetchone()
        if profile:
            row["germination_requirements"] = json.loads(profile["requirements_json"])
            row["requirements_source"] = profile["source_note"]
            row["requirements_updated_at"] = profile["updated_at"]
            row["requirements_configured"] = any(
                row["germination_requirements"].get(key) for key in ("temperature", "humidity", "soil_moisture")
            )
        else:
            row.update(germination_requirements=None, requirements_source=None, requirements_updated_at=None, requirements_configured=False)
        return public_crop(row)


@router.delete("/crops/{crop_id}", status_code=204)
def delete_crop(crop_id: int):
    with connection() as db:
        if not db.execute("SELECT crop_id FROM crops WHERE crop_id=?", (crop_id,)).fetchone():
            raise HTTPException(404, "Crop was not found.")
        references = (
            ("seedling_batches", "crop_id"),
            ("plant_germination_predictions", "plant_id"),
            ("germination_estimates", "crop_id"),
        )
        if any(db.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (crop_id,)).fetchone() for table, column in references):
            raise HTTPException(409, "This crop is linked to saved nursery records and cannot be deleted.")
        try:
            db.execute("DELETE FROM crops WHERE crop_id=?", (crop_id,))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "This crop is linked to saved nursery records and cannot be deleted.") from exc


def _condition_metric(records: list[dict], key: str, valid_range: tuple[float, float], *, soil: bool = False, stale_timeout: int = 90, now: datetime | None = None) -> dict:
    valid: list[tuple[float, str]] = []
    invalid_count = 0
    uncalibrated_count = 0
    latest_value = None
    latest_timestamp = None
    latest_state = "unavailable"
    for row in records:
        raw = row.get(key)
        if raw is None:
            if soil:
                sensor_status = row.get("soil_sensor_status")
                if sensor_status == "invalid":
                    invalid_count += 1
                if latest_timestamp is None:
                    if sensor_status == "invalid":
                        latest_timestamp = row["observed_at"]
                        latest_state = "invalid"
                    elif sensor_status == "sensor_unavailable":
                        latest_timestamp = row["observed_at"]
            continue
        timestamp = row["observed_at"]
        try:
            number = float(raw)
        except (TypeError, ValueError, OverflowError):
            number = math.nan
        sensor_valid = math.isfinite(number) and valid_range[0] <= number <= valid_range[1]
        if not sensor_valid:
            state = "invalid"
            invalid_count += 1
        elif soil and row.get("soil_sensor_status") != "valid":
            sensor_valid = False
            state = "invalid" if row.get("soil_sensor_status") == "invalid" else "unavailable"
            if state == "invalid":
                invalid_count += 1
        else:
            state = "current"
            valid.append((number, timestamp))
        if latest_timestamp is None:
            latest_timestamp = timestamp
            latest_state = state
            latest_value = number if sensor_valid else None
    latest_age = timestamp_age_seconds(latest_timestamp, now) if latest_timestamp else None
    if latest_state == "current" and latest_age is not None and latest_age > stale_timeout:
        latest_state = "stale"
    return {
        "average": round(sum(value for value, _ in valid) / len(valid), 2) if valid else None,
        "average_sample_count": len(valid),
        "latest_value": latest_value,
        "latest_timestamp": latest_timestamp,
        "status": latest_state,
        "invalid_count": invalid_count,
        "calibration_unverified_count": uncalibrated_count,
    }


@router.get("/crops/recent-conditions")
def recent_crop_conditions():
    """Summarize only configured ESP32 device-timestamped readings from the last five minutes."""
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=5)
    now_text = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    cutoff_text = cutoff.isoformat(timespec="seconds").replace("+00:00", "Z")
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id).strip()
        monitoring_area = cfg.get("monitoring_area", "").strip()
        sql = """SELECT temperature,humidity,soil_moisture,soil_raw,soil_calibration_version,observed_at,received_at,
                        observed_at_source,soil_moisture_source,soil_calibration_status,soil_sensor_status
                 FROM sensor_readings
                 WHERE device_id=?
                   AND julianday(CASE WHEN observed_at_source='device' THEN observed_at ELSE received_at END)>=julianday(?)
                   AND julianday(CASE WHEN observed_at_source='device' THEN observed_at ELSE received_at END)<=julianday(?)"""
        values: list[str] = [device_id, cutoff_text, now_text]
        if monitoring_area:
            sql += " AND monitoring_area=?"
            values.append(monitoring_area)
        rows = rows_as_dicts(db.execute(sql + " ORDER BY julianday(observed_at) DESC,reading_id DESC", values).fetchall())

    dated_records = []
    for row in rows:
        # A valid ESP32 clock supplies observation time; if it was unavailable,
        # the API's receipt timestamp is the trustworthy timestamp for this window.
        timestamp = row.get("observed_at") if row.get("observed_at_source") == "device" else row.get("received_at")
        parsed = parse_timestamp(timestamp)
        if parsed is not None:
            row["observed_at"] = parsed.isoformat(timespec="seconds").replace("+00:00", "Z")
            if row.get("soil_sensor_status") == "valid":
                raw = row.get("soil_raw")
                if raw is None:
                    row["soil_sensor_status"] = "sensor_unavailable"
                elif classify_soil_adc(raw, "valid") == "unknown":
                    row["soil_sensor_status"] = "invalid"
            row["soil_moisture"] = calculate_soil_moisture_percentage(
                row.get("soil_raw") if row.get("soil_sensor_status") == "valid" else None,
            )
            row["soil_moisture_source"] = "backend_reference_interpolated" if row["soil_moisture"] is not None else "unavailable"
            dated_records.append((parsed, row))
    dated_records.sort(key=lambda item: item[0], reverse=True)
    records = [row for _, row in dated_records]
    newest_at = records[0]["observed_at"] if records else None
    oldest_at = records[-1]["observed_at"] if records else None
    newest_age = timestamp_age_seconds(newest_at, now) if newest_at else None
    timeout = freshness_timeout_seconds(cfg)
    stale = newest_age is not None and newest_age > timeout
    window_status = "missing" if not records else "stale" if stale else "current"
    coverage = max(0.0, (dated_records[0][0] - dated_records[-1][0]).total_seconds()) if len(dated_records) > 1 else 0.0
    return {
        "window_seconds": 300,
        "coverage_seconds": round(coverage),
        "coverage_start": oldest_at,
        "coverage_end": newest_at,
        "reading_count": len(records),
        "latest_reading_at": newest_at,
        "status": window_status,
        "temperature": _condition_metric(records, "temperature", (-40.0, 80.0), stale_timeout=timeout, now=now),
        "humidity": _condition_metric(records, "humidity", (0.0, 100.0), stale_timeout=timeout, now=now),
        "soil_moisture": _condition_metric(records, "soil_moisture", (0.0, 100.0), soil=True, stale_timeout=timeout, now=now),
    }


@router.get("/batches")
def list_batches(status: str | None = None):
    with connection() as db:
        sql, values = (
            "SELECT b.*, c.crop_name, "
            "CASE WHEN b.seeds_planted IS NOT NULL AND b.seeds_germinated IS NOT NULL "
            "THEN b.seeds_planted-b.seeds_germinated ELSE NULL END AS seeds_remaining_unrecorded, "
            "CASE WHEN b.seeds_planted > 0 AND b.seeds_germinated IS NOT NULL "
            "THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS germination_percent "
            "FROM seedling_batches b JOIN crops c USING(crop_id)"
        ), []
        if status:
            sql += " WHERE b.status=?"
            values.append(status)
        rows = rows_as_dicts(db.execute(sql + " ORDER BY b.created_at DESC", values).fetchall())
        today = date.today()
        for row in rows:
            row["days_since_planting"] = max(0, (today - date.fromisoformat(row["planting_date"])).days)
        return {"items": [public_batch(row) for row in rows]}


@router.post("/batches", status_code=201)
def create_batch(payload: BatchIn):
    if date.fromisoformat(payload.planting_date) > date.today():
        raise HTTPException(422, "Planting date cannot be in the future.")
    if payload.seeds_germinated is not None and payload.seeds_planted is None:
        raise HTTPException(422, "Record the number of seeds planted before recording germinated seeds.")
    if payload.seeds_germinated is not None and payload.seeds_germinated > payload.seeds_planted:
        raise HTTPException(422, "Germinated seeds cannot exceed the number planted.")
    with connection() as db:
        if not db.execute("SELECT crop_id FROM crops WHERE crop_id=?", (payload.crop_id,)).fetchone():
            raise HTTPException(404, "Crop was not found.")
        registered = db.execute("SELECT crop_id,seed_variety FROM seed_registry WHERE seed_id=?", (payload.seed_id,)).fetchone()
        if not registered:
            try:
                db.execute(
                    "INSERT INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) "
                    "VALUES(?,?,?,?,?)",
                    (payload.seed_id, payload.crop_id, payload.seed_variety, "OPERATOR_REGISTERED", utc_now()),
                )
            except sqlite3.IntegrityError:
                # A concurrent registration may have created this seed after the first lookup.
                pass
            registered = db.execute(
                "SELECT crop_id,seed_variety FROM seed_registry WHERE seed_id=?", (payload.seed_id,)
            ).fetchone()
            if not registered:
                raise HTTPException(409, "The seed ID could not be registered. Check the seed details and try again.")
        if registered["crop_id"] != payload.crop_id or registered["seed_variety"].casefold() != payload.seed_variety.casefold():
            raise HTTPException(409, "The selected seed ID, crop, and variety must match the seed register.")
        try:
            cursor = db.execute("INSERT INTO seedling_batches(seed_id,crop_id,seed_variety,planting_date,monitoring_area,tray_identifier,status,notes,seeds_planted,seeds_germinated,created_at,data_source,dataset_mode) VALUES(?,?,?,?,?,?,?,?,?,?,?,'OPERATOR_REGISTERED','production')", (payload.seed_id, payload.crop_id, payload.seed_variety, payload.planting_date, payload.monitoring_area, payload.tray_identifier, payload.status, payload.notes, payload.seeds_planted, payload.seeds_germinated, utc_now()))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "The physical batch could not be added; check the registered seed and tray details.") from exc
        return public_batch(db.execute(
            "SELECT b.*,c.crop_name, "
            "CASE WHEN b.seeds_planted IS NOT NULL AND b.seeds_germinated IS NOT NULL "
            "THEN b.seeds_planted-b.seeds_germinated ELSE NULL END AS seeds_remaining_unrecorded, "
            "CASE WHEN b.seeds_planted > 0 AND b.seeds_germinated IS NOT NULL "
            "THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS germination_percent "
            "FROM seedling_batches b JOIN crops c USING(crop_id) WHERE batch_id=?", (cursor.lastrowid,)
        ).fetchone())


@router.get("/batches/{batch_id}")
def get_batch(batch_id: int):
    with connection() as db:
        row = db.execute(
            "SELECT b.*,c.crop_name, "
            "CASE WHEN b.seeds_planted IS NOT NULL AND b.seeds_germinated IS NOT NULL "
            "THEN b.seeds_planted-b.seeds_germinated ELSE NULL END AS seeds_remaining_unrecorded, "
            "CASE WHEN b.seeds_planted > 0 AND b.seeds_germinated IS NOT NULL "
            "THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS germination_percent "
            "FROM seedling_batches b JOIN crops c USING(crop_id) WHERE batch_id=?", (batch_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Seedling batch was not found.")
        result = dict(row)
        result["days_since_planting"] = max(0, (date.today() - date.fromisoformat(result["planting_date"])).days)
        return public_batch(result)


@router.patch("/batches/{batch_id}")
def update_batch(batch_id: int, payload: BatchUpdateIn):
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(422, "Provide at least one batch field to update.")
    with connection() as db:
        batch = db.execute("SELECT * FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Seedling batch was not found.")
        planting = values.get("planting_date", batch["planting_date"])
        if date.fromisoformat(planting) > date.today():
            raise HTTPException(422, "Planting date cannot be in the future.")
        planted_count = values.get("seeds_planted", batch["seeds_planted"])
        germinated_count = values.get("seeds_germinated", batch["seeds_germinated"])
        if germinated_count is not None and planted_count is None:
            raise HTTPException(422, "Record the number of seeds planted before recording germinated seeds.")
        if germinated_count is not None and germinated_count > planted_count:
            raise HTTPException(422, "Germinated seeds cannot exceed the number planted.")
        earliest_observation = db.execute("SELECT MIN(observation_date) FROM growth_records WHERE batch_id=?", (batch_id,)).fetchone()[0]
        if earliest_observation and earliest_observation < planting:
            raise HTTPException(409, "Planting date cannot be moved after an existing growth observation.")
        earliest_germination = db.execute("SELECT MIN(actual_germination_date) FROM growth_records WHERE batch_id=? AND actual_germination_date IS NOT NULL", (batch_id,)).fetchone()[0]
        if earliest_germination and earliest_germination < planting:
            raise HTTPException(409, "Planting date cannot be moved after an observed germination date.")
        if "seed_variety" in values:
            registered = db.execute("SELECT seed_variety FROM seed_registry WHERE seed_id=? AND crop_id=?", (batch["seed_id"], batch["crop_id"])).fetchone()
            if not registered or registered["seed_variety"].casefold() != values["seed_variety"].strip().casefold():
                raise HTTPException(409, "Batch variety must stay consistent with its registered seed ID.")
            values["seed_variety"] = registered["seed_variety"]
        assignments = ", ".join(f"{column}=?" for column in values)
        db.execute(f"UPDATE seedling_batches SET {assignments} WHERE batch_id=?", (*values.values(), batch_id))
        updated = db.execute(
            "SELECT b.*,c.crop_name, "
            "CASE WHEN b.seeds_planted IS NOT NULL AND b.seeds_germinated IS NOT NULL "
            "THEN b.seeds_planted-b.seeds_germinated ELSE NULL END AS seeds_remaining_unrecorded, "
            "CASE WHEN b.seeds_planted > 0 AND b.seeds_germinated IS NOT NULL "
            "THEN ROUND(100.0*b.seeds_germinated/b.seeds_planted,1) ELSE NULL END AS germination_percent "
            "FROM seedling_batches b JOIN crops c USING(crop_id) WHERE batch_id=?", (batch_id,)
        ).fetchone()
        return public_batch(updated)


@router.get("/batches/{batch_id}/growth")
def list_growth_records(batch_id: int):
    with connection() as db:
        if not db.execute("SELECT batch_id FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone():
            raise HTTPException(404, "Seedling batch was not found.")
        rows = rows_as_dicts(db.execute("SELECT * FROM growth_records WHERE batch_id=? ORDER BY observation_date DESC,growth_record_id DESC", (batch_id,)).fetchall())
        return {"items": [public_growth(row) for row in rows]}


@router.get("/batches/{batch_id}/tray-readings/recent")
def get_recent_tray_readings(batch_id: int):
    """Return this tray's sensor readings from the latest five minutes of today.

    The firmware reports a monitoring_area, not a batch_id. Use the explicit ESP32-to-batch
    assignment from Nursery settings and require the configured area to match the batch.
    Shared nursery readings are never presented as tray-specific measurements.
    """
    local_now = datetime.now(MANILA_TIMEZONE)
    local_today = local_now.date()
    day_start_utc = datetime.combine(local_today, time.min, tzinfo=MANILA_TIMEZONE).astimezone(timezone.utc)
    current_utc = local_now.astimezone(timezone.utc)
    window_start_utc = max(day_start_utc, current_utc - timedelta(minutes=5))
    start_text = window_start_utc.isoformat(timespec="seconds").replace("+00:00", "Z")
    end_text = current_utc.isoformat(timespec="seconds").replace("+00:00", "Z")

    with connection() as db:
        batch = db.execute(
            "SELECT batch_id,tray_identifier,monitoring_area FROM seedling_batches WHERE batch_id=?",
            (batch_id,),
        ).fetchone()
        if not batch:
            raise HTTPException(404, "Seedling batch was not found.")

        tray = str(batch["tray_identifier"] or "").strip()
        cfg = get_settings(db)
        device_id = (cfg.get("device_id") or settings.device_id).strip()
        configured_area = (cfg.get("monitoring_area") or "").strip()
        assigned_batch_id = (cfg.get("device_batch_id") or "").strip()

        # The ESP32 payload has no batch id, so use the batch id snapshotted on
        # each reading when the configured device-to-tray assignment was active.
        if (
            not tray
            or not configured_area
            or configured_area.casefold() != str(batch["monitoring_area"] or "").strip().casefold()
        ):
            return {
                "batch_id": batch_id,
                "date": local_today.isoformat(),
                "available": False,
                "temperature": None,
                "humidity": None,
                "observed_at": None,
                "message": "No sensor readings from this tray in the last 5 minutes. Check the ESP32 tray assignment in Nursery settings.",
            }

        reading = db.execute(
            "SELECT temperature,humidity,observed_at,received_at,observed_at_source "
            "FROM sensor_readings WHERE device_id=? AND batch_id=? AND lower(trim(monitoring_area))=lower(trim(?)) "
            "AND dataset_mode='production' AND record_scope='batch_specific' "
            "AND julianday(CASE WHEN observed_at_source='device' THEN observed_at ELSE received_at END)>=julianday(?) "
            "AND julianday(CASE WHEN observed_at_source='device' THEN observed_at ELSE received_at END)<=julianday(?) "
            "AND (temperature IS NOT NULL OR humidity IS NOT NULL) "
            "ORDER BY julianday(CASE WHEN observed_at_source='device' THEN observed_at ELSE received_at END) DESC,reading_id DESC LIMIT 1",
            (device_id, batch_id, batch["monitoring_area"], start_text, end_text),
        ).fetchone()

    if not reading:
        message = (
            "This tray is not assigned to the ESP32. Select it under Nursery settings > Tray sensor assignment; "
            "new sensor readings will then be linked to it."
            if assigned_batch_id != str(batch_id)
            else "No sensor reading for this tray reached the backend in the last 5 minutes. Check the device-to-backend connection."
        )
        return {
            "batch_id": batch_id,
            "date": local_today.isoformat(),
            "available": False,
            "temperature": None,
            "humidity": None,
            "observed_at": None,
            "message": message,
        }
    return {
        "batch_id": batch_id,
        "date": local_today.isoformat(),
        "available": True,
        "temperature": reading["temperature"],
        "humidity": reading["humidity"],
        "observed_at": reading["observed_at"] if reading["observed_at_source"] == "device" else reading["received_at"],
        "message": "Latest sensor reading for this tray from the last 5 minutes.",
    }


@router.post("/batches/{batch_id}/growth", status_code=201)
def create_growth_record(batch_id: int, payload: GrowthIn):
    if payload.measurement_scope != "batch_specific":
        raise HTTPException(422, "Shared nursery readings stay in sensor history. Record a growth observation only with measurements taken for this physical batch.")
    if payload.actual_germination_date is not None:
        raise HTTPException(422, "Record or correct first germination through the audited germination-outcome endpoint.")
    with connection() as db:
        batch = db.execute("SELECT batch_id, planting_date,dataset_mode FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Seedling batch was not found.")
        planting_date = date.fromisoformat(batch["planting_date"])
        today = datetime.now(MANILA_TIMEZONE).date()
        observation_date = date.fromisoformat(payload.observation_date)
        if observation_date > today:
            raise HTTPException(422, "Observation date cannot be in the future.")
        if observation_date < planting_date:
            raise HTTPException(422, "Observation date cannot be before the batch planting date.")
        if db.execute("SELECT 1 FROM growth_records WHERE batch_id=? AND observation_date=?", (batch_id, payload.observation_date)).fetchone():
            raise HTTPException(409, "An observation for this batch and date already exists.")
        from ..services.datasets import (
            OPERATOR_SOIL_STATE_SOURCE, RF_SOIL_STATE_SOURCE,
            classify_rf_soil_adc, normalize_rf_soil_category,
        )
        soil_raw = payload.soil_raw
        soil_state = classify_rf_soil_adc(soil_raw) if soil_raw is not None else normalize_rf_soil_category(payload.soil_state)
        moisture = calculate_soil_moisture_percentage(soil_raw) if soil_raw is not None else payload.soil_moisture
        if soil_raw is not None and moisture is None:
            raise HTTPException(422, "Raw soil ADC is outside the supported measurement range.")
        soil_state_source = RF_SOIL_STATE_SOURCE if soil_raw is not None else OPERATOR_SOIL_STATE_SOURCE if soil_state else "unknown"
        associated_at = utc_now()
        cursor = db.execute(
            "INSERT INTO growth_records(batch_id,observation_date,measured_height,actual_germination_date,notes,temperature,air_humidity,soil_moisture,soil_state,data_status,source_note,soil_raw,soil_state_source,measurement_scope,association_source,associated_at,source_record_id,dataset_mode) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?, ?,?,?,?,?,?,?)",
            (batch_id, payload.observation_date, payload.measured_height, None, payload.notes, payload.temperature, payload.air_humidity, moisture, soil_state, "REAL_SENSOR_AND_OBSERVATION_DATA", payload.source_note, soil_raw, soil_state_source, "batch_specific", "operator_confirmed_batch_observation", associated_at, payload.source_record_id, batch["dataset_mode"]),
        )
        return public_growth(db.execute("SELECT * FROM growth_records WHERE growth_record_id=?", (cursor.lastrowid,)).fetchone())


@router.put("/batches/{batch_id}/germination-outcome")
def set_germination_outcome(batch_id: int, payload: GerminationOutcomeIn):
    if not payload.confirmed_first_germination:
        raise HTTPException(422, "Confirm that this is the first observed germination for the batch.")
    actual_date = date.fromisoformat(payload.actual_first_germination_date)
    if actual_date > date.today():
        raise HTTPException(422, "First germination date cannot be in the future.")
    with connection() as db:
        batch = db.execute("SELECT planting_date FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone()
        if not batch:
            raise HTTPException(404, "Seedling batch was not found.")
        if actual_date < date.fromisoformat(batch["planting_date"]):
            raise HTTPException(422, "First germination cannot precede the planting date.")
        previous = db.execute("SELECT * FROM batch_germination_outcomes WHERE batch_id=?", (batch_id,)).fetchone()
        prior_date = previous["actual_first_germination_date"] if previous else None
        corrected = bool(previous and prior_date != payload.actual_first_germination_date)
        if corrected and not payload.correction_reason.strip():
            raise HTTPException(422, "Provide a correction reason when changing a recorded outcome.")
        status = "verified" if payload.confirmed_first_germination else "needs_review"
        now = utc_now()
        db.execute(
            "INSERT INTO batch_germination_outcomes(batch_id,actual_first_germination_date,verification_status,source_note,recorded_by,recorded_at,updated_at) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(batch_id) DO UPDATE SET actual_first_germination_date=excluded.actual_first_germination_date,verification_status=excluded.verification_status,source_note=excluded.source_note,recorded_by=excluded.recorded_by,updated_at=excluded.updated_at",
            (batch_id, payload.actual_first_germination_date, status, payload.source_note.strip(), "website_operator", now, now),
        )
        db.execute(
            "INSERT INTO batch_germination_outcome_audit(batch_id,action,previous_date,new_date,changed_by,source_note,correction_reason,changed_at) VALUES(?,?,?,?,?,?,?,?)",
            (batch_id, "corrected" if corrected else "verified" if previous else "recorded", prior_date, payload.actual_first_germination_date, "website_operator", payload.source_note.strip(), payload.correction_reason.strip(), now),
        )
        return {"batch_id": batch_id, "actual_first_germination_date": payload.actual_first_germination_date, "verification_status": status, "source_note": payload.source_note.strip(), "updated_at": now}


@router.get("/batches/{batch_id}/germination-outcome")
def get_germination_outcome(batch_id: int):
    with connection() as db:
        if not db.execute("SELECT 1 FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone():
            raise HTTPException(404, "Seedling batch was not found.")
        outcome = db.execute("SELECT * FROM batch_germination_outcomes WHERE batch_id=?", (batch_id,)).fetchone()
        return {"batch_id": batch_id, "outcome": dict(outcome) if outcome else None}


@router.get("/batches/{batch_id}/germination-outcome/audit")
def get_germination_outcome_audit(batch_id: int):
    with connection() as db:
        if not db.execute("SELECT 1 FROM seedling_batches WHERE batch_id=?", (batch_id,)).fetchone():
            raise HTTPException(404, "Seedling batch was not found.")
        rows = db.execute("SELECT action,previous_date,new_date,changed_by,source_note,correction_reason,changed_at FROM batch_germination_outcome_audit WHERE batch_id=? ORDER BY audit_id", (batch_id,)).fetchall()
        return {"batch_id": batch_id, "items": [dict(row) for row in rows]}


@router.get("/growth-records")
def recent_growth_records(limit: int = Query(default=20, ge=1, le=200)):
    with connection() as db:
        sql = "SELECT g.*,b.seed_id,b.seed_variety,c.crop_name FROM growth_records g JOIN seedling_batches b USING(batch_id) JOIN crops c USING(crop_id) ORDER BY g.observation_date DESC,g.growth_record_id DESC LIMIT ?"
        return {"items": [public_growth(row) for row in rows_as_dicts(db.execute(sql, (limit,)).fetchall())]}


@router.get("/research/export.csv")
def export_research_data():
    from ..services.datasets import (
        TRAINING_EXPORT_COLUMNS, RF_SOIL_STATE_SOURCE, OPERATOR_SOIL_STATE_SOURCE,
        classify_rf_soil_adc, normalize_rf_soil_category,
    )
    columns = TRAINING_EXPORT_COLUMNS
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    with connection() as db:
        rows = db.execute("SELECT g.*,b.seed_id,b.seed_variety,b.planting_date,b.batch_id,b.monitoring_area,b.tray_identifier,b.dataset_mode AS batch_dataset_mode,c.crop_name,o.actual_first_germination_date,o.verification_status FROM growth_records g JOIN seedling_batches b USING(batch_id) JOIN crops c USING(crop_id) LEFT JOIN batch_germination_outcomes o USING(batch_id) WHERE b.dataset_mode='production' AND g.dataset_mode='production' ORDER BY g.observation_date").fetchall()
        for row in rows:
            germination = row["actual_first_germination_date"] if row["verification_status"] == "verified" else ""
            raw = row["soil_raw"]
            metadata = {
                "measurement_scope": row["measurement_scope"], "association_source": row["association_source"],
                "associated_at": row["associated_at"], "source_record_id": row["source_record_id"],
                "source_note": row["source_note"], "soil_raw_adc": raw,
                "soil_state": classify_rf_soil_adc(raw) if raw is not None else normalize_rf_soil_category(row["soil_state"]) if row["soil_state_source"] == OPERATOR_SOIL_STATE_SOURCE else None,
                "soil_state_source": RF_SOIL_STATE_SOURCE if raw is not None else row["soil_state_source"],
            }
            writer.writerow({
                "seed_id": row["seed_id"], "seed_type": row["crop_name"],
                "observation_date": row["observation_date"],
                "days_since_planting": max(0, (date.fromisoformat(row["observation_date"]) - date.fromisoformat(row["planting_date"])).days),
                "temperature": row["temperature"] if row["temperature"] is not None else "",
                "air_humidity": row["air_humidity"] if row["air_humidity"] is not None else "",
                "soil_moisture": row["soil_moisture"] if row["soil_moisture"] is not None else "",
                "germination_date": germination, "variety": row["seed_variety"],
                "batch_id": row["batch_id"], "planting_date": row["planting_date"],
                "monitoring_area": row["monitoring_area"], "tray": row["tray_identifier"],
                "recorded_environment": json.dumps(metadata, separators=(",", ":")),
                "data_status": row["data_status"],
            })
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=agrinursery-observations.csv"})
