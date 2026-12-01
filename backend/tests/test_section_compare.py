"""
Regression tests for section-aware CAD comparison pipeline.

Golden dataset expectations based on Master.pdf vs user_modified.pdf.
Run: pytest tests/test_section_compare.py -v
"""

import pytest
from app.services.section_comparator import (
    segment_pdf, match_all_sections, classify_all_sections,
    extract_typed_features, feature_similarity,
    explain_severity, explain_unmatched,
)
from app.services.section_label_extractor import (
    extract_section_labels_from_pdf, extract_section_regions_from_pdf,
)
from app.services.notes_revision_extractor import (
    extract_notes_from_pdf, extract_revisions_from_pdf,
    compare_notes, classify_revision_change,
)

MASTER_PDF = "CAD_drwaings/Master.pdf"
USER_PDF = "CAD_drwaings/user_modified.pdf"

# ── Golden expectations ──

EXPECTED_SECTIONS = {"MAIN_VIEW", "SECTION_BB", "SECTION_AA",
                     "DETAIL_A", "DETAIL_B", "DETAIL_C"}

GOLDEN = {
    "summary": {"critical": 3, "major_min": 3, "major_max": 7, "verdict": "FAIL"},
    "clean_sections": ["DETAIL_A", "DETAIL_B", "MAIN_VIEW", "SECTION_AA"],
    "changed_sections": ["DETAIL_C", "SECTION_BB"],
    "notes_match_count": 10,
}


# ═══════════════════════════════════════════════════════════════════════
# Step 1: Section label extraction
# ═══════════════════════════════════════════════════════════════════════

class TestSectionLabels:
    def test_labels_found(self):
        labels = extract_section_labels_from_pdf(MASTER_PDF)
        names = {l["label"] for l in labels}
        assert "SECTION_AA" in names
        assert "SECTION_BB" in names
        assert "DETAIL_A" in names
        assert "DETAIL_B" in names
        assert "DETAIL_C" in names

    def test_regions_cover_page(self):
        regions = extract_section_regions_from_pdf(MASTER_PDF)
        labels = {r["label"] for r in regions}
        assert EXPECTED_SECTIONS == labels

    def test_deterministic(self):
        """Same input must produce identical output."""
        r1 = extract_section_labels_from_pdf(MASTER_PDF)
        r2 = extract_section_labels_from_pdf(MASTER_PDF)
        assert r1 == r2


# ═══════════════════════════════════════════════════════════════════════
# Step 2: Feature extraction
# ═══════════════════════════════════════════════════════════════════════

class TestFeatureExtraction:
    def test_features_extracted(self):
        feats = extract_typed_features(MASTER_PDF)
        assert len(feats) > 50, f"Too few features: {len(feats)}"

    def test_has_key_types(self):
        feats = extract_typed_features(MASTER_PDF)
        types = {f["semantic_type"] for f in feats}
        assert "dimension" in types
        assert "radius" in types
        assert "gdt" in types

    def test_no_junk_dimensions(self):
        """803, 03 should be filtered out."""
        feats = extract_typed_features(MASTER_PDF)
        raw_texts = {f["raw_text"] for f in feats}
        assert "803" not in raw_texts
        assert "03" not in raw_texts

    def test_deterministic(self):
        f1 = extract_typed_features(MASTER_PDF)
        f2 = extract_typed_features(MASTER_PDF)
        assert len(f1) == len(f2)
        for a, b in zip(f1, f2):
            assert a["raw_text"] == b["raw_text"]
            assert a["centroid"] == b["centroid"]


# ═══════════════════════════════════════════════════════════════════════
# Step 3: Segmentation
# ═══════════════════════════════════════════════════════════════════════

class TestSegmentation:
    def test_all_sections_populated(self):
        sections = segment_pdf(MASTER_PDF)
        assert set(sections.keys()) == EXPECTED_SECTIONS

    def test_no_empty_key_sections(self):
        sections = segment_pdf(MASTER_PDF)
        for sec_name in ["SECTION_BB", "DETAIL_A", "DETAIL_B", "DETAIL_C"]:
            assert len(sections[sec_name]) > 0, f"{sec_name} is empty"

    def test_no_double_counting(self):
        """Each feature assigned to exactly one section."""
        sections = segment_pdf(MASTER_PDF)
        all_texts = []
        for feats in sections.values():
            all_texts.extend(id(f) for f in feats)
        assert len(all_texts) == len(set(all_texts)), "Feature assigned to multiple sections"


# ═══════════════════════════════════════════════════════════════════════
# Step 4: Matching
# ═══════════════════════════════════════════════════════════════════════

class TestMatching:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.master = segment_pdf(MASTER_PDF)
        self.user = segment_pdf(USER_PDF)
        self.results = match_all_sections(self.master, self.user)

    def test_clean_sections_fully_matched(self):
        for sec in GOLDEN["clean_sections"]:
            r = self.results.get(sec)
            if r is None:
                continue
            assert len(r["unmatched_master"]) == 0, f"{sec} has unmatched master features"
            assert len(r["unmatched_user"]) == 0, f"{sec} has unmatched user features"

    def test_changed_sections_have_diffs(self):
        for sec in GOLDEN["changed_sections"]:
            r = self.results[sec]
            total_diffs = len(r["unmatched_master"]) + len(r["unmatched_user"])
            assert total_diffs > 0, f"{sec} should have changes"

    def test_similarity_same_feature(self):
        """Identical features must score high (value + spatial + text = 0.8)."""
        f = {"semantic_type": "dimension", "value": 130.0, "raw_text": "130",
             "centroid": (100, 200)}
        assert feature_similarity(f, f) == pytest.approx(0.8)

    def test_similarity_different_types(self):
        """Different types must score 0.0."""
        f1 = {"semantic_type": "dimension", "value": 130.0}
        f2 = {"semantic_type": "radius", "value": 130.0}
        assert feature_similarity(f1, f2) == 0.0


