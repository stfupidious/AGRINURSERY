"""Isolated Crop Catalog API checks.

Run from backend with: .venv\\Scripts\\python.exe scripts\\test_crop_catalog.py
All rows are written to a temporary database.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


class LocalResponse:
    def __init__(self, status_code: int, body: bytes):
        self.status_code = status_code
        self.text = body.decode("utf-8")

    def json(self):
        return json.loads(self.text)


class LocalASGITestClient:
    def __init__(self, app):
        self.app = app

    def request(self, method: str, target: str, payload=None):
        return asyncio.run(self._request(method, target, payload))

    async def _request(self, method: str, target: str, payload=None):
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
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method.upper(), "scheme": "http", "path": parsed.path,
            "raw_path": parsed.path.encode("ascii"), "query_string": parsed.query.encode("ascii"),
            "root_path": "", "headers": headers, "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        await self.app(scope, receive, send)
        status = next(item["status"] for item in messages if item["type"] == "http.response.start")
        response_body = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
        return LocalResponse(status, response_body)

    def get(self, target: str):
        return self.request("GET", target)

    def post(self, target: str, payload=None):
        return self.request("POST", target, payload)

    def put(self, target: str, payload=None):
        return self.request("PUT", target, payload)

    def delete(self, target: str):
        return self.request("DELETE", target)


def iso_at(seconds_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds").replace("+00:00", "Z")


with TemporaryDirectory(prefix="agrinursery-crop-catalog-") as temporary:
    os.environ["DATABASE_PATH"] = str(Path(temporary) / "crop-catalog-test.db")

    from app.config import settings
    from app.db import connection, initialize_database, put_setting, utc_now
    from app.main import app

    initialize_database()
    client = LocalASGITestClient(app)

    missing = client.get("/api/crops/recent-conditions")
    assert missing.status_code == 200
    assert missing.json()["status"] == "missing"
    assert missing.json()["temperature"]["status"] == "unavailable"

    initial = client.get("/api/plants")
    assert initial.status_code == 200
    crop_names = {item["crop_name"] for item in initial.json()["items"]}
    assert {"Tomato", "Pechay", "Lettuce", "Eggplant"} <= crop_names
    references = client.get("/api/plants/germination-references")
    assert {item["crop_name"] for item in references.json()["items"]} >= {"Tomato", "Pechay", "Lettuce", "Eggplant"}

    added = client.post("/api/crops", {"crop_name": "Pumpkin", "supported_varieties": ["Golden", " golden ", "Autumn"]})
    assert added.status_code == 201, added.text
    pumpkin_id = added.json()["crop_id"]
    assert added.json()["supported_varieties"] == ["Golden", "Autumn"]
    duplicate = client.post("/api/crops", {"crop_name": "pumpkin", "supported_varieties": []})
    assert duplicate.status_code == 409
    updated = client.put(f"/api/crops/{pumpkin_id}", {"crop_name": "Winter Squash", "supported_varieties": ["Waltham"]})
    assert updated.status_code == 200
    assert updated.json()["crop_name"] == "Winter Squash"
    assert updated.json()["supported_varieties"] == ["Waltham"]
    assert client.put(f"/api/crops/{pumpkin_id}", {"crop_name": "tomato", "supported_varieties": []}).status_code == 409
    reread = client.get("/api/plants")
    assert reread.status_code == 200
    stored = next(item for item in reread.json()["items"] if item["crop_id"] == pumpkin_id)
    assert stored["crop_name"] == "Winter Squash" and stored["supported_varieties"] == ["Waltham"]
    assert client.delete(f"/api/crops/{pumpkin_id}").status_code == 204
    assert all(item["crop_name"] != "Winter Squash" for item in client.get("/api/plants").json()["items"])
    assert client.post("/api/crops", {"crop_name": "", "supported_varieties": []}).status_code == 422

    protected = client.post("/api/crops", {"crop_name": "Protected Crop", "supported_varieties": []})
    protected_id = protected.json()["crop_id"]
    with connection() as db:
        db.execute(
            "INSERT INTO seed_registry(seed_id,crop_id,seed_variety,registration_source,created_at) VALUES(?,?,?,?,?)",
            ("catalog-test-batch", protected_id, "Test", "test_fixture", utc_now()),
        )
    batch = client.post("/api/batches", {
        "seed_id": "catalog-test-batch", "crop_id": protected_id, "seed_variety": "Test",
        "planting_date": datetime.now().date().isoformat(), "monitoring_area": "Main Nursery",
        "tray_identifier": "catalog-test-tray", "seeds_planted": 40, "seeds_germinated": 10,
    })
    assert batch.status_code == 201
    assert batch.json()["seeds_planted"] == 40
    assert batch.json()["seeds_germinated"] == 10
    assert batch.json()["seeds_remaining_unrecorded"] == 30
    assert batch.json()["germination_percent"] == 25
    updated_batch = client.request("PATCH", f"/api/batches/{batch.json()['batch_id']}", {"seeds_planted": 45})
    assert updated_batch.status_code == 200 and updated_batch.json()["seeds_planted"] == 45
    assert math.isclose(updated_batch.json()["germination_percent"], 22.2, abs_tol=1e-9)
    assert client.request("PATCH", f"/api/batches/{batch.json()['batch_id']}", {"seeds_germinated": 46}).status_code == 422
    assert client.request("PATCH", f"/api/batches/{batch.json()['batch_id']}", {"seeds_planted": 5}).status_code == 422
    assert client.post("/api/batches", {
        "seed_id": "catalog-test-zero-seeds", "crop_id": protected_id, "seed_variety": "Test",
        "planting_date": datetime.now().date().isoformat(), "monitoring_area": "Main Nursery",
        "tray_identifier": "catalog-test-tray", "seeds_planted": 0,
    }).status_code == 422
    assert client.delete(f"/api/crops/{protected_id}").status_code == 409

    with connection() as db:
        calibration = {
            "soil_calibration_status": "verified", "soil_calibration_device_id": settings.device_id,
            "soil_calibration_version": "1", "soil_raw_dry": "3300", "soil_raw_moderate": "2200", "soil_raw_wet": "1000",
            "soil_raw_dry_min": "3200", "soil_raw_dry_max": "3400",
            "soil_raw_moderate_min": "2100", "soil_raw_moderate_max": "2300",
            "soil_raw_wet_min": "900", "soil_raw_wet_max": "1100",
        }
        for key, value in calibration.items():
            put_setting(db, key, value)
        db.execute(
            "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_moisture_source,soil_calibration_status,soil_sensor_status,observed_at_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (settings.device_id, "catalog-stale-fixture", 20, 55, 2100, 52.2, iso_at(240), iso_at(1), "Main Nursery", "backend_calibrated", "verified", "valid", "device"),
        )
    missing_or_old_crop = client.get("/api/crops/recent-conditions")
    assert missing_or_old_crop.status_code == 200
    stale = missing_or_old_crop.json()
    assert stale["status"] == "stale"
    assert stale["temperature"]["status"] == "stale"
    assert stale["coverage_seconds"] == 0  # One record spans no elapsed coverage interval.
    with connection() as db:
        db.execute("DELETE FROM sensor_readings WHERE message_id='catalog-stale-fixture'")

    for message_id, seconds_ago, temperature, humidity, raw in (
        ("catalog-live-a", 240, 22.0, 60.0, 2100),
        ("catalog-live-b", 30, 26.0, 70.0, 2300),
    ):
        sample = client.post("/api/telemetry", {
            "device_id": settings.device_id, "message_id": message_id,
            "temperature": temperature, "humidity": humidity, "soil_raw": raw,
            "soil_sensor_status": "valid", "observed_at": iso_at(seconds_ago),
        })
        assert sample.status_code == 200, sample.text
    conditions = client.get("/api/crops/recent-conditions")
    assert conditions.status_code == 200
    live_data = conditions.json()
    assert live_data["status"] == "current"
    assert live_data["reading_count"] == 2
    assert abs(live_data["temperature"]["average"] - 24.0) < 0.01
    assert abs(live_data["humidity"]["average"] - 65.0) < 0.01
    assert live_data["soil_moisture"]["average_sample_count"] == 2
    assert live_data["soil_moisture"]["status"] == "current"
    assert live_data["latest_reading_at"] is not None
    assert 200 <= live_data["coverage_seconds"] <= 220  # Span from the 240-second to 30-second sample.

    server_time_fallback = client.post("/api/telemetry", {
        "device_id": settings.device_id, "message_id": "catalog-server-time-fallback",
        "temperature": 24.0, "humidity": 65.0, "soil_raw": 1872,
        "soil_sensor_status": "valid",
        "observed_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat().replace("+00:00", "Z"),
    })
    assert server_time_fallback.status_code == 200, server_time_fallback.text
    fallback_data = client.get("/api/crops/recent-conditions").json()
    assert fallback_data["reading_count"] == 3, fallback_data
    assert fallback_data["soil_moisture"]["average_sample_count"] == 3, fallback_data
    assert abs(fallback_data["soil_moisture"]["latest_value"] - 48.857142857142854) < 1e-9, fallback_data
    assert fallback_data["coverage_seconds"] >= 230, fallback_data

    with connection() as db:
        db.execute(
            "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_moisture_source,soil_calibration_status,soil_sensor_status,observed_at_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (settings.device_id, "catalog-invalid-fixture", 100, 120, 4096, 50, iso_at(10), iso_at(1), "Main Nursery", "unavailable", "not_configured", "valid", "device"),
        )
        db.execute(
            "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_moisture_source,soil_calibration_status,soil_sensor_status,observed_at_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (settings.device_id, "catalog-outside-window-fixture", 24, 65, None, None, iso_at(360), iso_at(360), "Main Nursery", "unavailable", "not_configured", "sensor_unavailable", "device"),
        )
    checked = client.get("/api/crops/recent-conditions").json()
    assert checked["reading_count"] == 4  # the six-minute-old row is outside the five-minute window
    assert checked["temperature"]["status"] == "current"  # A newer valid receipt is the current measurement.
    assert checked["temperature"]["invalid_count"] == 1
    assert checked["soil_moisture"]["status"] == "current"
    assert checked["soil_moisture"]["invalid_count"] == 1

    print("PASS: catalog list, sourced crop references, create/edit/delete, duplicate checks, protected-delete confirmation path, and validation")
    print("PASS: five-minute aggregation uses observation time or trusted server receipt fallback, real elapsed coverage, normalized raw ADC, stale and invalid handling")
