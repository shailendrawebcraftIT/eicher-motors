"""
Step 5 — Engineering Feature Comparison Engine.

Compares two normalized feature sets (master vs user) and detects
true engineering differences:
  - Modified features (field-level changes)
  - Missing features (in master but not user)
  - Added features (in user but not master)

Matching is semantic (by type + key attributes), NOT by ID or position.
"""

import copy

# ── Float comparison tolerance ───────────────────────────────────────────
_FLOAT_TOL = 0.001

# ── Severity rules ───────────────────────────────────────────────────────
_SEVERITY = {
    "hole_pattern": {
        "pcd": "critical",
        "count": "critical",
        "thread": "critical",
        "diameter": "major",
    },
    "iso_fit": {
        "fit_code": "major",
        "dimension": "major",
    },
    "diameter": {
        "value": "major",
    },
    "thread": {
        "value": "critical",
    },
    "gdt": {
        "tolerance": "critical",
        "datums": "major",
        "dimension": "major",
    },
    "datum": {
        "label": "critical",
    },
    "tolerance": {
        "upper": "critical",
        "lower": "critical",
        "nominal": "major",
        "subtype": "major",
    },
    "linear_dimension": {
        "value": "major",
        "tolerance_value": "major",
    },
}


def compare_features(master: dict, user: dict) -> dict:
    """
    Compare master and user normalized feature sets.

    Args:
        master: Normalized features from master drawing (Step 4 output).
        user:   Normalized features from user drawing (Step 4 output).

    Returns:
        Dict with "differences" list and "summary" counts.
    """
    master_features = master.get("features", [])
    user_features = user.get("features", [])

    differences = []

    # Group features by type
    master_by_type = _group_by_type(master_features)
    user_by_type = _group_by_type(user_features)

    all_types = set(master_by_type.keys()) | set(user_by_type.keys())

    for ftype in sorted(all_types):
        m_list = master_by_type.get(ftype, [])
        u_list = user_by_type.get(ftype, [])

        matcher = _MATCHERS.get(ftype, _match_generic)
        comparer = _COMPARERS.get(ftype, _compare_generic)

        # Match features semantically
        matched, unmatched_m, unmatched_u = _match_features(m_list, u_list, matcher)

        # Compare matched pairs
        for m_feat, u_feat in matched:
            diffs = comparer(m_feat, u_feat)
            differences.extend(diffs)

        # Missing features (in master, not in user)
        for m_feat in unmatched_m:
            severity = _missing_severity(ftype, m_feat)
            if severity:  # None means skip entirely
                differences.append({
                    "type": ftype,
                    "change": "missing",
                    "feature_id": m_feat.get("id"),
                    "detail": _feature_summary(m_feat),
                    "classification": m_feat.get("classification"),
                    "severity": severity,
                })

        # Added features (in user, not in master)
        for u_feat in unmatched_u:
            severity = _added_severity(ftype, u_feat)
            if severity:  # None means skip entirely
                differences.append({
                    "type": ftype,
                    "change": "added",
                    "feature_id": u_feat.get("id"),
                    "detail": _feature_summary(u_feat),
                    "classification": u_feat.get("classification"),
                    "severity": severity,
                })

    summary = {
        "total": len(differences),
        "critical": sum(1 for d in differences if d["severity"] == "critical"),
        "major": sum(1 for d in differences if d["severity"] == "major"),
        "minor": sum(1 for d in differences if d["severity"] == "minor"),
    }

    return {"differences": differences, "summary": summary}


# ═══════════════════════════════════════════════════════════════════════════
# Matching: pair features by engineering meaning, not by ID
# ═══════════════════════════════════════════════════════════════════════════

def _match_features(m_list, u_list, matcher):
    """
    Pair master and user features using a semantic matcher function.

    Returns:
        (matched_pairs, unmatched_master, unmatched_user)
    """
    matched = []
    used_u = set()
    unmatched_m = []

    for m in m_list:
        best_idx = None
        for i, u in enumerate(u_list):
            if i in used_u:
                continue
            if matcher(m, u):
                best_idx = i
                break
        if best_idx is not None:
            matched.append((m, u_list[best_idx]))
            used_u.add(best_idx)
        else:
            unmatched_m.append(m)

    unmatched_u = [u for i, u in enumerate(u_list) if i not in used_u]

    return matched, unmatched_m, unmatched_u


