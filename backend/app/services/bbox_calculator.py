"""
Bounding box computation for CAD geometry entities.

Adds an axis-aligned bounding box to every line, arc, and circle
for spatial indexing and fast overlap queries.
"""


def add_bounding_boxes(geometry: dict) -> dict:
    """
    Add a ``"bbox"`` field to every entity in the geometry dict.

    Args:
        geometry: Dict with optional keys "lines", "arcs", "circles".

    Returns:
        Same dict, each entity now has ``"bbox": {"x0", "y0", "x1", "y1"}``.
    """
    for line in geometry.get("lines", []):
        line["bbox"] = _bbox_line(line)

    for arc in geometry.get("arcs", []):
        arc["bbox"] = _bbox_arc(arc)

    for circle in geometry.get("circles", []):
        circle["bbox"] = _bbox_circle(circle)

    return geometry


def _bbox_line(line: dict) -> dict:
    p1 = line["p1"]
    p2 = line["p2"]
    return {
        "x0": min(p1["x"], p2["x"]),
        "y0": min(p1["y"], p2["y"]),
        "x1": max(p1["x"], p2["x"]),
        "y1": max(p1["y"], p2["y"]),
    }


def _bbox_arc(arc: dict) -> dict:
    xs = [arc["p1"]["x"], arc["c1"]["x"], arc["c2"]["x"], arc["p2"]["x"]]
    ys = [arc["p1"]["y"], arc["c1"]["y"], arc["c2"]["y"], arc["p2"]["y"]]
    return {
        "x0": min(xs),
        "y0": min(ys),
        "x1": max(xs),
        "y1": max(ys),
    }


def _bbox_circle(circle: dict) -> dict:
    cx = circle["center"]["x"]
    cy = circle["center"]["y"]
    r = circle["radius"]
    return {
        "x0": cx - r,
        "y0": cy - r,
        "x1": cx + r,
        "y1": cy + r,
    }
