# Active seed germination model

This directory contains the supplied germination-timing and status Random Forests, plus the trained germinated-count Random Forest. The application loads these artifacts through `backend/agrinursery_ml/imported_germination.py`.

The legacy timing regressor remains tied to `backend/data/model_sources/agrinursery-observations.csv`; its SHA-256 and artifact hashes are recorded in `deployment_manifest.json`. The updated user-supplied batch/tray source is preserved at `backend/data/model_sources/agrinursery-observations-updated-batch-ids-trays.csv`.

The timing regressor predicts days from planting to the recorded germination date using the legacy source. The updated status classifier and count regressor use a prepared subset of the updated CSV. Preparation retains the 1,200 rows in 200 crop-specific batch IDs (50 per crop), includes tray as a categorical feature, and excludes the 800 `BATCH02-*` rows because each crop repeats a single seed ID across inconsistent planting histories. The prepared file is `agrinursery-observations-updated-batch-ids-trays-count-training.csv`; the original upload remains unchanged.

The prepared rows are explicitly marked `SYNTHETIC_SIMULATED_NOT_REAL` because source provenance is not independently established. The status target is recalculated as `germination_date <= observation_date`, and elapsed days are recalculated from the dates. Supplied positive count labels are set to zero in the prepared copy when the germination date is later than the observation date; original labels remain in `germinated_count_target_source` and `seeds_germinated_source`. Both updated models are experimental and not real-world validated. The updated CSV's timing labels span 1 to 1,605 days; it is not used to retrain the timing regressor because those labels cannot support a credible nursery timing estimate.

The active app count model is `random_forest_germinated_count_updated_batches.joblib`; it divides its count estimate by the batch's registered planted total to show an estimated percentage and keeps actual observations separate. Training data provenance, row exclusions, grouped metrics, and limitations are recorded in `germination_status_updated_batches_metadata.json` and `germination_count_updated_batches_metadata.json`.

The previous count model remains available at `random_forest_germinated_count.joblib` with its 800-row source at `backend/data/model_sources/agrinursery-observations.10.csv`. Its model binary was reconstructed and its SHA-256 matches the previously recorded artifact hash; the sidecar metadata identifies the reconstruction. It is not the active count model.

Timing/count/status validation metrics are preliminary and do not establish real-world accuracy. See `model_metadata.json`, `germination_status_updated_batches_metadata.json`, `germination_count_updated_batches_metadata.json`, and `germination_count_metadata.json` for data limitations and provenance.

The supplied timing/status artifacts were saved with scikit-learn 1.8.0 while the runtime is 1.9.1; compatibility across those versions is not guaranteed. The added count artifact was trained with the project runtime's scikit-learn 1.9.1.