def _match_hole_pattern(m, u):
    """Match hole patterns by PCD value."""
    m_pcd = _dim_val(m.get("pcd"))
    u_pcd = _dim_val(u.get("pcd"))
    if m_pcd is None or u_pcd is None:
        return False
    return abs(m_pcd - u_pcd) < _FLOAT_TOL


def _match_iso_fit(m, u):
    """Match ISO fits by dimension value."""
    m_dim = _dim_val(m.get("dimension"))
    u_dim = _dim_val(u.get("dimension"))
    if m_dim is None or u_dim is None:
        return False
    # Match by dimension AND fit_code (same dimension can have multiple fits)
    return abs(m_dim - u_dim) < _FLOAT_TOL and m.get("fit_code") == u.get("fit_code")


def _match_thread(m, u):
    """Match threads by value string."""
    return m.get("value") == u.get("value")


def _match_diameter(m, u):
    """Match diameters by value."""
    m_val = _dim_val(m.get("value"))
    u_val = _dim_val(u.get("value"))
    if m_val is None or u_val is None:
        return False
    return abs(m_val - u_val) < _FLOAT_TOL


def _match_generic(m, u):
    """Fallback: match by type + all key values."""
    return m.get("type") == u.get("type")


def _match_gdt(m, u):
    """Match GD&T features by symbol + tolerance value + datums."""
    if m.get("symbol") != u.get("symbol"):
        return False
    m_tol = _dim_val(m.get("tolerance"))
    u_tol = _dim_val(u.get("tolerance"))
    if not _floats_equal(m_tol, u_tol):
        return False
    return sorted(m.get("datums", [])) == sorted(u.get("datums", []))


def _match_datum(m, u):
    """Match datums by label."""
    return m.get("label") == u.get("label")


def _match_tolerance(m, u):
    """Match tolerances by subtype + nominal value."""
    if m.get("subtype") != u.get("subtype"):
        return False
    m_nom = _dim_val(m.get("nominal"))
    u_nom = _dim_val(u.get("nominal"))
    return _floats_equal(m_nom, u_nom)


def _match_linear_dimension(m, u):
    """Match linear dimensions by value (classification may differ between PDFs)."""
    m_val = _dim_val(m.get("value"))
    u_val = _dim_val(u.get("value"))
    if m_val is None or u_val is None:
        return False
    return abs(m_val - u_val) < _FLOAT_TOL


_MATCHERS = {
    "hole_pattern": _match_hole_pattern,
    "iso_fit": _match_iso_fit,
    "thread": _match_thread,
    "diameter": _match_diameter,
    "gdt": _match_gdt,
    "datum": _match_datum,
    "tolerance": _match_tolerance,
    "linear_dimension": _match_linear_dimension,
}


# ═══════════════════════════════════════════════════════════════════════════
# Comparison: detect field-level differences in matched pairs
# ═══════════════════════════════════════════════════════════════════════════

def _compare_hole_pattern(m, u):
    """Compare two matched hole patterns field by field."""
    diffs = []
    ftype = "hole_pattern"

    # Count
    if m.get("count") != u.get("count"):
        diffs.append(_diff(ftype, "count", m.get("count"), u.get("count"), m, u))

    # Diameter
    m_dia = _dim_val(m.get("diameter"))
    u_dia = _dim_val(u.get("diameter"))
    if not _floats_equal(m_dia, u_dia):
        diffs.append(_diff(ftype, "diameter", m_dia, u_dia, m, u))

    # PCD (already matched by PCD, but check for small changes)
    m_pcd = _dim_val(m.get("pcd"))
    u_pcd = _dim_val(u.get("pcd"))
    if not _floats_equal(m_pcd, u_pcd):
        diffs.append(_diff(ftype, "pcd", m_pcd, u_pcd, m, u))

    # Thread
    if m.get("thread") != u.get("thread"):
        diffs.append(_diff(ftype, "thread", m.get("thread"), u.get("thread"), m, u))

    return diffs


