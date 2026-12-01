"""
Snapshot tests for the Engineering Drawing Comparison Pipeline.

Locks known-good behavior to prevent future regressions.
Run after any pipeline changes to verify correctness.
"""

import sys
import json

sys.path.insert(0, "/app")

from app.services.comparison_pipeline import extract_drawing_features, compare_drawings


def test_master_feature_count():
    """Master.pdf should extract 33 features (including rotated text)."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    count = len(result["features"])
    assert count == 33, f"Expected 33 features, got {count}"
    return True


def test_master_feature_types():
    """Master.pdf should have the correct feature type distribution."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    types = {}
    for f in result["features"]:
        t = f["type"]
        types[t] = types.get(t, 0) + 1

    expected = {
        "hole_pattern": 2,
        "iso_fit": 4,
        "gdt": 9,
        "datum": 3,
        "tolerance": 7,
        "linear_dimension": 8,
    }
    assert types == expected, f"Type mismatch:\n  expected: {expected}\n  got:      {types}"
    return True


def test_master_hole_patterns():
    """Hole patterns should have correct PCD, count, thread associations."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    hps = [f for f in result["features"] if f["type"] == "hole_pattern"]

    hp1 = hps[0]
    assert hp1["count"] == 8, f"HP_1 count: expected 8, got {hp1['count']}"
    assert hp1["pcd"]["value"] == 130.0, f"HP_1 PCD: expected 130.0, got {hp1['pcd']}"
    assert hp1["thread"] == "M8x1.25", f"HP_1 thread: expected M8x1.25, got {hp1['thread']}"
    assert hp1["diameter"] is None, f"HP_1 diameter: expected None, got {hp1['diameter']}"

    hp2 = hps[1]
    assert hp2["count"] == 10, f"HP_2 count: expected 10, got {hp2['count']}"
    assert hp2["pcd"]["value"] == 335.0, f"HP_2 PCD: expected 335.0, got {hp2['pcd']}"
    assert hp2["diameter"]["value"] == 22.5, f"HP_2 diameter: expected 22.5, got {hp2['diameter']}"
    assert hp2["thread"] is None, f"HP_2 thread: expected None, got {hp2['thread']}"

    return True


def test_master_iso_fits():
    """ISO fits should be correctly parsed (including rotated text)."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    fits = [f for f in result["features"] if f["type"] == "iso_fit"]
    fit_values = sorted([f["raw"] for f in fits])
    expected = ["100H8", "100R7", "130H8", "281h8"]
    assert fit_values == expected, f"Fits: expected {expected}, got {fit_values}"
    return True


def test_master_datums():
    """Datums P, Q, R should be detected."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    datums = sorted([f["label"] for f in result["features"] if f["type"] == "datum"])
    expected = ["P", "Q", "R"]
    assert datums == expected, f"Datums: expected {expected}, got {datums}"
    return True


def test_master_gdt_symbols():
    """GD&T should include position, concentricity, runout."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    symbols = set(f["symbol"] for f in result["features"] if f["type"] == "gdt")
    assert "position" in symbols, "Missing position GD&T"
    assert "concentricity" in symbols, "Missing concentricity GD&T"
    assert "runout" in symbols, "Missing runout GD&T"
    return True


def test_identical_comparison():
    """Comparing a drawing to itself should yield 0 differences."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/Master.pdf")
    total = report["summary"]["total"]
    assert total == 0, f"Self-comparison: expected 0 diffs, got {total}"
    return True


def test_modified_comparison():
    """Master vs user_modified should detect real engineering changes (fit, GD&T, tolerance)."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/user_modified.pdf")
    total = report["summary"]["total"]
    assert total >= 4, f"Modified comparison: expected >=4 diffs, got {total}"
    assert report["summary"]["critical"] >= 2, \
        f"Should have >=2 critical (fit + tolerance changes), got {report['summary']['critical']}"
    assert report["summary"]["major"] >= 1, \
        f"Should have >=1 major (added features), got {report['summary']['major']}"
    return True


