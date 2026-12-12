from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query

from ..config import settings
from ..db import (
    connection,
    device_buzzer_mode,
    device_buzzer_mode_key,
    device_buzzer_revision,
    device_buzzer_revision_key,
    ensure_device_buzzer_settings,
    get_settings,
    put_setting,
    rows_as_dicts,
    utc_now,
)
from ..schemas import DeviceBuzzerModeIn, TelemetryIn
from ..services.alerts import process_reading_alerts, record_device_alert, resolve_device_alert
from ..services.sensors import (
    DRY_MAX_MOISTURE_PERCENT,
    OFFICIAL_SOIL_CALIBRATION_VERSION,
    NORMAL_MAX_MOISTURE_PERCENT,
    calculate_soil_moisture_percentage,
    freshness_timeout_seconds,
    classify_soil_adc,
    soil_calibration_method,
    soil_calibration_note,
    soil_calibration_reason,
    soil_calibration_state,
    telemetry_is_current,
    timestamp_age_seconds,
)
from ..services.plant_germination import assess_all_registered_plants

router = APIRouter(prefix="/api", tags=["telemetry", "device"])


def _age(value: str | None) -> float | None:
    return timestamp_age_seconds(value)


def _number(cfg: dict[str, str], name: str) -> float | None:
    try:
        return float(cfg[name]) if cfg.get(name, "") != "" else None
    except (KeyError, TypeError, ValueError):
        return None


def _public_reading(record: dict, *, include_soil_raw: bool = False) -> dict:
    """Project stored rows onto fields used by nursery screens."""
    allowed = (
        "temperature", "humidity", "soil_raw", "soil_moisture",
        "soil_state", "buzzer_on", "observed_at",
        "received_at", "monitoring_area", "freshness", "is_live",
        "soil_sensor_status", "soil_calibration_status", "soil_calibration_version",
    )
    item = {key: record.get(key) for key in allowed if key in record}
    sensor_status = record.get("soil_sensor_status")
    raw = record.get("soil_raw")
    if raw is not None and calculate_soil_moisture_percentage(raw) is None:
        sensor_status = "invalid"
    elif raw is None and sensor_status != "invalid":
        sensor_status = "sensor_unavailable"
    item["soil_sensor_status"] = sensor_status
    reading_valid = sensor_status == "valid" and classify_soil_adc(raw, sensor_status) != "unknown"
    percentage = calculate_soil_moisture_percentage(raw) if reading_valid else None
    item["soil_moisture_percent"] = percentage
    # Retain the previous field while existing clients transition to the explicit name.
    item["soil_moisture"] = percentage
    item["soil_state"] = classify_soil_adc(raw if reading_valid else None, sensor_status)
    item["soil_calibration_status"] = "verified"
    item["soil_calibration_version"] = OFFICIAL_SOIL_CALIBRATION_VERSION
    item["soil_reading_available"] = reading_valid
    if not include_soil_raw:
        item.pop("soil_raw", None)
    if item.get("buzzer_on") is not None:
        item["buzzer_on"] = bool(item["buzzer_on"])
    return item


def _save_buzzer_mode(db, cfg: dict[str, str], device_id: str, mode: str) -> tuple[int, str]:
    revision = device_buzzer_revision(cfg, device_id) + 1
    now = utc_now()
    put_setting(db, device_buzzer_mode_key(device_id), mode)
    put_setting(db, device_buzzer_revision_key(device_id), str(revision))
    cfg[device_buzzer_mode_key(device_id)] = mode
    cfg[device_buzzer_revision_key(device_id)] = str(revision)
    return revision, now


