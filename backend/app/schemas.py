from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TelemetryIn(InputModel):
    device_id: str = Field(min_length=1, max_length=80)
    message_id: str = Field(min_length=1, max_length=120)
    temperature: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)
    humidity: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    soil_raw: int | None = Field(default=None, ge=0, le=4095)
    soil_moisture: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    soil_state: Literal["dry", "normal", "moderate", "moderately_moist", "wet", "ambiguous", "unknown"] | None = None
    soil_sensor_status: Literal["valid", "sensor_unavailable", "invalid"] | None = None
    soil_calibration_status: Literal["verified", "not_configured", "needs_review", "capturing"] | None = None
    soil_calibration_state: Literal["calibrated", "calibration_required"] | None = None
    soil_calibration_version: int | None = Field(default=None, ge=0, le=2147483647)
    observed_at: datetime | None = None
    wifi_rssi: int | None = Field(default=None, ge=-127, le=0)
    device_ip: str | None = Field(default=None, max_length=64)
    firmware_version: str | None = Field(default=None, max_length=40)
    buzzer_on: bool | None = None
    buzzer_mode: Literal["auto", "force_off"] | None = None
    buzzer_command_revision: int | None = Field(default=None, ge=0, le=2147483647)

    @model_validator(mode="before")
    @classmethod
    def mark_out_of_range_soil_sample(cls, values):
        # Keep otherwise valid temperature/humidity telemetry when the ADC
        # sample is invalid. The raw value is never used as a moisture result.
        if not isinstance(values, dict):
            return values
        raw = values.get("soil_raw")
        invalid_numeric = (
            isinstance(raw, (int, float))
            and not isinstance(raw, bool)
            and (raw < 0 or raw > 4095)
        )
        if isinstance(raw, bool) or invalid_numeric:
            values = dict(values)
            values["soil_raw"] = None
            values["soil_sensor_status"] = "invalid"
            values["soil_state"] = "unknown"
        return values

    @field_validator("soil_state", mode="before")
    @classmethod
    def normalize_soil_state(cls, value):
        if not isinstance(value, str):
            return value
        normalized = value.strip().lower().replace(" ", "_").replace("-", "_")
        if normalized in {"moderate", "moderately_moist", "normal"}:
            return "moderate"
        return normalized

    @field_validator("soil_calibration_status", mode="before")
    @classmethod
    def normalize_calibration_status(cls, value):
        if isinstance(value, str):
            normalized = value.strip().lower().replace(" ", "_")
            # Firmware 3.0 reported the older label "configured". The
            # backend now owns the official scale, whose equivalent status is
            # "verified"; preserve compatibility without weakening the enum.
            if normalized == "configured":
                return "verified"
            return normalized
        return value

    @field_validator("soil_calibration_state", mode="before")
    @classmethod
    def normalize_calibration_state(cls, value):
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_")
        return value

    @field_validator("soil_sensor_status", mode="before")
    @classmethod
    def normalize_sensor_status(cls, value):
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_")
        return value

    @field_validator("buzzer_mode", mode="before")
    @classmethod
    def normalize_telemetry_buzzer_mode(cls, value):
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_").replace("-", "_")
        return value

    @model_validator(mode="after")
    def has_a_measurement(self):
        if all(value is None for value in (self.temperature, self.humidity, self.soil_raw, self.soil_moisture)):
            raise ValueError("At least one sensor measurement is required")
        return self


class TemperatureRequirementsIn(InputModel):
    minimum_celsius: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)
    maximum_celsius: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)
    preferred_minimum_celsius: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)
    preferred_maximum_celsius: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_ranges(self):
        if (self.minimum_celsius is None) != (self.maximum_celsius is None):
            raise ValueError("Configure both minimum_celsius and maximum_celsius, or neither.")
        if self.minimum_celsius is not None and self.minimum_celsius >= self.maximum_celsius:
            raise ValueError("minimum_celsius must be lower than maximum_celsius.")
        if (self.preferred_minimum_celsius is None) != (self.preferred_maximum_celsius is None):
            raise ValueError("Configure both preferred temperature bounds, or neither.")
        if self.preferred_minimum_celsius is not None:
            if self.preferred_minimum_celsius >= self.preferred_maximum_celsius:
                raise ValueError("Preferred minimum temperature must be lower than its maximum.")
            if self.minimum_celsius is not None and (
                self.preferred_minimum_celsius < self.minimum_celsius
                or self.preferred_maximum_celsius > self.maximum_celsius
            ):
                raise ValueError("Preferred temperature range must be inside the minimum and maximum range.")
        if all(value is None for value in self.model_dump().values()):
            raise ValueError("Configure at least one temperature requirement.")
        return self


