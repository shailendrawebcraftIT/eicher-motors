"""
Geometry-Text Fusion Layer
===========================
Maps text dimensions to their nearest geometric features (holes, circles).
Creates complete engineering features where geometry defines position
and text provides the dimension value.

This is the bridge between:
  - Geometry layer (OpenCV/vector): holes, circles, edges → stable positions
  - Text layer (PyMuPDF): dimension values, tolerances → engineering meaning
"""

import re
import math
import logging

logger = logging.getLogger(__name__)


def _is_valid_dimension_text(text_content):
    """Check if text content is a valid engineering dimension (not a standard reference, note, etc.)."""
    if not text_content:
        return False
    t = text_content.strip()

    # Reject standards references (IS1865, 81-2021, etc.)
    if re.match(r'^(IS|BS|DIN|ASTM|EN)\d', t, re.IGNORECASE):
        return False
    if re.match(r'^\d{2,4}-\d{4}', t):  # 81-2021 pattern
        return False

    # Reject text with too many letters (notes, descriptions)
    alpha = sum(1 for c in t if c.isalpha())
    digit = sum(1 for c in t if c.isdigit())
    if alpha > 4 and alpha > digit:
        return False

    # Reject long text
    if len(t) > 20:
        return False

    return True


def fuse_geometry_and_text(features, dimensions, search_radius_px=150):
    """
    Attach text dimensions to their nearest geometric features.

    Args:
        features: List of geometric features from detect_features()
                  Each has: type, center, radius, x_px, y_px, feature_id
        dimensions: List of text dimensions from dimension_extractor
                    Each has: type, value, x_px, y_px, text, tolerance

    Returns:
        List of fused engineering features with geometry positions + text values
    """
    # Separate holes from dimension text
    holes = [f for f in features if f.get("type") == "hole"]
    dim_texts = [d for d in dimensions if d.get("type") in ("dimension", "diameter", "radius", "thread")]

    fused = []
    used_texts = set()

    for hole in holes:
        hx = hole.get("x_px", 0)
        hy = hole.get("y_px", 0)
        center_mm = hole.get("center", [0, 0])
        radius_mm = hole.get("radius", 0)

        # Find nearest dimension text to this hole
        best_text = None
        best_dist = search_radius_px + 1

        for i, dt in enumerate(dim_texts):
            if i in used_texts:
                continue
            if not _is_valid_dimension_text(dt.get("text", "")):
                continue

            tx = dt.get("x_px", 0)
            ty = dt.get("y_px", 0)
            dist = math.sqrt((hx - tx) ** 2 + (hy - ty) ** 2)

            if dist < best_dist:
                best_dist = dist
                best_text = (i, dt)

        # Build fused feature — geometry defines position, text provides value
        # Skip implausibly large circles (likely border/frame detections, not holes)
        diameter_mm = round(radius_mm * 2, 3)
        if diameter_mm > 500:
            continue

        fused_feature = {
            "feature_id": hole.get("feature_id"),
            "type": "hole",
            "center_mm": center_mm,
            "radius_mm": radius_mm,
            "diameter_mm": diameter_mm,
            # Pixel coordinates from geometry (stable, accurate)
            "x_px": hx,
            "y_px": hy,
            # Text attachment
            "dimension_value": None,
            "dimension_text": None,
            "tolerance": None,
            "text_distance_px": None,
        }

        if best_text and best_dist <= search_radius_px:
            idx, dt = best_text
            used_texts.add(idx)
            fused_feature["dimension_value"] = dt.get("value")
            fused_feature["dimension_text"] = dt.get("text")
            fused_feature["tolerance"] = dt.get("tolerance")
            fused_feature["text_distance_px"] = round(best_dist, 1)

        fused.append(fused_feature)

    # Also include unattached text dimensions (no nearby geometry)
    # These are standalone dimensions like linear measurements
    for i, dt in enumerate(dim_texts):
        if i in used_texts:
            continue
        if not _is_valid_dimension_text(dt.get("text", "")):
            continue

        tx = dt.get("x_px", 0)
        ty = dt.get("y_px", 0)
        val = dt.get("value")

        # Filter noise: skip if no valid coordinates
        if tx == 0 and ty == 0:
            continue

        fused.append({
            "feature_id": f"dim_standalone_{i}",
            "type": dt.get("type", "dimension"),
            "center_mm": None,
            "radius_mm": None,
            "diameter_mm": None,
            "x_px": tx,
            "y_px": ty,
            "dimension_value": val,
            "dimension_text": dt.get("text"),
            "tolerance": dt.get("tolerance"),
            "text_distance_px": None,
        })

    logger.info(f"Fusion: {len(holes)} holes + {len(dim_texts)} texts → {len(fused)} fused features ({len(used_texts)} attached)")

    return fused


def normalize_fused_features(fused_features):
    """
    Convert fused features into comparison-ready format.
    Geometry provides position, text provides engineering values.

    Returns:
        Dict with holes[], threads[], key_dimensions[] for compare_features()
    """
    holes = []
    threads = []
    key_dimensions = []

    for f in fused_features:
        if f["type"] == "hole":
            # Geometry diameter is ground truth for holes — text is secondary context
            diameter = f.get("diameter_mm", 0) or f.get("dimension_value", 0)
            # Skip implausibly large diameters
            try:
                if float(diameter) > 500:
                    continue
            except (ValueError, TypeError):
                pass
            holes.append({
                "diameter": diameter,
                "count": 1,
                "pcd": 0,
                "tolerance": f.get("tolerance"),
                "thread": None,
                "x_px": f.get("x_px", 0),
                "y_px": f.get("y_px", 0),
                "center_mm": f.get("center_mm"),
                "radius_mm": f.get("radius_mm", 0),
            })
        else:
            # Standalone dimension (linear, diameter text, radius text, thread)
            val = f.get("dimension_value")
            if val is None:
                continue

            try:
                v = float(val)
            except (ValueError, TypeError):
                continue

            # Apply same noise filters as before
            if v < 0.5 or v > 999:
                continue
            if v == int(v) and 2000 <= int(v) <= 2099:
                continue
            if v == int(v) and v <= 9:
                continue

            x_px = f.get("x_px", 0)
            y_px = f.get("y_px", 0)
            if x_px == 0 and y_px == 0:
                continue

            dim_type = f["type"]
            feature_name = f"{dim_type}_{int(x_px)}_{int(y_px)}"

            key_dimensions.append({
                "feature": feature_name,
                "value": round(v, 2),
                "type": dim_type,
                "tolerance": f.get("tolerance"),
                "x_px": x_px,
                "y_px": y_px,
            })

    return {
        "holes": holes,
        "threads": threads,
        "key_dimensions": key_dimensions,
    }
