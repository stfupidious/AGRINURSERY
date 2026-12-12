"""Legacy 200-row research retraining entry point; the app deploys the Colab model bundle."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from agrinursery_ml.train import train_models  # noqa: E402


if __name__ == "__main__":
    train_models()