class HumidityRequirementsIn(InputModel):
    minimum_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    maximum_percent: float = Field(ge=0, le=100, allow_inf_nan=False)
    required: bool = False

    @model_validator(mode="after")
    def validate_range(self):
        if self.minimum_percent >= self.maximum_percent:
            raise ValueError("minimum_percent must be lower than maximum_percent.")
        return self


class SoilMoistureRequirementsIn(InputModel):
    preferred_condition: Literal["WET", "MODERATE", "MODERATELY MOIST", "DRY", "ANY"]


class PlantGerminationRequirementsIn(InputModel):
    temperature: TemperatureRequirementsIn | None = None
    humidity: HumidityRequirementsIn | None = None
    soil_moisture: SoilMoistureRequirementsIn | None = None
    germination_days_min: int | None = Field(default=None, ge=1, le=365)
    germination_days_max: int | None = Field(default=None, ge=1, le=365)
    additional_requirements: list[str] = Field(default_factory=list, max_length=30)
    source_note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def validate_germination_days(self):
        if (self.germination_days_min is None) != (self.germination_days_max is None):
            raise ValueError("Configure both germination_days_min and germination_days_max, or neither.")
        if self.germination_days_min is not None and self.germination_days_min >= self.germination_days_max:
            raise ValueError("germination_days_min must be lower than germination_days_max.")
        return self


class GerminationEstimateIn(InputModel):
    variety: str = Field(min_length=1, max_length=120)
    batch_id: int | None = Field(default=None, gt=0)


