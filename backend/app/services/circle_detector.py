"""
Circle detection from cubic bezier arcs extracted from PDF vectors.

CAD systems export circles as sets of cubic bezier quarter-arcs
(typically 4 arcs × 90° = 360°). This module groups arcs by their
estimated center and radius, checks angular coverage, and emits
circle entities for groups that span a full revolution.
"""

import math
from collections import defaultdict


_CENTER_TOLERANCE = 1.0    # mm — max distance between arc centers to group
_RADIUS_TOLERANCE = 1.0    # mm — max radius difference to group
_MIN_COVERAGE_DEG = 350.0  # degrees — minimum arc coverage to call it a circle
_DEDUP_TOLERANCE = 1.5     # mm — distance between centers to consider duplicate


def detect_circles(arcs: list[dict]) -> list[dict]:
    """
    Group arcs into full circles.

    For each arc, estimate its center and radius from the cubic bezier
    control points. Group arcs with matching center/radius, compute
    total angular coverage, and emit a circle if coverage ≥ 350°.

    Args:
        arcs: List of arc dicts (normalized to mm) with keys
              p1, c1, c2, p2, and optionally style/color/width.

    Returns:
        List of circle dicts:
            center:      {"x": float, "y": float}
            radius:      float (mm)
            arc_count:   int — number of source arcs
            coverage_deg: float — total angular span
            style:       str — inherited from source arcs
            color:       list | None
            width:       float
    """
    # ── 1. Estimate center + radius for every arc ─────────────────────
    arc_data = []
    for i, arc in enumerate(arcs):
        center, radius = _estimate_center_radius(arc)
        if center is None or radius is None or radius <= 0:
            continue
        arc_data.append((i, center, radius))

    # ── 2. Group arcs by approximate center + radius ──────────────────
    groups = _group_arcs(arc_data)

    # ── 3. For each group, compute angular coverage ───────────────────
    circles = []
    for group in groups:
        indices = [g[0] for g in group]
        centers = [g[1] for g in group]
        radii = [g[2] for g in group]

        avg_cx = sum(c[0] for c in centers) / len(centers)
        avg_cy = sum(c[1] for c in centers) / len(centers)
        avg_r = sum(radii) / len(radii)

        coverage = _compute_angular_coverage(
            [arcs[i] for i in indices],
            (avg_cx, avg_cy),
        )

        if coverage < _MIN_COVERAGE_DEG:
            continue

        # Inherit style from the majority of source arcs
        source_arcs = [arcs[i] for i in indices]
        style = _majority_style(source_arcs)
        color = source_arcs[0].get("color")
        width = source_arcs[0].get("width", 0)

        circles.append({
            "center": {"x": round(avg_cx, 3), "y": round(avg_cy, 3)},
            "radius": round(avg_r, 3),
            "arc_count": len(indices),
            "coverage_deg": round(coverage, 1),
            "style": style,
            "color": color,
            "width": width,
        })

    # ── 4. De-duplicate overlapping circles ───────────────────────────
    circles = _deduplicate(circles)

    return circles


# ── Arc geometry helpers ──────────────────────────────────────────────

def _estimate_center_radius(arc: dict):
    """
    Estimate the center and radius of a circular arc represented
    as a cubic bezier.

    Uses the tangent-normal intersection method:
    the tangent at p1 is along p1→c1, at p2 along c2→p2.
    Normals at these points intersect at the circle center.
    """
    p1x, p1y = arc["p1"]["x"], arc["p1"]["y"]
    c1x, c1y = arc["c1"]["x"], arc["c1"]["y"]
    c2x, c2y = arc["c2"]["x"], arc["c2"]["y"]
    p2x, p2y = arc["p2"]["x"], arc["p2"]["y"]

    # Tangent vectors at endpoints
    t1x, t1y = c1x - p1x, c1y - p1y
    t2x, t2y = p2x - c2x, p2y - c2y

    # Inward normals (perpendicular to tangent)
    n1x, n1y = -t1y, t1x
    n2x, n2y = -t2y, t2x

    # Intersect: p1 + s·n1 = p2 + t·n2
    denom = n1x * n2y - n1y * n2x
    if abs(denom) < 1e-10:
        return None, None

    dx = p2x - p1x
    dy = p2y - p1y
    s = (dx * n2y - dy * n2x) / denom

    cx = p1x + s * n1x
    cy = p1y + s * n1y
    r = math.hypot(p1x - cx, p1y - cy)

    return (cx, cy), r


