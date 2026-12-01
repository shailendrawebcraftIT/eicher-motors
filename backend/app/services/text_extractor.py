"""
Text extraction and merging from vector PDFs using PyMuPDF.

Stage 1 — extract every raw text span from the first page.
Stage 2 — merge horizontally adjacent spans on the same line
          into complete strings (e.g. "Ø" + "50" → "Ø50").
"""

import fitz


def _classify_direction(dx: float, dy: float) -> str:
    """Bucket a writing-direction vector into h / v_up / v_down / other."""
    if abs(dx) >= 0.85 and abs(dy) <= 0.4:
        return "h"          # horizontal, x-increasing
    if abs(dy) >= 0.85 and abs(dx) <= 0.4:
        # PDF y grows downward; dir=(0,-1) means writing direction is
        # "up the page" (y-decreasing). dir=(0, 1) is the opposite.
        return "v_up" if dy < 0 else "v_down"
    return "other"


def extract_text_entities(pdf_path: str) -> list[dict]:
    """
    Extract all text spans from the first page of a vector PDF.

    Args:
        pdf_path: Absolute or relative path to the PDF file.

    Returns:
        List of dicts, each containing:
            - text:      stripped text content
            - bbox:      [x0, y0, x1, y1] in PDF points
            - center:    [cx, cy] midpoint of bbox
            - size:      font size in points
            - font:      font name string
            - direction: (dx, dy) writing-direction unit vector
            - rotation:  "h" | "v_up" | "v_down" | "other"
    """
    doc = fitz.open(pdf_path)
    page = doc[0]
    page_dict = page.get_text("dict")

    entities = []

    for block in page_dict["blocks"]:
        if block.get("type") != 0:
            continue

        for line in block["lines"]:
            ldir = tuple(line.get("dir", (1.0, 0.0)))
            rotation = _classify_direction(ldir[0], ldir[1])

            for span in line["spans"]:
                text = span["text"].strip()
                if not text:
                    continue

                x0, y0, x1, y1 = span["bbox"]

                entities.append({
                    "text": text,
                    "bbox": [x0, y0, x1, y1],
                    "center": [(x0 + x1) / 2, (y0 + y1) / 2],
                    "size": span["size"],
                    "font": span["font"],
                    "direction": ldir,
                    "rotation": rotation,
                })

    doc.close()
    return entities


# ---------------------------------------------------------------------------
# Stage 2 — Merge fragmented spans into complete strings
# ---------------------------------------------------------------------------

_DEFAULT_Y_TOLERANCE = 3.0   # max vertical offset to be "same line"
_DEFAULT_X_GAP = 5.0         # max horizontal gap to merge


def merge_text_spans(
    spans: list[dict],
    y_tolerance: float = _DEFAULT_Y_TOLERANCE,
    x_gap: float = _DEFAULT_X_GAP,
) -> list[dict]:
    """
    Merge adjacent text spans into complete strings.

    Handles three reading orientations independently:
      - Horizontal text (dir≈(1,0)): merge spans on the same Y row,
        adjacent in X. This is the original behaviour.
      - Vertical-up text (dir=(0,-1)): merge spans in the same X column,
        adjacent in Y. CAD drawings render bearing-seat / shaft callouts
        this way and the per-character spans must be reassembled along
        the column to recover strings like '130H8' or '-0.149'.
      - Vertical-down text (dir=(0,1)): same column logic but reading
        order is Y-ascending.

    Spans without an explicit `rotation` field are treated as horizontal
    (backwards-compatible with callers that hand in unannotated dicts).
    """
    if not spans:
        return []

    horizontal: list[dict] = []
    vertical_up: list[dict] = []
    vertical_down: list[dict] = []
    other: list[dict] = []

    for s in spans:
        rot = s.get("rotation", "h")
        if rot == "h":
            horizontal.append(s)
        elif rot == "v_up":
            vertical_up.append(s)
        elif rot == "v_down":
            vertical_down.append(s)
        else:
            other.append(s)

    merged = _merge_horizontal(horizontal, y_tolerance, x_gap)
    merged.extend(_merge_vertical(vertical_up, x_tolerance=y_tolerance,
                                  y_gap=x_gap, reading_y_descending=True))
    merged.extend(_merge_vertical(vertical_down, x_tolerance=y_tolerance,
                                  y_gap=x_gap, reading_y_descending=False))
    # Diagonal / unknown rotations are passed through unchanged so they
    # at least remain available to downstream parsers.
    for s in other:
        merged.append(_copy_span(s))

    return merged


