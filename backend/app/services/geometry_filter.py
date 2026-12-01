"""
Post-processing filter to remove micro geometry from CAD extractions.

Tiny line segments (tessellated curves, rendering artifacts) pollute
downstream feature detection and slow processing.  This module removes
entities below a configurable size threshold.
"""

import math

_DEFAULT_MIN_LENGTH_MM = 0.5  # minimum line length in mm
_DEFAULT_MIN_CHORD_MM = 0.5   # minimum arc chord length in mm


def filter_micro_geometry(
    geometry: dict,
    min_line_length: float = _DEFAULT_MIN_LENGTH_MM,
    min_arc_chord: float = _DEFAULT_MIN_CHORD_MM,
) -> dict:
    """
    Remove lines and arcs smaller than the given thresholds.

    Args:
        geometry:        Dict with "lines" and "arcs" lists.
        min_line_length: Discard lines shorter than this (mm).
        min_arc_chord:   Discard arcs whose chord (p1→p2) is
                         shorter than this (mm).

    Returns:
        New dict with the same structure, micro entities removed.
    """
    filtered_lines = [
        line for line in geometry.get("lines", [])
        if line.get("length", 0) >= min_line_length
    ]

    filtered_arcs = [
        arc for arc in geometry.get("arcs", [])
        if _chord_length(arc) >= min_arc_chord
    ]

    return {
        "lines": filtered_lines,
        "arcs": filtered_arcs,
    }


def _chord_length(arc: dict) -> float:
    """Straight-line distance from arc start (p1) to arc end (p2)."""
    p1 = arc.get("p1", {})
    p2 = arc.get("p2", {})
    dx = p2.get("x", 0) - p1.get("x", 0)
    dy = p2.get("y", 0) - p1.get("y", 0)
    return math.hypot(dx, dy)
