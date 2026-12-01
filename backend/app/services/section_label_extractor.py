"""
Step 0 — Extract section/detail labels from engineering drawing PDFs.

Identifies anchors like:
  SECTION A-A, SECTION B-B, DETAIL A, DETAIL B, DETAIL C

Works with both raw spans (word-level) and merged spans from text_extractor.
"""

import math
import re

from .text_extractor import extract_text_entities, merge_text_spans

# ---------------------------------------------------------------------------
# Patterns to match section / detail labels
# ---------------------------------------------------------------------------

# Patterns for fullmatch on individual/windowed spans
SECTION_PATTERNS = [
    r"SECTION\s+[A-Z]-[A-Z]",
    r"DETAIL\s+[A-Z]",
    r"VIEW\s+[A-Z]",
    r"SECTION\s+[A-Z]\s*-\s*[A-Z]",   # loose spacing around dash
]

# Patterns for search within glued text (e.g. "SECTIONB-B", "DETAILA")
GLUED_PATTERNS = [
    (r"SECTION\s*([A-Z])\s*-\s*([A-Z])", lambda m: f"SECTION {m.group(1)}-{m.group(2)}"),
    (r"DETAIL\s*([A-Z])(?:\s|$)",         lambda m: f"DETAIL {m.group(1)}"),
]

# Pre-compiled for speed
_COMPILED_PATTERNS = [re.compile(p) for p in SECTION_PATTERNS]
_COMPILED_GLUED = [(re.compile(p), fmt) for p, fmt in GLUED_PATTERNS]


def normalize_label(text: str) -> str:
    """Normalize label text into a canonical key.

    'SECTION A-A' -> 'SECTION_AA'
    'DETAIL C'    -> 'DETAIL_C'
    """
    text = text.upper().strip()
    text = text.replace("-", "")
    text = re.sub(r"\s+", "_", text)
    return text


def extract_section_labels(ocr_words: list[dict]) -> list[dict]:
    """Extract section/detail labels from a list of OCR word dicts.

    Args:
        ocr_words: list of dicts, each with at minimum:
            - "text": str
            - "bbox": [x0, y0, x1, y1]

    Returns:
        List of dicts:
            - "label":  normalized key  (e.g. "SECTION_AA")
            - "text":   original text   (e.g. "SECTION A-A")
            - "bbox":   (x0, y0, x1, y1)
    """
    labels = []
    seen = set()
    n = len(ocr_words)

    # --- Pass 1: exact fullmatch on single spans or 2-3 word windows ---
    for i in range(n):
        for window in range(1, 4):
            if i + window > n:
                continue

            chunk_words = ocr_words[i:i + window]
            text = " ".join(w["text"] for w in chunk_words).upper().strip()

            for pattern in _COMPILED_PATTERNS:
                if pattern.fullmatch(text):
                    _add_label(labels, seen, text, chunk_words)

    # --- Pass 2: search for glued patterns within each span ---
    # Handles cases like "SECTIONB-B", "DETAILA", "DETAILB"
    for word in ocr_words:
        text = word["text"].upper().strip()
        for pattern, formatter in _COMPILED_GLUED:
            m = pattern.search(text)
            if m:
                clean_text = formatter(m)
                _add_label(labels, seen, clean_text, [word])

    return labels


def _add_label(labels, seen, text, chunk_words):
    """Helper to deduplicate and append a label."""
    x0 = min(w["bbox"][0] for w in chunk_words)
    y0 = min(w["bbox"][1] for w in chunk_words)
    x1 = max(w["bbox"][2] for w in chunk_words)
    y1 = max(w["bbox"][3] for w in chunk_words)

    key = normalize_label(text)
    dedup = (key, round(x0), round(y0))
    if dedup in seen:
        return
    seen.add(dedup)

    labels.append({
        "label": key,
        "text": text,
        "bbox": (x0, y0, x1, y1),
    })


# ---------------------------------------------------------------------------
# Step 2.1 — Disambiguate: pick actual view labels, discard "SEE DETAIL X"
# ---------------------------------------------------------------------------