def _record_soil_transition(db, previous_state: str | None, soil_state: str, reading_id: int, now: str) -> None:
    if previous_state == soil_state or (previous_state is None and soil_state == "unknown"):
        return
    labels = {
        "dry": "DRY",
        "moderate": "MODERATELY MOIST",
        "wet": "WET",
        "unknown": "UNKNOWN",
    }
    previous = labels.get(previous_state or "", "NO PRIOR READING")
    current = labels.get(soil_state, "UNKNOWN")
    message = f"Soil status changed from {previous} to {current}."
    if soil_state == "dry":
        message += " In AUTO, the buzzer stays continuously ON unless FORCE_OFF is selected."
    elif soil_state == "moderate":
        message += " In AUTO, the buzzer is OFF."
    elif soil_state == "wet":
        message += " In AUTO, three short beeps repeat with a pause unless FORCE_OFF is selected."
    elif soil_state == "unknown":
        message += " Sensor status is unavailable; the buzzer remains OFF."
    severity = "warning" if soil_state in {"dry", "wet"} else "neutral"
    db.execute(
        "INSERT INTO alerts(alert_type,severity,message,reading_id,created_at,status,dedupe_key) VALUES(?,?,?,?,?,'resolved',?)",
        ("soil_state_changed", severity, message, reading_id, now, f"soil-state:{reading_id}"),
    )


