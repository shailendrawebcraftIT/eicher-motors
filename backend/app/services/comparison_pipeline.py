"""
Engineering Drawing Comparison Pipeline — Orchestrator.

Single entry point that chains all steps and produces a complete,
auditable comparison report with explainability.

Pipeline:
  Step 1: Text Extraction
  Step 2: Feature Extraction (regex)
  Step 2B: GD&T + Tolerance + Datum
  Step 2C: Plain Dimension Detection
  Step 3: Feature Grouping
  Step 4: Normalization
  Step 5: Comparison (semantic + severity-aware)
  Audit: Decision log for every feature
"""

from app.services.pdf_text_extractor import extract_text_from_pdf
from app.services.feature_extractor import extract_features
from app.services.gdt_extractor import extract_gdt
from app.services.tolerance_extractor import extract_tolerances
from app.services.plain_dimension_extractor import extract_plain_dimensions
from app.services.view_detector import detect_views
from app.services.feature_grouper import group_features
from app.services.feature_normalizer import normalize_features
from app.services.feature_comparator import compare_features


def extract_drawing_features(pdf_path: str) -> dict:
    """
    Run the full extraction pipeline on a single PDF.

    Returns:
        Dict with "features" (normalized) and "audit" (extraction log).
    """
    audit = []

    # Step 1: Text extraction (horizontal + rotated)
    lines = extract_text_from_pdf(pdf_path)

    # Count rotated spans for audit
    import fitz as _fitz
    _doc = _fitz.open(pdf_path)
    _page = _doc[0]
    _pd = _page.get_text("dict")
    _rotated = sum(
        1 for b in _pd["blocks"] if b.get("type") == 0
        for ln in b["lines"] if abs(ln.get("dir", (1, 0))[0]) < 0.5
        for sp in ln["spans"] if sp["text"].strip()
    )
    _horiz = sum(
        1 for b in _pd["blocks"] if b.get("type") == 0
        for ln in b["lines"] if abs(ln.get("dir", (1, 0))[0]) >= 0.5
        for sp in ln["spans"] if sp["text"].strip()
    )
    _doc.close()

    audit.append({
        "step": "text_extraction",
        "lines": len(lines),
        "horizontal_spans": _horiz,
        "rotated_spans": _rotated,
    })

    # Step 2: Base feature extraction
    extracted = extract_features(lines)
    audit.append({
        "step": "feature_extraction",
        "pcd": len(extracted["pcd"]),
        "hole_patterns": len(extracted["hole_patterns"]),
        "threads": len(extracted["threads"]),
        "fits": len(extracted["fits"]),
        "diameters": len(extracted["diameters"]),
    })

    # Step 2B: GD&T + Tolerances
    gdt_result = extract_gdt(lines)
    tol_result = extract_tolerances(lines)
    extracted["gdt"] = gdt_result["gdt"]
    extracted["datums"] = gdt_result["datums"]
    extracted["tolerances"] = tol_result["tolerances"]
    audit.append({
        "step": "gdt_tolerance",
        "gdt": len(gdt_result["gdt"]),
        "datums": len(gdt_result["datums"]),
        "tolerances": len(tol_result["tolerances"]),
    })

    # Step 2C: Plain dimensions
    already_captured = set()
    for hp in extracted["hole_patterns"]:
        if hp.get("pcd"):
            already_captured.add(hp["pcd"])
        if hp.get("diameter"):
            already_captured.add(hp["diameter"])
    pdim_result = extract_plain_dimensions(lines, already_captured)
    extracted["plain_dimensions"] = pdim_result["plain_dimensions"]
    audit.append({
        "step": "plain_dimensions",
        "total": len(pdim_result["plain_dimensions"]),
        "functional": sum(
            1 for d in pdim_result["plain_dimensions"]
            if d.get("classification") == "functional"
        ),
        "reference": sum(
            1 for d in pdim_result["plain_dimensions"]
            if d.get("classification") == "reference"
        ),
    })

    # Step 3-4: Grouping + Normalization
    grouped = group_features(extracted, lines)
    normalized = normalize_features(grouped)
    audit.append({
        "step": "normalization",
        "features": len(normalized["features"]),
    })

    # View detection — spatial coverage audit
    views = detect_views(pdf_path)
    audit.append({
        "step": "view_detection",
        "page_size_pt": views["page_size"],
        "regions": [
            {"id": r["id"], "label": r["label"], "spans": r["span_count"]}
            for r in views["regions"]
        ],
    })

    return {"features": normalized["features"], "audit": audit}