def _compare_iso_fit(m, u):
    """Compare two matched ISO fits."""
    diffs = []
    ftype = "iso_fit"

    # Fit code
    if m.get("fit_code") != u.get("fit_code"):
        diffs.append(_diff(ftype, "fit_code", m.get("fit_code"), u.get("fit_code"), m, u))

    # Dimension
    m_dim = _dim_val(m.get("dimension"))
    u_dim = _dim_val(u.get("dimension"))
    if not _floats_equal(m_dim, u_dim):
        diffs.append(_diff(ftype, "dimension", m_dim, u_dim, m, u))

    return diffs


def _compare_thread(m, u):
    """Compare two matched threads."""
    diffs = []
    if m.get("value") != u.get("value"):
        diffs.append(_diff("thread", "value", m.get("value"), u.get("value"), m, u))
    return diffs


def _compare_diameter(m, u):
    """Compare two matched diameters."""
    diffs = []
    m_val = _dim_val(m.get("value"))
    u_val = _dim_val(u.get("value"))
    if not _floats_equal(m_val, u_val):
        diffs.append(_diff("diameter", "value", m_val, u_val, m, u))
    return diffs


def _compare_generic(m, u):
    """Fallback comparison."""
    return []


def _compare_gdt(m, u):
    """Compare two matched GD&T features."""
    diffs = []
    ftype = "gdt"

    m_tol = _dim_val(m.get("tolerance"))
    u_tol = _dim_val(u.get("tolerance"))
    if not _floats_equal(m_tol, u_tol):
        diffs.append(_diff(ftype, "tolerance", m_tol, u_tol, m, u))

    if sorted(m.get("datums", [])) != sorted(u.get("datums", [])):
        diffs.append(_diff(ftype, "datums", m.get("datums"), u.get("datums"), m, u))

    m_dim = _dim_val(m.get("dimension"))
    u_dim = _dim_val(u.get("dimension"))
    if not _floats_equal(m_dim, u_dim):
        diffs.append(_diff(ftype, "dimension", m_dim, u_dim, m, u))

    return diffs


def _compare_datum(m, u):
    """Compare two matched datums."""
    diffs = []
    if m.get("label") != u.get("label"):
        diffs.append(_diff("datum", "label", m.get("label"), u.get("label"), m, u))
    return diffs


def _compare_tolerance(m, u):
    """Compare two matched tolerances."""
    diffs = []
    ftype = "tolerance"

    if not _floats_equal(m.get("upper"), u.get("upper")):
        diffs.append(_diff(ftype, "upper", m.get("upper"), u.get("upper"), m, u))

    if not _floats_equal(m.get("lower"), u.get("lower")):
        diffs.append(_diff(ftype, "lower", m.get("lower"), u.get("lower"), m, u))

    m_nom = _dim_val(m.get("nominal"))
    u_nom = _dim_val(u.get("nominal"))
    if not _floats_equal(m_nom, u_nom):
        diffs.append(_diff(ftype, "nominal", m_nom, u_nom, m, u))

    return diffs


def _compare_linear_dimension(m, u):
    """Compare two matched linear dimensions."""
    diffs = []
    ftype = "linear_dimension"

    m_val = _dim_val(m.get("value"))
    u_val = _dim_val(u.get("value"))
    if not _floats_equal(m_val, u_val):
        diffs.append(_diff(ftype, "value", m_val, u_val, m, u))

    m_tol = _dim_val(m.get("tolerance_value"))
    u_tol = _dim_val(u.get("tolerance_value"))
    if not _floats_equal(m_tol, u_tol):
        diffs.append(_diff(ftype, "tolerance_value", m_tol, u_tol, m, u))

    return diffs


_COMPARERS = {
    "hole_pattern": _compare_hole_pattern,
    "iso_fit": _compare_iso_fit,
    "thread": _compare_thread,
    "diameter": _compare_diameter,
    "gdt": _compare_gdt,
    "datum": _compare_datum,
    "tolerance": _compare_tolerance,
    "linear_dimension": _compare_linear_dimension,
}


