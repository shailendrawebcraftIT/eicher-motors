"""
Global engineering rules extraction from CAD drawing text entities.

Extracts units, general notes, tolerance callouts, and title block
text from the bottom-right region of the drawing (where title blocks
and general notes are conventionally placed).
"""

import re


# ── Keyword sets ─────────────────────────────────────────────────────

_NOTE_KEYWORDS = [
    "DO NOT SCALE",
    "DEBURR",
    "NOTE",
    "APPLY",
    "CASTING",
    "BREAK ALL",
    "SHARP EDGES",
    "SURFACE FINISH",
    "THIRD ANGLE",
    "FIRST ANGLE",
    "ALL DIMENSIONS",
    "INTERPRET",
    "MATERIAL",
]

_TOLERANCE_KEYWORDS = [
    "UNLESS SPECIFIED",
    "UNLESS OTHERWISE",
    "TOLERANCE",
    "GENERAL TOLERANCE",
    "ISO 2768",
    "R1",
    "R2",
    "UNSPECIFIED RADII",
    "ANGULAR",
    "LINEAR",
]

_UNITS_PATTERN = re.compile(r'\bMM\b|\bMILLIMET', re.IGNORECASE)


def extract_global_rules(
    text_entities: list,
    page_width_mm: float,
    page_height_mm: float,
) -> dict:
    """
    Extract global engineering rules from text entities.

    Focuses on the bottom-right region of the drawing where title
    blocks and general notes are conventionally placed.

    Args:
        text_entities: Merged text span dicts with "text", "center",
                       "bbox", "size" keys (in mm coordinates).
        page_width_mm:  Page width in mm.
        page_height_mm: Page height in mm.

    Returns:
        Dict with keys: units, notes, tolerances, title_block.
    """
    if not text_entities:
        return _empty_result()

    # ── 1. Filter to bottom-right region ─────────────────────────────
    x_threshold = page_width_mm * 0.6
    y_threshold = page_height_mm * 0.6

    region_texts = []
    for entity in text_entities:
        center = entity.get("center")
        if not center:
            continue

        cx, cy = _get_xy(center)

        if cx > x_threshold and cy > y_threshold:
            raw = entity.get("text", "").strip()
            if raw:
                region_texts.append(raw)

    # Also scan ALL text for strong keyword matches (notes sometimes
    # appear outside the title block region).
    all_texts = []
    for entity in text_entities:
        raw = entity.get("text", "").strip()
        if raw:
            all_texts.append(raw)

    # ── 2. Detect units ──────────────────────────────────────────────
    units = None
    for text in region_texts + all_texts:
        if _UNITS_PATTERN.search(text):
            units = "MM"
            break

    # ── 3. Detect notes ──────────────────────────────────────────────
    notes = []
    seen_notes = set()
    for text in region_texts + all_texts:
        upper = text.upper()
        for keyword in _NOTE_KEYWORDS:
            if keyword in upper and text not in seen_notes:
                notes.append(text)
                seen_notes.add(text)
                break

    # ── 4. Detect tolerances ─────────────────────────────────────────
    tolerances = []
    seen_tol = set()
    for text in region_texts + all_texts:
        upper = text.upper()
        for keyword in _TOLERANCE_KEYWORDS:
            if keyword in upper and text not in seen_tol:
                tolerances.append(text)
                seen_tol.add(text)
                break

    # ── 5. Title block (basic key-value from region text) ────────────
    title_block = _extract_title_block(region_texts)

    return {
        "units": units,
        "notes": notes,
        "tolerances": tolerances,
        "title_block": title_block,
    }


# ── Helpers ──────────────────────────────────────────────────────────

_TITLE_BLOCK_KEYS = [
    "DRAWING NO",
    "DWG NO",
    "PART NO",
    "PART NAME",
    "MATERIAL",
    "SCALE",
    "DATE",
    "DRAWN",
    "CHECKED",
    "APPROVED",
    "REV",
    "REVISION",
    "SHEET",
    "WEIGHT",
    "FINISH",
    "TITLE",
]

_TITLE_BLOCK_RE = re.compile(
    r'^(' + '|'.join(re.escape(k) for k in _TITLE_BLOCK_KEYS) + r')\s*[:.\-]?\s*(.+)',
    re.IGNORECASE,
)


def _extract_title_block(region_texts: list[str]) -> dict:
    """Try to match key-value pairs from title block region text."""
    block = {}
    for text in region_texts:
        m = _TITLE_BLOCK_RE.match(text.strip())
        if m:
            key = m.group(1).strip().upper().replace(" ", "_")
            value = m.group(2).strip()
            if value:
                block[key] = value
    return block


def _get_xy(center) -> tuple[float, float]:
    """Extract x, y from center (dict or list)."""
    if isinstance(center, dict):
        return center.get("x", 0), center.get("y", 0)
    if isinstance(center, (list, tuple)) and len(center) >= 2:
        return center[0], center[1]
    return 0, 0


def _empty_result() -> dict:
    return {
        "units": None,
        "notes": [],
        "tolerances": [],
        "title_block": {},
    }
