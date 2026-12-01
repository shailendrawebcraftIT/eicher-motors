from datetime import datetime

from pydantic import BaseModel


class ValidationErrorItem(BaseModel):
    field: str
    original: str
    uploaded: str
    reason: str


class OriginalMapResponse(BaseModel):
    id: str
    filename: str
    created_at: datetime


class ValidationHistoryResponse(BaseModel):
    id: str
    message: str
    summary: dict[str, int]
    created_at: datetime


class ValidationDiff(BaseModel):
    missing_circles: list[dict]
    extra_circles: list[dict]


class ValidationVisual(BaseModel):
    original_image_url: str
    candidate_image_url: str
    image_width: int
    image_height: int
    diff: ValidationDiff


class ValidationResponse(BaseModel):
    summary: dict[str, int]
    diff_entities: list[dict] = []
    visual: ValidationVisual | None = None
    classified_dimensions: list[dict] = []
    global_rules: dict = {}
