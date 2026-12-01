"""
Phase 2 — Circular hole pattern (PCD) detection.

Groups hole features by diameter, then uses least-squares circle
fitting, scaled radius tolerance, and circular statistics to
identify bolt-circle / PCD patterns with confidence scoring.
"""

import math
from statistics import mean, stdev


_DIAMETER_TOLERANCE = 0.5   # mm — max difference to group holes by size
_ANGLE_STD_MAX = 3.0        # degrees — max circular std-dev of angular deltas
_MIN_GROUP_SIZE = 3          # minimum holes to form a pattern


def detect_hole_patterns(features: list) -> list[dict]:
    """
    Detect circular hole patterns (PCD) from hole features.

    Args:
        features: List of feature dicts from feature_detector.

    Returns:
        List of pattern dicts with pattern_id, type, count, pcd,
        center, hole_diameter, feature_ids, angular_spacing_deg,
        confidence.
    """
    holes = [f for f in features if f and f.get("type") == "hole"]
    if len(holes) < _MIN_GROUP_SIZE:
        return []

    # ── 1. Group holes by diameter ───────────────────────────────────
    diameter_groups = _group_by_diameter(holes)

    # ── 2. Check each group for PCD pattern ──────────────────────────
    patterns = []
    used_ids = set()
    pattern_idx = 0

    for group in diameter_groups:
        if len(group) < _MIN_GROUP_SIZE:
            continue

        available = [h for h in group if h["feature_id"] not in used_ids]
        if len(available) < _MIN_GROUP_SIZE:
            continue

        result = _check_circular_pattern(available)
        if result is None:
            continue

        center, pcd, spacing_deg, member_ids, confidence = result

        for fid in member_ids:
            used_ids.add(fid)

        patterns.append({
            "pattern_id": f"pcd_{pattern_idx}",
            "type": "hole_pattern",
            "count": len(member_ids),
            "pcd": round(pcd, 3),
            "center": [round(center[0], 3), round(center[1], 3)],
            "hole_diameter": round(available[0]["diameter"], 3),
            "feature_ids": member_ids,
            "angular_spacing_deg": round(spacing_deg, 2),
            "confidence": round(confidence, 4),
        })
        pattern_idx += 1

    return patterns


# ── Grouping ─────────────────────────────────────────────────────────

def _group_by_diameter(holes: list) -> list[list]:
    """Group holes by diameter within tolerance (greedy merge)."""
    groups: list[list] = []
    group_diams: list[float] = []

    for hole in sorted(holes, key=lambda h: h["diameter"]):
        d = hole["diameter"]
        merged = False
        for gi, gd in enumerate(group_diams):
            if abs(d - gd) <= _DIAMETER_TOLERANCE:
                groups[gi].append(hole)
                n = len(groups[gi])
                group_diams[gi] = (gd * (n - 1) + d) / n
                merged = True
                break
        if not merged:
            groups.append([hole])
            group_diams.append(d)

    return groups


# ── Least-squares circle fit (Kåsa method) ───────────────────────────

