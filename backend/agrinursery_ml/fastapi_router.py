"""Optional FastAPI router exposing the two AgriNursery prediction helpers."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .inference import predict_batch_germination, predict_crop_type

router = APIRouter(prefix="/api/ai", tags=["AgriNursery AI"])


class BatchGerminationRequest(BaseModel):
    seed_type: str
    variety: str
    planting_date: str = Field(..., description="Planting date in YYYY-MM-DD format")
    temperature: float
    air_humidity: float
    soil_moisture: float
    tray: str = "A1"
    monitoring_area: str = "Main Nursery"
    elapsed_days_from_dates: float | None = Field(default=None, ge=0, le=365)


class CropTypeRequest(BaseModel):
    days_to_germinate: float
    days_since_planting: float
    temperature: float
    air_humidity: float
    soil_moisture: float
    data_status: str
    tray: str = "A1"
    monitoring_area: str = "Main Nursery"


@router.post("/predict-batch-germination")
def predict_batch_germination_endpoint(payload: BatchGerminationRequest):
    try:
        return predict_batch_germination(**payload.model_dump() if hasattr(payload, "model_dump") else payload.dict())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc


@router.post("/predict-crop-type")
def predict_crop_type_endpoint(payload: CropTypeRequest):
    try:
        return predict_crop_type(**payload.model_dump() if hasattr(payload, "model_dump") else payload.dict())
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400 if isinstance(exc, ValueError) else 503, detail=str(exc)) from exc