def _merge_horizontal(spans: list[dict],
                      y_tolerance: float,
                      x_gap: float) -> list[dict]:
    """Original same-row merger for left-to-right text."""
    if not spans:
        return []

    sorted_spans = sorted(spans, key=lambda s: (s["center"][1], s["bbox"][0]))

    lines: list[list[dict]] = []
    current_line: list[dict] = [sorted_spans[0]]

    for span in sorted_spans[1:]:
        prev_y = current_line[-1]["center"][1]
        curr_y = span["center"][1]

        if abs(curr_y - prev_y) <= y_tolerance:
            current_line.append(span)
        else:
            lines.append(current_line)
            current_line = [span]
    lines.append(current_line)

    merged: list[dict] = []
    for line_spans in lines:
        line_spans.sort(key=lambda s: s["bbox"][0])
        group = _copy_span(line_spans[0])

        for span in line_spans[1:]:
            gap = span["bbox"][0] - group["bbox"][2]
            if gap <= x_gap:
                needs_space = gap > 1.0 and not group["text"].endswith(" ")
                group["text"] += (" " if needs_space else "") + span["text"]
                group["bbox"][2] = max(group["bbox"][2], span["bbox"][2])
                group["bbox"][1] = min(group["bbox"][1], span["bbox"][1])
                group["bbox"][3] = max(group["bbox"][3], span["bbox"][3])
                group["center"] = [
                    (group["bbox"][0] + group["bbox"][2]) / 2,
                    (group["bbox"][1] + group["bbox"][3]) / 2,
                ]
            else:
                merged.append(group)
                group = _copy_span(span)
        merged.append(group)

    return merged


def _merge_vertical(spans: list[dict],
                    x_tolerance: float,
                    y_gap: float,
                    reading_y_descending: bool) -> list[dict]:
    """Same-column merger for rotated (vertical) text.

    Groups spans by their X centroid (within `x_tolerance` pt) into
    columns, then within each column merges spans whose Y-edges are
    within `y_gap` pt of each other in the reading direction.

    For dir=(0,-1) (writing "up" the page) reading order is the
    bottom of the column first → top, i.e. **Y descending**. For
    dir=(0,+1) it is **Y ascending**.
    """
    if not spans:
        return []

    sorted_spans = sorted(spans, key=lambda s: (s["center"][0], s["bbox"][1]))

    columns: list[list[dict]] = []
    current: list[dict] = [sorted_spans[0]]

    for span in sorted_spans[1:]:
        prev_x = current[-1]["center"][0]
        curr_x = span["center"][0]
        if abs(curr_x - prev_x) <= x_tolerance:
            current.append(span)
        else:
            columns.append(current)
            current = [span]
    columns.append(current)

    merged: list[dict] = []
    for col_spans in columns:
        # Sort within the column in WRITING (= reading) order
        col_spans.sort(
            key=lambda s: s["bbox"][1],
            reverse=reading_y_descending,
        )

        group = _copy_span(col_spans[0])
        for span in col_spans[1:]:
            if reading_y_descending:
                # group covers higher y, span should be just below
                # (lower y in PDF coords means higher on the page)
                gap = group["bbox"][1] - span["bbox"][3]
            else:
                gap = span["bbox"][1] - group["bbox"][3]

            if gap <= y_gap:
                needs_space = gap > 1.0 and not group["text"].endswith(" ")
                group["text"] += (" " if needs_space else "") + span["text"]
                group["bbox"][0] = min(group["bbox"][0], span["bbox"][0])
                group["bbox"][2] = max(group["bbox"][2], span["bbox"][2])
                group["bbox"][1] = min(group["bbox"][1], span["bbox"][1])
                group["bbox"][3] = max(group["bbox"][3], span["bbox"][3])
                group["center"] = [
                    (group["bbox"][0] + group["bbox"][2]) / 2,
                    (group["bbox"][1] + group["bbox"][3]) / 2,
                ]
            else:
                merged.append(group)
                group = _copy_span(span)
        merged.append(group)

    return merged


def _copy_span(span: dict) -> dict:
    """Shallow-copy a span dict with a fresh bbox list."""
    out = {
        "text": span["text"],
        "bbox": list(span["bbox"]),
        "center": list(span["center"]),
        "size": span["size"],
        "font": span["font"],
    }
    if "direction" in span:
        out["direction"] = span["direction"]
    if "rotation" in span:
        out["rotation"] = span["rotation"]
    return out
