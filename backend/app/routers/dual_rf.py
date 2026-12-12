from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from ..config import settings
from ..schemas import BatchGerminationEstimateIn, CropTypeEstimateIn
from ..services.dual_random_forest import (
    dual_rf_status,
    predict_batch_germination,
    predict_crop_type,
)

router = APIRouter(prefix="/api/ai/dual-rf", tags=["experimental dual Random Forest"])
logger = logging.getLogger(__name__)


@router.get("/status")
def status():
    return dual_rf_status()


@router.post("/predict-batch-germination")
def estimate_batch_germination(payload: BatchGerminationEstimateIn):
    if not settings.ai_enabled:
        raise HTTPException(503, "Experimental Random Forest estimates are disabled. Set AI_ENABLED=true and restart the backend.")
    try:
        return predict_batch_germination(**payload.model_dump())
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(503, "The experimental germination model is unavailable or incompatible.") from exc
    except Exception as exc:
        logger.exception("Prototype batch germination inference failed")
        raise HTTPException(503, "The experimental germination estimate could not be created.") from exc


@router.post("/predict-crop-type")
def estimate_crop_type(payload: CropTypeEstimateIn):
    if not settings.ai_enabled:
        raise HTTPException(503, "Experimental Random Forest estimates are disabled. Set AI_ENABLED=true and restart the backend.")
    try:
        return predict_crop_type(**payload.model_dump())
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(503, "The experimental crop model is unavailable or incompatible.") from exc
    except Exception as exc:
        logger.exception("Prototype crop type inference failed")
        raise HTTPException(503, "The experimental crop estimate could not be created.") from exc
