"""
Visual Diff Enricher — Maps visual diff bounding boxes to extracted text
and classifies each diff by engineering significance.

Takes raw visual diffs (bbox regions) and explains WHAT changed by:
1. Finding text that falls within each diff bbox (from both PDFs)
2. Comparing the text to identify the specific change
3. Classifying the change type (dimension, tolerance, GD&T, note, etc.)
"""

import re
from typing import List, Optional


# Classification patterns
_DIMENSION_PATTERN = re.compile(r'[ØRM]?\d+\.?\d*')
_TOLERANCE_PATTERN = re.compile(r'[±]\d|[+\-]\d+\.\d+|H\d|h\d|[A-Z]\d{1,2}\b')
_GDT_PATTERN = re.compile(r'\d+\.?\d*\s+[A-Z](?:\s*-\s*[A-Z])*$')
_FIT_PATTERN = re.compile(r'\d+[A-Za-z]\d{1,2}\b')


def enrich_visual_diffs(
    diffs: list,
    text_v1: list,
    text_v2: list,
    page_width_px: int,
    page_height_px: int,
    page_width_mm: float,
    page_height_mm: float,
) -> list:
    """
    Enrich visual diff metadata with text content and classification.

    Args:
        diffs:          Raw visual diff list [{id, type, bbox, area, confidence}]
        text_v1:        Text entities from baseline PDF [{text, bbox, center, ...}]
        text_v2:        Text entities from candidate PDF
        page_width_px:  Image width in pixels
        page_height_px: Image height in pixels
        page_width_mm:  Page width in mm
        page_height_mm: Page height in mm

    Returns:
        Enriched diff list with added fields: text_v1, text_v2, change_description,
        change_category, engineering_significance
    """
    # Convert text entity positions from mm to pixels for bbox matching
    def mm_to_px_x(mm):
        return mm / page_width_mm * page_width_px

    def mm_to_px_y(mm):
        return (page_height_mm - mm) / page_height_mm * page_height_px

    # Build pixel-space text lookups
    v1_spans = _convert_text_to_px(text_v1, mm_to_px_x, mm_to_px_y)
    v2_spans = _convert_text_to_px(text_v2, mm_to_px_x, mm_to_px_y)

    enriched = []
    for diff in diffs:
        bbox = diff.get("bbox", [0, 0, 0, 0])
        bx, by, bw, bh = bbox

        # Expand bbox slightly for text matching (text may be near edge)
        margin = 15
        search_box = (bx - margin, by - margin, bx + bw + margin, by + bh + margin)

        # Find text in this region from both PDFs
        texts_in_v1 = _find_text_in_bbox(v1_spans, search_box)
        texts_in_v2 = _find_text_in_bbox(v2_spans, search_box)

        v1_text = " ".join(t["text"] for t in texts_in_v1).strip()
        v2_text = " ".join(t["text"] for t in texts_in_v2).strip()

        # Classify the change
        category = _classify_change(v1_text, v2_text, diff["type"])
        description = _describe_change(v1_text, v2_text, diff["type"], category)
        significance = _rate_significance(category, v1_text, v2_text)

        enriched_diff = {
            **diff,
            "text_v1": v1_text or None,
            "text_v2": v2_text or None,
            "change_description": description,
            "change_category": category,
            "engineering_significance": significance,
        }
        enriched.append(enriched_diff)

    return enriched


def _convert_text_to_px(text_entities, mm_to_px_x, mm_to_px_y):
    """Convert text entity coordinates from mm to pixels."""
    result = []
    for t in text_entities:
        center = t.get("center", [0, 0])
        bbox = t.get("bbox", [0, 0, 0, 0])
        px_cx = mm_to_px_x(center[0])
        px_cy = mm_to_px_y(center[1])
        result.append({
            "text": t.get("text", ""),
            "cx": px_cx,
            "cy": px_cy,
            "bbox_px": [
                mm_to_px_x(bbox[0]),
                mm_to_px_y(bbox[3]),  # y-flip: top in image = max y in mm
                mm_to_px_x(bbox[2]),
                mm_to_px_y(bbox[1]),
            ],
        })
    return result


def _find_text_in_bbox(spans, search_box):
    """Find all text spans whose center falls within a search box."""
    x1, y1, x2, y2 = search_box
    found = []
    for s in spans:
        if x1 <= s["cx"] <= x2 and y1 <= s["cy"] <= y2:
            found.append(s)
    return found


def _classify_change(v1_text: str, v2_text: str, diff_type: str) -> str:
    """Classify a visual diff into an engineering category."""
    combined = (v1_text + " " + v2_text).strip()

    if not combined:
        return "visual"

    # Check for specific engineering patterns
    if _FIT_PATTERN.search(combined):
        return "iso_fit"
    if _GDT_PATTERN.search(combined):
        return "gdt"
    if _TOLERANCE_PATTERN.search(combined):
        return "tolerance"
    if _DIMENSION_PATTERN.search(combined) and len(combined) < 20:
        return "dimension"

    # Longer text = likely a note or annotation
    if len(combined) > 30:
        return "note"

    return "annotation"


def _describe_change(v1_text: str, v2_text: str, diff_type: str, category: str) -> str:
    """Generate a human-readable description of the change."""
    if not v1_text and not v2_text:
        return f"Visual {diff_type.lower()} (no text detected)"

    if diff_type == "Removed" and v1_text:
        return f"{category}: \"{v1_text}\" removed"
    if diff_type == "Added" and v2_text:
        return f"{category}: \"{v2_text}\" added"

    if v1_text and v2_text and v1_text != v2_text:
        return f"{category}: \"{v1_text}\" \u2192 \"{v2_text}\""

    if v1_text:
        return f"{category}: \"{v1_text}\" changed"
    if v2_text:
        return f"{category}: \"{v2_text}\" changed"

    return f"Visual {diff_type.lower()}"


def _rate_significance(category: str, v1_text: str, v2_text: str) -> str:
    """Rate the engineering significance of a change."""
    if category in ("iso_fit", "gdt", "tolerance"):
        return "high"
    if category == "dimension":
        return "medium"
    if category == "note":
        return "low"
    return "info"