class CropIn(InputModel):
    crop_name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    supported_varieties: list[str] = Field(default_factory=list, max_length=50)
    germination_requirements: PlantGerminationRequirementsIn | None = None

    @field_validator("supported_varieties")
    @classmethod
    def clean_supported_varieties(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for value in values:
            variety = value.strip()
            if not variety:
                continue
            if len(variety) > 120:
                raise ValueError("Each variety must be 120 characters or fewer.")
            if variety.casefold() not in seen:
                cleaned.append(variety)
                seen.add(variety.casefold())
        return cleaned


class CropUpdateIn(InputModel):
    crop_name: str = Field(min_length=1, max_length=80)
    supported_varieties: list[str] = Field(default_factory=list, max_length=50)
    germination_requirements: PlantGerminationRequirementsIn | None = None

    @field_validator("supported_varieties")
    @classmethod
    def clean_supported_varieties(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for value in values:
            variety = value.strip()
            if not variety:
                continue
            if len(variety) > 120:
                raise ValueError("Each variety must be 120 characters or fewer.")
            if variety.casefold() not in seen:
                cleaned.append(variety)
                seen.add(variety.casefold())
        return cleaned


class BatchIn(InputModel):
    seed_id: str = Field(min_length=1, max_length=80)
    crop_id: int = Field(gt=0)
    seed_variety: str = Field(min_length=1, max_length=120)
    planting_date: str = Field(min_length=10, max_length=10)
    monitoring_area: str = Field(min_length=1, max_length=120)
    tray_identifier: str = Field(min_length=1, max_length=80)
    seeds_planted: int | None = Field(default=None, ge=1, le=1000000)
    seeds_germinated: int | None = Field(default=None, ge=0, le=1000000)
    status: Literal["active", "completed", "archived"] = "active"
    notes: str = Field(default="", max_length=2000)
    data_source: str = Field(default="OPERATOR_REGISTERED", min_length=1, max_length=120)

    @field_validator("planting_date")
    @classmethod
    def valid_date(cls, value: str) -> str:
        datetime.strptime(value, "%Y-%m-%d")
        return value


class BatchUpdateIn(InputModel):
    seed_variety: str | None = Field(default=None, min_length=1, max_length=120)
    planting_date: str | None = Field(default=None, min_length=10, max_length=10)
    monitoring_area: str | None = Field(default=None, min_length=1, max_length=120)
    tray_identifier: str | None = Field(default=None, min_length=1, max_length=80)
    seeds_planted: int | None = Field(default=None, ge=1, le=1000000)
    seeds_germinated: int | None = Field(default=None, ge=0, le=1000000)
    status: Literal["active", "completed", "archived"] | None = None
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("planting_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value is not None:
            datetime.strptime(value, "%Y-%m-%d")
        return value

    @model_validator(mode="after")
    def reject_null_updates(self):
        if any(value is None for value in self.model_dump(exclude_unset=True).values()):
            raise ValueError("Batch fields cannot be cleared with null; provide a valid value.")
        return self


class GrowthIn(InputModel):
    observation_date: str = Field(min_length=10, max_length=10)
    measured_height: float | None = Field(default=None, ge=0, le=1000)
    # Kept for compatibility with the existing form; route handling requires
    # supervisor authorization before it can create or correct an outcome.
    actual_germination_date: str | None = Field(default=None, min_length=10, max_length=10)
    notes: str = Field(default="", max_length=2000)
    temperature: float | None = Field(default=None, ge=-40, le=80, allow_inf_nan=False)
    air_humidity: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    soil_moisture: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    soil_raw: int | None = Field(default=None, ge=0, le=4095)
    soil_state: Literal["wet", "moderately_moist", "dry", "unknown"] | None = None
    measurement_scope: Literal["batch_specific", "shared_nursery"]
    source_record_id: str | None = Field(default=None, min_length=1, max_length=120)
    source_note: str = Field(min_length=1, max_length=500)

    @field_validator("observation_date", "actual_germination_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value is not None:
            datetime.strptime(value, "%Y-%m-%d")
        return value

    @field_validator("soil_state", mode="before")
    @classmethod
    def normalize_growth_soil_state(cls, value):
        if isinstance(value, str):
            normalized = value.strip().lower().replace(" ", "_").replace("-", "_")
            if normalized in {"moderate", "normal", "moderately_moist"}:
                return "moderately_moist"
            return normalized
        return value



class SeedRegistrationIn(InputModel):
    seed_id: str = Field(min_length=1, max_length=80)
    crop_id: int = Field(gt=0)
    seed_variety: str = Field(min_length=1, max_length=120)


class GerminationOutcomeIn(InputModel):
    actual_first_germination_date: str = Field(min_length=10, max_length=10)
    source_note: str = Field(min_length=3, max_length=500)
    confirmed_first_germination: bool
    correction_reason: str = Field(default="", max_length=500)

    @field_validator("actual_first_germination_date")
    @classmethod
    def valid_first_germination_date(cls, value: str) -> str:
        datetime.strptime(value, "%Y-%m-%d")
        return value


class SensorCsvImportIn(InputModel):
    source_file: str = Field(min_length=1, max_length=250)
    csv_content: str = Field(min_length=1, max_length=5_000_000)
    source_timezone: str = Field(default="Asia/Manila", min_length=1, max_length=80)
    device_id: str | None = Field(default=None, min_length=1, max_length=80)


class BatchGerminationEstimateIn(InputModel):
    seed_type: Literal["Tomato", "Lettuce", "Eggplant", "Pechay"]
    variety: str = Field(min_length=1, max_length=120)
    planting_date: date
    temperature: float = Field(ge=-40, le=80, allow_inf_nan=False)
    air_humidity: float = Field(ge=0, le=100, allow_inf_nan=False)
    soil_moisture: float = Field(ge=0, le=100, allow_inf_nan=False)
    tray: str = Field(default="A1", min_length=1, max_length=40)
    monitoring_area: str = Field(default="Main Nursery", min_length=1, max_length=120)
    elapsed_days_from_dates: float | None = Field(default=None, ge=0, le=365, allow_inf_nan=False)


class CropTypeEstimateIn(InputModel):
    days_to_germinate: int = Field(ge=1, le=365)
    days_since_planting: int = Field(ge=0, le=365)
    temperature: float = Field(ge=-40, le=80, allow_inf_nan=False)
    air_humidity: float = Field(ge=0, le=100, allow_inf_nan=False)
    soil_moisture: float = Field(ge=0, le=100, allow_inf_nan=False)
    data_status: str = Field(min_length=1, max_length=80)
    tray: str = Field(default="A1", min_length=1, max_length=40)
    monitoring_area: str = Field(default="Main Nursery", min_length=1, max_length=120)


class PredictIn(InputModel):
    batch_id: int = Field(gt=0)


class SettingsIn(InputModel):
    values: dict[str, str | float | int]


class DeviceBuzzerModeIn(InputModel):
    device_id: str | None = Field(default=None, min_length=1, max_length=80)
    buzzer_mode: Literal["auto", "force_off"]

    @field_validator("buzzer_mode", mode="before")
    @classmethod
    def normalize_buzzer_mode(cls, value):
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_").replace("-", "_")
        return value


class CalibrationCaptureIn(InputModel):
    condition: Literal["dry", "normal", "wet"]
    operator_confirmed_in_medium: bool