@router.post("/telemetry")
def receive_telemetry(payload: TelemetryIn):
    now = utc_now()
    observed = payload.observed_at
    if observed is None:
        # Keep the received message for diagnostics, but never treat server
        # receipt time as proof of when the ESP32 observed the sensor values.
        observed_at = now
        observed_at_source = "server_receive"
    else:
        dt = observed if observed.tzinfo else observed.replace(tzinfo=timezone.utc)
        observed_at = dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        if timestamp_age_seconds(observed_at) is None:
            # A newly rebooted ESP32 may still have a bad NTP clock. Preserve
            # the valid sensor sample with server receipt time and mark its
            # origin, rather than dropping temperature/humidity telemetry.
            observed_at = now
            observed_at_source = "server_receive"
        else:
            observed_at_source = "device"

    with connection() as db:
        cfg = get_settings(db)
        configured_id = cfg.get("device_id", settings.device_id).strip()
        if payload.device_id != configured_id:
            raise HTTPException(403, "device_id does not match the configured nursery device.")
        cfg = ensure_device_buzzer_settings(db, configured_id)
        monitoring_area = cfg.get("monitoring_area", "").strip()
        if not monitoring_area:
            raise HTTPException(409, "Assign a monitoring area to the ESP32 before accepting telemetry.")
        # Snapshot the configured tray assignment onto each reading. This prevents
        # changing the assignment later from attributing today's earlier samples
        # to a different tray.
        sensor_batch_id = None
        assigned_batch = None
        try:
            configured_batch_id = int((cfg.get("device_batch_id") or "").strip())
        except ValueError:
            configured_batch_id = 0
        if configured_batch_id > 0:
            assigned_batch = db.execute(
                "SELECT batch_id,monitoring_area FROM seedling_batches WHERE batch_id=?",
                (configured_batch_id,),
            ).fetchone()
            if assigned_batch and str(assigned_batch["monitoring_area"] or "").strip().casefold() == monitoring_area.casefold():
                sensor_batch_id = configured_batch_id

        offline_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='device_offline' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
        stale_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='stale_reading' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
        existing = db.execute(
            "SELECT reading_id FROM sensor_readings WHERE device_id=? AND message_id=?",
            (payload.device_id, payload.message_id),
        ).fetchone()
        if existing:
            resolve_device_alert(db, "device_offline")
            buzzer_enabled = cfg.get("buzzer_enabled", "false").lower() == "true"
            return {
                "accepted": True,
                "duplicate": True,
                "received_at": now,
                "buzzer_enabled": buzzer_enabled,
                "buzzer_mode": device_buzzer_mode(cfg, configured_id),
                "buzzer_command_revision": device_buzzer_revision(cfg, configured_id),
            }

        previous = db.execute(
            "SELECT soil_raw,soil_sensor_status FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC,reading_id DESC LIMIT 1",
            (payload.device_id,),
        ).fetchone()
        previous_soil_state = classify_soil_adc(previous["soil_raw"], previous["soil_sensor_status"]) if previous else None

        # The fixed official scale is authoritative. Legacy device and database
        # calibration metadata remain available in diagnostic columns only.
        backend_calibration_status = "verified"
        soil_sensor_status = payload.soil_sensor_status or (
            "valid" if payload.soil_raw is not None else "sensor_unavailable"
        )
        soil_sample_valid = (
            soil_sensor_status == "valid"
            and payload.soil_raw is not None
        )
        device_soil_state = payload.soil_state or "unknown"
        adc_soil_state = classify_soil_adc(payload.soil_raw if soil_sample_valid else None, soil_sensor_status)
        device_soil_class = {
            "normal": "moderate",
            "moderately_moist": "moderate",
            "ambiguous": "unknown",
        }.get(device_soil_state, device_soil_state)
        # Backend interpolation is canonical. Keep the ESP32 category only in its
        # diagnostic column so a stale/mismatched firmware label cannot
        # override the fixed server classification.
        soil_state = adc_soil_state
        if soil_sample_valid and device_soil_class not in {"unknown", "ambiguous", adc_soil_state}:
            soil_labels = {
                "dry": "DRY",
                "moderate": "MODERATELY MOIST",
                "wet": "WET",
                "unknown": "UNKNOWN",
            }
            db.execute(
                "INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)",
                (
                    payload.device_id,
                    "soil_state_mismatch",
                    f"ESP32 reported {soil_labels.get(device_soil_class, 'UNKNOWN')}; calibrated moisture classified {soil_labels.get(adc_soil_state, 'UNKNOWN')}. The backend classification is canonical; the device value is retained for diagnosis.",
                    now,
                ),
            )
        soil_moisture = calculate_soil_moisture_percentage(
            payload.soil_raw if soil_sample_valid else None,
        )
        calibration_version = OFFICIAL_SOIL_CALIBRATION_VERSION
        moisture_source = "backend_reference_interpolated" if soil_moisture is not None else "unavailable"

        device_calibration_status = payload.soil_calibration_state or payload.soil_calibration_status or "unknown"
        device_calibration_version = payload.soil_calibration_version
        if (
            device_calibration_version is not None
            and device_calibration_version != OFFICIAL_SOIL_CALIBRATION_VERSION
        ):
            db.execute(
                "INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)",
                (
                    payload.device_id,
                    "soil_calibration_mismatch",
                    f"ESP32 reports legacy calibration version {device_calibration_version}; backend uses the fixed official soil scale.",
                    now,
                ),
            )

        try:
            cursor = db.execute(
                "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,batch_id,soil_raw,soil_moisture,observed_at,received_at,wifi_rssi,device_ip,firmware_version,monitoring_area,soil_calibration_version,soil_moisture_source,soil_calibration_status,soil_sensor_status,soil_state,device_soil_state,device_calibration_status,device_calibration_version,buzzer_on,observed_at_source,record_scope,source_provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    payload.device_id, payload.message_id, payload.temperature,
                    payload.humidity, sensor_batch_id, payload.soil_raw, soil_moisture, observed_at,
                    now, payload.wifi_rssi, payload.device_ip, payload.firmware_version,
                    monitoring_area, calibration_version, moisture_source,
                    backend_calibration_status, soil_sensor_status, soil_state, device_soil_state,
                    device_calibration_status, device_calibration_version,
                    None if payload.buzzer_on is None else int(payload.buzzer_on),
                    observed_at_source,
                    "batch_specific" if sensor_batch_id is not None else "shared_nursery",
                    "settings_device_batch_assignment" if sensor_batch_id is not None else "configured_nursery_area",
                ),
            )
        except Exception as exc:
            raise HTTPException(500, "Unable to store the sensor reading.") from exc

        reading = dict(db.execute("SELECT * FROM sensor_readings WHERE reading_id=?", (cursor.lastrowid,)).fetchone())
        plant_assessments = assess_all_registered_plants(db, reading)
        observed_age = _age(observed_at)
        timeout = freshness_timeout_seconds(cfg)
        timestamp_is_recent = telemetry_is_current(
            {"received_at": now, "observed_at": observed_at, "observed_at_source": observed_at_source},
            cfg,
        )
        current_buzzer_mode = device_buzzer_mode(cfg, configured_id)
        current_buzzer_revision = device_buzzer_revision(cfg, configured_id)
        if not timestamp_is_recent:
            age_text = f"{int(observed_age)} seconds old" if observed_age is not None else "missing, invalid, or too far in the future"
            record_device_alert(db, "stale_reading", "warning", f"ESP32 observation timestamp is {age_text}.", cursor.lastrowid)
        else:
            process_reading_alerts(db, reading)
            resolve_device_alert(db, "stale_reading")
            _record_soil_transition(db, previous_soil_state, soil_state, cursor.lastrowid, now)
        resolve_device_alert(db, "device_offline")
        if offline_before:
            db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (payload.device_id, "device_reconnected", "A new telemetry message was received after an offline period.", now))
        if stale_before and timestamp_is_recent:
            db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (payload.device_id, "reading_fresh", "A fresh sensor timestamp was received after a stale period.", now))
        db.execute(
            "INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)",
            (payload.device_id, "telemetry_received", f"Sensor message {payload.message_id} stored.", now),
        )
        buzzer_enabled = cfg.get("buzzer_enabled", "false").lower() == "true"
        return {
            "accepted": True,
            "duplicate": False,
            "received_at": now,
            "buzzer_enabled": buzzer_enabled,
            "buzzer_mode": current_buzzer_mode,
            "buzzer_command_revision": current_buzzer_revision,
            "buzzer_on": payload.buzzer_on,
        }


