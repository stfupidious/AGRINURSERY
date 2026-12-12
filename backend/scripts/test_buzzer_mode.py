"""Isolated API and persistence checks for per-device buzzer modes.

Run from backend with: python scripts/test_buzzer_mode.py
The test uses a temporary SQLite database, never the nursery database.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sqlite3
import sys
from contextlib import closing
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND.parent
sys.path.insert(0, str(BACKEND))


class Response:
    def __init__(self, status_code: int, body: bytes):
        self.status_code = status_code
        self.text = body.decode("utf-8")

    def json(self):
        return json.loads(self.text)


class ASGITestClient:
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
        status = next(m["status"] for m in messages if m["type"] == "http.response.start")
        response_body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        return Response(status, response_body)

    def get(self, target: str):
        return self.request("GET", target)

    def put(self, target: str, payload=None):
        return self.request("PUT", target, payload)

    def post(self, target: str, payload=None):
        return self.request("POST", target, payload)


with TemporaryDirectory(prefix="agrinursery-buzzer-test-") as temporary:
    database = Path(temporary) / "buzzer-test.db"
    os.environ["DATABASE_PATH"] = str(database)

    from app.db import initialize_database, utc_now
    from app.main import app

    initialize_database()
    client = ASGITestClient(app)
    firmware = (PROJECT / "firmware" / "AgriNurseryESP32" / "AgriNurseryESP32.ino").read_text(encoding="utf-8")
    controller = (PROJECT / "firmware" / "AgriNurseryESP32" / "BuzzerController.h").read_text(encoding="utf-8")
    example_config_path = PROJECT / "firmware" / "AgriNurseryESP32" / "secrets.example.h"
    assert "CONFIG_CHECK_INTERVAL_MS = 2000" in firmware
    assert 'preferences.getString("buz_mode", "auto")' in firmware
    assert 'preferences.putString("buz_mode"' in firmware
    assert '#include "BuzzerController.h"' in firmware
    assert 'buildApiUrl("telemetry")' in firmware
    assert 'buildApiUrl("device/config")' in firmware
    if example_config_path.exists():
        example_config = example_config_path.read_text(encoding="utf-8")
        assert "HTTPClient" not in example_config and "void setup()" not in example_config
        assert "WIFI_SSID" in example_config and "SERVER_URL" in example_config
    assert "delay(" not in firmware + controller
    assert "BuzzerMode mode_ = BUZZER_AUTO" in controller
    assert controller.index("if (mode_ == BUZZER_FORCE_OFF)") < controller.index("if (condition == SOIL_DRY)")
    assert "BEEP_ON_MS = 180" in controller
    assert "BEEP_OFF_MS = 180" in controller
    assert "GROUP_PAUSE_MS = 700" in controller
    assert "BEEPS_PER_GROUP = 3" in controller
    assert "GROUP_PAUSE" in controller
    assert "WET_DONE" not in controller
    assert "moderate_release_armed_" not in controller
    assert "condition == SOIL_DRY" in controller and "write_(true)" in controller
    assert "condition == SOIL_MODERATE" in controller and "write_(false)" in controller
    assert "condition == SOIL_UNKNOWN" in controller and "write_(false)" in controller
    assert "buzzer_command_revision" in firmware
    assert 'preferences.getString("buz_mode", "auto")' in firmware
    assert 'savedMode == "force_off" ? BUZZER_FORCE_OFF : BUZZER_AUTO' in firmware

    settings = client.get("/api/settings").json()
    device_id = os.getenv("DEVICE_ID", "AGRINURSERY_ESP32_01")
    assert not {"device_id", "server_url", "server_host", "server_port", "sensor_interval_seconds"} & settings.keys()

    # Fresh installation and legacy buzzer_enabled=false both start AUTO.
    initial = client.get("/api/device/buzzer-mode").json()
    assert initial["buzzer_mode"] == "auto"
    assert not {"device_id", "buzzer_command_revision"} & initial.keys()
    config = client.get("/api/device/config").json()
    assert config["buzzer_mode"] == "auto" and config["buzzer_command_revision"] == 1
    assert client.get("/api/settings").json()["buzzer_enabled"] is False

    # Simulate the earlier v11 legacy-false migration output. v12 safely fixes
    # only that seeded row while preserving the legacy compatibility setting.
    with closing(sqlite3.connect(database)) as db:
        marker = db.execute("SELECT applied_at FROM schema_migrations WHERE version=11").fetchone()[0]
        db.execute("UPDATE system_settings SET setting_value='force_off',updated_at=? WHERE setting_name=?", (marker, f"device_buzzer_mode:{device_id}"))
        db.execute("DELETE FROM system_settings WHERE setting_name LIKE 'device_buzzer_revision:%'")
        db.execute("DELETE FROM schema_migrations WHERE version=12")
        db.commit()
    initialize_database()
    assert client.get("/api/device/buzzer-mode").json()["buzzer_mode"] == "auto"
    with closing(sqlite3.connect(database)) as db:
        db.execute("UPDATE system_settings SET setting_value='force_off',updated_at='2099-01-01T00:00:00Z' WHERE setting_name=?", (f"device_buzzer_mode:{device_id}",))
        db.execute("UPDATE system_settings SET setting_value='9' WHERE setting_name=?", (f"device_buzzer_revision:{device_id}",))
        db.execute("DELETE FROM schema_migrations WHERE version=12")
        db.commit()
    initialize_database()
    assert client.get("/api/device/buzzer-mode").json()["buzzer_mode"] == "force_off"
    assert client.get("/api/device/config").json()["buzzer_command_revision"] == 9

    forced = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "force_off"})
    assert forced.status_code == 200, forced.text
    assert forced.json()["saved"] is True
    assert not {"device_id", "buzzer_command_revision"} & forced.json().keys()
    force_revision = client.get("/api/device/config").json()["buzzer_command_revision"]
    assert client.get("/api/device/config").json()["buzzer_mode"] == "force_off"
    assert client.get("/api/settings").json()["buzzer_enabled"] is False
    assert not any(key.startswith("device_buzzer_mode:") for key in client.get("/api/settings").json())

    # Database initialization simulates an API restart; the chosen mode remains.
    initialize_database()
    assert client.get("/api/device/buzzer-mode").json()["buzzer_mode"] == "force_off"
    automatic = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "AUTO"})
    assert automatic.status_code == 200, automatic.text
    assert automatic.json()["buzzer_mode"] == "auto"
    initialize_database()
    assert client.get("/api/device/config").json()["buzzer_command_revision"] > force_revision
    assert client.get("/api/device/config").json()["buzzer_mode"] == "auto"

    wrong_device = client.put("/api/device/buzzer-mode", {"device_id": "UNASSIGNED_ESP32", "buzzer_mode": "force_off"})
    assert wrong_device.status_code == 409
    invalid_mode = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "muted"})
    assert invalid_mode.status_code == 422

    # Device association is backend configuration and cannot be changed by a
    # regular settings request.
    assert client.put("/api/settings", {"values": {"device_id": "UNASSIGNED_ESP32"}}).status_code == 422
    assert client.get("/api/device/buzzer-mode").json()["buzzer_mode"] == "auto"

    # Return to the configured main device and verify force-off persistence,
    # state persistence, browser privacy, and transition-notification dedupe.
    forced = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "force_off"}).json()
    revision = client.get("/api/device/config").json()["buzzer_command_revision"]
    common = {
        "device_id": device_id, "temperature": 24.0, "humidity": 70.0,
        "soil_sensor_status": "valid", "soil_calibration_status": "not_configured",
        "soil_calibration_version": 0, "wifi_rssi": -55,
        "device_ip": "127.0.0.1", "firmware_version": "3.3.0",
        "buzzer_on": False, "buzzer_mode": "force_off",
        "buzzer_command_revision": revision,
    }
    dry = {**common, "message_id": "mute-test-dry", "soil_raw": 3185, "soil_state": "DRY", "observed_at": utc_now()}
    dry_response = client.post("/api/telemetry", dry)
    assert dry_response.status_code == 200, dry_response.text
    assert dry_response.json()["buzzer_mode"] == "force_off"
    assert client.get("/api/telemetry/latest").json()["reading"]["soil_state"] == "dry"
    assert "soil_raw" not in dry_response.json()
    assert "reading_id" not in dry_response.json() and "device_id" not in dry_response.json()
    repeated_dry = client.post("/api/telemetry", {**dry, "message_id": "mute-test-dry-repeat", "observed_at": utc_now()})
    assert repeated_dry.status_code == 200
    moderate = {**common, "message_id": "mute-test-moderate", "soil_raw": 2300, "soil_state": "MODERATELY MOIST", "observed_at": utc_now()}
    moderate_response = client.post("/api/telemetry", moderate)
    assert moderate_response.status_code == 200, moderate_response.text
    assert client.get("/api/telemetry/latest").json()["reading"]["soil_state"] == "moderate"
    assert moderate_response.json()["buzzer_mode"] == "force_off"
    assert moderate_response.json()["buzzer_command_revision"] == revision
    restored = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "auto"})
    assert restored.status_code == 200 and restored.json()["buzzer_mode"] == "auto"
    restored_revision = client.get("/api/device/config").json()["buzzer_command_revision"]
    assert restored_revision > revision
    repeat_moderate = client.post("/api/telemetry", {**moderate, "message_id": "mute-test-moderate-repeat", "buzzer_mode": "auto", "buzzer_command_revision": restored_revision, "observed_at": utc_now()})
    assert repeat_moderate.status_code == 200
    with closing(sqlite3.connect(database)) as db:
        notifications = db.execute("SELECT COUNT(*) FROM alerts WHERE alert_type='soil_state_changed'").fetchone()[0]
        stored = db.execute("SELECT soil_raw,soil_state,buzzer_on FROM sensor_readings WHERE message_id='mute-test-moderate'").fetchone()
        assert notifications == 2, notifications
        assert tuple(stored) == (2300, "moderate", 0)

    # A mute selected while soil is already moderate stays saved through
    # repeated moderate polls; it clears after an actual transition back in.
    held_mute = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "force_off"}).json()
    held_revision = client.get("/api/device/config").json()["buzzer_command_revision"]
    held_moderate = client.post("/api/telemetry", {
        **common, "message_id": "mute-test-hold-moderate",
        "soil_raw": 2300, "soil_state": "MODERATELY MOIST",
        "buzzer_mode": "force_off", "buzzer_command_revision": held_revision,
        "observed_at": utc_now(),
    })
    assert held_moderate.status_code == 200 and held_moderate.json()["buzzer_mode"] == "force_off"
    dry_again = client.post("/api/telemetry", {
        **common, "message_id": "mute-test-dry-again", "soil_raw": 3185,
        "soil_state": "DRY", "buzzer_mode": "force_off",
        "buzzer_command_revision": held_revision,
        "observed_at": utc_now(),
    })
    assert dry_again.status_code == 200 and dry_again.json()["buzzer_mode"] == "force_off"
    moderate_again = client.post("/api/telemetry", {
        **common, "message_id": "mute-test-moderate-again", "soil_raw": 2300,
        "soil_state": "MODERATELY MOIST", "buzzer_mode": "force_off",
        "buzzer_command_revision": held_revision,
        "observed_at": utc_now(),
    })
    assert moderate_again.status_code == 200 and moderate_again.json()["buzzer_mode"] == "force_off"
    explicit_restore = client.put("/api/device/buzzer-mode", {"device_id": device_id, "buzzer_mode": "auto"})
    assert explicit_restore.status_code == 200 and explicit_restore.json()["buzzer_mode"] == "auto"
    with closing(sqlite3.connect(database)) as db:
        notifications = db.execute("SELECT COUNT(*) FROM alerts WHERE alert_type='soil_state_changed'").fetchone()[0]
        assert notifications == 4, notifications
    assert client.get("/api/telemetry/latest").json()["reading"]["buzzer_on"] is False
    assert client.get("/api/telemetry/latest").json()["reading"]["soil_raw"] == 2300

    # Backend calculation is authoritative for telemetry, dashboard and history.
    def post_soil(message_id: str, raw: int, device_state: str = "unknown"):
        return client.post("/api/telemetry", {
            **common,
            "message_id": message_id,
            "soil_raw": raw,
            "soil_state": device_state,
            "observed_at": utc_now(),
        })

    reference = post_soil("calibration-reference-1442", 1442, "MODERATELY MOIST")
    assert reference.status_code == 200, reference.text
    latest = client.get("/api/telemetry/latest").json()["reading"]
    assert abs(latest["soil_moisture_percent"] - 85.39325842696628) < 1e-6
    assert latest["soil_state"] == "moderate"
    history = client.get("/api/telemetry/history?limit=500").json()["items"]
    historical_reference = next(item for item in history if item["soil_moisture_percent"] is not None and abs(item["soil_moisture_percent"] - 85.39325842696628) < 1e-6)
    assert historical_reference["soil_state"] == "moderate"
    assert "soil_raw" not in historical_reference

    assert post_soil("alert-dry-boundary", 3185, "DRY").status_code == 200
    assert post_soil("alert-dry-repeat", 3185, "DRY").status_code == 200
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(*) FROM alerts WHERE dedupe_key='soil_moisture_low' AND status IN ('open','acknowledged')").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM alerts WHERE dedupe_key='soil_prediction_dry' AND status IN ('open','acknowledged')").fetchone()[0] == 0
    assert post_soil("alert-moderate-boundary", 3184, "MODERATELY MOIST").status_code == 200
    assert post_soil("calibration-reference-1393", 1393, "MODERATELY MOIST").status_code == 200
    assert client.get("/api/telemetry/latest").json()["reading"]["soil_state"] == "moderate"
    assert post_soil("alert-wet-boundary", 1392, "WET").status_code == 200
    assert post_soil("alert-wet-repeat", 1286, "WET").status_code == 200
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT COUNT(*) FROM alerts WHERE dedupe_key='soil_moisture_high' AND status IN ('open','acknowledged')").fetchone()[0] == 1
        wet_alert = db.execute("SELECT status,message FROM alerts WHERE dedupe_key='soil_moisture_high'").fetchone()
        assert wet_alert[0] == "open" and "WET" in wet_alert[1]
    invalid = post_soil("invalid-soil-reading", 5000, "DRY")
    assert invalid.status_code == 200, invalid.text
    latest_invalid = client.get("/api/telemetry/latest").json()["reading"]
    assert latest_invalid["soil_moisture_percent"] is None
    assert latest_invalid["soil_state"] == "unknown"
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT status FROM alerts WHERE dedupe_key='soil_moisture_high'").fetchone()[0] == "resolved"
        assert db.execute("SELECT status FROM alerts WHERE dedupe_key='invalid_sensor'").fetchone()[0] == "open"

print("PASS: AUTO defaults, FORCE_OFF persistence, explicit AUTO restoration, revision sync, protected device association, and telemetry state reporting")
print("PASS: transition notifications are deduplicated; raw ADC appears only on live telemetry")
print("PASS: firmware source has local AUTO default, force-off priority, repeating three-beep groups, retries, and config/telemetry API paths")
