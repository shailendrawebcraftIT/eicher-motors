"""
Step 4 — Feature Normalization.

Standardizes grouped features (Step 3) into a canonical, comparison-ready form:
  - Assigns unique feature IDs (HP_1, FIT_1, etc.)
  - Converts all numeric values to float
  - Attaches units ("mm") to dimensional values
  - Enforces consistent schema per feature type
  - Sorts features deterministically
"""


# ── ID prefix per feature type ───────────────────────────────────────────
_ID_PREFIX = {
    "hole_pattern": "HP",
    "iso_fit": "FIT",
    "thread": "THR",
    "diameter": "DIA",
    "gdt": "GDT",
    "datum": "DAT",
    "tolerance": "TOL",
    "linear_dimension": "LDIM",
}


def normalize_features(grouped: dict) -> dict:
    """
    Normalize grouped features into canonical, diff-ready form.

    Args:
        grouped: Output from feature_grouper.group_features()

    Returns:
        Dict with "features" list — normalized, ID'd, sorted.
    """
    raw_features = grouped.get("features", [])

    # Sort first so IDs are stable: by type, then by key value
    sorted_features = sorted(raw_features, key=_sort_key)

    # Assign IDs and normalize each feature
    counters: dict[str, int] = {}
    normalized = []

    for f in sorted_features:
        ftype = f["type"]
        prefix = _ID_PREFIX.get(ftype, ftype.upper())
        counters[prefix] = counters.get(prefix, 0) + 1
        fid = f"{prefix}_{counters[prefix]}"

        norm = _normalize_feature(f, fid)
        normalized.append(norm)

    return {"features": normalized}


def _sort_key(f: dict) -> tuple:
    """Deterministic sort: type → primary value."""
    ftype = f.get("type", "")
    if ftype == "hole_pattern":
        return (0, _to_float(f.get("pcd")), _to_float(f.get("count")))
    elif ftype == "iso_fit":
        return (1, _to_float(f.get("dimension")), f.get("fit_code", ""))
    elif ftype == "thread":
        return (2, f.get("value", ""))
    elif ftype == "diameter":
        return (3, _to_float(f.get("value")))
    elif ftype == "gdt":
        return (4, f.get("symbol", ""), _to_float(f.get("tolerance")))
    elif ftype == "datum":
        return (5, f.get("label", ""))
    elif ftype == "tolerance":
        return (6, f.get("subtype", ""), _to_float(f.get("nominal")))
    elif ftype == "linear_dimension":
        return (7, _to_float(f.get("value")))
    return (9, 0)


def _normalize_feature(f: dict, fid: str) -> dict:
    """Dispatch to type-specific normalizer."""
    ftype = f["type"]
    if ftype == "hole_pattern":
        return _norm_hole_pattern(f, fid)
    elif ftype == "iso_fit":
        return _norm_iso_fit(f, fid)
    elif ftype == "thread":
        return _norm_thread(f, fid)
    elif ftype == "diameter":
        return _norm_diameter(f, fid)
    elif ftype == "gdt":
        return _norm_gdt(f, fid)
    elif ftype == "datum":
        return _norm_datum(f, fid)
    elif ftype == "tolerance":
        return _norm_tolerance(f, fid)
    elif ftype == "linear_dimension":
        return _norm_linear_dimension(f, fid)
    # Unknown type: pass through with ID
    return {"id": fid, **f}


def _norm_hole_pattern(f: dict, fid: str) -> dict:
    diameter = f.get("diameter")
    return {
        "id": fid,
        "type": "hole_pattern",
        "count": int(f.get("count", 0)),
        "diameter": _dim(diameter),
        "pcd": _dim(f.get("pcd")),
        "thread": f.get("thread"),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_iso_fit(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "iso_fit",
        "dimension": _dim(f.get("dimension")),
        "fit_code": f.get("fit_code", ""),
        "raw": f.get("raw", ""),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_thread(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "thread",
        "value": f.get("value", ""),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_diameter(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "diameter",
        "value": _dim(f.get("value")),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_gdt(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "gdt",
        "symbol": f.get("symbol", ""),
        "tolerance": _dim(f.get("tolerance")),
        "datums": sorted(f.get("datums", [])),
        "dimension": _dim(f.get("dimension")),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_datum(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "datum",
        "label": f.get("label", ""),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_tolerance(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "tolerance",
        "subtype": f.get("subtype", ""),
        "nominal": _dim(f.get("nominal")),
        "upper": float(f.get("upper", 0)),
        "lower": float(f.get("lower", 0)),
        "confidence": f.get("confidence", "high"),
        "source": f.get("source", "text"),
    }


def _norm_linear_dimension(f: dict, fid: str) -> dict:
    return {
        "id": fid,
        "type": "linear_dimension",
        "value": _dim(f.get("value")),
        "tolerance_value": _dim(f.get("tolerance_value")),
        "classification": f.get("classification", "reference"),
        "confidence": f.get("confidence", "medium"),
        "source": f.get("source", "inferred_text"),
    }


# ── Helpers ──────────────────────────────────────────────────────────────

def _to_float(v) -> float:
    """Safe float conversion for sorting."""
    if v is None:
        return 0.0
    try:
        return float(v)
    except (ValueError, TypeError):
        return 0.0


def _dim(v) -> dict | None:
    """Wrap a numeric value as a dimensioned dict with unit."""
    if v is None:
        return None
    return {"value": float(v), "unit": "mm"}


def _check_units(feats: list) -> bool:
    """Verify all dimensional dicts have 'unit' key."""
    for f in feats:
        for key in ("pcd", "diameter", "dimension", "value"):
            v = f.get(key)
            if isinstance(v, dict) and "value" in v:
                if "unit" not in v:
                    return False
    return True


def _check_floats(feats: list) -> bool:
    """Verify numeric values inside dimension dicts are float."""
    for f in feats:
        for key in ("pcd", "diameter", "dimension", "value"):
            v = f.get(key)
            if isinstance(v, dict) and "value" in v:
                if not isinstance(v["value"], float):
                    return False
    return True


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf
    from app.services.feature_extractor import extract_features
    from app.services.feature_grouper import group_features

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 4: Normalization — {pdf_path}")
    print(f"{'='*60}\n")

    # Pipeline
    lines = extract_text_from_pdf(pdf_path)
    extracted = extract_features(lines)
    grouped = group_features(extracted, lines)
    normalized = normalize_features(grouped)

    print(f"  {len(normalized['features'])} normalized features\n")
    print(json.dumps(normalized, indent=2))

    # Validation
    print(f"\n{'='*60}")
    print("  Validation:")
    feats = normalized["features"]
    checks = {
        "All features have IDs": all("id" in f for f in feats),
        "All IDs unique": len(set(f["id"] for f in feats)) == len(feats),
        "Dimensional values have units": _check_units(feats),
        "Numeric values are floats": _check_floats(feats),
        "Output is sorted (by type)": feats == sorted(feats, key=_sort_key),
    }
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        print(f"    [{status}] {check}")
    print(f"{'='*60}\n")
