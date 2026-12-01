"""
Phase 0 — Clean geometry extraction pipeline for CAD PDFs.

Orchestrates all extraction, normalization, filtering, classification,
circle detection, and bounding box computation into a single call.

Usage:
    from app.services.geometry_pipeline import extract_clean_geometry

    result = extract_clean_geometry("/path/to/drawing.pdf")
    # result["lines"], result["arcs"], result["circles"], result["text"]
"""

import fitz

from app.services.text_extractor import extract_text_entities, merge_text_spans
from app.services.geometry_extractor import extract_geometry
from app.services.coordinate_normalizer import normalize_coordinates
from app.services.geometry_filter import filter_micro_geometry
from app.services.line_classifier import classify_all
from app.services.circle_detector import detect_circles
from app.services.bbox_calculator import add_bounding_boxes


def extract_clean_geometry(
    pdf_path: str,
    *,
    min_line_length: float = 0.5,
    min_arc_chord: float = 0.5,
    flip_y: bool = True,
) -> dict:
    """
    Full extraction pipeline: PDF → clean, classified, indexed geometry.

    Args:
        pdf_path:        Path to a vector PDF.
        min_line_length: Discard lines shorter than this (mm).
        min_arc_chord:   Discard arcs with chord shorter than this (mm).
        flip_y:          If True, flip Y-axis to bottom-left origin.

    Returns:
        Dict with keys:
            meta     — source file, units, entity counts
            lines    — classified, filtered, with bboxes (mm)
            arcs     — classified, filtered, with bboxes (mm)
            circles  — detected from arcs, with bboxes (mm)
            text     — merged text spans, positions in mm
    """
    # ── 1. Read page dimensions ───────────────────────────────────────
    doc = fitz.open(pdf_path)
    page = doc[0]
    page_height_pt = page.rect.height
    page_width_pt = page.rect.width
    doc.close()

    # ── 2. Extract raw data ───────────────────────────────────────────
    raw_text = extract_text_entities(pdf_path)
    raw_geometry = extract_geometry(pdf_path)

    # ── 3. Classify line styles (before normalization — uses raw dashes/color/width)
    classify_all(raw_geometry["lines"])
    classify_all(raw_geometry["arcs"])

    # ── 4. Merge fragmented text spans ────────────────────────────────
    merged_text = merge_text_spans(raw_text)

    # ── 5. Normalize coordinates to mm ────────────────────────────────
    height = page_height_pt if flip_y else None
    normalized = normalize_coordinates(
        {
            "lines": raw_geometry["lines"],
            "arcs": raw_geometry["arcs"],
            "text": merged_text,
        },
        page_height_pt=height,
    )

    # ── 6. Filter micro geometry ──────────────────────────────────────
    filtered = filter_micro_geometry(
        normalized,
        min_line_length=min_line_length,
        min_arc_chord=min_arc_chord,
    )

    # ── 7. Detect circles from arcs ───────────────────────────────────
    circles = detect_circles(filtered["arcs"])

    # ── 8. Add bounding boxes ─────────────────────────────────────────
    output = {
        "lines": filtered["lines"],
        "arcs": filtered["arcs"],
        "circles": circles,
    }
    add_bounding_boxes(output)

    # ── 9. Assemble final result ──────────────────────────────────────
    pt_to_mm = 25.4 / 72.0
    output["text"] = normalized["text"]
    output["meta"] = {
        "source": pdf_path,
        "units": "mm",
        "y_origin": "bottom-left" if flip_y else "top-left",
        "page_width_mm": page_width_pt * pt_to_mm,
        "page_height_mm": page_height_pt * pt_to_mm,
        "counts": {
            "raw_text_spans": len(raw_text),
            "merged_text_spans": len(normalized["text"]),
            "lines": len(filtered["lines"]),
            "arcs": len(filtered["arcs"]),
            "circles": len(circles),
        },
    }

    return output
