"""
Coordinate normalization for CAD geometry extracted from PDFs.

Converts all positions from PDF points to millimeters and optionally
flips the Y-axis so that the origin sits at the bottom-left (CAD
convention) instead of the top-left (PDF convention).
"""

# 1 PDF point = 1/72 inch, 1 inch = 25.4 mm
_PT_TO_MM = 25.4 / 72.0


def normalize_coordinates(
    data: dict,
    page_height_pt: float | None = None,
) -> dict:
    """
    Convert every coordinate in *data* from PDF points to millimeters.

    Args:
        data: Combined extraction result with keys:
              - "lines"  (from geometry_extractor)
              - "arcs"   (from geometry_extractor)
              - "text"   (from text_extractor / merge_text_spans)
        page_height_pt: If provided, Y values are flipped so that
                        y=0 is the bottom of the page (standard CAD).
                        Pass ``page.rect.height`` from PyMuPDF.

    Returns:
        New dict with identical structure but all coordinates in mm.
    """
    flip_y = page_height_pt is not None

    def _cvt(val: float) -> float:
        return val * _PT_TO_MM

    def _cvt_y(val: float) -> float:
        if flip_y:
            return (page_height_pt - val) * _PT_TO_MM
        return val * _PT_TO_MM

    def _cvt_point(pt: dict) -> dict:
        return {"x": _cvt(pt["x"]), "y": _cvt_y(pt["y"])}

    # ── lines ─────────────────────────────────────────────────────────
    norm_lines = []
    for line in data.get("lines", []):
        norm_line = {
            **line,
            "p1": _cvt_point(line["p1"]),
            "p2": _cvt_point(line["p2"]),
            "length": _cvt(line["length"]),
        }
        norm_lines.append(norm_line)

    # ── arcs (cubic beziers) ──────────────────────────────────────────
    norm_arcs = []
    for arc in data.get("arcs", []):
        norm_arc = {
            **arc,
            "p1": _cvt_point(arc["p1"]),
            "c1": _cvt_point(arc["c1"]),
            "c2": _cvt_point(arc["c2"]),
            "p2": _cvt_point(arc["p2"]),
        }
        norm_arcs.append(norm_arc)

    # ── text spans ────────────────────────────────────────────────────
    norm_text = []
    for span in data.get("text", []):
        x0, y0, x1, y1 = span["bbox"]

        ny0 = _cvt_y(y0)
        ny1 = _cvt_y(y1)
        # After Y-flip the top/bottom swap; keep y_min < y_max.
        bbox_y_min = min(ny0, ny1)
        bbox_y_max = max(ny0, ny1)

        norm_span = {
            **span,
            "bbox": [_cvt(x0), bbox_y_min, _cvt(x1), bbox_y_max],
            "center": [
                _cvt((x0 + x1) / 2),
                (bbox_y_min + bbox_y_max) / 2,
            ],
            "size": _cvt(span["size"]),
        }
        norm_text.append(norm_span)

    return {
        "lines": norm_lines,
        "arcs": norm_arcs,
        "text": norm_text,
    }
