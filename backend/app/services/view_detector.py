"""
View Detection — Spatial region assignment for engineering drawing features.

Segments a PDF page into logical drawing views (top view, section view,
detail view, title block) based on text density clustering, then assigns
each extracted text line to a view region.

Used to:
  - Prevent cross-view feature matching
  - Show users which region a change belongs to
  - Audit spatial coverage of extraction
"""

import fitz
from typing import List
from collections import defaultdict


# Grid cell size in PDF points (~70mm at 72 DPI)
_CELL_SIZE = 200

# Regions with these keywords are classified as title block / notes
_TITLE_BLOCK_KEYWORDS = {
    "MATERIAL", "SCALE", "DRN", "CHD", "APPD", "TOLERANCE", "HARDNESS",
    "FINISH", "SURFACE", "ROUGHNESS", "CLASS", "HEAT", "TREATMENT",
    "PART", "DRG", "SHT", "SIZE", "WEIGHT", "WT",
}


def detect_views(pdf_path: str) -> dict:
    """
    Detect drawing view regions from a PDF.

    Returns:
        Dict with:
          - "page_size": [width, height] in points
          - "regions": list of {"id", "label", "bbox", "span_count"}
          - "title_block_bbox": estimated title block area
    """
    doc = fitz.open(pdf_path)
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    page_dict = page.get_text("dict")

    # Collect all text spans with positions
    spans = []
    for block in page_dict["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                text = span["text"].strip()
                if not text:
                    continue
                x0, y0, x1, y1 = span["bbox"]
                spans.append({
                    "text": text,
                    "cx": (x0 + x1) / 2,
                    "cy": (y0 + y1) / 2,
                })

    doc.close()

    # Grid-based density clustering
    grid = defaultdict(list)
    for s in spans:
        gx = int(s["cx"] // _CELL_SIZE)
        gy = int(s["cy"] // _CELL_SIZE)
        grid[(gx, gy)].append(s)

    # Identify title block region (typically bottom-right, keyword-dense)
    title_block_cells = set()
    for (gx, gy), cell_spans in grid.items():
        texts = " ".join(s["text"].upper() for s in cell_spans)
        keyword_hits = sum(1 for kw in _TITLE_BLOCK_KEYWORDS if kw in texts)
        if keyword_hits >= 3:
            title_block_cells.add((gx, gy))

    # Build region labels based on quadrants
    mid_x = pw / 2
    mid_y = ph / 2

    regions = []
    quadrant_counts = defaultdict(int)
    for s in spans:
        q_x = "left" if s["cx"] < mid_x else "right"
        q_y = "top" if s["cy"] < mid_y else "bottom"
        quadrant_counts[f"{q_y}-{q_x}"] += 1

    for quadrant, count in sorted(quadrant_counts.items()):
        q_y, q_x = quadrant.split("-")
        x1 = 0 if q_x == "left" else mid_x
        x2 = mid_x if q_x == "left" else pw
        y1 = 0 if q_y == "top" else mid_y
        y2 = mid_y if q_y == "top" else ph

        # Check if this quadrant is primarily title block
        is_title = False
        for gx in range(int(x1 // _CELL_SIZE), int(x2 // _CELL_SIZE) + 1):
            for gy in range(int(y1 // _CELL_SIZE), int(y2 // _CELL_SIZE) + 1):
                if (gx, gy) in title_block_cells:
                    is_title = True
                    break

        label = "title_block" if is_title else quadrant
        regions.append({
            "id": quadrant,
            "label": label,
            "bbox": [x1, y1, x2, y2],
            "span_count": count,
        })

    return {
        "page_size": [pw, ph],
        "regions": regions,
    }


def assign_view_to_line(line_text: str, line_index: int, all_spans: list, pw: float, ph: float) -> str:
    """
    Assign a view region label to a text line based on its approximate position.

    This is a heuristic — it finds the first span matching the line text
    and returns the quadrant.
    """
    mid_x = pw / 2
    mid_y = ph / 2

    for s in all_spans:
        if s["text"].strip() == line_text.strip():
            q_x = "left" if s["cx"] < mid_x else "right"
            q_y = "top" if s["cy"] < mid_y else "bottom"
            return f"{q_y}-{q_x}"

    return "unknown"


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  View Detection — {pdf_path}")
    print(f"{'='*60}\n")

    result = detect_views(pdf_path)
    print(f"  Page: {result['page_size'][0]:.0f} x {result['page_size'][1]:.0f} pt")
    print(f"  Regions:")
    for r in result["regions"]:
        print(f"    {r['id']:15s} label={r['label']:15s} spans={r['span_count']}")
