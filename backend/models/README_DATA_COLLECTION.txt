ACTIVE AGRINURSERY GERMINATION MODEL

The deployed germination timing and germination-status models are the
Random Forest artifacts in:
  backend/models/seed_germination_ai/

Their 800-row source dataset is:
  backend/data/model_sources/agrinursery-observations.csv

The backend verifies source and model artifact hashes from
deployment_manifest.json. The model estimates days to recorded germination
and a binary status derived from the package's observation labels. It does not
estimate germinated seed count or germination percentage.

TRAINING DATA LIMITATIONS

The dataset has four batch groups, one per crop. The package notes date
inconsistencies, long germination intervals, unspecified sensor units, and a
status label derived from recorded dates rather than independent biological
verification. Included validation results are preliminary and do not prove
real-world accuracy. Model details and predictions remain marked
real_world_validated=false and production_eligible=false.

The original 200-row observation file remains at:
  backend/data/agrinursery_seed_observation_filled_200-v2.csv

It remains available to the site's other data workflows and the separate crop
type model. Its former batch-timing model is no longer loaded by the active
prediction service.
