"""
Phase 2 — Pattern-to-dimension linking.

Links detected PCD hole patterns with nearby dimension text
annotations: PCD diameter, hole count, and hole diameter.
Uses spatial proximity and value matching.
"""

import math
import re


_MAX_DISTANCE_MM = 120.0
_PCD_VALUE_TOL = 1.0        # mm tolerance for PCD diameter match
_DIAMETER_VALUE_TOL = 1.0   # mm tolerance for hole diameter match

_COUNT_RE = re.compile(r'(\d+)\s*(?:HOLES?|holes?|X\b|x\b)', re.IGNORECASE)
_PCD_RE = re.compile(
    r'(?:PCD|P\.?C\.?D\.?|PITCH\s*CIRCLE)\s*[:\-]?\s*([\d.]+)',
    re.IGNORECASE,
)


def link_pattern_to_dimensions(
    patterns: list,
    classified_dimensions: list,
    text_entities: list,
) -> list[dict]:
    """
    Link PCD patterns to dimension/text annotations.

    Args:
        patterns:               From detect_hole_patterns().
        classified_dimensions:  From classify_dimension_text().
        text_entities:          Merged text spans from vector pipeline.

    Returns:
        List of link dicts with pattern_id, matched dimension/text IDs,
        and confidence.
    """
    if not patterns:
        return []

    # Pre-index diameter dimensions
    diameter_dims = []
    for dim in classified_dimensions:
        if not dim or dim.get("type") != "diameter":
            continue
        nominal = _get_nominal(dim)
        pos = _get_position(dim)
        if nominal is not None and pos is not None:
            diameter_dims.append({
                "id": dim.get("id", ""),
                "nominal": nominal,
                "x": pos[0],
                "y": pos[1],
            })

    # Pre-scan text entities for PCD values and hole counts
    pcd_texts = []
    count_texts = []
    for i, te in enumerate(text_entities):
        text = te.get("text", "")
        pos = _get_text_position(te)
        if pos is None:
            continue

        tid = f"text_{i}"

        # Check for PCD
        m = _PCD_RE.search(text)
        if m:
            pcd_texts.append({
                "id": tid,
                "value": float(m.group(1)),
                "x": pos[0],
                "y": pos[1],
                "raw": text,
            })

        # Check for hole count
        m = _COUNT_RE.search(text)
        if m:
            count_texts.append({
                "id": tid,
                "value": int(m.group(1)),
                "x": pos[0],
                "y": pos[1],
                "raw": text,
            })

    # ── Link each pattern ────────────────────────────────────────────
    links = []

    for pat in patterns:
        pcx, pcy = pat["center"][0], pat["center"][1]

        # Find best PCD text match
        pcd_match = _find_best_match(
            pcd_texts, pcx, pcy,
            target_value=pat["pcd"],
            value_tol=_PCD_VALUE_TOL,
        )

        # Find best count text match
        count_match = _find_best_match(
            count_texts, pcx, pcy,
            target_value=pat["count"],
            value_tol=0.5,  # integer match (±0 effectively)
        )

        # Find best diameter dimension match
        diam_match = _find_best_match(
            diameter_dims, pcx, pcy,
            target_value=pat["hole_diameter"],
            value_tol=_DIAMETER_VALUE_TOL,
        )

        # Collect all matched diameter dim IDs (there may be multiple
        # annotations for the same hole size near the pattern)
        diameter_dim_ids = []
        if diam_match:
            diameter_dim_ids.append(diam_match["id"])

        # Cross-validation checks
        cross_checks = {}
        if pcd_match:
            pcd_dev = abs(pat["pcd"] - pcd_match["value"])
            cross_checks["pcd_deviation"] = round(pcd_dev, 3)
            cross_checks["pcd_valid"] = pcd_dev <= _PCD_VALUE_TOL
        if count_match:
            cross_checks["count_valid"] = count_match["value"] == pat["count"]
        if diam_match:
            diam_dev = abs(pat["hole_diameter"] - diam_match["nominal"])
            cross_checks["diameter_deviation"] = round(diam_dev, 3)
            cross_checks["diameter_valid"] = diam_dev <= _DIAMETER_VALUE_TOL

        # Confidence: weighted by match + cross-validation
        match_count = sum([
            pcd_match is not None,
            count_match is not None,
            diam_match is not None,
        ])
        base_confidence = match_count / 3.0

        # Penalize if cross-validation fails
        valid_count = sum(1 for k, v in cross_checks.items()
                         if k.endswith("_valid") and v)
        check_count = sum(1 for k in cross_checks if k.endswith("_valid"))
        cross_score = valid_count / check_count if check_count > 0 else 1.0

        confidence = 0.6 * base_confidence + 0.4 * cross_score

        links.append({
            "pattern_id": pat["pattern_id"],
            "pcd_text_id": pcd_match["id"] if pcd_match else None,
            "pcd_value_matched": pcd_match["value"] if pcd_match else None,
            "count_text_id": count_match["id"] if count_match else None,
            "count_value_matched": count_match["value"] if count_match else None,
            "diameter_dimension_ids": diameter_dim_ids,
            "cross_validation": cross_checks,
            "confidence": round(confidence, 4),
        })

    return links


# ── Helpers ──────────────────────────────────────────────────────────

def _find_best_match(
    candidates: list[dict],
    cx: float,
    cy: float,
    target_value: float,
    value_tol: float,
) -> dict | None:
    """Find nearest candidate within distance and value tolerance."""
    best = None
    best_dist = _MAX_DISTANCE_MM

    for cand in candidates:
        # Value check
        if abs(cand["value"] - target_value) > value_tol:
            continue

        dist = math.hypot(cand["x"] - cx, cand["y"] - cy)
        if dist < best_dist:
            best_dist = dist
            best = cand

    return best


def _get_nominal(dim: dict) -> float | None:
    value = dim.get("value")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        n = value.get("nominal")
        if n is not None:
            return float(n)
    return None


def _get_position(dim: dict) -> tuple[float, float] | None:
    pos = dim.get("position")
    if isinstance(pos, dict):
        x, y = pos.get("x"), pos.get("y")
        if x is not None and y is not None:
            return (float(x), float(y))
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return (float(pos[0]), float(pos[1]))
    bbox = dim.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
        return ((float(bbox[0]) + float(bbox[2])) / 2,
                (float(bbox[1]) + float(bbox[3])) / 2)
    return None


def _get_text_position(te: dict) -> tuple[float, float] | None:
    center = te.get("center")
    if isinstance(center, dict):
        x, y = center.get("x"), center.get("y")
        if x is not None and y is not None:
            return (float(x), float(y))
    if isinstance(center, (list, tuple)) and len(center) >= 2:
        return (float(center[0]), float(center[1]))
    return None
