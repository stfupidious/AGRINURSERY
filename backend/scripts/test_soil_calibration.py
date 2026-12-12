"""Checks the fixed soil references, piecewise interpolation, and boundaries.

Run from the backend folder with: .venv/Scripts/python.exe scripts/test_soil_calibration.py
"""
from __future__ import annotations

from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.schemas import TelemetryIn
from app.services.sensors import calculate_soil_moisture_percentage, classify_soil_adc


def close(actual: float | None, expected: float, tolerance: float = 0.01) -> None:
    assert actual is not None and abs(actual - expected) <= tolerance, (actual, expected)


close(calculate_soil_moisture_percentage(4095), 0.0)
close(calculate_soil_moisture_percentage(1820), 50.0)
close(calculate_soil_moisture_percentage(1286), 100.0)
close(calculate_soil_moisture_percentage(1442), 85.39325842696628)
close(calculate_soil_moisture_percentage(1393), 89.9812734082397)
close(calculate_soil_moisture_percentage(1392), 90.0749063670412)
close(calculate_soil_moisture_percentage(3185), 20.0)
assert calculate_soil_moisture_percentage(0) == 100.0

assert classify_soil_adc(3185) == "dry"
assert classify_soil_adc(3184) == "moderate"
assert classify_soil_adc(1820) == "moderate"
assert classify_soil_adc(1442) == "moderate"
assert classify_soil_adc(1393) == "moderate"
assert classify_soil_adc(1392) == "wet"
assert classify_soil_adc(1286) == "wet"
for invalid in (None, -1, 4096, True, 1.5):
    assert calculate_soil_moisture_percentage(invalid) is None, invalid
    assert classify_soil_adc(invalid) == "unknown", invalid
assert classify_soil_adc(1442, "sensor_unavailable") == "unknown"

invalid_payload = TelemetryIn(
    device_id="AGRINURSERY_ESP32_01",
    message_id="invalid-soil-test",
    temperature=24.0,
    humidity=65.0,
    soil_raw=4096,
)
assert invalid_payload.soil_raw is None
assert invalid_payload.soil_sensor_status == "invalid"
assert invalid_payload.soil_state == "unknown"

print("PASS: reference percentages, 1442 ADC, dry/moderate/wet boundaries, and invalid telemetry handling")