# ═══════════════════════════════════════════════════════════════════════
# Step 5: Classification
# ═══════════════════════════════════════════════════════════════════════

class TestClassification:
    @pytest.fixture(autouse=True)
    def setup(self):
        master = segment_pdf(MASTER_PDF)
        user = segment_pdf(USER_PDF)
        results = match_all_sections(master, user)
        self.classified = classify_all_sections(results)

    def test_verdict(self):
        total_c = sum(
            1 for changes in self.classified.values()
            for c in changes if c["severity"] == "CRITICAL"
        )
        assert total_c == GOLDEN["summary"]["critical"]

    def test_detail_c_has_critical(self):
        changes = self.classified["DETAIL_C"]
        crits = [c for c in changes if c["severity"] == "CRITICAL"]
        assert len(crits) == 3

    def test_gdt_changes_are_critical(self):
        """GD&T missing/new must always be CRITICAL."""
        for changes in self.classified.values():
            for c in changes:
                if c.get("feature", {}).get("semantic_type") == "gdt":
                    assert c["severity"] == "CRITICAL"
                if c.get("master", {}).get("semantic_type") == "gdt":
                    if c.get("changes"):
                        assert c["severity"] == "CRITICAL"

    def test_clean_sections_no_changes(self):
        for sec in GOLDEN["clean_sections"]:
            changes = self.classified.get(sec, [])
            assert len(changes) == 0, f"{sec} should have no changes, got {len(changes)}"

    def test_major_without_symbol_gets_no_symbol_reason(self):
        severity, reason_code, reason = explain_severity(
            ["VALUE_CHANGE"],
            {"semantic_type": "dimension", "raw_text": "31"},
        )
        assert severity == "MAJOR"
        assert reason_code == "no_symbol"
        assert reason == "No critical symbol in this feature group"

    def test_symbol_override_keeps_symbol_reason(self):
        severity, reason_code, reason = explain_severity(
            ["VALUE_CHANGE"],
            {"semantic_type": "dimension", "raw_text": "31", "symbol_mark": "CRITICAL"},
        )
        assert severity == "CRITICAL"
        assert reason_code == "symbol_critical"
        assert reason == "Critical symbol governs this feature group"

    def test_unmatched_without_symbol_gets_no_symbol_reason(self):
        severity, reason_code, reason = explain_unmatched(
            {"semantic_type": "dimension", "raw_text": "R1"},
        )
        assert severity == "MAJOR"
        assert reason_code == "no_symbol"
        assert reason == "No critical symbol in this feature group"


# ═══════════════════════════════════════════════════════════════════════
# Step 6: Notes & Revisions
# ═══════════════════════════════════════════════════════════════════════

class TestNotesRevisions:
    def test_notes_extracted(self):
        notes = extract_notes_from_pdf(MASTER_PDF)
        assert len(notes) >= 8, f"Expected 8+ notes, got {len(notes)}"

    def test_notes_match(self):
        m_notes = extract_notes_from_pdf(MASTER_PDF)
        u_notes = extract_notes_from_pdf(USER_PDF)
        diff = compare_notes(m_notes, u_notes)
        assert diff["match_count"] == GOLDEN["notes_match_count"]
        assert len(diff["missing"]) == 0
        assert len(diff["new"]) == 0

    def test_revisions_extracted(self):
        revs = extract_revisions_from_pdf(MASTER_PDF)
        assert len(revs) >= 2

    def test_revision_severity(self):
        assert classify_revision_change("DIMN 100H8 DELETED") == "CRITICAL"
        assert classify_revision_change("CHAMFER 4X45 WAS 2X45") == "MAJOR"
        assert classify_revision_change("CRITICAL MARK ADDED") == "MAJOR"


# ═══════════════════════════════════════════════════════════════════════
# Full pipeline (integration)
# ═══════════════════════════════════════════════════════════════════════

class TestFullPipeline:
    def test_end_to_end(self):
        """Full pipeline produces expected golden output."""
        master = segment_pdf(MASTER_PDF)
        user = segment_pdf(USER_PDF)
        results = match_all_sections(master, user)
        classified = classify_all_sections(results)

        total_c = sum(1 for ch in classified.values() for c in ch if c["severity"] == "CRITICAL")
        total_m = sum(1 for ch in classified.values() for c in ch if c["severity"] == "MAJOR")

        assert total_c == GOLDEN["summary"]["critical"]
        assert GOLDEN["summary"]["major_min"] <= total_m <= GOLDEN["summary"]["major_max"]

    def test_deterministic_full(self):
        """Two runs produce identical results."""
        def run():
            m = segment_pdf(MASTER_PDF)
            u = segment_pdf(USER_PDF)
            r = match_all_sections(m, u)
            c = classify_all_sections(r)
            return {
                sec: [(x["severity"], x["type"]) for x in changes]
                for sec, changes in c.items()
            }

        r1 = run()
        r2 = run()
        assert r1 == r2