# ═══════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════

def _missing_severity(ftype: str, feat: dict) -> str | None:
    """Determine severity for a missing feature, or None to skip."""
    if ftype == "linear_dimension":
        cls = feat.get("classification", "reference")
        if cls == "functional":
            return "critical"
        # Reference dimensions: flag as minor (could be real change or view noise)
        return "minor"
    # All other types: missing is always critical
    return "critical"


def _added_severity(ftype: str, feat: dict) -> str | None:
    """Determine severity for an added feature, or None to skip."""
    if ftype == "linear_dimension":
        cls = feat.get("classification", "reference")
        if cls == "functional":
            return "major"
        # Reference dimensions: flag as minor (could be real change or view noise)
        return "minor"
    # All other types: added is major
    return "major"


def _group_by_type(features):
    """Group features list into dict keyed by type."""
    groups = {}
    for f in features:
        ftype = f.get("type", "unknown")
        groups.setdefault(ftype, []).append(f)
    return groups


def _dim_val(v):
    """Extract numeric value from a dimension dict or raw value."""
    if v is None:
        return None
    if isinstance(v, dict):
        return v.get("value")
    return v


def _floats_equal(a, b):
    """Compare two floats (or Nones) with tolerance."""
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(a - b) < _FLOAT_TOL


def _diff(ftype, field, master_val, user_val, m_feat, u_feat):
    """Build a difference record."""
    severity = _SEVERITY.get(ftype, {}).get(field, "minor")
    return {
        "type": ftype,
        "change": "modified",
        "field": field,
        "master": master_val,
        "user": user_val,
        "master_id": m_feat.get("id"),
        "user_id": u_feat.get("id"),
        "severity": severity,
    }


def _feature_summary(f):
    """Human-readable one-liner for a feature."""
    ftype = f.get("type", "unknown")
    if ftype == "hole_pattern":
        pcd = _dim_val(f.get("pcd"))
        return f"{f.get('count')} holes PCD {pcd} thread={f.get('thread')}"
    elif ftype == "iso_fit":
        return f"{f.get('raw', '')} ({f.get('fit_code')})"
    elif ftype == "thread":
        return f"Thread {f.get('value')}"
    elif ftype == "diameter":
        return f"Ø{_dim_val(f.get('value'))}"
    elif ftype == "gdt":
        return f"{f.get('symbol')} tol={_dim_val(f.get('tolerance'))} datums={f.get('datums')}"
    elif ftype == "datum":
        return f"Datum {f.get('label')}"
    elif ftype == "tolerance":
        return f"{f.get('subtype')} nom={_dim_val(f.get('nominal'))} +{f.get('upper')}/{f.get('lower')}"
    elif ftype == "linear_dimension":
        return f"Dim {_dim_val(f.get('value'))}mm"
    return str(f)


