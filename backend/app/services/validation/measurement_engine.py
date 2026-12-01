"""
Phase 3 — Measurement engine.

Extracts measured values from detected features and patterns
for comparison against tolerance ranges by the validation engine.

Does NOT recompute geometry — reads values already computed by
feature_detector and pattern_detector.
"""


def compute_measurements(features: list, patterns: list) -> dict:
    """
    Collect measured values from features and patterns.

    Args:
        features: List of feature dicts from feature_detector.
        patterns: List of pattern dicts from pattern_detector.

    Returns:
        Dict with feature_measurements and pattern_measurements.
    """
    feature_measurements = {}
    for feat in features:
        if not feat:
            continue
        fid = feat.get("feature_id")
        if not fid:
            continue

        m = {"diameter": float(feat.get("diameter", 0))}

        center = feat.get("center")
        if center and len(center) >= 2:
            m["center_x"] = float(center[0])
            m["center_y"] = float(center[1])

        m["radius"] = float(feat.get("radius", 0))

        feature_measurements[fid] = m

    pattern_measurements = {}
    for pat in patterns:
        if not pat:
            continue
        pid = pat.get("pattern_id")
        if not pid:
            continue

        fids = pat.get("feature_ids", [])

        pattern_measurements[pid] = {
            "pcd": float(pat.get("pcd", 0)),
            "angular_spacing_deg": float(pat.get("angular_spacing_deg", 0)),
            "count": len(fids),
            "hole_diameter": float(pat.get("hole_diameter", 0)),
        }

    return {
        "feature_measurements": feature_measurements,
        "pattern_measurements": pattern_measurements,
    }
