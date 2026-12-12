from __future__ import annotations

import sqlite3

from ..db import get_settings, utc_now
from .sensors import (
    DRY_MAX_MOISTURE_PERCENT,
    NORMAL_MAX_MOISTURE_PERCENT,
    calculate_soil_moisture_percentage,
    classify_soil_adc,
)


def _number(settings: dict[str, str], key: str, default: float) -> float:
    try:
        return float(settings.get(key, default))
    except (TypeError, ValueError):
        return default


def _set_condition(db: sqlite3.Connection, key: str, active: bool, severity: str, message: str, reading_id: int) -> None:
    now = utc_now()
    existing = db.execute("SELECT alert_id FROM alerts WHERE dedupe_key=? AND status IN ('open','acknowledged') LIMIT 1", (key,)).fetchone()
    if active and not existing:
        db.execute("INSERT INTO alerts(alert_type,severity,message,reading_id,created_at,status,dedupe_key) VALUES (?,?,?,?,?,'open',?)", (key, severity, message, reading_id or None, now, key))
    elif active and existing:
        # Preserve the original event time while keeping the latest value and reading link current.
        db.execute("UPDATE alerts SET severity=?, message=?, reading_id=? WHERE alert_id=?", (severity, message, reading_id or None, existing["alert_id"]))
    elif not active and existing:
        db.execute("UPDATE alerts SET status='resolved' WHERE dedupe_key=? AND status IN ('open','acknowledged')", (key,))


def process_reading_alerts(db: sqlite3.Connection, row: dict) -> None:
    cfg = get_settings(db)
    rid = int(row["reading_id"])

    temp = row.get("temperature")
    if temp is not None:
        low_critical = _number(cfg, "temperature_critical_min", 12)
        high_critical = _number(cfg, "temperature_critical_max", 40)
        low_warning = _number(cfg, "temperature_warning_min", 18)
        high_warning = _number(cfg, "temperature_warning_max", 35)
        if temp < low_critical:
            _set_condition(db, "temperature_low", True, "critical", f"Temperature is below the configured critical limit ({temp:.1f} °C).", rid)
        elif temp < low_warning:
            _set_condition(db, "temperature_low", True, "warning", f"Temperature is below the configured warning limit ({temp:.1f} °C).", rid)
        else:
            _set_condition(db, "temperature_low", False, "warning", "", rid)
        if temp > high_critical:
            _set_condition(db, "temperature_high", True, "critical", f"Temperature is above the configured critical limit ({temp:.1f} °C).", rid)
        elif temp > high_warning:
            _set_condition(db, "temperature_high", True, "warning", f"Temperature is above the configured warning limit ({temp:.1f} °C).", rid)
        else:
            _set_condition(db, "temperature_high", False, "warning", "", rid)

    humidity = row.get("humidity")
    if humidity is not None:
        low = _number(cfg, "humidity_warning_min", 40)
        high = _number(cfg, "humidity_high_threshold", _number(cfg, "humidity_warning_max", 90))
        _set_condition(db, "humidity_low", humidity < low, "warning", f"Humidity is below the configured limit ({humidity:.1f} %).", rid)
        _set_condition(db, "humidity_high", humidity > high, "warning", f"Humidity is above the configured limit ({humidity:.1f} %).", rid)

    soil_state = classify_soil_adc(row.get("soil_raw"), row.get("soil_sensor_status"))
    soil_percent = calculate_soil_moisture_percentage(row.get("soil_raw")) if soil_state != "unknown" else None
    dry_message = (
        f"Soil condition is DRY ({soil_percent:.1f}%; at or below {DRY_MAX_MOISTURE_PERCENT:.0f}%)."
        if soil_percent is not None else ""
    )
    wet_message = (
        f"Soil condition is WET ({soil_percent:.1f}%; above {NORMAL_MAX_MOISTURE_PERCENT:.0f}%)."
        if soil_percent is not None else ""
    )
    _set_condition(db, "soil_moisture_low", soil_state == "dry", "warning", dry_message, rid)
    _set_condition(db, "soil_moisture_high", soil_state == "wet", "warning", wet_message, rid)
    # Retire the older duplicate dry alert while resolving any one that is open.
    _set_condition(db, "soil_prediction_dry", False, "warning", "", rid)

    missing = [label for key, label in (("temperature", "temperature"), ("humidity", "humidity")) if row.get(key) is None]
    if soil_state == "unknown":
        missing.append("soil moisture condition")
    invalid = bool(missing)
    message = f"A required sensor measurement is missing: {', '.join(missing)}." if missing else ""
    _set_condition(db, "invalid_sensor", invalid, "warning", message, rid)


def record_device_alert(db: sqlite3.Connection, key: str, severity: str, message: str, reading_id: int = 0) -> None:
    _set_condition(db, key, True, severity, message, reading_id)


def resolve_device_alert(db: sqlite3.Connection, key: str) -> None:
    _set_condition(db, key, False, "warning", "", 0)
