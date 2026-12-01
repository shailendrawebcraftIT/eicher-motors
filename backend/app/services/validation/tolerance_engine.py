"""
Phase 3 — Tolerance engine.

Converts classified dimension values into numeric min/max ranges
for use by the validation engine.

Handles all dimension value formats produced by dimension_classifier:
    - plain nominal (no tolerance)
    - symmetric tolerance (tolerance_plus / tolerance_minus)
    - asymmetric tolerance
    - limit dimensions (upper_limit / lower_limit)
    - fit classes (ISO 286 lookup)
"""


# ── ISO 286 fundamental deviation + IT grade tables (subset) ─────────
# Covers common hole-basis fits for nominal ranges up to 500mm.
# Key: (letter, grade) → (lower_dev_um, upper_dev_um) relative to nominal.
# Only the most common fits are included; unknown fits fall back to ±0.

_ISO_286_HOLE = {
    # H fits (zero lower deviation)
    ("H", 6):  (0, 13),    ("H", 7):  (0, 21),    ("H", 8):  (0, 33),
    ("H", 9):  (0, 52),    ("H", 10): (0, 84),    ("H", 11): (0, 130),
    # G fits
    ("G", 6):  (5, 18),    ("G", 7):  (5, 26),
    # J fits (approximate)
    ("J", 6):  (-5, 8),    ("J", 7):  (-7, 14),
    # K fits
    ("K", 6):  (-9, 4),    ("K", 7):  (-14, 7),
    # M fits
    ("M", 6):  (-13, 0),   ("M", 7):  (-14, 7),
    # N fits
    ("N", 6):  (-17, -4),  ("N", 7):  (-21, 0),
    # P fits
    ("P", 6):  (-26, -13), ("P", 7):  (-33, -12),
}

_ISO_286_SHAFT = {
    # h fits (zero upper deviation)
    ("h", 5):  (-9, 0),    ("h", 6):  (-13, 0),   ("h", 7):  (-21, 0),
    ("h", 8):  (-33, 0),   ("h", 9):  (-52, 0),
    # g fits
    ("g", 5):  (-14, -5),  ("g", 6):  (-20, -7),
    # f fits
    ("f", 6):  (-30, -17), ("f", 7):  (-36, -15),
    # e fits
    ("e", 7):  (-50, -29), ("e", 8):  (-61, -28),
    # k fits
    ("k", 5):  (1, 10),    ("k", 6):  (1, 14),
    # m fits
    ("m", 5):  (4, 13),    ("m", 6):  (4, 17),
    # p fits
    ("p", 5):  (12, 21),   ("p", 6):  (12, 25),
}


def compute_tolerance_range(dimension: dict) -> dict:
    """
    Convert a classified dimension into a min/max range.

    Args:
        dimension: A classified dimension dict with "value" field
                   as produced by dimension_classifier.

    Returns:
        {"min": float, "max": float}
        Returns {"min": 0, "max": 0} if value is unusable.
    """
    value = dimension.get("value")
    if value is None:
        return {"min": 0.0, "max": 0.0}

    # Plain number (legacy / simplified)
    if isinstance(value, (int, float)):
        v = float(value)
        return {"min": v, "max": v}

    if not isinstance(value, dict):
        return {"min": 0.0, "max": 0.0}

    nominal = value.get("nominal")
    if nominal is None:
        return {"min": 0.0, "max": 0.0}
    nominal = float(nominal)

    # ── Limit dimensions (already have explicit bounds) ──────────────
    upper_limit = value.get("upper_limit")
    lower_limit = value.get("lower_limit")
    if upper_limit is not None and lower_limit is not None:
        return {
            "min": float(lower_limit),
            "max": float(upper_limit),
        }

    # ── Tolerance plus/minus ─────────────────────────────────────────
    tol_plus = value.get("tolerance_plus")
    tol_minus = value.get("tolerance_minus")
    if tol_plus is not None and tol_minus is not None:
        return {
            "min": round(nominal + float(tol_minus), 6),
            "max": round(nominal + float(tol_plus), 6),
        }

    # ── Fit class → ISO 286 lookup ───────────────────────────────────
    fit_class = value.get("fit_class")
    if fit_class:
        result = _resolve_fit_class(nominal, fit_class)
        if result:
            return result

    # Separate hole/shaft class fields
    hole_class = value.get("hole_class")
    shaft_class = value.get("shaft_class")
    if hole_class:
        result = _resolve_fit_class(nominal, hole_class)
        if result:
            return result
    if shaft_class:
        result = _resolve_fit_class(nominal, shaft_class)
        if result:
            return result

    # ── No tolerance info → exact nominal ────────────────────────────
    return {"min": nominal, "max": nominal}


def _resolve_fit_class(nominal: float, fit_str: str) -> dict | None:
    """
    Resolve an ISO 286 fit class string like "H7" or "g6" to a range.

    Uses a lookup table for common fits. Returns None if not found.
    """
    if not fit_str or len(fit_str) < 2:
        return None

    letter = fit_str[0]
    try:
        grade = int(fit_str[1:])
    except ValueError:
        return None

    # Look up in hole or shaft table
    table = _ISO_286_HOLE if letter.isupper() else _ISO_286_SHAFT
    devs = table.get((letter, grade))
    if devs is None:
        return None

    lower_um, upper_um = devs
    return {
        "min": round(nominal + lower_um / 1000.0, 6),
        "max": round(nominal + upper_um / 1000.0, 6),
    }
