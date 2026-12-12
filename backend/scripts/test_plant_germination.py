"""Isolated telemetry and plant-independent germination API integration checks.

Run from the backend directory with: python scripts/test_plant_germination.py
The test uses a temporary database and does not open the nursery database.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from contextlib import closing
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


class LocalResponse:
    def __init__(self, status_code: int, body: bytes, headers=None):
        self.status_code = status_code
        self.content = body
        self.text = body.decode("utf-8")
        self.headers = {key.decode("latin1").lower(): value.decode("latin1") for key, value in (headers or [])}

    def json(self):
        return json.loads(self.text)


class LocalASGITestClient:
    """Small ASGI client for integration tests without optional test-client packages."""

    def __init__(self, app):
        self.app = app

    def request(self, method: str, target: str, payload=None, extra_headers=None):
        return asyncio.run(self._request(method, target, payload, extra_headers))

    async def _request(self, method: str, target: str, payload=None, extra_headers=None):
        parsed = urlsplit(target)
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        consumed = False
        messages = []

        async def receive():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        headers = [(b"host", b"testserver")]
        if payload is not None:
            headers.append((b"content-type", b"application/json"))
        for key, value in (extra_headers or {}).items():
            headers.append((key.lower().encode("ascii"), value.encode("ascii")))
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": parsed.path,
            "raw_path": parsed.path.encode("ascii"),
            "query_string": parsed.query.encode("ascii"),
            "root_path": "",
            "headers": headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await self.app(scope, receive, send)
        status = next(message["status"] for message in messages if message["type"] == "http.response.start")
        response_headers = next(message.get("headers", []) for message in messages if message["type"] == "http.response.start")
        response_body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
        return LocalResponse(status, response_body, response_headers)

    def get(self, target: str):
        return self.request("GET", target)

    def post(self, target: str, json=None):
        return self.request("POST", target, json)

    def put(self, target: str, json=None):
        return self.request("PUT", target, json)


with TemporaryDirectory(prefix="agrinursery-pechay-test-") as temporary:
    test_database = Path(temporary) / "telemetry-test.db"
    os.environ["DATABASE_PATH"] = str(test_database)
    os.environ["AI_ENABLED"] = "false"
    # Keep this suite isolated from the configured nursery device and data.
    os.environ["DEVICE_ID"] = "PLANT_GERMINATION_TEST_DEVICE"

    from app.main import app
    from app.db import connection, initialize_database, utc_now

    base = {
        "device_id": os.getenv("DEVICE_ID", "AGRINURSERY_ESP32_01"),
        "temperature": 22.0,
        "humidity": 60.0,
        "soil_moisture": None,
        "soil_sensor_status": "valid",
        "soil_calibration_status": "not_configured",
        "soil_calibration_version": 0,
        "wifi_rssi": -48,
        "device_ip": "192.168.1.50",
        "firmware_version": "2.4.0",
    }
    samples = [
        (0, "WET", "wet"),
        (500, "WET", "wet"),
        (1000, "WET", "wet"),
        (1286, "WET", "wet"),
        (1392, "WET", "wet"),
        (1393, "MODERATELY MOIST", "moderate"),
        (1442, "MODERATELY MOIST", "moderate"),
        (1820, "MODERATELY MOIST", "moderate"),
        (1872, "MODERATELY MOIST", "moderate"),
        (1900, "MODERATELY MOIST", "moderate"),
        (1901, "MODERATELY MOIST", "moderate"),
        (2200, "MODERATELY MOIST", "moderate"),
        (2600, "MODERATELY MOIST", "moderate"),
        (2601, "MODERATELY MOIST", "moderate"),
        (3000, "MODERATELY MOIST", "moderate"),
        (3184, "MODERATELY MOIST", "moderate"),
        (3185, "DRY", "dry"),
        (3500, "DRY", "dry"),
        (4095, "DRY", "dry"),
    ]
    firmware_source = (BACKEND.parent / "firmware" / "AgriNurseryESP32" / "AgriNurseryESP32.ino").read_text(encoding="utf-8")
    assert re.search(r"SOIL_PIN\s*=\s*33", firmware_source)
    assert re.search(r"DHT_PIN\s*=\s*32", firmware_source)
    assert re.search(r"BUZZER_PIN\s*=\s*14", firmware_source)
    for constant, value in (("DRY_REFERENCE_ADC", 4095), ("NORMAL_REFERENCE_ADC", 1820),
                            ("WET_REFERENCE_ADC", 1286), ("DRY_MAX_MOISTURE_PERCENT", 20.0),
                            ("NORMAL_MAX_MOISTURE_PERCENT", 90.0)):
        assert re.search(rf"{constant}\s*=\s*{value}", firmware_source), f"Firmware calibration mismatch: {constant}"
    assert "DRY_MIN_ADC" not in firmware_source and "MODERATE_MIN_ADC" not in firmware_source

    initialize_database()
    def register_test_seed(seed_id, crop_id, variety):
        with connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
                (seed_id, crop_id, variety, "test_fixture", utc_now()),
            )

    from app.services.sensors import (
        active_calibration,
        calculate_soil_moisture_percentage,
        calibrated_soil_percent,
        classify_soil_adc,
        moisture_percent_supported,
    )
    compatibility_calibration = active_calibration({}, "PLANT_GERMINATION_TEST_DEVICE")
    assert compatibility_calibration is not None
    assert (compatibility_calibration.dry, compatibility_calibration.wet) == (0.0, 4095.0)
    assert moisture_percent_supported(compatibility_calibration)
    assert abs(calibrated_soil_percent(1900, compatibility_calibration) - 48.24175824175824) < 1e-9
    official_values = {
        0: (100.0, "wet"), 500: (100.0, "wet"), 1000: (100.0, "wet"),
        1286: (100.0, "wet"), 1392: (90.0749063670412, "wet"),
        1393: (89.9812734082397, "moderate"), 1442: (85.39325842696628, "moderate"),
        1820: (50.0, "moderate"), 1872: (48.857142857142854, "moderate"),
        1900: (48.24175824175824, "moderate"), 1901: (48.21978021978022, "moderate"),
        2200: (41.64835164835165, "moderate"), 2600: (32.857142857142854, "moderate"),
        2601: (32.83516483516483, "moderate"), 3000: (24.065934065934066, "moderate"),
        3184: (20.021978021978022, "moderate"), 3185: (20.0, "dry"),
        3500: (13.076923076923077, "dry"), 4095: (0.0, "dry"),
    }
    for raw, (percentage, condition) in official_values.items():
        assert abs(calculate_soil_moisture_percentage(raw) - percentage) < 1e-9
        assert classify_soil_adc(raw) == condition
    assert calculate_soil_moisture_percentage(None) is None
    assert calculate_soil_moisture_percentage(-1) is None
    assert calculate_soil_moisture_percentage(4096) is None
    assert classify_soil_adc(None) == classify_soil_adc(-1) == classify_soil_adc(4096) == "unknown"
    print("PASS: official ADC boundaries, normalized percentages, and invalid/missing readings")
    # Start with legacy calibration settings to verify they cannot override
    # the official ADC scale.
    with closing(sqlite3.connect(test_database)) as db:
        db.execute(
            "UPDATE system_settings SET setting_value='' WHERE setting_name IN ("
            "'soil_raw_dry','soil_raw_moderate','soil_raw_wet','soil_raw_dry_min','soil_raw_dry_max',"
            "'soil_raw_moderate_min','soil_raw_moderate_max','soil_raw_wet_min','soil_raw_wet_max',"
            "'soil_calibration_updated_at','soil_calibration_device_id')"
        )
        db.execute("UPDATE system_settings SET setting_value='not_configured' WHERE setting_name='soil_calibration_status'")
        db.execute("UPDATE system_settings SET setting_value='0' WHERE setting_name='soil_calibration_version'")
        db.commit()
    client = LocalASGITestClient(app)
    assert client.post("/api/api/telemetry", json=base).status_code == 404
    print("PASS: telemetry is available on its public route without a duplicate prefix")
    model_status = client.get("/api/ai/status").json()
    assert model_status["available"] is False
    assert model_status["status"] == "unavailable"
    assert model_status["predicted_germination_count_available"] is False
    assert model_status["estimated_germination_percentage_available"] is False
    assert "dataset_status" not in model_status
    assert isinstance(model_status["message"], str)
    assert client.get("/openapi.json").status_code == 404
    assert client.get("/docs").status_code == 404
    assert client.get("/api/device/logs").status_code == 403
    print("PASS: model status is user-safe; public API docs and device logs are unavailable")

    reading_ids = []
    for index, (raw, esp32_state, expected_state) in enumerate(samples):
        observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        payload = {
            **base,
            "message_id": f"pechay-test-{index}",
            "soil_raw": raw,
            "soil_state": esp32_state,
            "observed_at": observed_at,
        }
        response = client.post("/api/telemetry", json=payload)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["accepted"] is True
        assert not {"soil_state", "soil_raw", "reading_id", "device_id"} & body.keys()
        current = client.get("/api/telemetry/latest").json()["reading"]
        assert current["soil_state"] == expected_state
        assert abs(current["soil_moisture_percent"] - official_values[raw][0]) < 1e-9
        assert abs(current["soil_moisture"] - official_values[raw][0]) < 1e-9
        with closing(sqlite3.connect(test_database)) as db:
            reading_ids.append(db.execute("SELECT reading_id FROM sensor_readings WHERE message_id=?", (payload["message_id"],)).fetchone()[0])

    # Simulate old derived labels, then verify API history re-derives its public
    # category and percentage from the unchanged original raw ADC values.
    with closing(sqlite3.connect(test_database)) as db:
        db.execute("UPDATE sensor_readings SET soil_state='legacy_value'")
        db.commit()
    history = client.get("/api/telemetry/history?limit=20").json()["items"]
    # History intentionally hides raw/device identity fields. Check the
    # returned derived values in newest-first order against the isolated
    # fixture sequence, despite the legacy stored labels above.
    expected_history = [official_values[raw] for raw, _, _ in reversed(samples)]
    assert len(history) == len(expected_history)
    for row, (expected_percent, expected_state) in zip(history, expected_history):
        assert abs(row["soil_moisture_percent"] - expected_percent) < 1e-9
        assert row["soil_state"] == expected_state
    print("PASS: historical categories and percentages are derived from preserved raw ADC data")

    with closing(sqlite3.connect(test_database)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT reading_id,soil_raw,soil_state,device_soil_state,soil_moisture,soil_calibration_status "
            "FROM sensor_readings ORDER BY reading_id"
        ).fetchall()
        assert [row["soil_raw"] for row in rows] == [value[0] for value in samples]
        assert [row["soil_state"] for row in rows] == ["legacy_value"] * len(samples)
        assert rows[0]["device_soil_state"] == "wet"
        assert all(
            abs(row["soil_moisture"] - official_values[value[0]][0]) < 1e-9
            for row, value in zip(rows, samples)
        )
        assert all(row["soil_calibration_status"] == "verified" for row in rows)
        plant_count = db.execute("SELECT COUNT(*) FROM crops").fetchone()[0]
        generic_count = db.execute("SELECT COUNT(*) FROM plant_germination_predictions").fetchone()[0]
        assert generic_count == len(samples) * plant_count
        per_reading = db.execute(
            "SELECT reading_id,COUNT(DISTINCT plant_id) AS plants,COUNT(DISTINCT soil_state) AS states "
            "FROM plant_germination_predictions GROUP BY reading_id ORDER BY reading_id"
        ).fetchall()
        assert all(row["plants"] == plant_count and row["states"] == 1 for row in per_reading)
    plant_count_response = client.post("/api/telemetry", json={**base, "message_id": "plant-count-check", "soil_raw": 1741, "soil_state": "MODERATE", "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")})
    assert plant_count_response.status_code == 200
    assert plant_count_response.json()["accepted"] is True
    assert "plant_predictions" not in plant_count_response.json() and "reading_id" not in plant_count_response.json()
    with closing(sqlite3.connect(test_database)) as db:
        assert db.execute("SELECT COUNT(*) FROM plant_germination_predictions").fetchone()[0] == (len(samples) + 1) * plant_count
    print("PASS: fixed references and interpolated percentages remain canonical across telemetry and plant assessments")

    latest = client.get("/api/telemetry/latest").json()
    history = client.get("/api/telemetry/history?limit=20").json()
    device = client.get("/api/device/status").json()
    overview = client.get("/api/overview").json()
    calibration = client.get("/api/soil-calibration").json()
    calibration_save_response = client.post("/api/soil-calibration/save")
    calibration_save = calibration_save_response.json()
    settings = client.get("/api/settings").json()
    assert latest["reading"]["soil_raw"] == 1741
    assert latest["reading"]["soil_state"] == "moderate"
    assert abs(latest["reading"]["soil_moisture_percent"] - 57.39700374531835) < 1e-9
    assert overview["latest"]["reading"]["soil_raw"] == 1741
    hidden_reading_fields = {"reading_id", "device_id", "wifi_rssi", "device_ip", "firmware_version", "soil_moisture_source", "observed_at_source"}
    assert not hidden_reading_fields & latest["reading"].keys()
    assert latest["reading"]["soil_calibration_status"] == "verified" and latest["reading"]["soil_calibration_version"] == 1
    assert calibration["soil_calibration_state"] == "calibrated" and calibration["soil_calibration_method"] == "fixed_reference_interpolation"
    assert calibration["soil_moisture_available"] is True and calibration["warnings"] == []
    assert calibration_save_response.status_code == 409
    assert not {"status", "reading_stale", "last_reading", "device_id"} & device.keys()
    assert all("alert_id" not in alert for alert in overview["alerts"])
    for response_body in (history, device, calibration, calibration_save):
        assert "soil_raw" not in json.dumps(response_body)
    assert "latest_raw" not in calibration
    assert "reference_ranges" not in calibration
    assert "medians" not in json.dumps(calibration_save)
    assert not any(key.startswith("soil_raw_") for key in settings)
    assert not {"device_id", "server_url", "server_host", "server_port", "sensor_interval_seconds"} & settings.keys()
    print("PASS: live telemetry and overview expose raw ADC and calibration status/version; history and calibration diagnostics remain filtered")

    analytics = client.get("/api/analytics/summary?days=7")
    assert analytics.status_code == 200, analytics.text
    summary = analytics.json()
    assert summary["measurement_count"] >= len(samples) + 1
    assert "sample_count" not in summary["soil_distribution"]
    assert sum(item["count"] for item in summary["soil_distribution"]["categories"].values()) == summary["measurement_count"]
    assert not {"uptime_percent", "offline_events", "reconnect_events"} & summary["device_availability"].keys()
    assert "batch_model_by_dataset" not in summary["germination_predictions"]
    assert client.get("/api/analytics/summary?days=0").status_code == 422
    print("PASS: period analytics summarize real temporary-database readings and avoid inventing uptime")

    cors = client.request("OPTIONS", "/api/analytics/summary", extra_headers={
        "origin": "http://192.168.136.1:5174",
        "access-control-request-method": "GET",
    })
    assert cors.status_code == 200
    assert cors.headers.get("access-control-allow-origin") == "http://192.168.136.1:5174"
    print("PASS: private-network Vite origins receive the configured CORS response")

    plants = client.get("/api/plants").json()["items"]
    pechay = next(plant for plant in plants if plant["crop_name"] == "Pechay")
    tomato = next(plant for plant in plants if plant["crop_name"] == "Tomato")
    eggplant = next(plant for plant in plants if plant["crop_name"] == "Eggplant")
    lettuce = next(plant for plant in plants if plant["crop_name"] == "Lettuce")
    assert pechay["requirements_configured"] is True
    assert tomato["requirements_configured"] is False
    unconfigured_crop = client.post("/api/crops", {
        "crop_name": "Unconfigured Test Crop",
        "description": "Temporary profile used to verify missing requirements.",
        "supported_varieties": [],
    })
    assert unconfigured_crop.status_code == 201, unconfigured_crop.text
    unconfigured_id = unconfigured_crop.json()["crop_id"]
    unconfigured = client.get(f"/api/plants/{unconfigured_id}/environmental-assessment").json()["assessment"]
    assert unconfigured["suitability_category"] == "INSUFFICIENT DATA", unconfigured
    assert unconfigured["requirements_configured"] is False
    assert unconfigured["explanation"] == "Set this plant's growing requirements before comparing current conditions."
    print("PASS: existing Pechay requirements are migrated; missing crop requirements report insufficient data")

    tomato_requirements = {
        "temperature": {"minimum_celsius": 18, "maximum_celsius": 28, "preferred_minimum_celsius": 20, "preferred_maximum_celsius": 25},
        "humidity": {"minimum_percent": 45, "maximum_percent": 80, "required": True},
        "soil_moisture": {"preferred_condition": "MODERATELY MOIST"},
        "germination_days_min": 5,
        "germination_days_max": 10,
        "source_note": "Test-specific requirements only.",
    }
    saved_tomato = client.put(f"/api/plants/{tomato['crop_id']}/requirements", json=tomato_requirements)
    assert saved_tomato.status_code == 200, saved_tomato.text
    assert client.get(f"/api/plants/{tomato['crop_id']}/requirements").json()["requirements"]["temperature"]["minimum_celsius"] == 18

    new_crop_payload = {
        "crop_name": "Test Basil",
        "description": "Temporary integration-test plant.",
        "supported_varieties": [],
        "germination_requirements": {
            "temperature": {"minimum_celsius": 18, "maximum_celsius": 28, "preferred_minimum_celsius": 20, "preferred_maximum_celsius": 24},
            "soil_moisture": {"preferred_condition": "MODERATELY MOIST"},
            "additional_requirements": ["Test note: additional requirements remain informational without matching sensors."],
            "source_note": "Test-specific requirements only.",
        },
    }
    created_crop = client.post("/api/crops", json=new_crop_payload)
    assert created_crop.status_code == 201, created_crop.text
    basil = created_crop.json()
    assert basil["requirements_configured"] is True

    favorable_payload = {
        **base,
        "message_id": "plant-test-update-favorable",
        "temperature": 22.0,
        "humidity": 60.0,
        "soil_raw": 2300,
        "soil_state": "MODERATELY MOIST",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    assert client.post("/api/telemetry", json=favorable_payload).status_code == 200
    for crop in (pechay, tomato, basil):
        assessment_response = client.get(f"/api/plants/{crop['crop_id']}/environmental-assessment")
        assert assessment_response.status_code == 200, assessment_response.text
        assessment = assessment_response.json()["assessment"]
        assert assessment["requirements_configured"] is True
        assert assessment["soil_moisture_assessment"]["condition"] == "MODERATELY MOIST"
        assert assessment["soil_moisture_assessment"]["status"] == "favorable"
        assert "soil_raw" not in json.dumps(assessment)
    assert client.get(f"/api/plants/{tomato['crop_id']}/environmental-assessment").json()["assessment"]["suitability_category"] == "FAVORABLE"
    changed_tomato = {**tomato_requirements, "temperature": {"minimum_celsius": 25, "maximum_celsius": 30, "preferred_minimum_celsius": 26, "preferred_maximum_celsius": 28}}
    assert client.put(f"/api/plants/{tomato['crop_id']}/requirements", json=changed_tomato).status_code == 200
    assert client.get(f"/api/plants/{tomato['crop_id']}/germination-estimate").json()["germination_estimate"]["category"] == "UNFAVORABLE"
    assert client.get(f"/api/plants/{basil['crop_id']}/germination-estimate").json()["germination_estimate"]["category"] == "FAVORABLE"
    plant_history = client.get(f"/api/plants/{tomato['crop_id']}/prediction-history?limit=20").json()
    assert len(plant_history["items"]) == min(20, len(samples) + 2)
    assert "soil_raw" not in json.dumps(plant_history)
    pechay_alias = client.get("/api/pechay/germination/latest").json()
    assert pechay_alias["available"] is True
    assert pechay_alias["prediction"]["plant_name"] == "Pechay"
    print("PASS: existing Pechay, configured existing Tomato, and newly registered configured plant use the shared service and retain history")

    register_test_seed("ESTIMATE-TOMATO-ROMA", tomato["crop_id"], "Roma VF")
    created_variety_batch = client.post("/api/batches", json={
        "seed_id": "ESTIMATE-TOMATO-ROMA",
        "crop_id": tomato["crop_id"],
        "seed_variety": "Roma VF",
        "planting_date": datetime.now(timezone.utc).date().isoformat(),
        "monitoring_area": "Main Nursery",
        "tray_identifier": "ESTIMATE-TRAY",
    })
    assert created_variety_batch.status_code == 201, created_variety_batch.text
    estimate_url = f"/api/plants/{tomato['crop_id']}/germination-estimates"
    estimate_payload = {"variety": "Roma VF", "batch_id": created_variety_batch.json()["batch_id"]}
    fresh_pattern_reading = client.post("/api/telemetry", json={
        **base,
        "message_id": "pattern-current-environment-before-check",
        "temperature": 22.0,
        "humidity": 60.0,
        "soil_raw": 2300,
        "soil_state": "MODERATELY MOIST",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    })
    assert fresh_pattern_reading.status_code == 200, fresh_pattern_reading.text
    estimated = client.post(estimate_url, json=estimate_payload)
    assert estimated.status_code == 409, estimated.text
    assert "custom and published day ranges remain references" in estimated.json()["detail"].lower(), estimated.text
    stored_history = client.get(estimate_url + "?limit=20").json()
    assert stored_history["count"] == 0

    base_day = datetime.now(timezone.utc).date()
    for index, duration in enumerate((4, 5, 6)):
        planted = base_day - timedelta(days=24 - index * 6)
        germinated = planted + timedelta(days=duration)
        historical_seed_id = f"HISTORICAL-TOMATO-{index}"
        register_test_seed(historical_seed_id, tomato["crop_id"], "Roma VF")
        historical_batch = client.post("/api/batches", json={
            "seed_id": historical_seed_id,
            "crop_id": tomato["crop_id"],
            "seed_variety": "Roma VF",
            "planting_date": planted.isoformat(),
            "monitoring_area": "Main Nursery",
            "tray_identifier": f"HISTORICAL-TRAY-{index}",
        })
        assert historical_batch.status_code == 201, historical_batch.text
        observation = client.post(f"/api/batches/{historical_batch.json()['batch_id']}/growth", json={
            "observation_date": germinated.isoformat(),
            "temperature": 22.0,
            "air_humidity": 60.0,
            "soil_raw": 2300,
            "measurement_scope": "batch_specific",
            "source_note": "Temporary real-observation fixture in an isolated integration-test database.",
        })
        assert observation.status_code == 201, observation.text
        with connection() as db:
            recorded_at = utc_now()
            db.execute(
                "INSERT INTO batch_germination_outcomes(batch_id,actual_first_germination_date,verification_status,source_note,recorded_by,recorded_at,updated_at) VALUES(?,?,'verified',?,'test_fixture',?,?)",
                (historical_batch.json()["batch_id"], germinated.isoformat(), "Test fixture outcome", recorded_at, recorded_at),
            )
        sensor_time = datetime.combine(germinated - timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc).replace(hour=12)
        historical_sensor = client.post("/api/telemetry", json={
            **base,
            "message_id": f"HISTORICAL-TOMATO-SENSOR-{index}",
            "temperature": 22.0,
            "humidity": 60.0,
            "soil_raw": 2300,
            "soil_state": "MODERATELY MOIST",
            "observed_at": sensor_time.isoformat(timespec="seconds").replace("+00:00", "Z"),
        })
        assert historical_sensor.status_code == 200, historical_sensor.text

    fresh_pattern_reading = client.post("/api/telemetry", json={
        **base,
        "message_id": "pattern-current-environment-before-estimate",
        "temperature": 22.0,
        "humidity": 60.0,
        "soil_raw": 2300,
        "soil_state": "MODERATELY MOIST",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    })
    assert fresh_pattern_reading.status_code == 200, fresh_pattern_reading.text
    estimated = client.post(estimate_url, json=estimate_payload)
    assert estimated.status_code == 200, estimated.text
    estimate = estimated.json()["estimate"]
    assert estimate["duration_min_days"] == 4 and estimate["duration_max_days"] == 6
    assert estimate["sources"]["predicted_days"] == 5
    assert estimate["sources"]["germination_days_basis"] == "observed nursery pattern"
    assert estimate["sources"]["pattern_matched_count"] == 3
    assert estimate["humidity_assessment"]["status"] == "SUITABLE"
    assert estimate["estimated_date_start"] <= estimate["estimated_date_end"]
    stored_history = client.get(estimate_url + "?limit=20").json()
    assert stored_history["count"] == 1 and stored_history["items"][0]["created_at"] == estimate["created_at"]
    print("PASS: custom 5-10 day settings do not replace a prediction from three real completed batch patterns")

    reference_response = client.get("/api/plants/germination-references")
    assert reference_response.status_code == 200, reference_response.text
    references = {item["crop_name"]: item for item in reference_response.json()["items"]}
    expected_periods = {"Tomato": (6, 12), "Eggplant": (6, 10), "Lettuce": (6, 8), "Pechay": (4, 8)}
    assert set(references) == set(expected_periods)
    for name, period in expected_periods.items():
        assert (references[name]["duration_min_days"], references[name]["duration_max_days"]) == period
    for crop, variety_name in ((eggplant, "Black Beauty"), (lettuce, "Green Ice"), (pechay, "Joi Choi")):
        estimate_seed_id = f"ESTIMATE-{crop['crop_name'].upper()}"
        register_test_seed(estimate_seed_id, crop["crop_id"], variety_name)
        batch = client.post("/api/batches", json={
            "seed_id": estimate_seed_id,
            "crop_id": crop["crop_id"],
            "seed_variety": variety_name,
            "planting_date": datetime.now(timezone.utc).date().isoformat(),
            "monitoring_area": "Main Nursery",
            "tray_identifier": f"TRAY-{crop['crop_name'].upper()}",
        })
        assert batch.status_code == 201, batch.text
        result = client.post(f"/api/plants/{crop['crop_id']}/germination-estimates", json={"variety": variety_name, "batch_id": batch.json()["batch_id"]})
        assert result.status_code == 409, result.text
        assert "no timing estimate was created" in result.json()["detail"].lower()
    print("PASS: crop references remain available, but no baseline is presented as a nursery timing prediction")

    unsupported = client.post(estimate_url, json={"variety": "Unsupported Test Variety"})
    assert unsupported.status_code == 422
    print("PASS: unsupported varieties are rejected without creating an estimate")

    for index, (raw, expected) in enumerate(((1000, "wet"), (2300, "moderate"), (3500, "dry"))):
        payload = {**base, "message_id": f"estimate-soil-{index}", "soil_raw": raw,
                   "soil_state": "unknown", "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
        assert client.post("/api/telemetry", json=payload).status_code == 200
        assert client.get("/api/telemetry/latest").json()["reading"]["soil_state"] == expected
    print("PASS: telemetry classifies WET, MODERATELY MOIST, and DRY directly from raw ADC percentages")

    missing_temp = {**base, "message_id": "estimate-missing-temperature", "temperature": None,
                    "soil_raw": 2300, "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
    assert client.post("/api/telemetry", json=missing_temp).status_code == 200
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 422
    missing_humidity = {**base, "message_id": "estimate-missing-humidity", "humidity": None,
                        "soil_raw": 2300, "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
    assert client.post("/api/telemetry", json=missing_humidity).status_code == 200
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 422
    missing_soil = {**base, "message_id": "estimate-missing-soil", "soil_raw": None,
                    "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
    assert client.post("/api/telemetry", json=missing_soil).status_code == 200
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 422
    invalid_soil = {**base, "message_id": "estimate-invalid-soil", "soil_raw": 2300,
                    "soil_sensor_status": "invalid", "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
    assert client.post("/api/telemetry", json=invalid_soil).status_code == 200
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 422
    print("PASS: missing temperature, humidity, ADC, or invalid soil status prevent estimate creation")

    with closing(sqlite3.connect(test_database)) as db:
        db.execute("UPDATE system_settings SET setting_value='UNREGISTERED_ESP32' WHERE setting_name='device_id'")
        db.commit()
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 409
    with closing(sqlite3.connect(test_database)) as db:
        db.execute("UPDATE system_settings SET setting_value=? WHERE setting_name='device_id'", (base["device_id"],))
        db.commit()
    stale_payload = {**base, "message_id": "estimate-stale-reading", "soil_raw": 2300,
                     "observed_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds").replace("+00:00", "Z")}
    assert client.post("/api/telemetry", json=stale_payload).status_code == 200
    assert client.post(estimate_url, json={"variety": "Roma VF"}).status_code == 409
    print("PASS: an offline configured device and stale ESP32 timestamps are rejected")

    partial_payload = {
        **base,
        "message_id": "pechay-test-partial",
        "temperature": 20.0,
        "humidity": None,
        "soil_raw": None,
        "soil_state": "unknown",
        "soil_sensor_status": "sensor_unavailable",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    partial_response = client.post("/api/telemetry", json=partial_payload)
    assert partial_response.status_code == 200, partial_response.text
    partial_prediction = client.get(f"/api/plants/{tomato['crop_id']}/environmental-assessment").json()["assessment"]
    assert partial_prediction["suitability_category"] == "INSUFFICIENT DATA"
    assert partial_prediction["soil_moisture_assessment"]["category"] == "INSUFFICIENT DATA"
    assert partial_prediction["humidity"] is None
    assert "current_percent" not in partial_prediction["humidity_assessment"]
    print("PASS: missing sensor values are accepted safely and produce INSUFFICIENT DATA")

    # Obsolete calibration actions cannot disable the official fixed scale.
    calibration_reset = client.post("/api/soil-calibration/reset")
    assert calibration_reset.status_code == 409
    wet_case_payload = {
        **base,
        "message_id": "soil-3000-legacy-status",
        "temperature": 29.1,
        "humidity": 70.0,
        "soil_raw": 3000,
        "soil_state": "WET",
        "soil_sensor_status": "valid",
        "soil_calibration_status": "needs_review",
        "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }
    wet_response = client.post("/api/telemetry", json=wet_case_payload)
    assert wet_response.status_code == 200, wet_response.text
    latest_reading = client.get("/api/telemetry/latest").json()["reading"]
    assert latest_reading["soil_state"] == "moderate"
    assert latest_reading["soil_calibration_status"] == "verified"
    assert abs(latest_reading["soil_moisture_percent"] - 24.065934065934066) < 1e-9
    assert latest_reading["soil_raw"] == 3000
    with closing(sqlite3.connect(test_database)) as db:
        stored_status, stored_version = db.execute("SELECT soil_calibration_status,soil_calibration_version FROM sensor_readings WHERE message_id='soil-3000-legacy-status'").fetchone()
        assert stored_status == "verified" and stored_version == latest_reading["soil_calibration_version"] == 1, (stored_status, stored_version, latest_reading)
    pechay_estimate = client.get(f"/api/plants/{pechay['crop_id']}/germination-estimate").json()
    assert "prediction_status" not in pechay_estimate["assessment"]
    assert pechay_estimate["assessment"]["suitability_category"] in {"FAVORABLE", "MODERATE", "UNFAVORABLE"}
    assert pechay_estimate["assessment"]["soil_moisture_assessment"]["condition"] == "MODERATELY MOIST"
    print("PASS: official soil scale remains active after legacy calibration metadata and no recalibration is requested")

    duplicate_response = client.post("/api/telemetry", json=wet_case_payload).json()
    assert duplicate_response["accepted"] is True and duplicate_response["duplicate"] is True
    assert "reading_id" not in duplicate_response
    invalid_adc = {**wet_case_payload, "message_id": "out-of-range-adc", "soil_raw": 4096}
    invalid_response = client.post("/api/telemetry", json=invalid_adc)
    assert invalid_response.status_code == 200 and invalid_response.json()["accepted"] is True
    invalid_reading = client.get("/api/telemetry/latest").json()["reading"]
    assert invalid_reading["soil_raw"] is None and invalid_reading["soil_sensor_status"] == "invalid"
    assert invalid_reading["soil_state"] == "unknown" and invalid_reading["temperature"] == 29.1 and invalid_reading["humidity"] == 70.0
    print("PASS: duplicate IDs are idempotent; invalid ADC is unavailable while valid DHT11 values are retained")

print("All plant-independent germination checks passed using a temporary SQLite database.")
