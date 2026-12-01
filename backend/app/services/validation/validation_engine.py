"""
Phase 3 — Validation engine.

Compares expected values (from dimensions + tolerance ranges) with
measured values (from geometry) to produce PASS / FAIL / WARNING
verdicts with severity, direction, and summary statistics.
"""


_PCD_TOLERANCE_MM = 1.0
_ANGLE_TOLERANCE_DEG = 2.0
_WARNING_MARGIN = 0.1  # 10% of tolerance band triggers WARNING

_SEVERITY_MAP = {
    "diameter": "CRITICAL",
    "pcd": "CRITICAL",
    "count": "CRITICAL",
    "angular_spacing": "MAJOR",
    "radius": "MAJOR",
    "linear": "MAJOR",
    "thread": "CRITICAL",
    "chamfer": "MINOR",
    "angular": "MINOR",
}


def validate_all(
    classified_dimensions: list,
    linked_features: list,
    pattern_links: list,
    measurements: dict,
) -> dict:
    """
    Run validation across all linked features and patterns.

    Returns dict with feature_validations, pattern_validations,
    and summary counts.
    """
    feature_vals = _validate_features(
        classified_dimensions, linked_features, measurements
    )
    pattern_vals = _validate_patterns(
        pattern_links, measurements
    )

    all_results = feature_vals + pattern_vals
    summary = {
        "total": len(all_results),
        "pass": sum(1 for r in all_results if r["status"] == "PASS"),
        "warning": sum(1 for r in all_results if r["status"] == "WARNING"),
        "fail": sum(1 for r in all_results if r["status"] == "FAIL"),
    }

    return {
        "summary": summary,
        "feature_validations": feature_vals,
        "pattern_validations": pattern_vals,
    }


# ── Feature validation ───────────────────────────────────────────────

def _validate_features(
    classified_dimensions: list,
    linked_features: list,
    measurements: dict,
) -> list[dict]:
    dim_lookup = {}
    for dim in classified_dimensions:
        did = dim.get("id")
        if did:
            dim_lookup[did] = dim

    feat_meas = measurements.get("feature_measurements", {})
    results = []

    for link in linked_features:
        fid = link.get("feature_id")
        did = link.get("dimension_id")
        if not fid or not did:
            continue

        dim = dim_lookup.get(did)
        if dim is None:
            continue

        tol = dim.get("tolerance_range")
        if not tol:
            continue

        min_val = tol.get("min")
        max_val = tol.get("max")
        if min_val is None or max_val is None:
            continue

        fm = feat_meas.get(fid)
        if fm is None:
            continue

        measured = fm.get("diameter")
        if measured is None:
            continue

        dim_type = dim.get("type", "diameter")
        link_quality = link.get("quality", "high")
        status, deviation, direction = _check_value(measured, min_val, max_val)

        # Confidence × Validation fusion: downgrade FAIL on weak links
        reason = None
        if link_quality == "low" and status == "FAIL":
            status = "WARNING"
            reason = "Low-confidence link"
        elif link_quality == "medium" and status == "FAIL":
            reason = "Medium-confidence link"

        # Tolerance-aware intensity (0..1, how far from boundary)
        band = max_val - min_val if max_val > min_val else 1e-6
        boundary_ratio = round(min(abs(deviation) / band, 2.0), 4) if abs(deviation) > 0 else 0.0

        entry = {
            "feature_id": fid,
            "dimension_id": did,
            "type": dim_type,
            "expected": {"min": min_val, "max": max_val},
            "measured": round(measured, 4),
            "status": status,
            "severity": _SEVERITY_MAP.get(dim_type, "MAJOR"),
            "deviation": round(abs(deviation), 4),
            "direction": direction,
            "link_quality": link_quality,
            "boundary_ratio": boundary_ratio,
        }
        if reason:
            entry["reason"] = reason
        results.append(entry)

    return results


# ── Pattern validation ───────────────────────────────────────────────

def _validate_patterns(
    pattern_links: list,
    measurements: dict,
) -> list[dict]:
    pat_meas = measurements.get("pattern_measurements", {})
    results = []

    for plink in pattern_links:
        pid = plink.get("pattern_id")
        if not pid:
            continue

        pm = pat_meas.get(pid)
        if pm is None:
            continue

        # (A) PCD
        pcd_expected = plink.get("pcd_value_matched")
        pcd_measured = pm.get("pcd")
        if pcd_expected is not None and pcd_measured is not None:
            status, deviation, direction = _check_value(
                pcd_measured,
                pcd_expected - _PCD_TOLERANCE_MM,
                pcd_expected + _PCD_TOLERANCE_MM,
            )
            band = 2 * _PCD_TOLERANCE_MM
            br = round(min(abs(deviation) / band, 2.0), 4) if abs(deviation) > 0 else 0.0
            results.append({
                "pattern_id": pid,
                "type": "pcd",
                "expected": float(pcd_expected),
                "measured": round(pcd_measured, 3),
                "status": status,
                "severity": "CRITICAL",
                "deviation": round(abs(deviation), 3),
                "direction": direction,
                "boundary_ratio": br,
            })

        # (B) Count
        count_expected = plink.get("count_value_matched")
        count_measured = pm.get("count")
        if count_expected is not None and count_measured is not None:
            ce, cm = int(count_expected), int(count_measured)
            diff = cm - ce
            results.append({
                "pattern_id": pid,
                "type": "count",
                "expected": ce,
                "measured": cm,
                "status": "PASS" if cm == ce else "FAIL",
                "severity": "CRITICAL",
                "deviation": abs(diff),
                "direction": "OVER" if diff > 0 else "UNDER" if diff < 0 else "NOMINAL",
            })

        # (C) Angular spacing
        count_for_angle = count_expected or pm.get("count")
        angle_measured = pm.get("angular_spacing_deg")
        if count_for_angle and count_for_angle > 0 and angle_measured is not None:
            angle_expected = 360.0 / float(count_for_angle)
            status, deviation, direction = _check_value(
                angle_measured,
                angle_expected - _ANGLE_TOLERANCE_DEG,
                angle_expected + _ANGLE_TOLERANCE_DEG,
            )
            results.append({
                "pattern_id": pid,
                "type": "angular_spacing",
                "expected": round(angle_expected, 2),
                "measured": round(angle_measured, 2),
                "status": status,
                "severity": "MAJOR",
                "deviation": round(abs(deviation), 2),
                "direction": direction,
            })

    return results


# ── Core check ───────────────────────────────────────────────────────

def _check_value(
    measured: float,
    min_val: float,
    max_val: float,
) -> tuple[str, float, str]:
    """
    Check measured value against min/max range.

    Returns (status, signed_deviation, direction).
    """
    if min_val <= measured <= max_val:
        band = max_val - min_val
        if band > 0:
            margin = band * _WARNING_MARGIN
            if measured < min_val + margin:
                return "WARNING", 0.0, "NOMINAL"
            if measured > max_val - margin:
                return "WARNING", 0.0, "NOMINAL"
        return "PASS", 0.0, "NOMINAL"

    if measured < min_val:
        return "FAIL", measured - min_val, "UNDER"
    return "FAIL", measured - max_val, "OVER"