@router.get("/telemetry/latest")
def latest_telemetry():
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id)
        row = db.execute(
            "SELECT * FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC, reading_id DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        calibration_state = soil_calibration_state(cfg, device_id)
        calibration_reason = soil_calibration_reason(cfg, device_id)
        calibration_method = soil_calibration_method(cfg, device_id)
        calibration_note = soil_calibration_note(cfg, device_id)
        calibration_version = OFFICIAL_SOIL_CALIBRATION_VERSION
        if not row:
            return {
                "available": False,
                "status": "missing",
                "is_live": False,
                "device_online": False,
                "sensor_valid": False,
                "missing_fields": ["temperature", "humidity", "soil moisture condition"],
                "calibration_required": False,
                "soil_calibration_state": calibration_state,
                "soil_calibration_method": calibration_method,
                "soil_calibration_version": calibration_version,
                "soil_calibration_reason": calibration_reason,
                "soil_calibration_note": calibration_note,
                "soil_reading_calibration_mismatch": False,
                "soil_moisture_status": "reading_unavailable",
                "reading": None,
                "message": "No sensor readings received yet.",
            }
        item = dict(row)
        reading_calibration_mismatch = False
        received_age = _age(item.get("received_at"))
        observed_age = _age(item.get("observed_at"))
        timeout = freshness_timeout_seconds(cfg)
        device_online = received_age is not None and received_age <= timeout
        reading_fresh = telemetry_is_current(item, cfg)
        is_live = device_online and reading_fresh
        missing_fields = [
            label for key, label in (("temperature", "temperature"), ("humidity", "humidity"))
            if item.get(key) is None
        ]
        if classify_soil_adc(item.get("soil_raw"), item.get("soil_sensor_status")) == "unknown":
            missing_fields.append("soil moisture condition")
        item.update({"is_live": is_live})
        soil_sensor_available = classify_soil_adc(item.get("soil_raw"), item.get("soil_sensor_status")) != "unknown"
        moisture_status = (
            "reading_unavailable" if item.get("soil_sensor_status") == "invalid"
            else "sensor_unavailable" if not soil_sensor_available
            else "calibrated" if calculate_soil_moisture_percentage(item.get("soil_raw")) is not None
            else "reading_unavailable"
        )
        message = (
            "Current sensor reading; the ESP32 clock is unavailable, so the server receipt time is used."
            if is_live and item.get("observed_at_source") == "server_receive"
            else "Current sensor reading." if is_live
            else "No recent sensor readings have been received."
        )
        if missing_fields:
            message = "One or more sensor measurements are unavailable."
        return {
            "available": True,
            "status": "live" if is_live else "stale",
            "is_live": is_live,
            "device_online": device_online,
            "sensor_valid": not missing_fields,
            "missing_fields": missing_fields,
            "calibration_required": moisture_status == "calibration_required",
            "soil_calibration_state": calibration_state,
            "soil_calibration_method": calibration_method,
            "soil_calibration_version": calibration_version,
            "soil_calibration_reason": calibration_reason,
            "soil_calibration_note": calibration_note,
            "soil_reading_calibration_mismatch": reading_calibration_mismatch,
            "soil_moisture_status": moisture_status,
            "reading": _public_reading(item, include_soil_raw=True),
            "message": message,
        }


@router.get("/telemetry/history")
def telemetry_history(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=5000),
    device_id: str | None = None,
):
    clauses, values = [], []
    if start:
        clauses.append("observed_at >= ?")
        values.append(start)
    if end:
        clauses.append("observed_at <= ?")
        values.append(end)
    # Always scope browser history to the configured nursery device.
    with connection() as db:
        configured_id = get_settings(db).get("device_id", settings.device_id)
    clauses.append("device_id = ?")
    values.append(configured_id)
    sql = "SELECT * FROM sensor_readings" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY observed_at DESC, reading_id DESC LIMIT ?"
    values.append(limit)
    with connection() as db:
        stored_rows = rows_as_dicts(db.execute(sql, values).fetchall())
        cfg = get_settings(db)
        current = db.execute(
            "SELECT reading_id FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC, reading_id DESC LIMIT 1",
            (cfg.get("device_id", settings.device_id),),
        ).fetchone()
        current_id = current["reading_id"] if current else None
        rows = []
        for stored in stored_rows:
            is_live = stored["reading_id"] == current_id and telemetry_is_current(stored, cfg)
            item = _public_reading(stored)
            item["freshness"] = "live" if is_live else "stale" if stored["reading_id"] == current_id else "historical"
            item["is_live"] = is_live
            rows.append(item)
        return {"count": len(rows), "items": rows}