def test_views_changed_comparison():
    """Master vs user_views_changed should have no critical/major engineering diffs."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/user_views_changed.pdf")
    assert report["summary"]["critical"] == 0, \
        f"Should have no critical diffs, got {report['summary']['critical']}: {report['differences']}"
    assert report["summary"]["major"] == 0, \
        f"Should have no major diffs, got {report['summary']['major']}: {report['differences']}"
    return True


def test_decision_log_present():
    """Comparison report should include a decision log."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/Master.pdf")
    assert "decision_log" in report, "Missing decision_log"
    assert len(report["decision_log"]) > 0, "Decision log is empty"
    # Every feature should have a decision entry
    decisions = {e["decision"] for e in report["decision_log"]}
    assert "matched" in decisions, "No 'matched' decisions in log"
    return True


def test_audit_trail_present():
    """Extraction result should include audit trail."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    assert "audit" in result, "Missing audit trail"
    steps = [a["step"] for a in result["audit"]]
    assert "text_extraction" in steps
    assert "feature_extraction" in steps
    assert "gdt_tolerance" in steps
    assert "plain_dimensions" in steps
    assert "normalization" in steps
    return True


def test_dimension_classification():
    """Dimensions should be classified as functional or reference."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    dims = [f for f in result["features"] if f["type"] == "linear_dimension"]
    for d in dims:
        assert d.get("classification") in ("functional", "reference"), \
            f"{d['id']} missing classification: {d.get('classification')}"
    functional = [d for d in dims if d["classification"] == "functional"]
    assert len(functional) > 0, "No functional dimensions found"
    return True


def test_all_features_have_ids():
    """Every feature should have a unique ID."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    ids = [f["id"] for f in result["features"]]
    assert len(ids) == len(set(ids)), f"Duplicate IDs found: {ids}"
    return True


def test_all_dimensions_have_units():
    """All dimensional values should have 'mm' unit."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    for f in result["features"]:
        for key in ("pcd", "diameter", "dimension", "value", "tolerance"):
            v = f.get(key)
            if isinstance(v, dict) and "value" in v:
                assert v.get("unit") == "mm", \
                    f"{f['id']}.{key} missing unit: {v}"
    return True


def test_consistency_across_pdfs():
    """All 3 PDFs should extract the same core features (hole patterns, fits)."""
    pdfs = [
        "CAD_drwaings/Master.pdf",
        "CAD_drwaings/user_modified.pdf",
        "CAD_drwaings/user_views_changed.pdf",
    ]
    results = []
    for pdf in pdfs:
        r = extract_drawing_features(pdf)
        core = {
            "hole_patterns": len([f for f in r["features"] if f["type"] == "hole_pattern"]),
            "iso_fits": len([f for f in r["features"] if f["type"] == "iso_fit"]),
            "datums": len([f for f in r["features"] if f["type"] == "datum"]),
        }
        results.append(core)

    for i in range(1, len(results)):
        assert results[i] == results[0], \
            f"Core features differ:\n  {pdfs[0]}: {results[0]}\n  {pdfs[i]}: {results[i]}"
    return True


def test_rotated_text_iso_fit():
    """Rotated text should yield the 130H8 ISO fit from vertical annotation."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    fits = [f for f in result["features"] if f["type"] == "iso_fit"]
    fit_raws = [f["raw"] for f in fits]
    assert "130H8" in fit_raws, f"130H8 (from vertical text) not found. Fits: {fit_raws}"
    return True


def test_rotated_text_gdt():
    """Rotated GD&T callouts should be extracted (position tolerance with P-Q datums)."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    gdts = [f for f in result["features"] if f["type"] == "gdt"]
    pq_gdts = [g for g in gdts if set(g.get("datums", [])) == {"P", "Q"}]
    assert len(pq_gdts) >= 2, f"Expected >=2 GD&T with P-Q datums, got {len(pq_gdts)}"
    return True