def _group_arcs(arc_data: list[tuple]) -> list[list[tuple]]:
    """
    Group arc entries by proximity of center and radius.

    Uses a greedy merge: for each arc, find an existing group whose
    average center/radius is within tolerance, or start a new group.
    """
    groups: list[list[tuple]] = []
    group_stats: list[tuple] = []  # (avg_cx, avg_cy, avg_r, count)

    for entry in arc_data:
        _, center, radius = entry
        merged = False

        for gi, (gcx, gcy, gr, gc) in enumerate(group_stats):
            dist = math.hypot(center[0] - gcx, center[1] - gcy)
            if dist <= _CENTER_TOLERANCE and abs(radius - gr) <= _RADIUS_TOLERANCE:
                groups[gi].append(entry)
                # Update running average
                new_count = gc + 1
                new_cx = (gcx * gc + center[0]) / new_count
                new_cy = (gcy * gc + center[1]) / new_count
                new_r = (gr * gc + radius) / new_count
                group_stats[gi] = (new_cx, new_cy, new_r, new_count)
                merged = True
                break

        if not merged:
            groups.append([entry])
            group_stats.append((center[0], center[1], radius, 1))

    return groups


def _compute_angular_coverage(arcs: list[dict], center: tuple) -> float:
    """
    Compute total unique angular coverage of arcs around a center.

    Converts each arc's start/end points to angles, merges overlapping
    ranges, and returns total span in degrees.
    """
    cx, cy = center
    intervals = []

    for arc in arcs:
        a1 = math.atan2(arc["p1"]["y"] - cy, arc["p1"]["x"] - cx)
        a2 = math.atan2(arc["p2"]["y"] - cy, arc["p2"]["x"] - cx)

        # Normalize span to positive direction
        span = a2 - a1
        while span < 0:
            span += 2 * math.pi
        while span > 2 * math.pi:
            span -= 2 * math.pi

        # Use the shorter arc (≤ π for quarter arcs)
        if span > math.pi:
            span = 2 * math.pi - span
            a1, a2 = a2, a1

        # Normalize a1 to [0, 2π)
        a1 = a1 % (2 * math.pi)
        a2 = a1 + span

        intervals.append((a1, a2))

    # Merge overlapping intervals
    merged = _merge_intervals(intervals)
    total = sum(hi - lo for lo, hi in merged)

    return math.degrees(total)


def _merge_intervals(intervals: list[tuple]) -> list[tuple]:
    """Merge overlapping (lo, hi) intervals."""
    if not intervals:
        return []

    sorted_iv = sorted(intervals, key=lambda x: x[0])
    merged = [sorted_iv[0]]

    for lo, hi in sorted_iv[1:]:
        prev_lo, prev_hi = merged[-1]
        if lo <= prev_hi + 0.01:  # small tolerance for floating errors
            merged[-1] = (prev_lo, max(prev_hi, hi))
        else:
            merged.append((lo, hi))

    return merged


def _majority_style(arcs: list[dict]) -> str:
    """Return the most common style among a set of arcs."""
    counts: dict[str, int] = {}
    for arc in arcs:
        s = arc.get("style", "visible")
        counts[s] = counts.get(s, 0) + 1
    return max(counts, key=counts.get) if counts else "visible"


def _deduplicate(circles: list[dict]) -> list[dict]:
    """
    Remove duplicate circles (same center and radius within tolerance).

    Keeps the circle with the highest arc_count (most evidence).
    """
    # Sort by arc_count descending so the best-supported circle wins
    circles.sort(key=lambda c: -c["arc_count"])

    kept = []
    for circle in circles:
        cx = circle["center"]["x"]
        cy = circle["center"]["y"]
        r = circle["radius"]

        is_dup = False
        for existing in kept:
            dist = math.hypot(cx - existing["center"]["x"],
                              cy - existing["center"]["y"])
            if dist <= _DEDUP_TOLERANCE and abs(r - existing["radius"]) <= _RADIUS_TOLERANCE:
                is_dup = True
                break

        if not is_dup:
            kept.append(circle)

    return kept