@router.get("/device/status")
def device_status():
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id)
        row = db.execute(
            "SELECT * FROM sensor_readings WHERE device_id=? ORDER BY received_at DESC, reading_id DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        if not row:
            offline_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='device_offline' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
            stale_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='stale_reading' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
            record_device_alert(db, "device_offline", "warning", f"ESP32 {device_id} has not sent a reading yet.")
            record_device_alert(db, "stale_reading", "warning", f"No sensor reading is available from ESP32 {device_id}.")
            if not offline_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "device_offline", "No successful sensor transmission has been received.", utc_now()))
            if not stale_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "stale_reading", "No sensor reading is available.", utc_now()))
            return {"online": False, "last_communication": None, "monitoring_area": cfg.get("monitoring_area")}

        reading = dict(row)
        age = _age(reading.get("received_at"))
        observed_age = _age(reading.get("observed_at"))
        timeout = freshness_timeout_seconds(cfg)
        online = age is not None and age <= timeout
        reading_stale = not telemetry_is_current(reading, cfg)
        offline_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='device_offline' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
        stale_before = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key='stale_reading' AND status IN ('open','acknowledged') LIMIT 1").fetchone()
        if online:
            resolve_device_alert(db, "device_offline")
            if offline_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "device_reconnected", "ESP32 communication returned within the configured timeout.", utc_now()))
        else:
            record_device_alert(db, "device_offline", "warning", f"ESP32 {device_id} has not communicated within the configured timeout.")
            if not offline_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "device_offline", f"ESP32 communication exceeded the {timeout}-second timeout.", utc_now()))
        if reading_stale:
            age_text = f"{int(observed_age)} seconds old" if observed_age is not None else "missing or invalid"
            record_device_alert(db, "stale_reading", "warning", f"The latest ESP32 measurement timestamp is {age_text}.")
            if not stale_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "stale_reading", "The latest measurement timestamp is missing, invalid, or outside the recency window.", utc_now()))
        else:
            resolve_device_alert(db, "stale_reading")
            if stale_before:
                db.execute("INSERT INTO device_logs(device_id,event_type,message,timestamp) VALUES(?,?,?,?)", (device_id, "reading_fresh", "The latest sensor timestamp is current again.", utc_now()))
        return {
            "online": online,
            "last_communication": reading["received_at"],
            "monitoring_area": cfg.get("monitoring_area"),
        }


