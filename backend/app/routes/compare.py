from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.services.compare_features import compare_features
from app.services.report_generator import generate_report, generate_text_report
from app.services.pdf_export import build_single_pdf, build_batch_pdf

router = APIRouter(prefix="/compare", tags=["compare"])


# ─── SCHEMAS ──────────────────────────────────────────────────────────────────

class CompareRequest(BaseModel):
    v1: Dict[str, Any]
    v2: Dict[str, Any]
    text_report: bool = False


class ChangeSummary(BaseModel):
    total_changes: int
    critical: int
    major: int
    minor: int


class ReportEntry(BaseModel):
    feature: str
    description: str
    change_type: str
    location: Optional[Dict[str, Any]] = None
    confidence: Optional[float] = None
    confidence_level: Optional[str] = None


class ReportGroup(BaseModel):
    critical: List[ReportEntry]
    major:    List[ReportEntry]
    minor:    List[ReportEntry]


class CompareResponse(BaseModel):
    summary:     ChangeSummary
    report:      ReportGroup
    text_report: Optional[str] = None


# ── Batch schemas ──────────────────────────────────────────────────────────────

class BatchPair(BaseModel):
    id: str
    v1: Dict[str, Any]
    v2: Dict[str, Any]


class BatchRequest(BaseModel):
    pairs: List[BatchPair]


class BatchSummary(BaseModel):
    total_parts:   int
    total_changes: int
    critical:      int
    major:         int
    minor:         int


class PartChangeEntry(BaseModel):
    feature:     str
    description: str
    change_type: str
    severity:    str


class PartResult(BaseModel):
    id:      str
    summary: ChangeSummary
    changes: List[PartChangeEntry]


class Analytics(BaseModel):
    critical_parts:       List[str]
    feature_distribution: Dict[str, int]
    top_issues:           List[List[Any]]   # [[description, count], ...]


class BatchResponse(BaseModel):
    summary:   BatchSummary
    parts:     List[PartResult]
    analytics: Analytics


# ─── SINGLE COMPARE ───────────────────────────────────────────────────────────

@router.post("", response_model=CompareResponse)
def compare(req: CompareRequest) -> CompareResponse:
    """
    Compare two normalized CAD feature JSON objects.

    - **v1**: master / reference drawing features
    - **v2**: candidate / supplier drawing features
    - **text_report**: set `true` to include human-readable text in response
    """
    try:
        raw    = compare_features(req.v1, req.v2)
        report = generate_report(raw)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        **report,
        "text_report": generate_text_report(report) if req.text_report else None,
    }


# ─── ANALYTICS ────────────────────────────────────────────────────────────────

def _generate_analytics(parts: List[dict]) -> dict:
    """Derive cross-part insights from a completed batch run."""
    critical_parts: List[str] = []
    issue_counts: Dict[str, int] = {}
    feature_dist: Dict[str, int] = {
        "hole": 0, "dimension": 0, "tolerance": 0,
        "thread": 0, "pattern": 0,
    }

    for p in parts:
        if p["summary"]["critical"] > 0:
            critical_parts.append(p["id"])

        for change in p["changes"]:
            feat = change["feature"]
            feature_dist[feat] = feature_dist.get(feat, 0) + 1
            desc = change["description"]
            issue_counts[desc] = issue_counts.get(desc, 0) + 1

    ranked: List[Any] = list(sorted(issue_counts.items(), key=lambda kv: kv[1], reverse=True))
    top_issues: List[List[Any]] = [[desc, cnt] for desc, cnt in ranked[:5]]

    return {
        "critical_parts":       critical_parts,
        "feature_distribution": feature_dist,
        "top_issues":           top_issues,
    }


# ─── BATCH COMPARE ────────────────────────────────────────────────────────────

@router.post("/batch", response_model=BatchResponse)
def compare_batch(req: BatchRequest) -> BatchResponse:
    """
    Compare multiple drawing pairs in one call.

    Each pair requires an **id**, **v1** (master), and **v2** (candidate).
    Returns per-part results, an aggregated summary, and cross-part analytics.
    """
    if not req.pairs:
        raise HTTPException(status_code=422, detail="pairs list must not be empty")

    agg = {"total_parts": len(req.pairs), "total_changes": 0, "critical": 0, "major": 0, "minor": 0}
    parts: List[dict] = []
    errors: List[str] = []

    for pair in req.pairs:
        try:
            raw = compare_features(pair.v1, pair.v2)
        except Exception as exc:
            errors.append(f"{pair.id}: {exc}")
            continue

        s = raw["summary"]
        agg["total_changes"] += s["total_changes"]
        agg["critical"]      += s["critical"]
        agg["major"]         += s["major"]
        agg["minor"]         += s["minor"]

        parts.append({"id": pair.id, "summary": s, "changes": raw["changes"]})

    if errors and not parts:
        raise HTTPException(status_code=422, detail="; ".join(errors))

    return {"summary": agg, "parts": parts, "analytics": _generate_analytics(parts)}


# ─── PDF EXPORT ───────────────────────────────────────────────────────────────

class PdfRequest(BaseModel):
    v1:      Dict[str, Any]
    v2:      Dict[str, Any]
    part_id: str = ""


@router.post("/pdf")
def export_single_pdf(req: PdfRequest) -> Response:
    """
    Generate a downloadable PDF report for a single v1 vs v2 comparison.

    - **part_id**: optional label printed in the report header
    """
    try:
        raw    = compare_features(req.v1, req.v2)
        report = generate_report(raw)
        pdf    = build_single_pdf(report, part_id=req.part_id)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    filename = f"comparison_{req.part_id or 'report'}.pdf"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/batch/pdf")
def export_batch_pdf(req: BatchRequest) -> Response:
    """
    Generate a downloadable PDF report for an entire batch run.
    """
    if not req.pairs:
        raise HTTPException(status_code=422, detail="pairs list must not be empty")

    # Run the batch (reuses existing logic cleanly)
    agg    = {"total_parts": len(req.pairs), "total_changes": 0, "critical": 0, "major": 0, "minor": 0}
    parts: List[dict] = []
    for pair in req.pairs:
        try:
            raw = compare_features(pair.v1, pair.v2)
        except Exception:
            continue
        s = raw["summary"]
        for k in ("total_changes", "critical", "major", "minor"):
            agg[k] += s[k]
        parts.append({"id": pair.id, "summary": s, "changes": raw["changes"]})

    batch_result = {"summary": agg, "parts": parts, "analytics": _generate_analytics(parts)}

    try:
        pdf = build_batch_pdf(batch_result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="batch_comparison_report.pdf"'},
    )
