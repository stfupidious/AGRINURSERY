# Crop Germination

The Crop germination page saves an assessment for a registered crop and variety. It uses the selected batch's planting date and real saved sensor readings. When at least three completed batches for that crop have actual germination dates and recorded environmental conditions, it matches the current temperature, humidity, and soil pattern to similar completed batches and uses their observed germination timing. It does not create crop records or infer that a seed has emerged.

## Live sensor input and soil categories

`POST /api/plants/{crop_id}/germination-estimates` reads the latest saved telemetry for the configured ESP32. A reading must have fresh server receipt and a recent device timestamp, plus valid temperature, humidity, and soil sensor status. Missing or stale values fail the request; the service never substitutes sample values. `GET /api/telemetry/latest` includes raw ADC for the live page. Other history and device APIs continue to omit it.

The backend derives soil moisture and classification from the same three fixed references used by firmware: 4095 ADC = 0%, 1820 ADC = 50%, and 1286 ADC = 100%. For readings at or above 1820, moisture is `((4095 - raw) / (4095 - 1820)) * 50`. From 1286 through 1819, it is `50 + ((1820 - raw) / (1820 - 1286)) * 50`; readings below 1286 clamp to 100%.

| Moisture percentage | Category |
| --- | --- |
| 0–20% | DRY |
| Above 20% through 90% | MODERATELY MOIST |
| Above 90% through 100% | WET |
| Invalid ADC reading | UNKNOWN |

The original integer ADC value is saved with every estimate. Percentages are relative to the supplied references, not laboratory-measured volumetric water content. New estimates derive their category from unrounded percentages. Existing historical rows and stored categories are retained; monitoring APIs project the current percentage and classification from stored raw ADC without rewriting those rows.

## Reference method

The crop-profile estimator uses real nursery history when at least three completed batches have actual germination dates and recorded conditions. It matches same-crop history and prefers the selected variety when at least three completed batches exist for that variety. The nearest five or fewer outcomes, ranked by recorded temperature, humidity, and soil condition, provide a weighted-median day estimate and an interquartile timing range. These are observations from this nursery, not a validated biological model. If there is not enough actual history, the app labels the configured crop window or published crop window as a provisional baseline; it does not label that baseline as a learned prediction.

The repository also contains a dual Random Forest trained from the supplied 200-row synthetic/curated research dataset. The **Batch estimates** page can return a germination-duration estimate when the model artifacts, batch, and current readings pass readiness checks. The source readings are shared nursery measurements recorded after germination and assigned to batches; the model has not been validated against prospective physical-batch outcomes. The saved result retains this provenance and reports `production_eligible: false` and `real_world_validated: false`.

Production eligibility is a separate data-readiness gate. The repository does not contain a production Random Forest artifact or a production inference path. If `AI_ENABLED` is unset, the application defaults it to false; the checked-in `.env.example` enables the experimental models for local use. Inference is available only after model metadata, dataset, feature contract, and artifact hashes validate. See [`DATA_PIPELINE.md`](DATA_PIPELINE.md) for the canonical CSV, model features, evaluation, and API routes.

| Crop | Crop-level germination period | Preferred soil temperature |
| --- | ---: | ---: |
| Tomato | 6–12 days | 18.3–29.4 °C (65–85 °F) |
| Eggplant | 6–10 days | 18.3–29.4 °C (65–85 °F) |
| Lettuce | 6–8 days | 10.0–18.3 °C (50–65 °F) |
| Pechay / bok choy | 4–8 days | 15–25 °C preferred from the existing project profile; broader 10–26.7 °C |

Utah State University Extension provides the Tomato, Eggplant, and Lettuce germination-day and preferred soil-temperature values. Oregon State University Extension supplies broader minimum/maximum soil-temperature limits for Tomato and Eggplant. For Lettuce, the USU garden guide says seed germination is reduced above 80 °F. The existing Pechay profile cites Canadian seed-testing guidance and Cornell Cooperative Extension; University of Nevada, Reno Extension supplies the 4–8 day bok-choy germination period. The USU moisture reference says seed medium should remain damp and not waterlogged.

References: [USU transplant germination table](https://extension.usu.edu/yardandgarden/research/grow-your-own-transplants-at-home), [OSU soil-temperature limits](https://extension.oregonstate.edu/catalog/soil-temperature-conditions-vegetable-seed-germination), [USU lettuce guidance](https://extension.usu.edu/yardandgarden/research/lettuce-in-your-garden), [UNR bok-choy reference](https://extension.unr.edu/publication.aspx?PubID=3904), and the [existing Pechay sources and profile](PLANT_GERMINATION.md).

The DHT11 measures air temperature, while the published crop values are soil-temperature references. Air temperature is therefore a proxy, not a direct match. The current and recent median air temperatures are shown. Humidity is shown but not scored: ambient relative humidity is not seed-zone humidity, and the project has no common validated air-humidity requirement across these crops. Moisture advice is crop-neutral because the raw ADC classes do not establish volumetric water content: moderately moist is treated as suitable, WET prompts a drainage check, and DRY prompts even watering without waterlogging.

## Score, dates, and progress

The environmental suitability score is a deterministic checklist, not a model probability or confidence value. Temperature contributes up to 50 points: 50 inside the preferred band, 25 within the broader reference limits, and 0 outside them. Soil contributes up to 50 points: 50 for MODERATELY MOIST, 25 for WET, and 0 for DRY. Humidity contributes no points. Categories are FAVORABLE (80–100), MODERATE (40–79), and LIMITED (0–39). Batch seed counts are recorded when supplied, but the current service does not predict germination percentage or expected emerged-seed counts; it does not multiply this score by the batch count.

When enough completed nursery batches exist, the displayed center estimate and date range come from actual germination dates in similar batches. Timing is projected from the selected batch's planting date. Temperature, humidity, and soil condition summarize saved telemetry over the batch period when available; otherwise the estimator uses saved growth observations and the current real readings. The environmental suitability score remains a separate checklist and is not a probability. Without enough labeled local outcomes, the configured or published day range is shown only as a baseline. Germination progress can only be confirmed by an observation in Growth records.

## API and history

- `POST /api/plants/{crop_id}/germination-estimates` with `{"variety":"Roma VF"}` creates and saves an estimate from the actual latest live ESP32 reading.
- `GET /api/plants/{crop_id}/germination-estimates?limit=25` returns saved estimates, optionally filtered by `variety`.

The `germination_estimates` table snapshots crop/variety, device and reading IDs, observed timestamp, raw ADC and soil class, current and recent median environmental values, period/date range, suitability assessments, timing basis and matched real-batch counts, limitations, references, method version, and creation timestamp. The UI reads crop-profile estimates separately from Random Forest estimates. A stale device, missing environmental value, invalid ADC/status, unsupported crop, or unregistered variety returns an error and saves no crop-profile estimate.