# ═══════════════════════════════════════════════════════════════════════════
# Test block
# ═══════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    import json

    print(f"\n{'='*60}")
    print("  Step 5: Comparison Engine — Test Suite")
    print(f"{'='*60}\n")

    # ── Base feature set (Master) ────────────────────────────────────
    master = {"features": [
        {
            "id": "HP_1", "type": "hole_pattern", "count": 8,
            "diameter": None,
            "pcd": {"value": 130.0, "unit": "mm"},
            "thread": "M8x1.25", "confidence": "high", "source": "text",
        },
        {
            "id": "HP_2", "type": "hole_pattern", "count": 10,
            "diameter": {"value": 22.5, "unit": "mm"},
            "pcd": {"value": 335.0, "unit": "mm"},
            "thread": None, "confidence": "high", "source": "text",
        },
        {
            "id": "FIT_1", "type": "iso_fit",
            "dimension": {"value": 100.0, "unit": "mm"},
            "fit_code": "H8", "raw": "100H8",
            "confidence": "high", "source": "text",
        },
        {
            "id": "FIT_2", "type": "iso_fit",
            "dimension": {"value": 281.0, "unit": "mm"},
            "fit_code": "h8", "raw": "281h8",
            "confidence": "high", "source": "text",
        },
    ]}

    results = {}

    # ── Case 1: No change (identical) ────────────────────────────────
    user_same = copy.deepcopy(master)
    r1 = compare_features(master, user_same)
    results["Case 1 — No change"] = r1["summary"]["total"] == 0
    print(f"  Case 1 — No change:        {r1['summary']}")

    # ── Case 2: Hole count change (10 → 8) ───────────────────────────
    user_count = copy.deepcopy(master)
    user_count["features"][1]["count"] = 8
    r2 = compare_features(master, user_count)
    results["Case 2 — Count change"] = (
        r2["summary"]["total"] == 1
        and r2["differences"][0]["field"] == "count"
        and r2["differences"][0]["severity"] == "critical"
    )
    print(f"  Case 2 — Count change:     {r2['summary']}")
    for d in r2["differences"]:
        print(f"    -> {d['field']}: {d['master']} → {d['user']} [{d['severity']}]")

    # ── Case 3: PCD change (335 → 330) ───────────────────────────────
    # Since matching is by PCD, a changed PCD means the feature is
    # missing + a new one is added (correct engineering behavior)
    user_pcd = copy.deepcopy(master)
    user_pcd["features"][1]["pcd"]["value"] = 330.0
    r3 = compare_features(master, user_pcd)
    results["Case 3 — PCD change"] = (
        r3["summary"]["total"] == 2  # missing + added
        and r3["summary"]["critical"] >= 1
    )
    print(f"  Case 3 — PCD change:       {r3['summary']}")
    for d in r3["differences"]:
        print(f"    -> {d['change']}: {d.get('detail', d.get('field', ''))}")

    # ── Case 4: Fit code change (H8 → R7) ────────────────────────────
    # fit_code is part of matching key, so changed fit_code = missing + added
    user_fit = copy.deepcopy(master)
    user_fit["features"][2]["fit_code"] = "R7"
    user_fit["features"][2]["raw"] = "100R7"
    r4 = compare_features(master, user_fit)
    results["Case 4 — Fit change"] = r4["summary"]["total"] >= 1
    print(f"  Case 4 — Fit change:       {r4['summary']}")
    for d in r4["differences"]:
        print(f"    -> {d['change']}: {d.get('detail', d.get('field', ''))}")

    # ── Case 5: Reordered features (no false positives) ──────────────
    user_reorder = copy.deepcopy(master)
    user_reorder["features"] = list(reversed(user_reorder["features"]))
    r5 = compare_features(master, user_reorder)
    results["Case 5 — Reordered"] = r5["summary"]["total"] == 0
    print(f"  Case 5 — Reordered:        {r5['summary']}")

    # ── Case 6: Thread change (M8x1.25 → M10x1.5) ───────────────────
    user_thread = copy.deepcopy(master)
    user_thread["features"][0]["thread"] = "M10x1.5"
    r6 = compare_features(master, user_thread)
    results["Case 6 — Thread change"] = (
        r6["summary"]["total"] == 1
        and r6["differences"][0]["severity"] == "critical"
    )
    print(f"  Case 6 — Thread change:    {r6['summary']}")
    for d in r6["differences"]:
        print(f"    -> {d['field']}: {d['master']} → {d['user']} [{d['severity']}]")

    # ── Case 7: Feature missing ──────────────────────────────────────
    user_missing = copy.deepcopy(master)
    user_missing["features"] = [f for f in user_missing["features"] if f["type"] != "hole_pattern" or f["count"] != 10]
    r7 = compare_features(master, user_missing)
    results["Case 7 — Feature missing"] = (
        r7["summary"]["total"] == 1
        and r7["differences"][0]["change"] == "missing"
        and r7["differences"][0]["severity"] == "critical"
    )
    print(f"  Case 7 — Feature missing:  {r7['summary']}")
    for d in r7["differences"]:
        print(f"    -> {d['change']}: {d.get('detail', '')}")

    # ── Summary ──────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print("  Test Results:")
    all_pass = True
    for name, passed in results.items():
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_pass = False
        print(f"    [{status}] {name}")
    print(f"\n  Overall: {'ALL PASS' if all_pass else 'SOME FAILED'}")
    print(f"{'='*60}\n")