def compare_drawings(
    master_path: str,
    user_path: str,
) -> dict:
    """
    Compare two engineering drawings end-to-end.

    Returns:
        Complete comparison report with differences, audit trail,
        and explainability for every decision.
    """
    master_result = extract_drawing_features(master_path)
    user_result = extract_drawing_features(user_path)

    master_norm = {"features": master_result["features"]}
    user_norm = {"features": user_result["features"]}

    comparison = compare_features(master_norm, user_norm)

    # Text-level fallback diff (safety net for unstructured changes)
    text_diffs = _compute_text_diffs(master_path, user_path)

    # Build decision log: explain every feature's fate
    decision_log = _build_decision_log(
        master_result["features"],
        user_result["features"],
        comparison["differences"],
    )

    return {
        "differences": comparison["differences"],
        "summary": comparison["summary"],
        "master": {
            "path": master_path,
            "feature_count": len(master_result["features"]),
            "audit": master_result["audit"],
        },
        "user": {
            "path": user_path,
            "feature_count": len(user_result["features"]),
            "audit": user_result["audit"],
        },
        "decision_log": decision_log,
        "text_diffs": text_diffs,
    }


def _extract_gdt_text_blocks(lines: list) -> list:
    """Extract raw GD&T-like text blocks for text-level comparison."""
    import re
    blocks = []
    for line in lines:
        stripped = line.strip()
        # Match patterns like "0.35 P-Q", "0.08 P", "0.1 R"
        if re.match(r'^[\d.]+\s+[A-Z](?:\s*-\s*[A-Z])*$', stripped):
            blocks.append(stripped)
        # Match named GD&T: "CONCENTRICITY 0.35"
        for kw in ("CONCENTRICITY", "POSITION", "RUNOUT", "FLATNESS", "PARALLELISM"):
            if kw in stripped.upper() and re.search(r'\d+\.?\d*', stripped):
                blocks.append(stripped)
                break
    return sorted(set(blocks))


def _compute_text_diffs(master_path: str, user_path: str) -> dict:
    """
    Text-level fallback diff — catches unstructured changes that the
    feature pipeline might miss. Uses set comparison on extracted lines.

    Returns:
        Dict with "only_master", "only_user", "similarity" fields.
    """
    from difflib import SequenceMatcher

    m_lines = extract_text_from_pdf(master_path)
    u_lines = extract_text_from_pdf(user_path)

    m_set = set(m_lines)
    u_set = set(u_lines)

    only_master = sorted(m_set - u_set)
    only_user = sorted(u_set - m_set)

    # Overall text similarity
    similarity = SequenceMatcher(
        None, "\n".join(sorted(m_set)), "\n".join(sorted(u_set))
    ).ratio()

    # GD&T text-level diff (safety net for missed GD&T changes)
    m_gdt_blocks = _extract_gdt_text_blocks(m_lines)
    u_gdt_blocks = _extract_gdt_text_blocks(u_lines)
    gdt_only_master = sorted(set(m_gdt_blocks) - set(u_gdt_blocks))
    gdt_only_user = sorted(set(u_gdt_blocks) - set(m_gdt_blocks))

    return {
        "only_master": only_master,
        "only_user": only_user,
        "master_lines": len(m_lines),
        "user_lines": len(u_lines),
        "unique_diffs": len(only_master) + len(only_user),
        "similarity": round(similarity, 4),
        "gdt_text_diffs": {
            "only_master": gdt_only_master,
            "only_user": gdt_only_user,
            "count": len(gdt_only_master) + len(gdt_only_user),
        },
    }


