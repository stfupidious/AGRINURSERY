"""Shared sensor calibration and timestamp rules for ingestion and prediction."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math

from ..config import settings

MAX_FUTURE_CLOCK_SKEW_SECONDS = 60
CALIBRATION_CAPTURE_WINDOW_SECONDS = 10 * 60
CALIBRATION_CAPTURE_COUNT = 5
MIN_DRY_WET_GAP_RAW = 100
MIN_CONDITION_GAP_RAW = 20
MAX_UNSATURATED_RAW = 4089
DRY_REFERENCE_ADC = 4095
NORMAL_REFERENCE_ADC = 1820
WET_REFERENCE_ADC = 1286
DRY_MAX_MOISTURE_PERCENT = 20.0
NORMAL_MAX_MOISTURE_PERCENT = 90.0
OFFICIAL_SOIL_CALIBRATION_VERSION = 1


def classify_soil_adc(raw: int | None, sensor_status: str | None = "valid") -> str:
    """Classify raw ADC through the fixed piecewise moisture calibration."""
    if sensor_status not in (None, "valid"):
        return "unknown"
    percent = calculate_soil_moisture_percentage(raw)
    if percent is None:
        return "unknown"
    if percent <= DRY_MAX_MOISTURE_PERCENT:
        return "dry"
    if percent <= NORMAL_MAX_MOISTURE_PERCENT:
        return "moderate"
    return "wet"


def calculate_soil_moisture_percentage(adc: int | None) -> float | None:
    """Interpolate a valid ADC reading between fixed references.

    Percentages are relative to the supplied calibration references, not
    laboratory-measured volumetric water content. Keep the unrounded value for
    classification; display clients handle rounding.
    """
    if isinstance(adc, bool) or not isinstance(adc, int) or not 0 <= adc <= 4095:
        return None
    if adc >= NORMAL_REFERENCE_ADC:
        return ((DRY_REFERENCE_ADC - adc) / (DRY_REFERENCE_ADC - NORMAL_REFERENCE_ADC)) * 50.0
    if adc >= WET_REFERENCE_ADC:
        return 50.0 + ((NORMAL_REFERENCE_ADC - adc) / (NORMAL_REFERENCE_ADC - WET_REFERENCE_ADC)) * 50.0
    return 100.0


@dataclass(frozen=True)
class SoilCalibration:
    dry: float
    moderate: float
    wet: float
    version: int
    dry_range: tuple[int, int]
    moderate_range: tuple[int, int]
    wet_range: tuple[int, int]


@dataclass(frozen=True)
class TwoPointSoilCalibration:
    """Saved wet/dry endpoints used for percentage calculation only."""
    dry: float
    wet: float
    version: int


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def timestamp_age_seconds(value: str | None, now: datetime | None = None) -> float | None:
    parsed = parse_timestamp(value)
    if parsed is None:
        return None
    now = now or datetime.now(timezone.utc)
    age = (now.astimezone(timezone.utc) - parsed).total_seconds()
    if age < -MAX_FUTURE_CLOCK_SKEW_SECONDS:
        return None
    return max(0.0, age)


def freshness_timeout_seconds(cfg: dict[str, str]) -> int:
    try:
        interval = int(float(cfg.get("sensor_interval_seconds", 30)))
    except (TypeError, ValueError):
        interval = 30
    return max(settings.device_online_timeout_seconds, max(10, interval) * 3)


def reading_is_recent(reading: dict, cfg: dict[str, str], now: datetime | None = None) -> bool:
    timeout = freshness_timeout_seconds(cfg)
    received_age = timestamp_age_seconds(reading.get("received_at"), now)
    observed_age = timestamp_age_seconds(reading.get("observed_at"), now)
    return bool(
        received_age is not None
        and observed_age is not None
        and reading.get("observed_at_source") == "device"
        and received_age <= timeout
        and observed_age <= timeout
    )


def telemetry_is_current(reading: dict, cfg: dict[str, str], now: datetime | None = None) -> bool:
    """Use accepted receipt time when the ESP32 clock is unavailable.

    Calibration capture still uses reading_is_recent(), which requires device
    timestamps. For live display and connectivity, a recent server receipt is
    trustworthy evidence that the ESP32 just sent this sensor snapshot.
    """
    timeout = freshness_timeout_seconds(cfg)
    received_age = timestamp_age_seconds(reading.get("received_at"), now)
    if received_age is None or received_age > timeout:
        return False
    if reading.get("observed_at_source") == "server_receive":
        return True
    observed_age = timestamp_age_seconds(reading.get("observed_at"), now)
    return bool(reading.get("observed_at_source") == "device" and observed_age is not None and observed_age <= timeout)


def _finite_number(cfg: dict[str, str], key: str) -> float | None:
    try:
        value = float(cfg[key])
    except (KeyError, TypeError, ValueError):
        return None
    return value if math.isfinite(value) and 0 <= value <= 4095 else None


def _adc_range(cfg: dict[str, str], key: str) -> tuple[int, int] | None:
    low, high = _finite_number(cfg, f"soil_raw_{key}_min"), _finite_number(cfg, f"soil_raw_{key}_max")
    if low is None or high is None or low != int(low) or high != int(high) or low > high:
        return None
    return int(low), int(high)


def active_calibration(cfg: dict[str, str], device_id: str) -> TwoPointSoilCalibration | None:
    """Compatibility adapter for callers of the retired saved-endpoint API.

    The official scale is fixed and independent of device or database settings.
    """
    return TwoPointSoilCalibration(dry=0.0, wet=4095.0, version=OFFICIAL_SOIL_CALIBRATION_VERSION)


def soil_calibration_state(cfg: dict[str, str], device_id: str) -> str:
    """Return compatibility readiness for the already-established official scale."""
    return "calibrated"


def soil_calibration_reason(cfg: dict[str, str], device_id: str) -> str | None:
    """Obsolete database calibration metadata cannot disable the official scale."""
    return None


def classification_calibration(cfg: dict[str, str], device_id: str) -> SoilCalibration | None:
    """Saved qualitative sample ranges do not override the official ADC bands."""
    return None


def classify_soil_raw(raw: int | None, _calibration: SoilCalibration | None = None) -> str:
    """Backward-compatible threshold classifier; calibration is irrelevant here."""
    return classify_soil_adc(raw)


def calibrated_soil_percent(raw: int | None, calibration: TwoPointSoilCalibration | None) -> float | None:
    """Backward-compatible name for the official normalized ADC percentage."""
    return calculate_soil_moisture_percentage(raw)


def moisture_percent_supported(calibration: TwoPointSoilCalibration | None) -> bool:
    """Compatibility check for the official increasing 0-to-4095 ADC scale."""
    return bool(
        calibration is not None
        and math.isfinite(calibration.dry)
        and math.isfinite(calibration.wet)
        and 0 <= calibration.dry <= 4095
        and 0 <= calibration.wet <= 4095
        and calibration.wet > calibration.dry
    )


def soil_calibration_method(cfg: dict[str, str], device_id: str) -> str | None:
    return "fixed_reference_interpolation"


def soil_calibration_note(cfg: dict[str, str], device_id: str) -> str | None:
    """Describe the fixed reference interpolation; saved records are audit-only."""
    return (
        "Fixed soil references: 4095 ADC = 0%, 1820 ADC = 50%, and 1286 ADC = 100%. "
        "Classification uses DRY at or below 20%, MODERATELY MOIST above 20% through 90%, "
        "and WET above 90%. Percentages are relative to these references, not laboratory-measured "
        "volumetric water content. Saved calibration records are retained for audit only."
    )
