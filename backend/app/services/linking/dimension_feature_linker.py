"""
Phase 2 — Dimension-to-feature linking via spatial proximity.

Links diameter dimensions to hole features using nearest-neighbor
matching with a size sanity check. Greedy one-to-one assignment
ensures each feature is linked to at most one dimension.
"""

import math


_MAX_DISTANCE_MM = 50.0
_SIZE_TOLERANCE_MM = 1.0
_SIZE_MATCH_BOOST = 0.2
_SIZE_MISMATCH_PENALTY = 0.7
_MIN_CONFIDENCE = 0.3


def link_dimensions_to_features(
    features: list,
    classified_dimensions: list,
) -> list[dict]:
    """
    Link diameter dimensions to hole features by proximity + size match.

    Args:
        features:               List of feature dicts from feature_detector.
        classified_dimensions:  List of classified dimension dicts.

    Returns:
        List of link dicts with feature_id, dimension_id, link_type,
        confidence, and distance_mm.
    """
    # ── 1. Filter to diameter dimensions with usable data ────────────
    diameter_dims = []
    for dim in classified_dimensions:
        if not dim or dim.get("type") != "diameter":
            continue

        nominal = _extract_nominal(dim)
        if nominal is None or nominal <= 0:
            continue

        pos = _extract_position(dim)
        if pos is None:
            continue

        diameter_dims.append({
            "id": dim.get("id", ""),
            "nominal": nominal,
            "x": pos[0],
            "y": pos[1],
        })

    # ── 2. Filter to hole features with usable data ──────────────────
    hole_features = []
    for feat in features:
        if not feat or feat.get("type") != "hole":
            continue
        center = feat.get("center")
        if not center or len(center) < 2:
            continue
        hole_features.append(feat)

    if not diameter_dims or not hole_features:
        return []

    # ── 3. Build scored candidates for each dimension ────────────────
    candidates = []
    for dim in diameter_dims:
        for feat in hole_features:
            cx, cy = feat["center"][0], feat["center"][1]
            distance = math.hypot(dim["x"] - cx, dim["y"] - cy)

            if distance > _MAX_DISTANCE_MM:
                continue

            size_match = abs(feat["diameter"] - dim["nominal"]) <= _SIZE_TOLERANCE_MM

            base_conf = max(0.0, 1.0 - (distance / _MAX_DISTANCE_MM))
            if size_match:
                confidence = min(1.0, base_conf + _SIZE_MATCH_BOOST)
            else:
                confidence = base_conf * _SIZE_MISMATCH_PENALTY

            if confidence < _MIN_CONFIDENCE:
                continue

            candidates.append({
                "feature_id": feat["feature_id"],
                "dimension_id": dim["id"],
                "link_type": "diameter",
                "confidence": round(confidence, 4),
                "quality": _quality_label(confidence),
                "distance_mm": round(distance, 3),
            })

    # ── 4. Greedy one-to-one assignment (best confidence first) ──────
    candidates.sort(key=lambda c: -c["confidence"])

    assigned_features = set()
    assigned_dimensions = set()
    links = []

    for cand in candidates:
        fid = cand["feature_id"]
        did = cand["dimension_id"]

        if fid in assigned_features or did in assigned_dimensions:
            continue

        assigned_features.add(fid)
        assigned_dimensions.add(did)
        links.append(cand)

    return links


# ── Helpers ──────────────────────────────────────────────────────────

def _extract_nominal(dim: dict) -> float | None:
    """Extract the nominal diameter value from a dimension dict."""
    value = dim.get("value")
    if value is None:
        return None

    if isinstance(value, (int, float)):
        return float(value)

    if isinstance(value, dict):
        nominal = value.get("nominal")
        if nominal is not None:
            return float(nominal)

    return None


def _extract_position(dim: dict) -> tuple[float, float] | None:
    """Extract (x, y) position from a dimension dict.

    Falls back to bbox center if position is missing.
    """
    pos = dim.get("position")

    if isinstance(pos, dict):
        x = pos.get("x")
        y = pos.get("y")
        if x is not None and y is not None:
            return (float(x), float(y))

    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        return (float(pos[0]), float(pos[1]))

    # Fallback: derive center from bbox
    bbox = dim.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) >= 4:
        return (
            (float(bbox[0]) + float(bbox[2])) / 2,
            (float(bbox[1]) + float(bbox[3])) / 2,
        )

    return None


def _quality_label(confidence: float) -> str:
    """Map confidence score to a human-readable quality label."""
    if confidence > 0.8:
        return "high"
    if confidence > 0.5:
        return "medium"
    return "low"
