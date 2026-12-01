"""
Dimension text classification for CAD engineering drawings.

Identifies dimension-related text from extracted PDF text entities
and classifies them into engineering dimension types with parsed
nominal values and tolerances.

Supported types:
    linear, diameter, radius, angular, thread, chamfer, limit, fit
"""

import re
import uuid


def classify_dimension_text(text_entities: list[dict]) -> list[dict]:
    """
    Filter and classify dimension text from a list of text entities.

    Args:
        text_entities: List of merged text span dicts, each with
                       "text", "center", "bbox", "size", "font".

    Returns:
        List of classified dimension dicts (non-dimension text excluded).
    """
    dimensions = []

    for entity in text_entities:
        raw = entity.get("text", "").strip()
        if not raw:
            continue

        # Normalize: commas → dots, collapse whitespace
        normalized = raw.replace(",", ".").strip()

        result = _try_classify(normalized)
        if result is None:
            continue

        dim_type, value = result

        dimensions.append({
            "id": str(uuid.uuid4()),
            "type": dim_type,
            "raw_text": raw,
            "value": value,
            "position": _get_position(entity),
            "bbox": entity.get("bbox"),
            "font_size": entity.get("size"),
        })

    return dimensions


# ── Classification engine ─────────────────────────────────────────────

def _try_classify(text: str) -> tuple[str, dict] | None:
    """
    Attempt to classify a text string as a dimension.

    Returns (type, value_dict) or None if not a dimension.
    Patterns are tested in priority order — first match wins.
    """
    # Order matters: more specific patterns first to avoid false matches.

    # ── Chamfer: "2X45°", "1.5 x 30°", "0.5X45", "45 X2" ──────────
    m = re.match(
        r'^([\d.]+)\s*[Xx×]\s*([\d.]+)\s*°?$',
        text,
    )
    if m:
        v1 = float(m.group(1))
        v2 = float(m.group(2))
        # Determine which is the angle (15–60°) and which is depth
        if 15 <= v2 <= 60 and v1 < 20:
            return "chamfer", {"nominal_depth": v1, "angle_deg": v2}
        if 15 <= v1 <= 60 and v2 < 20:
            return "chamfer", {"nominal_depth": v2, "angle_deg": v1}

    # ── Thread: "M8", "M10x1.5", "M8x1.25" ──────────────────────────
    m = re.match(
        r'^M(\d+(?:\.\d+)?)\s*(?:[Xx×]\s*([\d.]+))?$',
        text,
    )
    if m:
        diameter = float(m.group(1))
        pitch = float(m.group(2)) if m.group(2) else None
        return "thread", {
            "nominal": diameter,
            "pitch": pitch,
        }

    # ── Fit class: "50H7", "40g6", "281h8", "50H7g6" ─────────────────
    m = re.match(
        r'^([\d.]+)\s*([A-Z])(\d+)\s*(?:([a-z])(\d+))?$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        hole_letter = m.group(2)
        hole_grade = int(m.group(3))
        shaft_letter = m.group(4)
        shaft_grade = int(m.group(5)) if m.group(5) else None
        fit_class = f"{hole_letter}{hole_grade}"
        if shaft_letter:
            fit_class += f"{shaft_letter}{shaft_grade}"
        return "fit", {
            "nominal": nominal,
            "fit_class": fit_class,
            "hole_class": f"{hole_letter}{hole_grade}",
            "shaft_class": f"{shaft_letter}{shaft_grade}" if shaft_letter else None,
        }

    # ── Fit class lowercase: "281h8", "100R7" ─────────────────────────
    # Valid ISO 286 fit letters (hole basis uppercase, shaft basis lowercase)
    _VALID_FIT_LETTERS = set("ABCDEFGHJKMNPRSTUVXYZabcdefghjkmnprstuvxyz")
    m = re.match(
        r'^([\d.]+)\s*([A-Za-z])(\d{1,2})$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        letter = m.group(2)
        grade = int(m.group(3))
        if letter in _VALID_FIT_LETTERS and 1 <= grade <= 18 and nominal >= 1:
            return "fit", {
                "nominal": nominal,
                "fit_class": f"{letter}{grade}",
                "hole_class": f"{letter}{grade}" if letter.isupper() else None,
                "shaft_class": f"{letter}{grade}" if letter.islower() else None,
            }

    # ── Diameter with tolerance: "Ø50 ±0.02", "⌀20" ──────────────────
    m = re.match(
        r'^[ØⲪ∅⌀]\s*([\d.]+)\s*(?:[±]\s*([\d.]+))?$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        tol = float(m.group(2)) if m.group(2) else None
        value = {"nominal": nominal, "is_diameter": True}
        if tol is not None:
            value["tolerance_plus"] = tol
            value["tolerance_minus"] = -tol
        return "diameter", value

    # ── Radius: "R10", "R 5.5", "R0.5", "R80" ───────────────────────
    m = re.match(
        r'^R\s*([\d.]+)$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        return "radius", {
            "nominal": nominal,
            "is_radius": True,
        }

    # ── Angular: "45°", "90 °", "120°" ───────────────────────────────
    m = re.match(
        r'^([\d.]+)\s*°$',
        text,
    )
    if m:
        angle = float(m.group(1))
        if 0 < angle <= 360:
            return "angular", {
                "nominal": angle,
            }

    # ── Limit dimension: "24.98-25.02" ──────────────────────────────
    # True limit dimensions have two values close to each other.
    # Reject standard refs like "81-2021" (ratio > 5x) and
    # negative tolerance notation like "37-0.5" (second value much smaller).
    m = re.match(
        r'^([\d.]+)\s*[-–]\s*([\d.]+)$',
        text,
    )
    if m:
        v1 = float(m.group(1))
        v2 = float(m.group(2))
        if v1 > 0 and v2 > 0:
            high = max(v1, v2)
            low = min(v1, v2)
            # Limit dims: the two values must be close (within ~5% of each other)
            # e.g. 24.98-25.02 → ratio ≈ 1.0, valid
            # e.g. 81-2021     → ratio ≈ 25, reject
            # e.g. 37-0.5      → ratio ≈ 74, reject
            ratio = high / low if low > 0 else 999
            if ratio < 1.5 and "." in m.group(1) and "." in m.group(2):
                nominal = round((low + high) / 2, 4)
                return "limit", {
                    "nominal": nominal,
                    "upper_limit": high,
                    "lower_limit": low,
                    "tolerance_plus": round(high - nominal, 4),
                    "tolerance_minus": round(low - nominal, 4),
                }

    # ── Linear with bilateral tolerance: "25 ±0.02" ──────────────────
    m = re.match(
        r'^([\d.]+)\s*[±]\s*([\d.]+)$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        tol = float(m.group(2))
        return "linear", {
            "nominal": nominal,
            "tolerance_plus": tol,
            "tolerance_minus": -tol,
        }

    # ── Linear with asymmetric tolerance: "25 +0.1 -0.05" ────────────
    m = re.match(
        r'^([\d.]+)\s*\+\s*([\d.]+)\s*-\s*([\d.]+)$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        plus = float(m.group(2))
        minus = float(m.group(3))
        return "linear", {
            "nominal": nominal,
            "tolerance_plus": plus,
            "tolerance_minus": -minus,
        }

    # ── Plain linear number: "25", "155.0", "334.6" ──────────────────
    # Must be a standalone number, not a single digit (avoid "A", "3" labels)
    m = re.match(
        r'^([\d.]+)$',
        text,
    )
    if m:
        try:
            nominal = float(m.group(1))
        except ValueError:
            return None
        # Filter: reject single digits ≤ 9 (usually labels/notes),
        # allow decimals like "0.15" and numbers ≥ 10
        if nominal < 10 and "." not in m.group(1):
            return None
        # Reject bare "0"
        if nominal == 0:
            return None
        return "linear", {
            "nominal": nominal,
        }

    # ── Reference dimension: "(226)", "(TYP)" ────────────────────────
    m = re.match(
        r'^\(([\d.]+)\)$',
        text,
    )
    if m:
        nominal = float(m.group(1))
        return "linear", {
            "nominal": nominal,
            "is_reference": True,
        }

    return None


# ── Helpers ───────────────────────────────────────────────────────────

def _get_position(entity: dict) -> dict:
    """Extract position from entity center or bbox."""
    center = entity.get("center")
    if center:
        if isinstance(center, dict):
            return {"x": center["x"], "y": center["y"]}
        if isinstance(center, (list, tuple)) and len(center) >= 2:
            return {"x": center[0], "y": center[1]}
    return {"x": 0, "y": 0}