def _fit_circle(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """
    Fit a circle to 2D points using the Kåsa algebraic method.

    Returns (cx, cy, radius). Falls back to centroid if fit
    is degenerate.
    """
    n = len(points)
    if n < 3:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        cx, cy = mean(xs), mean(ys)
        r = mean(math.hypot(p[0] - cx, p[1] - cy) for p in points)
        return cx, cy, max(r, 0.001)

    # Build normal equations: A * [a, b, c]^T = d
    # where circle is x^2 + y^2 + ax + by + c = 0
    # center = (-a/2, -b/2), radius = sqrt(a^2/4 + b^2/4 - c)
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    sx2 = sum(p[0] ** 2 for p in points)
    sy2 = sum(p[1] ** 2 for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    sx3 = sum(p[0] ** 3 for p in points)
    sy3 = sum(p[1] ** 3 for p in points)
    sx2y = sum(p[0] ** 2 * p[1] for p in points)
    sxy2 = sum(p[0] * p[1] ** 2 for p in points)

    a11 = sx2 - sx * sx / n
    a12 = sxy - sx * sy / n
    a22 = sy2 - sy * sy / n

    b1 = 0.5 * (sx3 + sxy2 - sx * (sx2 + sy2) / n)
    b2 = 0.5 * (sx2y + sy3 - sy * (sx2 + sy2) / n)

    det = a11 * a22 - a12 * a12
    if abs(det) < 1e-12:
        # Degenerate — fall back to centroid
        cx, cy = sx / n, sy / n
        r = mean(math.hypot(p[0] - cx, p[1] - cy) for p in points)
        return cx, cy, max(r, 0.001)

    cx = (b1 * a22 - b2 * a12) / det
    cy = (a11 * b2 - a12 * b1) / det
    r = mean(math.hypot(p[0] - cx, p[1] - cy) for p in points)

    return cx, cy, max(r, 0.001)


# ── Circular statistics ──────────────────────────────────────────────

def _circular_std_deg(angles_deg: list[float]) -> float:
    """
    Compute circular standard deviation in degrees.

    Uses the mean resultant length R to compute circular dispersion,
    which correctly handles the 360°→0° wrap-around.
    """
    if len(angles_deg) < 2:
        return 0.0

    rads = [math.radians(a) for a in angles_deg]
    S = sum(math.sin(r) for r in rads) / len(rads)
    C = sum(math.cos(r) for r in rads) / len(rads)
    R = math.hypot(S, C)  # mean resultant length, 0..1

    # Circular variance = 1 - R, circular std = sqrt(-2 * ln(R))
    if R >= 1.0:
        return 0.0
    if R <= 0.0:
        return 180.0  # maximally dispersed

    return math.degrees(math.sqrt(-2.0 * math.log(R)))


# ── Pattern check ────────────────────────────────────────────────────

def _check_circular_pattern(holes: list) -> tuple | None:
    """
    Check if a set of same-diameter holes form a circular pattern.

    Uses least-squares circle fit instead of centroid, scaled radius
    tolerance, and circular statistics for angular uniformity.

    Returns (center, pcd, angular_spacing_deg, feature_ids, confidence)
    or None.
    """
    points = [(h["center"][0], h["center"][1]) for h in holes]

    # ── Circle fit ───────────────────────────────────────────────────
    cx, cy, fit_radius = _fit_circle(points)

    if fit_radius < 1.0:
        return None

    # ── Radius consistency (scaled tolerance) ────────────────────────
    radii = [math.hypot(h["center"][0] - cx, h["center"][1] - cy) for h in holes]
    avg_radius = mean(radii)
    radius_tol = max(0.5, 0.005 * avg_radius)  # 0.5mm or 0.5% of radius

    if len(radii) >= 2:
        radius_std = stdev(radii)
        if radius_std > radius_tol:
            return None
        radius_score = max(0.0, 1.0 - radius_std / radius_tol)
    else:
        radius_score = 1.0

    pcd = avg_radius * 2

    # ── Angular spacing ──────────────────────────────────────────────
    angles = [math.degrees(math.atan2(h["center"][1] - cy, h["center"][0] - cx))
              for h in holes]
    angles.sort()

    # Compute deltas
    deltas = []
    for i in range(len(angles)):
        next_i = (i + 1) % len(angles)
        delta = angles[next_i] - angles[i]
        if delta <= 0:
            delta += 360.0
        deltas.append(delta)

    # Check uniformity via circular std of deltas
    if len(deltas) >= 2:
        circ_std = _circular_std_deg(deltas)
        if circ_std > _ANGLE_STD_MAX:
            return None
        angle_score = max(0.0, 1.0 - circ_std / _ANGLE_STD_MAX)
    else:
        angle_score = 1.0

    spacing_deg = mean(deltas) if deltas else 0

    # ── Count bonus ──────────────────────────────────────────────────
    count = len(holes)
    count_score = min(1.0, count / 6.0)  # 6+ holes → full score

    # ── Combined confidence ──────────────────────────────────────────
    confidence = 0.4 * radius_score + 0.4 * angle_score + 0.2 * count_score

    feature_ids = [h["feature_id"] for h in holes]
    return (cx, cy), pcd, spacing_deg, feature_ids, confidence