def pick_actual_labels(labels: list[dict], features: list[dict],
                       radius: float = 200.0) -> list[dict]:
    """Keep only the actual view label when duplicates exist.

    For labels that appear once, keep as-is.
    For duplicates (e.g. "SEE DETAIL A" reference + "DETAIL A" heading),
    pick the one surrounded by the most features (dimensions, text).

    Args:
        labels:   output from extract_section_labels().
        features: list of dicts with "centroid": (x, y) — typically
                  dimension spans or extracted features.
        radius:   search radius around label center (PDF points).

    Returns:
        Deduplicated list of labels (one per unique label key).
    """
    from collections import defaultdict

    grouped = defaultdict(list)
    for lbl in labels:
        grouped[lbl["label"]].append(lbl)

    final = []
    for label_key, candidates in grouped.items():
        if len(candidates) == 1:
            final.append(candidates[0])
            continue

        # Score each candidate by nearby feature density
        best = None
        best_score = -1

        for cand in candidates:
            cx = (cand["bbox"][0] + cand["bbox"][2]) / 2
            cy = (cand["bbox"][1] + cand["bbox"][3]) / 2

            count = sum(
                1 for f in features
                if abs(f["centroid"][0] - cx) < radius
                and abs(f["centroid"][1] - cy) < radius
            )

            if count > best_score:
                best = cand
                best_score = count

        final.append(best)

    return final


# ---------------------------------------------------------------------------
# Step 2.2 — Convert labels → section regions (bounding boxes)
# ---------------------------------------------------------------------------

def build_section_regions(labels: list[dict],
                          page_width: float,
                          page_height: float) -> list[dict]:
    """Convert section/detail labels into full region bounding boxes.

    Strategy:
      - Each label heading sits ABOVE its view content.
      - Region top = label Y position.
      - Region bottom = next label's Y, or page bottom.
      - For labels on the same vertical band, split horizontally
        using label X positions (2D awareness).

    Args:
        labels:      filtered labels (from pick_actual_labels).
        page_width:  PDF page width in points.
        page_height: PDF page height in points.

    Returns:
        List of dicts:
            - "label": normalized key
            - "bbox":  (x0, y0, x1, y1) region bounding box
    """
    if not labels:
        return []

    # Sort top-to-bottom, then left-to-right
    sorted_labels = sorted(labels, key=lambda l: (l["bbox"][1], l["bbox"][0]))

    # Group labels into vertical bands (labels on ~same Y row)
    Y_BAND_TOL = 100.0  # labels within 100pt vertically = same row
    rows: list[list[dict]] = []
    current_row = [sorted_labels[0]]

    for lbl in sorted_labels[1:]:
        prev_cy = (current_row[-1]["bbox"][1] + current_row[-1]["bbox"][3]) / 2
        curr_cy = (lbl["bbox"][1] + lbl["bbox"][3]) / 2
        if abs(curr_cy - prev_cy) <= Y_BAND_TOL:
            current_row.append(lbl)
        else:
            rows.append(current_row)
            current_row = [lbl]
    rows.append(current_row)

    # Build regions row by row
    regions = []
    n_rows = len(rows)

    for ri, row in enumerate(rows):
        # Vertical bounds: from this row's top to next row's top (or page bottom)
        row_top = min(lbl["bbox"][1] for lbl in row)
        if ri < n_rows - 1:
            next_row_top = min(lbl["bbox"][1] for lbl in rows[ri + 1])
            row_bottom = next_row_top
        else:
            row_bottom = page_height

        # Sort labels in this row left-to-right
        row_sorted = sorted(row, key=lambda l: l["bbox"][0])
        n_cols = len(row_sorted)

        for ci, lbl in enumerate(row_sorted):
            # Horizontal bounds: midpoint to neighbours, or page edges
            if ci == 0:
                left = 0.0
            else:
                prev_cx = (row_sorted[ci - 1]["bbox"][0]
                           + row_sorted[ci - 1]["bbox"][2]) / 2
                curr_cx = (lbl["bbox"][0] + lbl["bbox"][2]) / 2
                left = (prev_cx + curr_cx) / 2

            if ci == n_cols - 1:
                right = page_width
            else:
                nxt_cx = (row_sorted[ci + 1]["bbox"][0]
                          + row_sorted[ci + 1]["bbox"][2]) / 2
                curr_cx = (lbl["bbox"][0] + lbl["bbox"][2]) / 2
                right = (curr_cx + nxt_cx) / 2

            regions.append({
                "label": lbl["label"],
                "bbox": (left, row_top, right, row_bottom),
            })

    return regions


# ---------------------------------------------------------------------------
# Step 2.3 — Fix detail regions: extend ABOVE label, not below
# ---------------------------------------------------------------------------

_DEFAULT_DETAIL_HEIGHT = 400.0  # points upward from label