def test_rotated_text_tolerances():
    """Stacked vertical tolerance blocks should be extracted."""
    result = extract_drawing_features("CAD_drwaings/Master.pdf")
    tols = [f for f in result["features"] if f["type"] == "tolerance"]
    assert len(tols) >= 5, f"Expected >=5 tolerances (including vertical), got {len(tols)}"
    return True


def test_rotated_text_detection_count():
    """Verify rotated text detection extracts a meaningful number of spans."""
    import fitz
    doc = fitz.open("CAD_drwaings/Master.pdf")
    page = doc[0]
    page_dict = page.get_text("dict")
    rotated = 0
    for block in page_dict["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            dx = line.get("dir", (1, 0))[0]
            if abs(dx) < 0.5:
                for span in line["spans"]:
                    if span["text"].strip():
                        rotated += 1
    doc.close()
    assert rotated >= 100, f"Expected >=100 rotated spans, got {rotated}"
    return True


def test_modified_detects_fit_change():
    """user_modified should detect the 130H8->140H8 fit change."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/user_modified.pdf")
    diffs = report["differences"]
    fit_diffs = [d for d in diffs if d["type"] == "iso_fit"]
    assert len(fit_diffs) >= 2, f"Expected fit change (missing+added), got {fit_diffs}"
    details = [d.get("detail", "") for d in fit_diffs]
    has_130 = any("130H8" in d for d in details)
    has_140 = any("140H8" in d for d in details)
    assert has_130 and has_140, f"Expected 130H8->140H8 change. Details: {details}"
    return True


def test_modified_detects_tolerance_change():
    """user_modified should detect tolerance value changes from rotated text."""
    report = compare_drawings("CAD_drwaings/Master.pdf", "CAD_drwaings/user_modified.pdf")
    diffs = report["differences"]
    tol_diffs = [d for d in diffs if d["type"] == "tolerance" and d["change"] == "modified"]
    assert len(tol_diffs) >= 1, f"Expected tolerance modifications, got {tol_diffs}"
    return True


def test_cross_view_runs_without_error():
    """Cross-view validator should complete on real PDF data."""
    from app.services.geometry_pipeline import extract_clean_geometry
    from app.services.view_clusterer import detect_clusters, assign_features_to_clusters
    from app.services.cross_view_validator import validate_cross_view_consistency

    geo = extract_clean_geometry("CAD_drwaings/Master.pdf")
    clusters = detect_clusters(geo.get("text", []))
    clusters, _ = assign_features_to_clusters(
        geo.get("text", []), clusters,
        page_width_mm=geo["meta"]["page_width_mm"],
        page_height_mm=geo["meta"]["page_height_mm"],
    )
    result = validate_cross_view_consistency(clusters)
    assert "cross_view_issues" in result, "Missing cross_view_issues"
    assert result["clusters_analyzed"] >= 5, f"Expected >=5 clusters, got {result['clusters_analyzed']}"
    assert result["features_scanned"] > 100, f"Expected >100 features, got {result['features_scanned']}"
    return True


def test_cross_view_no_false_positives():
    """Master.pdf should have 0 cross-view inconsistencies (clean drawing)."""
    from app.services.geometry_pipeline import extract_clean_geometry
    from app.services.view_clusterer import detect_clusters, assign_features_to_clusters
    from app.services.cross_view_validator import validate_cross_view_consistency

    geo = extract_clean_geometry("CAD_drwaings/Master.pdf")
    clusters = detect_clusters(geo.get("text", []))
    clusters, _ = assign_features_to_clusters(
        geo.get("text", []), clusters,
        page_width_mm=geo["meta"]["page_width_mm"],
        page_height_mm=geo["meta"]["page_height_mm"],
    )
    result = validate_cross_view_consistency(clusters)
    issue_count = len(result["cross_view_issues"])
    assert issue_count == 0, f"Expected 0 cross-view issues (clean drawing), got {issue_count}: {result['cross_view_issues']}"
    return True


def test_protected_engineering_never_filtered():
    """Tolerance, GD&T, and ISO fit text must NEVER be filtered by noise reduction."""
    from app.services.cluster_comparator import _is_valid_text

    # These are sacred engineering constraints — must always pass validation
    protected = [
        "0.08 P-Q",      # GD&T with datums
        "5 P",            # GD&T position tolerance
        "0.35 P-Q",       # GD&T concentricity
        "37-0.5",         # Tolerance with nominal
        "130-0.149",      # Tolerance with precise deviation
        "±0.05",          # Plus-minus tolerance
        "+0.14",          # Asymmetric upper limit
        "-0.149",         # Asymmetric lower limit
        "130H8",          # ISO fit
        "281h8",          # ISO fit lowercase
        "100R7",          # ISO fit
    ]

    for text in protected:
        assert _is_valid_text(text), f"CRITICAL: Protected engineering text '{text}' was filtered!"

    return True


def test_pipeline_end_to_end_with_explanation():
    """Full pipeline produces explanations for each change."""
    from app.services.geometry_pipeline import extract_clean_geometry
    from app.services.view_clusterer import detect_clusters, assign_features_to_clusters, match_clusters
    from app.services.cluster_comparator import compare_clusters

    def process(pdf):
        geo = extract_clean_geometry(pdf)
        c = detect_clusters(geo.get("text", []))
        c, _ = assign_features_to_clusters(geo.get("text", []), c,
            page_width_mm=geo["meta"]["page_width_mm"],
            page_height_mm=geo["meta"]["page_height_mm"])
        return c

    report = compare_clusters(
        match_clusters(
            process("CAD_drwaings/Master.pdf"),
            process("CAD_drwaings/user_modified.pdf"),
        )["matched"]
    )

    # Every cluster should have an explanation
    for r in report:
        assert "explanation" in r, f"Cluster {r['label']} missing explanation"
        assert len(r["explanation"]) > 10, f"Cluster {r['label']} has empty explanation"

    # Changes should have explanations too
    changed = [r for r in report if r["status"] != "MATCH"]
    assert len(changed) >= 2, f"Expected >=2 changed clusters, got {len(changed)}"

    for r in changed:
        for mod in r.get("modifications", []):
            assert "explanation" in mod, f"Modification in {r['label']} missing explanation"
        for d in r.get("differences", []):
            assert "explanation" in d, f"Difference in {r['label']} missing explanation"

    return True


# ─── Runner ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    tests = [
        test_master_feature_count,
        test_master_feature_types,
        test_master_hole_patterns,
        test_master_iso_fits,
        test_master_datums,
        test_master_gdt_symbols,
        test_identical_comparison,
        test_modified_comparison,
        test_views_changed_comparison,
        test_decision_log_present,
        test_audit_trail_present,
        test_dimension_classification,
        test_all_features_have_ids,
        test_all_dimensions_have_units,
        test_consistency_across_pdfs,
        # Rotated text coverage
        test_rotated_text_iso_fit,
        test_rotated_text_gdt,
        test_rotated_text_tolerances,
        test_rotated_text_detection_count,
        test_modified_detects_fit_change,
        test_modified_detects_tolerance_change,
        # Cross-view consistency
        test_cross_view_runs_without_error,
        test_cross_view_no_false_positives,
        # Production hardening
        test_protected_engineering_never_filtered,
        test_pipeline_end_to_end_with_explanation,
    ]

    print(f"\n{'='*60}")
    print(f"  Snapshot Test Suite — {len(tests)} tests")
    print(f"{'='*60}\n")

    passed = 0
    failed = 0

    for test in tests:
        name = test.__name__
        try:
            test()
            print(f"  [PASS] {name}")
            passed += 1
        except AssertionError as e:
            print(f"  [FAIL] {name}: {e}")
            failed += 1
        except Exception as e:
            print(f"  [ERR ] {name}: {type(e).__name__}: {e}")
            failed += 1

    print(f"\n{'='*60}")
    print(f"  Results: {passed} passed, {failed} failed")
    status = "ALL PASS" if failed == 0 else "SOME FAILED"
    print(f"  Status:  {status}")
    print(f"{'='*60}\n")