def _build_decision_log(
    master_features: list,
    user_features: list,
    differences: list,
) -> list:
    """
    Build an explainable log of every comparison decision.

    Each entry explains: what was compared, what happened, and why.
    """
    log = []
    diff_ids = set()
    for d in differences:
        if d.get("master_id"):
            diff_ids.add(d["master_id"])
        if d.get("user_id"):
            diff_ids.add(d["user_id"])
        if d.get("feature_id"):
            diff_ids.add(d["feature_id"])

    # Log matched features (no difference)
    for f in master_features:
        fid = f["id"]
        if fid not in diff_ids:
            log.append({
                "feature_id": fid,
                "type": f["type"],
                "decision": "matched",
                "reason": _match_reason(f),
                "detail": _feature_label(f),
            })

    # Log differences
    for d in differences:
        entry = {
            "feature_id": d.get("feature_id") or d.get("master_id") or d.get("user_id"),
            "type": d["type"],
            "decision": d["change"],
            "severity": d["severity"],
            "detail": d.get("detail", ""),
        }

        if d["change"] == "modified":
            entry["reason"] = (
                f"{d['field']} changed from {d['master']} to {d['user']}"
            )
        elif d["change"] == "missing":
            entry["reason"] = "Feature present in master but not in user drawing"
        elif d["change"] == "added":
            entry["reason"] = "Feature present in user drawing but not in master"

        log.append(entry)

    # Log ignored reference dimensions
    for f in master_features:
        if f["type"] == "linear_dimension" and f.get("classification") == "reference":
            log.append({
                "feature_id": f["id"],
                "type": f["type"],
                "decision": "ignored",
                "reason": "Reference dimension (view-dependent, not functionally significant)",
                "detail": _feature_label(f),
            })

    for f in user_features:
        if f["type"] == "linear_dimension" and f.get("classification") == "reference":
            if f["id"] not in diff_ids:
                log.append({
                    "feature_id": f["id"],
                    "type": f["type"],
                    "decision": "ignored",
                    "reason": "Reference dimension in user drawing (view-dependent)",
                    "detail": _feature_label(f),
                })

    return log


def _match_reason(f: dict) -> str:
    """Human-readable reason why a feature matched."""
    ftype = f["type"]
    conf = f.get("confidence", "unknown")
    if ftype == "hole_pattern":
        return f"Hole pattern matched by PCD value (confidence: {conf})"
    elif ftype == "iso_fit":
        return f"ISO fit matched by dimension + fit code (confidence: {conf})"
    elif ftype == "gdt":
        return f"GD&T matched by symbol + tolerance + datums (confidence: {conf})"
    elif ftype == "datum":
        return f"Datum matched by label (confidence: {conf})"
    elif ftype == "tolerance":
        return f"Tolerance matched by subtype + nominal (confidence: {conf})"
    elif ftype == "linear_dimension":
        cls = f.get("classification", "unknown")
        return f"Dimension matched by value (class: {cls}, confidence: {conf})"
    return f"Feature matched (confidence: {conf})"


def _feature_label(f: dict) -> str:
    """Short label for a feature."""
    ftype = f["type"]
    if ftype == "hole_pattern":
        pcd = f["pcd"]["value"] if f.get("pcd") else "?"
        return f"{f.get('count')} holes PCD {pcd}"
    elif ftype == "iso_fit":
        return f.get("raw", str(f.get("dimension", {}).get("value", "?")))
    elif ftype == "gdt":
        tol = f["tolerance"]["value"] if f.get("tolerance") else "?"
        return f"{f.get('symbol')} tol={tol}"
    elif ftype == "datum":
        return f"Datum {f.get('label')}"
    elif ftype == "tolerance":
        nom = f["nominal"]["value"] if f.get("nominal") else "?"
        return f"{f.get('subtype')} nom={nom}"
    elif ftype == "linear_dimension":
        val = f["value"]["value"] if f.get("value") else "?"
        return f"{val}mm"
    return str(f.get("id", "?"))


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    # Must be run via: python -c "import sys; sys.path.insert(0,'/app'); ..."
    # or from the test file which sets up the path

    master = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"
    user = sys.argv[2] if len(sys.argv) > 2 else "CAD_drwaings/user_modified.pdf"

    print(f"\n{'='*60}")
    print(f"  Engineering Drawing Comparison")
    print(f"  Master: {master}")
    print(f"  User:   {user}")
    print(f"{'='*60}\n")

    report = compare_drawings(master, user)

    print(f"  Master features: {report['master']['feature_count']}")
    print(f"  User features:   {report['user']['feature_count']}")
    print(f"  Differences:     {report['summary']}")

    if report["differences"]:
        print(f"\n  Changes:")
        for d in report["differences"]:
            print(f"    [{d['severity']:8s}] {d['type']:20s} {d['change']}")
    else:
        print(f"\n  No engineering differences detected.")

    # Decision log summary
    decisions = {}
    for entry in report["decision_log"]:
        d = entry["decision"]
        decisions[d] = decisions.get(d, 0) + 1
    print(f"\n  Decision log: {decisions}")

    print(f"\n  Audit trail:")
    for a in report["master"]["audit"]:
        print(f"    Master {a['step']:25s}: {a}")
