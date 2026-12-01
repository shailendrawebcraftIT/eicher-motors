"""
Vector geometry extraction from PDFs using PyMuPDF.

Extracts raw line segments and cubic bezier arcs from the first page
via page.get_drawings(). No classification, filtering, or feature
detection — pure geometric data.
"""

import math
import fitz


def extract_geometry(pdf_path: str) -> dict:
    """
    Extract all vector geometry from the first page of a PDF.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        Dict with two keys:
            lines - list of line segment dicts
            arcs  - list of cubic bezier curve dicts
    """
    doc = fitz.open(pdf_path)
    page = doc[0]
    drawings = page.get_drawings()

    lines = []
    arcs = []

    for path in drawings:
        color = path.get("color")
        width = path.get("width", 0)
        fill = path.get("fill")
        closepath = path.get("closePath", False)
        dashes = path.get("dashes", "")

        path_meta = {
            "color": _normalize_color(color),
            "width": width,
            "fill": _normalize_color(fill),
            "closePath": closepath,
            "dashes": dashes,
        }

        for item in path["items"]:
            kind = item[0]

            if kind == "l":
                p1, p2 = item[1], item[2]
                dx = p2.x - p1.x
                dy = p2.y - p1.y
                length = math.hypot(dx, dy)

                lines.append({
                    "p1": {"x": p1.x, "y": p1.y},
                    "p2": {"x": p2.x, "y": p2.y},
                    "length": length,
                    **path_meta,
                })

            elif kind == "c":
                p1 = item[1]
                c1 = item[2]
                c2 = item[3]
                p2 = item[4]

                arcs.append({
                    "p1": {"x": p1.x, "y": p1.y},
                    "c1": {"x": c1.x, "y": c1.y},
                    "c2": {"x": c2.x, "y": c2.y},
                    "p2": {"x": p2.x, "y": p2.y},
                    **path_meta,
                })

    doc.close()

    return {
        "lines": lines,
        "arcs": arcs,
    }


def _normalize_color(color) -> list | None:
    """Convert fitz color tuple to list, or None if absent."""
    if color is None:
        return None
    return list(color)