@router.get("/device/config")
def device_config():
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id)
        cfg = ensure_device_buzzer_settings(db, device_id)
        buzzer_mode_row = db.execute(
            "SELECT updated_at FROM system_settings WHERE setting_name=?",
            (device_buzzer_mode_key(device_id),),
        ).fetchone()
    interval = _number(cfg, "sensor_interval_seconds")
    try:
        sample_interval = int(interval or 30)
    except (TypeError, ValueError):
        sample_interval = 30
    calibration_status = "verified"
    calibration_version = OFFICIAL_SOIL_CALIBRATION_VERSION
    humidity_threshold = _number(cfg, "humidity_high_threshold")
    calibration_state = soil_calibration_state(cfg, device_id)
    calibration_method = soil_calibration_method(cfg, device_id)
    calibration_note = soil_calibration_note(cfg, device_id)
    moisture_percent_available = calibration_state == "calibrated"
    moisture_percent_reason = soil_calibration_reason(cfg, device_id)
    return {
        "buzzer_mode": device_buzzer_mode(cfg, device_id),
        "buzzer_command_revision": device_buzzer_revision(cfg, device_id),
        "buzzer_mode_updated_at": buzzer_mode_row["updated_at"] if buzzer_mode_row else None,
        "monitoring_area": cfg.get("monitoring_area", ""),
        "sample_interval_seconds": max(10, min(3600, sample_interval)),
        "soil_raw_dry": None,
        "soil_raw_moderate": None,
        "soil_raw_wet": None,
        # Compatibility fields are retained in the response shape. The
        # calibrated percentage and backend soil_state are authoritative.
        "soil_raw_dry_min": None,
        "soil_raw_dry_max": None,
        "soil_raw_moderate_min": None,
        "soil_raw_moderate_max": None,
        "soil_raw_wet_min": None,
        "soil_raw_wet_max": None,
        "soil_calibration_status": calibration_status,
        "soil_calibration_state": calibration_state,
        "soil_calibration_method": calibration_method,
        "soil_calibration_note": calibration_note,
        "soil_calibration_updated_at": cfg.get("soil_calibration_updated_at") or None,
        "soil_calibration_version": calibration_version,
        "soil_classification_available": True,
        "soil_moisture_available": moisture_percent_available,
        "soil_moisture_reason": moisture_percent_reason,
        "humidity_high_threshold": humidity_threshold if humidity_threshold is not None else 80.0,
        "soil_moisture_warning_min": DRY_MAX_MOISTURE_PERCENT,
        "soil_moisture_warning_max": NORMAL_MAX_MOISTURE_PERCENT,
        "soil_moisture_critical_min": DRY_MAX_MOISTURE_PERCENT,
        "soil_moisture_critical_max": NORMAL_MAX_MOISTURE_PERCENT,
        "temperature_warning_min": _number(cfg, "temperature_warning_min"),
        "temperature_warning_max": _number(cfg, "temperature_warning_max"),
        "temperature_critical_min": _number(cfg, "temperature_critical_min"),
        "temperature_critical_max": _number(cfg, "temperature_critical_max"),
        "buzzer_enabled": cfg.get("buzzer_enabled", "false").lower() == "true",
    }


@router.get("/device/buzzer-mode")
def get_device_buzzer_mode():
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id).strip()
        cfg = ensure_device_buzzer_settings(db, device_id)
        key = device_buzzer_mode_key(device_id)
        row = db.execute(
            "SELECT updated_at FROM system_settings WHERE setting_name=?",
            (key,),
        ).fetchone()
        return {
            "buzzer_mode": device_buzzer_mode(cfg, device_id),
            "updated_at": row["updated_at"] if row else None,
        }


@router.put("/device/buzzer-mode")
def set_device_buzzer_mode(payload: DeviceBuzzerModeIn):
    with connection() as db:
        cfg = get_settings(db)
        device_id = cfg.get("device_id", settings.device_id).strip()
        if payload.device_id is not None and payload.device_id != device_id:
            raise HTTPException(409, "device_id does not match the configured nursery ESP32.")
        cfg = ensure_device_buzzer_settings(db, device_id)
        revision, _ = _save_buzzer_mode(db, cfg, device_id, payload.buzzer_mode)
        updated_at = db.execute(
            "SELECT updated_at FROM system_settings WHERE setting_name=?",
            (device_buzzer_mode_key(device_id),),
        ).fetchone()["updated_at"]
        return {
            "saved": True,
            "buzzer_mode": payload.buzzer_mode,
            "updated_at": updated_at,
        }


@router.get("/device/buzzer")
def device_buzzer_state():
    with connection() as db:
        cfg = get_settings(db)
    return {"buzzer_enabled": cfg.get("buzzer_enabled", "false").lower() == "true"}


@router.get("/device/logs")
def device_logs(limit: int = Query(default=100, ge=1, le=1000)):
    raise HTTPException(403, "Device diagnostics are not available.")
