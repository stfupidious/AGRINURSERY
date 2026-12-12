"""Loopback integration checks for the official soil scale and telemetry lifecycle.

All requests use a temporary SQLite database and a server bound to 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def send(base_url: str, path: str, payload: dict | None = None, method: str | None = None) -> tuple[int, dict]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        base_url + path,
        data=body,
        method=method or ("POST" if payload is not None else "GET"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as response:
        return response.code, json.loads(response.read().decode("utf-8"))


def wait_until_ready(base_url: str, thread: threading.Thread) -> None:
    for _ in range(100):
        if not thread.is_alive():
            raise RuntimeError("Temporary API stopped before becoming ready.")
        try:
            code, health = send(base_url, "/api/health")
            if code == 200 and health.get("database") == "ok":
                return
        except (URLError, TimeoutError):
            time.sleep(0.1)
    raise RuntimeError("Temporary API did not become ready.")


def start_server(app, port: int):
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def main() -> None:
    project_root = Path(__file__).resolve().parents[2]
    backend_root = project_root / "backend"
    firmware_path = project_root / "firmware" / "AgriNurseryESP32" / "AgriNurseryESP32.ino"
    firmware = firmware_path.read_text(encoding="utf-8")
    for constant, value in (
        ("DRY_REFERENCE_ADC", 4095), ("NORMAL_REFERENCE_ADC", 1820),
        ("WET_REFERENCE_ADC", 1286),
        ("DRY_MAX_MOISTURE_PERCENT", 20.0),
        ("NORMAL_MAX_MOISTURE_PERCENT", 90.0),
    ):
        assert re.search(rf"{constant}\s*=\s*{value}", firmware), f"Firmware boundary mismatch: {constant}"
    assert "static float soilMoisturePercentage(int adc)" in firmware
    assert "static SoilCondition classifySoil(int raw, bool valid)" in firmware
    assert "DRY_REFERENCE_ADC - NORMAL_REFERENCE_ADC" in firmware
    assert 'payload["soil_raw"]' in firmware and 'payload["soil_state"]' in firmware
    assert "Soil Moisture: %.2f%%" in firmware
    legacy_firmware = (project_root / "firmware" / "AgriNurseryESP32_Single" / "AgriNurseryESP32_Single.ino").read_text(encoding="utf-8")
    for sketch in (firmware, legacy_firmware):
        for constant, value in (
            ("DRY_REFERENCE_ADC", 4095), ("NORMAL_REFERENCE_ADC", 1820),
            ("WET_REFERENCE_ADC", 1286),
            ("DRY_MAX_MOISTURE_PERCENT", 20.0),
            ("NORMAL_MAX_MOISTURE_PERCENT", 90.0),
        ):
            assert re.search(rf"{constant}\s*=\s*{value}", sketch), f"Firmware boundary mismatch: {constant}"
        assert "static SoilCondition classifySoil(int raw, bool valid)" in sketch
        assert "BACKEND_DISCONNECTED" in sketch and "BACKEND_REACHABLE" in sketch
        assert "BACKEND_ONLINE" in sketch and "BACKEND_ERROR" in sketch
        assert 'status == 422' in sketch
        assert 'Telemetry Accepted:' in sketch and 'Response Message:' in sketch
        assert 'preferences.putULong64("msg_seq", messageCounter)' in sketch
        assert 'preferences.getULong64("msg_seq", 0)' in sketch
        assert 'pendingMessageId = makeMessageId()' in sketch
    hooks = (project_root / "frontend" / "src" / "hooks.ts").read_text(encoding="utf-8")
    views = (project_root / "frontend" / "src" / "views.tsx").read_text(encoding="utf-8")
    assert "window.setInterval(load, interval)" in hooks
    assert "api.latest(), 5000" in views
    print("PASS: firmware references, interpolation and telemetry source checks")

    with tempfile.TemporaryDirectory(prefix="agrinursery-soil-integration-") as temporary:
        database_path = Path(temporary) / "isolated-test.db"
        test_device = "SOIL_INTEGRATION_TEST_DEVICE"
        os.environ["DATABASE_PATH"] = str(database_path)
        os.environ["DEVICE_ID"] = test_device
        os.environ["SERVER_PUBLIC_URL"] = "http://127.0.0.1"
        sys.path.insert(0, str(backend_root))

        from app.db import connection, initialize_database, put_setting, utc_now
        from app.main import app

        initialize_database()
        with connection() as db:
            put_setting(db, "device_id", test_device)
            put_setting(db, "monitoring_area", "Main Nursery")
            put_setting(db, "sensor_interval_seconds", "10")
            # Simulate obsolete saved calibration metadata. Runtime endpoints
            # must continue using the fixed official scale.
            put_setting(db, "soil_raw_dry", "4095")
            put_setting(db, "soil_raw_moderate", "1349.5")
            put_setting(db, "soil_raw_wet", "1592")
            put_setting(db, "soil_calibration_status", "needs_review")
            put_setting(db, "soil_calibration_version", "0")

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base_url = f"http://127.0.0.1:{port}"
        server, thread = start_server(app, port)
        try:
            wait_until_ready(base_url, thread)
            code, latest = send(base_url, "/api/telemetry/latest")
            assert code == 200 and latest["status"] == "missing" and latest["reading"] is None, latest
            _, history = send(base_url, "/api/telemetry/history?limit=10")
            assert history["count"] == 0 and history["items"] == [], history
            _, config = send(base_url, "/api/device/config")
            assert config["soil_calibration_status"] == "verified"
            assert config["soil_calibration_version"] == 1
            for key in (
                "soil_raw_dry_min", "soil_raw_dry_max",
                "soil_raw_moderate_min", "soil_raw_moderate_max",
                "soil_raw_wet_min", "soil_raw_wet_max",
            ):
                assert config[key] is None, (key, config)
            _, calibration = send(base_url, "/api/soil-calibration")
            assert calibration["soil_calibration_state"] == "calibrated" and calibration["warnings"] == [], calibration
            assert calibration["soil_calibration_method"] == "fixed_reference_interpolation"
            assert calibration["soil_classification_thresholds"] == {
                "dry_max_moisture_percent": 20.0,
                "normal_max_moisture_percent": 90.0,
            }
            for action in ("capture", "save", "reset"):
                payload = {"condition": "dry", "operator_confirmed_in_medium": True} if action == "capture" else {}
                status, _ = send(base_url, f"/api/soil-calibration/{action}", payload)
                assert status == 409, (action, status)
            print("PASS: empty history, fixed config and obsolete saved calibration cannot trigger recapture")

            firmware_30_payload = {
                "device_id": test_device,
                "message_id": "AGRINURSERY_ESP32_01-704c214b-1",
                "temperature": 30.0,
                "humidity": 80.0,
                "soil_raw": 4095,
                "soil_state": "dry",
                "soil_sensor_status": "valid",
                "soil_calibration_status": "configured",
                "soil_calibration_state": "calibrated",
                "soil_calibration_version": 1,
                "wifi_rssi": -54,
                "device_ip": "192.168.51.114",
                "firmware_version": "3.0.0",
                "buzzer_on": False,
                "buzzer_mode": "auto",
                "buzzer_command_revision": 23,
                "observed_at": utc_now(),
            }
            status, accepted = send(base_url, "/api/telemetry", firmware_30_payload)
            assert status == 200 and accepted["accepted"] is True and accepted["duplicate"] is False, accepted
            _, latest_firmware_30 = send(base_url, "/api/telemetry/latest")
            assert latest_firmware_30["reading"]["soil_raw"] == 4095
            assert latest_firmware_30["reading"]["soil_state"] == "dry"
            assert latest_firmware_30["reading"]["soil_moisture_percent"] == 0.0
            status, repeated = send(base_url, "/api/telemetry", firmware_30_payload)
            assert status == 200 and repeated["accepted"] is True and repeated["duplicate"] is True, repeated
            with connection() as db:
                stored = db.execute(
                    "SELECT COUNT(*) FROM sensor_readings WHERE device_id=? AND message_id=?",
                    (test_device, firmware_30_payload["message_id"]),
                ).fetchone()[0]
            assert stored == 1, stored

            invalid_firmware_payload = {
                **firmware_30_payload,
                "message_id": "invalid-calibration-label",
                "soil_calibration_status": "not-a-real-status",
            }
            invalid_status, invalid_response = send(base_url, "/api/telemetry", invalid_firmware_payload)
            assert invalid_status == 422 and invalid_response == {"detail": "Device data could not be accepted."}, invalid_response
            with connection() as db:
                invalid_log = db.execute(
                    "SELECT message FROM device_logs WHERE device_id=? AND event_type='invalid_telemetry' ORDER BY log_id DESC LIMIT 1",
                    (test_device,),
                ).fetchone()[0]
            assert "soil_calibration_status (literal_error)" in invalid_log, invalid_log
            print("PASS: configured calibration label is accepted, retries are idempotent, and invalid labels are logged safely")

            official = {
                0: (100.0, "wet"), 500: (100.0, "wet"),
                1000: (100.0, "wet"), 1286: (100.0, "wet"),
                1392: (90.0749063670412, "wet"),
                1393: (89.9812734082397, "moderate"),
                1442: (85.39325842696628, "moderate"),
                1820: (50.0, "moderate"),
                1872: (48.857142857142854, "moderate"),
                3184: (20.021978021978022, "moderate"),
                3185: (20.0, "dry"), 4095: (0.0, "dry"),
            }
            base_payload = {
                "device_id": test_device, "temperature": 25.0, "humidity": 65.0,
                "soil_sensor_status": "valid", "soil_calibration_status": "needs_review",
                "soil_calibration_version": 0,
            }
            for raw, (percentage, state) in official.items():
                payload = {
                    **base_payload, "message_id": f"official-{raw}", "soil_raw": raw,
                    "soil_state": "dry",  # stale device labels cannot override raw ADC
                    "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                }
                status, accepted = send(base_url, "/api/telemetry", payload)
                assert status == 200 and accepted["accepted"], accepted
                _, latest = send(base_url, "/api/telemetry/latest")
                reading = latest["reading"]
                assert reading["soil_raw"] == raw
                assert abs(reading["soil_moisture_percent"] - percentage) < 1e-9
                assert abs(reading["soil_moisture"] - percentage) < 1e-9
                assert reading["soil_state"] == state
                assert reading["soil_reading_available"] is True
                assert reading["soil_calibration_status"] == "verified"
            print("PASS: all official ADC samples return backend-normalized percentage and canonical state")

            for raw in (-1, 4096):
                payload = {
                    **base_payload, "message_id": f"invalid-{raw}", "soil_raw": raw,
                    "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                }
                status, accepted = send(base_url, "/api/telemetry", payload)
                assert status == 200 and accepted["accepted"], accepted
                _, latest = send(base_url, "/api/telemetry/latest")
                reading = latest["reading"]
                assert reading["soil_raw"] is None and reading["soil_moisture_percent"] is None
                assert reading["soil_state"] == "unknown" and reading["soil_sensor_status"] == "invalid", reading
                assert latest["soil_moisture_status"] == "reading_unavailable", latest

            unavailable = {
                **base_payload, "message_id": "missing-soil", "soil_raw": None,
                "soil_sensor_status": "sensor_unavailable",
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            }
            status, accepted = send(base_url, "/api/telemetry", unavailable)
            assert status == 200 and accepted["accepted"], accepted
            _, latest = send(base_url, "/api/telemetry/latest")
            assert latest["reading"]["soil_moisture_percent"] is None
            assert latest["reading"]["soil_sensor_status"] == "sensor_unavailable"
            assert latest["soil_moisture_status"] == "sensor_unavailable"

            missing_marked_valid = {
                **base_payload, "message_id": "missing-soil-marked-valid", "soil_raw": None,
                "soil_sensor_status": "valid",
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            }
            status, accepted = send(base_url, "/api/telemetry", missing_marked_valid)
            assert status == 200 and accepted["accepted"], accepted
            _, latest = send(base_url, "/api/telemetry/latest")
            assert latest["reading"]["soil_moisture_percent"] is None
            assert latest["reading"]["soil_sensor_status"] == "sensor_unavailable"

            invalid_status = {
                **base_payload, "message_id": "invalid-status", "soil_raw": 1800,
                "soil_sensor_status": "invalid",
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            }
            status, accepted = send(base_url, "/api/telemetry", invalid_status)
            assert status == 200 and accepted["accepted"], accepted
            _, latest = send(base_url, "/api/telemetry/latest")
            assert latest["reading"]["soil_moisture_percent"] is None
            assert latest["reading"]["soil_state"] == "unknown"
            print("PASS: out-of-range ADC, missing samples and invalid sensor status remain unavailable")

            # A historical row carries an intentionally stale derived value
            # and reversed label; the history API must re-derive from its ADC.
            yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
            with connection() as db:
                db.execute(
                    "INSERT INTO sensor_readings(device_id,message_id,temperature,humidity,soil_raw,soil_moisture,observed_at,received_at,monitoring_area,soil_calibration_status,soil_sensor_status,soil_state,observed_at_source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (test_device, "legacy-history", 25.0, 65.0, 1872, 99.0, yesterday, yesterday, "Main Nursery", "needs_review", "valid", "wet", "device"),
                )
            _, historical = send(base_url, "/api/telemetry/history?limit=100")
            historical_row = next(item for item in historical["items"] if item["observed_at"] == yesterday)
            assert abs(historical_row["soil_moisture_percent"] - 48.857142857142854) < 1e-9
            assert historical_row["soil_state"] == "moderate"
            assert "soil_raw" not in historical_row
            print("PASS: historical API derives the fixed percentage/category without changing original ADC")

            final_payload = {
                **base_payload, "message_id": "restart-persisted", "soil_raw": 1872,
                "soil_state": "dry",
                "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            }
            status, accepted = send(base_url, "/api/telemetry", final_payload)
            assert status == 200 and accepted["accepted"], accepted

            server.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive(), "Temporary API did not stop for the restart check."
            server, thread = start_server(app, port)
            wait_until_ready(base_url, thread)
            _, restarted = send(base_url, "/api/telemetry/latest")
            assert restarted["is_live"] is True
            assert restarted["reading"]["soil_raw"] == 1872
            assert abs(restarted["reading"]["soil_moisture_percent"] - 48.857142857142854) < 1e-9
            assert restarted["reading"]["soil_state"] == "moderate"
            print("PASS: backend restart preserves telemetry and returns the same normalized result")

            old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec="seconds").replace("+00:00", "Z")
            with connection() as db:
                db.execute("UPDATE sensor_readings SET received_at=?,observed_at=? WHERE device_id=?", (old, old, test_device))
            _, offline = send(base_url, "/api/device/status")
            _, stale = send(base_url, "/api/telemetry/latest")
            assert offline["online"] is False
            assert stale["is_live"] is False and stale["status"] == "stale"
            assert abs(stale["reading"]["soil_moisture_percent"] - 48.857142857142854) < 1e-9
            print("PASS: offline readings are marked stale and are not presented as live")
        finally:
            server.should_exit = True
            thread.join(timeout=5)

    print("PASS: all loopback checks used a disposable database; production nursery data was untouched")


if __name__ == "__main__":
    main()
