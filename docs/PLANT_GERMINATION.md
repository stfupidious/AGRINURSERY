# Plant-specific germination environment assessment

AgriNursery uses one reusable, transparent rule service for every registered plant in `crops`. It compares recent ESP32 measurements with the selected plant's own configured requirements. It assesses environmental suitability; it does not claim that seeds have germinated and it does not report ML probabilities or days-to-germination.

## Plant profile requirements

Requirements are stored by `crop_id` in `plant_germination_requirements`. Profiles are not inherited across plants. Migration 9 copies the existing Pechay settings into Pechay's profile. Tomato, Eggplant, Lettuce, and newly registered plants stay unconfigured until their own requirements are entered.

Configure a profile through `PUT /api/plants/{plant_id}/requirements`, or include `germination_requirements` when registering through `POST /api/crops`:

```json
{
  "temperature": {
    "minimum_celsius": 10,
    "maximum_celsius": 26.7,
    "preferred_minimum_celsius": 15,
    "preferred_maximum_celsius": 25
  },
  "humidity": {
    "minimum_percent": 55,
    "maximum_percent": 65,
    "required": false
  },
  "soil_moisture": { "preferred_condition": "MODERATELY MOIST" },
  "additional_requirements": [],
  "source_note": "Document the source or growing protocol for these values."
}
```

The values above document the existing Pechay profile only; they are not defaults for other plants. New profile fields are optional. The API validates paired bounds and preferred-range order. If no assessable environmental requirements are configured, the result is exactly `INSUFFICIENT DATA / REQUIREMENTS NOT CONFIGURED`.

### Pechay's migrated reference

The existing Pechay temperature profile uses 15–25 °C as the preferred range and 10–26.7 °C as the broader range. Those values are supported by the Canadian seed-testing guidance for *Brassica rapa* subsp. *chinensis* and Cornell Cooperative Extension's bok choy guidance. Cornell also recommends well-drained medium with consistent moisture. [Canadian seed-testing guidance](https://csi-ics.ca/sites/default/files/MP_2020%20Edition_English_compressed%20%282%29.pdf), [Cornell Cooperative Extension](https://s3.amazonaws.com/assets.cce.cornell.edu/attachments/22749/Bok-choy.pdf?1493928220=).

The migrated 55–65% humidity reference is optional and informational. It comes from a published Pak Choi growth-chamber experiment at 25 ± 1 °C and 60 ± 5% RH, not a validated ambient-humidity optimum. It only affects Pechay's humidity assessment when configured as optional and does not change overall suitability. [Pak Choi study](https://www.mdpi.com/2311-7524/11/12/1477).

## Assessment rules

- Temperature and humidity use up to 12 device-timestamped readings from the same ESP32 within six hours; medians are compared with the selected plant's profile.
- A temperature value outside configured minimum/maximum is `UNFAVORABLE`; inside the preferred range is `FAVORABLE`; inside the acceptable range but outside preference is `MODERATE`. If only a preferred range exists, an outside value is `MODERATE` because no unacceptable bounds were supplied.
- Humidity participates in overall suitability only when the plant profile marks it `required`. Optional humidity remains informational.
- Soil condition is derived from raw ADC using the shared 4095 = 0%, 1820 = 50%, and 1286 = 100% references. DRY is at or below 20%, MODERATELY MOIST is above 20% through 90%, WET is above 90%, and invalid readings are UNKNOWN. Percentages are relative to these references, not laboratory-measured volumetric water content. A configured preference match is `FAVORABLE`; a mismatch is `MODERATE` because a preference alone is not a defined failure range.
- Missing readings required by the profile produce `INSUFFICIENT DATA`. Additional textual requirements are retained with the profile and shown to the user, but are not declared sensor-assessed unless this installation has a corresponding sensor.
- Overall suitability is `UNFAVORABLE` if a required assessment is unfavorable; otherwise `MODERATE` if a requirement is outside preference; otherwise `FAVORABLE` if every configured required reading is available and met.

Every accepted telemetry record is assessed against all registered plants. A selected plant can also be reassessed immediately through its assessment or germination-estimate endpoint. A unique `(plant_id, reading_id)` constraint keeps one current assessment per plant and sensor record while allowing a profile update to refresh that record. Prediction history is scoped to the selected plant.

## Database preservation

Migration 9 adds the per-plant requirements and prediction tables and copies Pechay's existing prediction history into the shared history table. Migration 10 backfills missing plant-and-reading assessments across the existing sensor history. Both are additive: the original Pechay table, telemetry, crop registrations, batches, growth observations, AI prediction history, and calibration records remain intact. Existing non-Pechay plants receive no fabricated references.

The separate batch Random Forest pathway estimates remaining days from current temperature, humidity, soil moisture, crop, variety, monitoring area, and tray. It is active for experimental use with the supplied synthetic/curated research CSV and requires a current, valid reading for the selected batch area. Results are saved with `SYNTHETIC_EXPERIMENTAL`, remain ineligible for production, and are not validated against real germination outcomes. The all-plant assessment described here remains rule-based and does not claim a trained ML estimate or accuracy score.
