"""
Rule-based line style classification for CAD vector geometry.

Classifies each line or arc as:
    "visible"      — solid outline / feature edge
    "hidden"       — dashed or light-gray line (behind-surface geometry)
    "center"       — centerline (long-short-short dash pattern)
    "construction" — hairline helper geometry (near-zero width)

Uses dash pattern, stroke color, and width from PDF drawings.

Classification priority:
    1. Dash pattern  (highest — unambiguous signal)
    2. Color         (light gray = hidden, even without dashes)
    3. Width         (hairlines = construction, medium gray = hidden)
    4. Default       → "visible"
"""

import re


# ── Thresholds (tuned on real Eicher Motors CAD PDFs) ─────────────────

_GRAY_HIDDEN_THRESHOLD = 0.65      # avg RGB ≥ this → hidden
_GRAY_SOFT_THRESHOLD = 0.55        # avg RGB ≥ this AND mid-width → hidden
_CONSTRUCTION_WIDTH_MAX = 0.001    # width below this → construction
_HIDDEN_WIDTH_RANGE = (0.6, 0.85)  # width in this range + gray → hidden


def classify_line_style(entity: dict) -> str:
    """
    Classify a single line or arc entity by its visual style.

    Args:
        entity: Dict with "width", "dashes", and "color" keys
                (as produced by geometry_extractor.extract_geometry).

    Returns:
        One of "visible", "hidden", "center", or "construction".
    """
    dashes = entity.get("dashes")
    width = entity.get("width") or 0.0
    color = entity.get("color")

    # ── 1. Dash-based classification (highest priority) ──────────────
    segments = _parse_dash_pattern(dashes)

    if segments:
        if _is_center_pattern(segments):
            return "center"
        if _is_hidden_pattern(segments):
            return "hidden"
        # Any other non-empty dash pattern → hidden
        return "hidden"

    # ── 2. Color-based fallback ──────────────────────────────────────
    avg_rgb = _avg_rgb(color)

    if avg_rgb is not None:
        # Strong gray (avg ≥ 0.65) → hidden regardless of width
        #   e.g. (0.69, 0.69, 0.71) width=0.72 → hidden
        if avg_rgb >= _GRAY_HIDDEN_THRESHOLD:
            return "hidden"

        # Softer gray (avg ≥ 0.55) with mid-range width → hidden
        #   e.g. (0.57, 0.59, 0.63) width=0.36
        if avg_rgb >= _GRAY_SOFT_THRESHOLD:
            if _HIDDEN_WIDTH_RANGE[0] <= width <= _HIDDEN_WIDTH_RANGE[1]:
                return "hidden"
            # Thin gray lines at this level are still "hidden"
            # (dimension annotation lines drawn in lighter weight)
            return "hidden"

    # ── 3. Width-based fallback ──────────────────────────────────────
    if 0 < width < _CONSTRUCTION_WIDTH_MAX:
        return "construction"

    # ── 4. Default ───────────────────────────────────────────────────
    return "visible"


def classify_all(entities: list[dict]) -> list[dict]:
    """
    Add a ``"style"`` field to every entity in the list.

    Args:
        entities: List of line or arc dicts.

    Returns:
        Same list, each dict now has ``entity["style"]``.
    """
    for entity in entities:
        entity["style"] = classify_line_style(entity)
    return entities


# ── Internal helpers ──────────────────────────────────────────────────

_DASH_RE = re.compile(r"[\d.]+")


def _parse_dash_pattern(dashes) -> list[float]:
    """
    Extract numeric dash/gap lengths from a PyMuPDF dashes string.

    Examples:
        "[] 0"                          → []          (solid)
        "[ 10.11 6.74 ] 0"             → [10.11, 6.74]
        "[ 33.7 10.1 3.37 6.74 ... ] 0"→ [33.7, 10.1, 3.37, ...]
        None                            → []
    """
    if not dashes or not isinstance(dashes, str):
        return []

    # Strip the trailing phase number after "]"
    bracket_end = dashes.find("]")
    if bracket_end != -1:
        inside = dashes[:bracket_end]
    else:
        inside = dashes

    values = [float(v) for v in _DASH_RE.findall(inside)]
    return values


def _is_center_pattern(segments: list[float]) -> bool:
    """
    Detect a center-line dash pattern.

    Center lines (ISO 128) repeat: long dash — gap — short dash — gap.
    In PDF arrays this appears as 4 or 6 numeric values where the
    longest segment is ≥ 3× the shortest segment.

    Common real-world patterns:
        [33.7, 10.1, 3.37, 6.74, 3.37, 10.1]   ← long-short-short
        [12.8, 12.8, 38.4, 12.8]                ← long-gap variant
    """
    if len(segments) < 4:
        return False

    longest = max(segments)
    shortest = min(segments)

    if shortest <= 0:
        return False

    ratio = longest / shortest
    return ratio >= 3.0


def _is_hidden_pattern(segments: list[float]) -> bool:
    """
    Detect a hidden-line dash pattern.

    Hidden lines (ISO 128) repeat: short dash — gap, roughly uniform.
    Typically 2 values: [dash, gap] with similar magnitudes.
    """
    if len(segments) != 2:
        return False

    dash, gap = segments
    if dash <= 0 or gap <= 0:
        return False

    ratio = max(dash, gap) / min(dash, gap)
    return ratio < 3.0


def _avg_rgb(color) -> float | None:
    """
    Compute the average of an RGB color tuple (each channel 0–1).

    Returns None if color is absent or malformed.
    """
    if color is None:
        return None
    try:
        if len(color) >= 3:
            return (color[0] + color[1] + color[2]) / 3.0
    except (TypeError, IndexError):
        pass
    return None