def adjust_detail_regions(regions: list[dict],
                          labels: list[dict],
                          detail_height: float = _DEFAULT_DETAIL_HEIGHT,
                          ) -> list[dict]:
    """Fix DETAIL regions to extend ABOVE their label.

    In engineering drawings, detail/section labels sit BELOW their view.
    SECTION views use horizontal bands (correct as-is).
    DETAIL views need their region flipped upward.

    Args:
        regions:       output from build_section_regions().
        labels:        disambiguated labels (from pick_actual_labels).
        detail_height: how far above the label to extend (PDF points).

    Returns:
        Updated region list with corrected DETAIL bboxes.
    """
    # Build quick lookup: label key -> label object
    label_map = {lbl["label"]: lbl for lbl in labels}

    updated = []
    for r in regions:
        if "DETAIL" not in r["label"]:
            updated.append(r)
            continue

        lbl = label_map.get(r["label"])
        if not lbl:
            updated.append(r)
            continue

        # Keep horizontal bounds from the row-based split
        x0 = r["bbox"][0]
        x1 = r["bbox"][2]

        # Extend upward from label top
        label_top = lbl["bbox"][1]
        new_top = max(0.0, label_top - detail_height)
        # Bottom = just below the label text
        new_bottom = lbl["bbox"][3] + 10.0

        updated.append({
            "label": r["label"],
            "bbox": (x0, new_top, x1, new_bottom),
        })

    return updated


# ---------------------------------------------------------------------------
# Step 2.4 — Add implicit MAIN_VIEW region
# ---------------------------------------------------------------------------

MAIN_VIEW_LABEL = "MAIN_VIEW"


def add_main_view_region(regions: list[dict],
                         page_width: float,
                         page_height: float) -> list[dict]:
    """Add a MAIN_VIEW region covering area above the first labeled section.

    Engineering drawings always have a primary view (top/front) that has
    no explicit label. This region captures that unlabeled main geometry.

    Args:
        regions:     existing labeled regions.
        page_width:  PDF page width in points.
        page_height: PDF page height in points.

    Returns:
        Updated region list with MAIN_VIEW prepended.
    """
    if not regions:
        # No labeled sections at all — entire page is MAIN_VIEW
        return [{
            "label": MAIN_VIEW_LABEL,
            "bbox": (0.0, 0.0, page_width, page_height),
        }]

    # Top of first labeled region = bottom of MAIN_VIEW
    first_top = min(r["bbox"][1] for r in regions)

    if first_top <= 20.0:
        # First section starts at page top — no room for MAIN_VIEW
        return regions

    return [{
        "label": MAIN_VIEW_LABEL,
        "bbox": (0.0, 0.0, page_width, first_top),
    }] + regions


# ---------------------------------------------------------------------------
# Step 3 — Assign each feature to exactly ONE section
# ---------------------------------------------------------------------------

def get_label_centers(labels: list[dict]) -> dict[str, tuple[float, float]]:
    """Compute center point of each label's bbox."""
    centers = {}
    for lbl in labels:
        x0, y0, x1, y1 = lbl["bbox"]
        centers[lbl["label"]] = ((x0 + x1) / 2, (y0 + y1) / 2)
    return centers


def assign_features_to_sections(
    features: list[dict],
    regions: list[dict],
    label_centers: dict[str, tuple[float, float]],
) -> tuple[dict[str, list[dict]], list[dict]]:
    """Assign each feature to exactly one section region.

    When a feature falls inside multiple overlapping regions,
    it is assigned to the region whose label anchor is closest.

    Args:
        features:      list of dicts with "centroid": (x, y).
        regions:       list of region dicts with "label" and "bbox".
        label_centers: dict mapping label key -> (cx, cy).

    Returns:
        (section_features, unassigned)
        - section_features: dict[label] -> list of features
        - unassigned: features outside all regions
    """
    section_features = {r["label"]: [] for r in regions}
    unassigned = []

    for f in features:
        fx, fy = f["centroid"]

        # Find all regions containing this feature
        candidates = []
        for r in regions:
            rx0, ry0, rx1, ry1 = r["bbox"]
            if rx0 <= fx <= rx1 and ry0 <= fy <= ry1:
                candidates.append(r["label"])

        if len(candidates) == 0:
            unassigned.append(f)
        elif len(candidates) == 1:
            section_features[candidates[0]].append(f)
        else:
            # Tie-break: closest label anchor wins
            best_label = min(
                candidates,
                key=lambda lbl: math.dist((fx, fy), label_centers[lbl]),
            )
            section_features[best_label].append(f)

    return section_features, unassigned


# ---------------------------------------------------------------------------
# Convenience: full pipeline from PDF
# ---------------------------------------------------------------------------

def extract_section_labels_from_pdf(pdf_path: str) -> list[dict]:
    """Extract section labels directly from a PDF file.

    Uses PyMuPDF vector text extraction -> merge spans -> label detection.
    """
    raw_spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(raw_spans)
    return extract_section_labels(merged)


def extract_section_regions_from_pdf(pdf_path: str) -> list[dict]:
    """Full pipeline: PDF → labels → disambiguate → regions.

    Returns list of region dicts with "label" and "bbox".
    """
    import fitz

    # Extract text spans
    raw_spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(raw_spans)

    # Step 1: find all labels
    all_labels = extract_section_labels(merged)

    # Build feature centroids from dimension-like spans
    features = []
    for s in merged:
        if re.search(r"[\dØø±]", s["text"]) and len(s["text"]) < 30:
            cx = (s["bbox"][0] + s["bbox"][2]) / 2
            cy = (s["bbox"][1] + s["bbox"][3]) / 2
            features.append({"centroid": (cx, cy)})

    # Step 2.1: disambiguate duplicates
    unique_labels = pick_actual_labels(all_labels, features)

    # Step 2.2: convert to regions
    doc = fitz.open(pdf_path)
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    doc.close()

    regions = build_section_regions(unique_labels, pw, ph)
    regions = adjust_detail_regions(regions, unique_labels)
    regions = add_main_view_region(regions, pw, ph)
    return regions


# ---------------------------------------------------------------------------
# CLI test entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    # ── Step 1: raw labels ──
    print(f"\n{'='*60}")
    print(f"  STEP 1 — Section labels from: {pdf_path}")
    print(f"{'='*60}\n")

    all_labels = extract_section_labels_from_pdf(pdf_path)
    print(f"  Raw labels ({len(all_labels)}):")
    for lbl in all_labels:
        print(f"    {lbl['label']:15s} bbox=({lbl['bbox'][0]:.0f}, "
              f"{lbl['bbox'][1]:.0f}, {lbl['bbox'][2]:.0f}, {lbl['bbox'][3]:.0f})")

    # ── Step 2: disambiguate + regions ──
    print(f"\n{'='*60}")
    print(f"  STEP 2 — Disambiguate + Build Regions")
    print(f"{'='*60}\n")

    import fitz
    raw_spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(raw_spans)

    all_raw_labels = extract_section_labels(merged)
    features = []
    for s in merged:
        if re.search(r"[\dØø±]", s["text"]) and len(s["text"]) < 30:
            cx = (s["bbox"][0] + s["bbox"][2]) / 2
            cy = (s["bbox"][1] + s["bbox"][3]) / 2
            features.append({"centroid": (cx, cy), "text": s["text"]})

    unique_labels = pick_actual_labels(all_raw_labels, features)

    doc = fitz.open(pdf_path)
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    doc.close()

    regions = build_section_regions(unique_labels, pw, ph)
    regions = adjust_detail_regions(regions, unique_labels)
    regions = add_main_view_region(regions, pw, ph)

    print(f"  Regions ({len(regions)}):")
    for r in regions:
        x0, y0, x1, y1 = r["bbox"]
        print(f"    {r['label']:15s}  ({x0:.0f}, {y0:.0f}) -> ({x1:.0f}, {y1:.0f})  "
              f"[{x1-x0:.0f} x {y1-y0:.0f} pt]")

    # ── Step 3: assign features to sections ──
    print(f"\n{'='*60}")
    print(f"  STEP 3 — Assign Features to Sections (no double-counting)")
    print(f"{'='*60}\n")

    label_centers = get_label_centers(unique_labels)
    # Add MAIN_VIEW center from its region bbox
    for r in regions:
        if r["label"] not in label_centers:
            rx0, ry0, rx1, ry1 = r["bbox"]
            label_centers[r["label"]] = ((rx0 + rx1) / 2, (ry0 + ry1) / 2)
    section_features, unassigned_feats = assign_features_to_sections(
        features, regions, label_centers
    )

    total_assigned = 0
    for label_key in sorted(section_features.keys()):
        feats = section_features[label_key]
        total_assigned += len(feats)
        print(f"    {label_key:15s}  {len(feats):3d} features")

    print(f"\n  Total features:  {len(features)}")
    print(f"  Assigned:        {total_assigned}")
    print(f"  Unassigned:      {len(unassigned_feats)}  (title block / notes)")

    # Verify no double-counting
    assert total_assigned + len(unassigned_feats) == len(features), \
        "BUG: feature count mismatch!"
    print(f"\n  [CHECK] No double-counting: PASS")

    # Show sample unassigned
    if unassigned_feats:
        print(f"\n  Sample unassigned (first 5):")
        for f in unassigned_feats[:5]:
            print(f"    ({f['centroid'][0]:.0f}, {f['centroid'][1]:.0f})  "
                  f"{f.get('text', '')!r}")

    print(f"\n{'='*60}\n")
