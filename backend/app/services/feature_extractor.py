"""
Step 2 — Feature Extraction from engineering drawing text.

Two extraction modes:
  A) Line-based extraction (original) — extracts into categories:
     PCD, hole patterns, diameters, threads, ISO fits

  B) Claude-style extraction (new) — extracts into typed features:
     hole (diameter), dimension (value), radius (value),
     chamfer (length+angle), angle (value)

     Uses type-specific fields (NOT generic "value" for all types),
     with validation and normalization layers.
"""

import re
from typing import List, Optional


def extract_features(lines: List[str]) -> dict:
    """
    Extract engineering features from text lines.

    Args:
        lines: Clean text lines from pdf_text_extractor.

    Returns:
        Dict with keys: pcd, hole_patterns, diameters, threads, fits
    """
    result: dict = {
        "pcd": [],
        "hole_patterns": [],
        "diameters": [],
        "threads": [],
        "fits": [],
    }

    # Join all lines for multi-line pattern context
    full_text = "\n".join(lines)

    # ── PCD ──────────────────────────────────────────────────────────
    _seen_pcd = set()
    for m in re.finditer(r'PCD\s+(\d+\.?\d*)', full_text):
        val = float(m.group(1))
        if val not in _seen_pcd:
            _seen_pcd.add(val)
            result["pcd"].append({"value": val, "confidence": "high", "source": "text"})

    # ── Hole patterns ────────────────────────────────────────────────
    # Strategy: scan each line for hole count, diameter, PCD,
    # then look at neighboring lines (within ±3) for missing info.
    for i, line in enumerate(lines):
        upper = line.upper()

        # Detect hole count: "10 HOLES", "8-HOLES", "10HOLES"
        hole_match = re.search(r'(\d+)\s*[-]?\s*HOLES?', upper)
        if not hole_match:
            continue

        count = int(hole_match.group(1))
        diameter = None
        pcd = None

        # Search current line + nearby lines for diameter and PCD
        context = _get_context(lines, i, window=4)

        # Diameter: Ø22.5 or standalone number near HOLES (e.g. "22.50" on next line)
        dia_confidence = "high"
        dia_match = re.search(r'[Øø](\d+\.?\d*)', context)
        if dia_match:
            diameter = float(dia_match.group(1))
        else:
            # Look for standalone decimal number on nearby lines (likely hole diameter)
            for j in range(max(0, i - 2), min(len(lines), i + 3)):
                nearby = lines[j].strip()
                standalone = re.match(r'^(\d+\.\d+)$', nearby)
                if standalone:
                    candidate = float(standalone.group(1))
                    # Reasonable hole diameter range (1mm - 100mm)
                    if 1 < candidate < 100:
                        diameter = candidate
                        dia_confidence = "medium"  # inferred, no Ø prefix
                        break

        # PCD: "ON PCD 335", "PCD 335"
        pcd_match = re.search(r'PCD\s+(\d+\.?\d*)', context)
        if pcd_match:
            pcd = float(pcd_match.group(1))

        pattern = {
            "count": count,
            "diameter": diameter,
            "pcd": pcd,
            "confidence": "high" if pcd else "medium",
            "diameter_confidence": dia_confidence if diameter else None,
            "source": "text",
        }

        # Avoid duplicates (compare by count + pcd)
        if not any(p["count"] == count and p["pcd"] == pcd for p in result["hole_patterns"]):
            result["hole_patterns"].append(pattern)

    # ── Diameters (standalone Ø values) ──────────────────────────────
    # Match Ø followed by a number, skip hole pattern diameters and material specs
    hole_diameters = {p["diameter"] for p in result["hole_patterns"] if p["diameter"]}
    for m in re.finditer(r'[Øø](\d+\.?\d*)', full_text):
        val = float(m.group(1))
        if val < 1:  # Skip tiny values (noise or material grade like Ø7 in "SG 500/7")
            continue
        # Skip if preceded by "SG" or similar material codes (e.g. "SG 50Ø7")
        before = full_text[max(0, m.start()-5):m.start()]
        if re.search(r'SG\s*\d*$', before):
            continue
        if val not in hole_diameters and not any(d["value"] == val for d in result["diameters"]):
            result["diameters"].append({"value": val, "confidence": "high", "source": "text"})

    # ── Threads ──────────────────────────────────────────────────────
    # M8, M8x1.25, M10x1.5
    for m in re.finditer(r'(M\d+(?:[xX]\d+\.?\d*)?)', full_text):
        thread = m.group(1)
        # Skip false positives like "MM", "MS 81"
        after = full_text[m.end():m.end()+2]
        if after.startswith("M") or after.startswith("S"):
            continue
        if not any(t["value"] == thread for t in result["threads"]):
            result["threads"].append({"value": thread, "confidence": "high", "source": "text"})

    # ── ISO Fits ─────────────────────────────────────────────────────
    # 100H8, 281h8, 50H7 — dimension value + fit letter + IT grade
    # Strict pattern: 2+ digit number, immediately followed by fit letter + 1-2 digit grade
    _FIT_LETTERS = set("ABCDEFGHJKMNPRSTUVXYZabcdefghjkmnprstuvxyz")
    for m in re.finditer(r'\b(\d{2,})([A-Za-z])(\d{1,2})\b', full_text):
        value_str = m.group(1)
        letter = m.group(2)
        grade_str = m.group(3)

        if letter not in _FIT_LETTERS:
            continue

        grade = int(grade_str)
        value = int(value_str)

        # IT grades are 01..18; dimension should be realistic (>=5mm)
        if grade < 1 or grade > 18:
            continue
        if value < 5:
            continue

        # Skip if preceded by alpha (part of a longer code like "CA-25-00047036F6")
        start = m.start()
        if start > 0 and (full_text[start - 1].isalpha() or full_text[start - 1] == '-'):
            continue

        # Skip if followed by alpha (part of a word)
        end = m.end()
        if end < len(full_text) and full_text[end].isalpha():
            continue

        fit_str = f"{value_str}{letter}{grade_str}"
        if not any(f["value"] == fit_str for f in result["fits"]):
            result["fits"].append({"value": fit_str, "confidence": "high", "source": "text"})

    # Sort diameters for readability
    result["diameters"].sort(key=lambda d: d["value"])

    return result


def _get_context(lines: List[str], center: int, window: int = 3) -> str:
    """Get text from lines around a center index."""
    start = max(0, center - window)
    end = min(len(lines), center + window + 1)
    return " ".join(lines[start:end])


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    # Allow testing with pdf_text_extractor
    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 2: Feature Extraction from {pdf_path}")
    print(f"{'='*60}\n")

    # Step 1: Extract text
    lines = extract_text_from_pdf(pdf_path)
    print(f"  Input: {len(lines)} text lines from Step 1\n")

    # Step 2: Extract features
    features = extract_features(lines)

    print(json.dumps(features, indent=2))

    # Validation
    print(f"\n{'='*60}")
    print("  Validation:")
    checks = {
        "PCD found": len(features["pcd"]) > 0,
        "Hole patterns found": len(features["hole_patterns"]) > 0,
        "Threads found": len(features["threads"]) > 0,
        "ISO fits found": len(features["fits"]) > 0,
    }
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        print(f"    [{status}] {check}")
    print(f"{'='*60}\n")


# ═══════════════════════════════════════════════════════════════════════
# MODE B: Claude-style typed feature extraction
# ═══════════════════════════════════════════════════════════════════════
# Type-specific fields:
#   hole    → diameter (NOT value)
#   chamfer → length + angle (NOT value)
#   dimension, radius, angle → value
# ═══════════════════════════════════════════════════════════════════════

def extract_typed_features(ocr_text: str) -> list[dict]:
    """
    Extract engineering features from raw OCR text into typed structures.
    Each feature uses type-specific fields for comparison-ready output.

    Returns a list of validated, normalized feature dicts.
    """
    if not ocr_text or not ocr_text.strip():
        return []

    lines = [line.strip() for line in ocr_text.strip().splitlines() if line.strip()]
    features = []

    for line in lines:
        feat = _parse_typed_line(line)
        if feat and validate_typed_feature(feat):
            features.append(normalize_typed_feature(feat))

    return features


def _parse_typed_line(text: str) -> Optional[dict]:
    """Try each typed parser in priority order against a single OCR line."""
    return (
        _parse_typed_gdt(text)
        or _parse_typed_hole(text)
        or _parse_typed_chamfer(text)
        or _parse_typed_radius(text)
        or _parse_typed_angle(text)
        or _parse_typed_dimension(text)
    )


# ── GD&T Symbols ───────────────────────────────────────────────────────
# Maps OCR representations to canonical GD&T subtypes
_GDT_SYMBOLS = {
    "⌀": "position", "POS": "position", "POSITION": "position",
    "⏥": "flatness", "FLAT": "flatness", "FLATNESS": "flatness",
    "∥": "parallelism", "PAR": "parallelism", "PARALLELISM": "parallelism",
    "⊥": "perpendicularity", "PERP": "perpendicularity", "PERPENDICULARITY": "perpendicularity",
    "○": "circularity", "CIRC": "circularity", "CIRCULARITY": "circularity",
    "⌭": "cylindricity", "CYL": "cylindricity", "CYLINDRICITY": "cylindricity",
    "◎": "concentricity", "CONC": "concentricity", "CONCENTRICITY": "concentricity",
    "↗": "runout", "RUN": "runout", "RUNOUT": "runout",
    "⌯": "total_runout", "TRUN": "total_runout",
    "⏜": "profile_line", "PROF": "profile_line",
    "⌓": "profile_surface",
    "⟋": "angularity", "ANG": "angularity",
}

# Build regex alternation from symbol keys (longest first to avoid partial matches)
_GDT_PATTERN_ALTS = "|".join(
    re.escape(k) for k in sorted(_GDT_SYMBOLS.keys(), key=len, reverse=True)
)


def _parse_typed_gdt(text: str) -> Optional[dict]:
    """
    Detect GD&T callouts:
      - Symbol-based: '⌀ 0.08 A B'  (position 0.08mm, datums A-B)
      - Text-based:   'POSITION 0.05 A-B'
      - Compact:      '0.08 A-B'  (tolerance + datum refs)
    """
    t = text.strip()

    # Pattern 1: Symbol/keyword + tolerance + datums
    sym_match = re.match(
        rf'^({_GDT_PATTERN_ALTS})\s+(\d+\.?\d*)\s+([A-Z](?:\s*[-\s]\s*[A-Z])*)$',
        t, re.IGNORECASE
    )
    if sym_match:
        symbol = sym_match.group(1).upper()
        subtype = _GDT_SYMBOLS.get(symbol, _GDT_SYMBOLS.get(sym_match.group(1), "unknown"))
        tol_val = float(sym_match.group(2))
        datums = [d.strip() for d in re.split(r'[\s-]+', sym_match.group(3)) if d.strip()]
        return {
            "type": "gdt",
            "subtype": subtype,
            "tolerance": tol_val,
            "datums": datums,
            "unit": "mm",
            "raw": t,
        }

    # Pattern 2: Compact — tolerance + datum refs only (e.g., '0.08 A-B', '0.05 P-Q')
    compact_match = re.match(
        r'^(\d+\.?\d*)\s+([A-Z](?:\s*-\s*[A-Z])*)$',
        t
    )
    if compact_match:
        tol_val = float(compact_match.group(1))
        datum_str = compact_match.group(2)
        datums = [d.strip() for d in re.split(r'\s*-\s*', datum_str) if d.strip()]
        if datums and tol_val < 10:  # GD&T tolerances are typically small
            return {
                "type": "gdt",
                "subtype": "unspecified",
                "tolerance": tol_val,
                "datums": datums,
                "unit": "mm",
                "raw": t,
            }

    # Pattern 3: GD&T with modifier (e.g., '⌀ 0.1 M A B' where M = MMC)
    mod_match = re.match(
        rf'^({_GDT_PATTERN_ALTS})\s+(\d+\.?\d*)\s+([MLF])\s+([A-Z](?:\s*[-\s]\s*[A-Z])*)$',
        t, re.IGNORECASE
    )
    if mod_match:
        symbol = mod_match.group(1).upper()
        subtype = _GDT_SYMBOLS.get(symbol, _GDT_SYMBOLS.get(mod_match.group(1), "unknown"))
        tol_val = float(mod_match.group(2))
        modifier_map = {"M": "MMC", "L": "LMC", "F": "RFS"}
        modifier = modifier_map.get(mod_match.group(3).upper(), mod_match.group(3))
        datums = [d.strip() for d in re.split(r'[\s-]+', mod_match.group(4)) if d.strip()]
        return {
            "type": "gdt",
            "subtype": subtype,
            "tolerance": tol_val,
            "modifier": modifier,
            "datums": datums,
            "unit": "mm",
            "raw": t,
        }

    return None


def _parse_typed_hole(text: str) -> Optional[dict]:
    """Detect: 'Ø10 H7', 'ø12.5 h6', 'Ø8+0.02/-0.01'"""
    match = re.match(
        r'^[Øø]\s*(\d+\.?\d*)\s*([A-Za-z]\d{1,2})?\s*'
        r'([±+\-]\d+\.?\d*(?:\s*/\s*[±+\-]?\d+\.?\d*)?)?$',
        text.strip()
    )
    if not match:
        return None

    return {
        "type": "hole",
        "diameter": float(match.group(1)),
        "unit": "mm",
        "tolerance": match.group(2) or match.group(3) or None,
        "raw": text.strip(),
    }


def _parse_typed_chamfer(text: str) -> Optional[dict]:
    """Detect: '2x45°', '1.5 x 45°', '3X60°'"""
    match = re.match(
        r'^(\d+\.?\d*)\s*[xX×]\s*(\d+\.?\d*)\s*°?$',
        text.strip()
    )
    if not match:
        return None

    return {
        "type": "chamfer",
        "length": float(match.group(1)),
        "angle": float(match.group(2)),
        "unit": "mm",
        "raw": text.strip(),
    }


def _parse_typed_radius(text: str) -> Optional[dict]:
    """Detect: 'R5', 'R12.5', 'r3'"""
    match = re.match(r'^[Rr]\s*(\d+\.?\d*)$', text.strip())
    if not match:
        return None

    return {
        "type": "radius",
        "value": float(match.group(1)),
        "unit": "mm",
        "tolerance": None,
        "raw": text.strip(),
    }


def _parse_typed_angle(text: str) -> Optional[dict]:
    """Detect: '45°', '30.5°', '90°'"""
    match = re.match(r'^(\d+\.?\d*)\s*°$', text.strip())
    if not match:
        return None

    return {
        "type": "angle",
        "value": float(match.group(1)),
        "unit": "deg",
        "tolerance": None,
        "raw": text.strip(),
    }


def _parse_typed_dimension(text: str) -> Optional[dict]:
    """Detect: '50 ±0.1', '120', '37.5+0.02', '155-0.05'"""
    # Dimension with tolerance
    match = re.match(
        r'^(\d+\.?\d*)\s*([±+\-]\s*\d+\.?\d*(?:\s*/\s*[±+\-]?\d+\.?\d*)?)$',
        text.strip()
    )
    if match:
        return {
            "type": "dimension",
            "value": float(match.group(1)),
            "unit": "mm",
            "tolerance": match.group(2).replace(" ", ""),
            "raw": text.strip(),
        }

    # Plain numeric dimension
    match = re.match(r'^(\d+\.?\d*)$', text.strip())
    if match and len(text.strip()) >= 2:
        return {
            "type": "dimension",
            "value": float(match.group(1)),
            "unit": "mm",
            "tolerance": None,
            "raw": text.strip(),
        }

    return None


# ── Validation ──────────────────────────────────────────────────────────

def validate_typed_feature(f: dict) -> bool:
    """Validate that a typed feature has physically reasonable values."""
    ftype = f.get("type")

    if ftype == "dimension":
        return 0 < f.get("value", 0) <= 400

    if ftype == "hole":
        return 0 < f.get("diameter", 0) <= 200

    if ftype == "radius":
        return 0 < f.get("value", 0) <= 200

    if ftype == "chamfer":
        return (
            0 < f.get("length", 0) <= 50
            and 0 < f.get("angle", 0) <= 90
        )

    if ftype == "angle":
        return 0 < f.get("value", 0) <= 360

    if ftype == "gdt":
        tol = f.get("tolerance", 0)
        datums = f.get("datums", [])
        return 0 < tol < 50 and len(datums) <= 6

    return False


# ── Normalization ───────────────────────────────────────────────────────

def normalize_typed_feature(f: dict) -> dict:
    """Normalize typed feature values to consistent float types."""
    ftype = f.get("type")

    if ftype == "dimension":
        f["value"] = float(f["value"])

    elif ftype == "hole":
        f["diameter"] = float(f["diameter"])

    elif ftype == "radius":
        f["value"] = float(f["value"])

    elif ftype == "chamfer":
        f["length"] = float(f["length"])
        f["angle"] = float(f["angle"])

    elif ftype == "angle":
        f["value"] = float(f["value"])

    elif ftype == "gdt":
        f["tolerance"] = float(f["tolerance"])
        f["datums"] = [d.upper() for d in f.get("datums", [])]

    return f


# ═══════════════════════════════════════════════════════════════════════
# CANONICALIZATION LAYER
# ═══════════════════════════════════════════════════════════════════════
# Converts features to a canonical form before scoring, eliminating:
#   - Ordering noise (datums A,B vs B,A)
#   - Floating-point representation drift (10.000 vs 10.0)
#   - Tolerance notation variants (± 0.1 vs ±0.1)
#   - Unit inconsistencies (future: mm/cm/inch)
# ═══════════════════════════════════════════════════════════════════════

# Standard tolerance aliases → canonical form
_TOL_ALIASES = {
    "h7": "H7", "h8": "H8", "h6": "H6", "h9": "H9", "h11": "H11",
    "g6": "G6", "g7": "G7", "f7": "F7", "f8": "F8",
    "js7": "JS7", "js6": "JS6", "k6": "K6", "k7": "K7",
    "m6": "M6", "m7": "M7", "n6": "N6", "n7": "N7",
    "p6": "P6", "p7": "P7", "r6": "R6", "r7": "R7",
    "s6": "S6", "s7": "S7",
}


def canonicalize(feature: dict) -> dict:
    """
    Convert a feature to its canonical form for stable comparison.
    Returns a NEW dict — original is not mutated.
    """
    c = dict(feature)  # shallow copy
    ftype = c["type"]

    # Round numeric values to 3 decimal places
    if ftype == "dimension":
        c["value"] = round(c["value"], 3)
        c["tolerance"] = _canonicalize_tolerance(c.get("tolerance"))

    elif ftype == "hole":
        c["diameter"] = round(c["diameter"], 3)
        c["tolerance"] = _canonicalize_tolerance(c.get("tolerance"))

    elif ftype == "radius":
        c["value"] = round(c["value"], 3)

    elif ftype == "chamfer":
        c["length"] = round(c["length"], 3)
        c["angle"] = round(c["angle"], 3)

    elif ftype == "angle":
        c["value"] = round(c["value"], 3)

    elif ftype == "gdt":
        c["tolerance"] = round(c["tolerance"], 3)
        # Sort datums — order-independent comparison
        c["datums"] = sorted([d.upper() for d in c.get("datums", [])])
        c["subtype"] = (c.get("subtype") or "unspecified").lower()
        if c.get("modifier"):
            c["modifier"] = c["modifier"].upper()

    # Normalize unit
    c["unit"] = _canonicalize_unit(c.get("unit", "mm"))

    return c


def _canonicalize_tolerance(tol) -> Optional[str]:
    """Normalize tolerance strings to canonical form."""
    if tol is None:
        return None
    t = str(tol).strip()
    # Check alias table (case-insensitive fit codes)
    if t in _TOL_ALIASES:
        return _TOL_ALIASES[t]
    if t.upper() in _TOL_ALIASES.values():
        return t.upper()
    # Normalize whitespace in ± expressions
    t = re.sub(r'\s+', '', t)
    return t


def _canonicalize_unit(unit: str) -> str:
    """Normalize unit strings."""
    u = unit.strip().lower()
    _UNIT_MAP = {
        "mm": "mm", "millimeter": "mm", "millimeters": "mm",
        "cm": "cm", "centimeter": "cm",
        "in": "in", "inch": "in", "inches": "in",
        "deg": "deg", "degree": "deg", "degrees": "deg", "°": "deg",
    }
    return _UNIT_MAP.get(u, u)


def canonicalize_features(features: list[dict]) -> list[dict]:
    """Canonicalize a list of features."""
    return [canonicalize(f) for f in features]


# ═══════════════════════════════════════════════════════════════════════
# SIMILARITY SCORING ENGINE
# ═══════════════════════════════════════════════════════════════════════
# Returns 0.0 (no match) to 1.0 (identical) for any feature pair.
# Used by audit mode and the comparison engine.
# ═══════════════════════════════════════════════════════════════════════

# Default thresholds — used when adaptive thresholding has insufficient data
EXACT_THRESHOLD = 0.95    # above this = exact match
CLOSE_THRESHOLD = 0.60    # above this = same entity, changed values
# below CLOSE_THRESHOLD = different features (added/removed)

# Adaptive thresholding requires at least this many score samples
_ADAPTIVE_MIN_SAMPLES = 4


def similarity_score(f1: dict, f2: dict) -> float:
    """
    Compute a 0.0–1.0 similarity score between two typed features.
    Convenience wrapper — returns only the final score.
    """
    return similarity_score_detailed(f1, f2)["score"]


def similarity_score_detailed(f1: dict, f2: dict) -> dict:
    """
    Compute a detailed similarity breakdown between two typed features.

    Returns:
        {
            "score": float (0.0–1.0),
            "factors": {
                "type": float,
                "value": float,       # or "diameter", "length", etc.
                "tolerance": float,
                "datums": float,      # GD&T only
                ...
            },
            "weights": {factor_name: weight, ...},
        }
    """
    if f1["type"] != f2["type"]:
        return {
            "score": 0.0,
            "factors": {"type": 0.0},
            "weights": {"type": 1.0},
        }

    ftype = f1["type"]

    if ftype == "hole":
        factors = {
            "type": 1.0,
            "diameter": _value_similarity(f1["diameter"], f2["diameter"]),
            "tolerance": 1.0 if f1.get("tolerance") == f2.get("tolerance") else 0.0,
        }
        weights = {"diameter": 0.6, "tolerance": 0.4}
        score = factors["diameter"] * 0.6 + factors["tolerance"] * 0.4

    elif ftype == "dimension":
        factors = {
            "type": 1.0,
            "value": _value_similarity(f1["value"], f2["value"]),
            "tolerance": 1.0 if f1.get("tolerance") == f2.get("tolerance") else 0.0,
        }
        weights = {"value": 0.6, "tolerance": 0.4}
        score = factors["value"] * 0.6 + factors["tolerance"] * 0.4

    elif ftype == "radius":
        factors = {"type": 1.0, "value": _value_similarity(f1["value"], f2["value"])}
        weights = {"value": 1.0}
        score = factors["value"]

    elif ftype == "chamfer":
        factors = {
            "type": 1.0,
            "length": _value_similarity(f1["length"], f2["length"]),
            "angle": _value_similarity(f1["angle"], f2["angle"]),
        }
        weights = {"length": 0.3, "angle": 0.7}
        score = factors["length"] * 0.3 + factors["angle"] * 0.7

    elif ftype == "angle":
        factors = {"type": 1.0, "value": _value_similarity(f1["value"], f2["value"])}
        weights = {"value": 1.0}
        score = factors["value"]

    elif ftype == "gdt":
        factors = {
            "type": 1.0,
            "subtype": 1.0 if f1.get("subtype") == f2.get("subtype") else 0.3,
            "tolerance": _value_similarity(f1["tolerance"], f2["tolerance"]),
            "datums": _datum_similarity(f1.get("datums", []), f2.get("datums", [])),
        }
        weights = {"subtype": 0.3, "tolerance": 0.3, "datums": 0.4}
        score = factors["subtype"] * 0.3 + factors["tolerance"] * 0.3 + factors["datums"] * 0.4

    else:
        return {"score": 0.0, "factors": {"type": 1.0}, "weights": {}}

    return {
        "score": round(score, 4),
        "factors": {k: round(v, 4) for k, v in factors.items()},
        "weights": weights,
    }


def _value_similarity(a: float, b: float) -> float:
    """Compute similarity between two numeric values. Returns 0.0–1.0."""
    if a == b:
        return 1.0
    max_val = max(abs(a), abs(b), 0.001)
    ratio = abs(a - b) / max_val
    # Linear decay: 0% diff = 1.0, 20% diff = 0.0
    return max(0.0, 1.0 - ratio / 0.2)


def _datum_similarity(d1: list, d2: list) -> float:
    """Compare datum reference sets. Order-independent."""
    if not d1 and not d2:
        return 1.0
    if not d1 or not d2:
        return 0.0
    s1, s2 = set(d1), set(d2)
    if s1 == s2:
        return 1.0
    intersection = len(s1 & s2)
    union = len(s1 | s2)
    return intersection / union if union > 0 else 0.0


# ═══════════════════════════════════════════════════════════════════════
# STEP 1 — FULL COMPARISON ENGINE
# ═══════════════════════════════════════════════════════════════════════
# Pipeline: Typed Matching → Change Detection → Classification → Report
# Solves: false positives from raw-text or position-based comparison
# ═══════════════════════════════════════════════════════════════════════

def compare_features(
    master: list[dict],
    user: list[dict],
    audit: bool = False,
    adaptive: bool = True,
) -> dict:
    """
    Full deterministic comparison between master and user feature sets.

    Args:
        master:   Features from master/reference drawing.
        user:     Features from user/submitted drawing.
        audit:    If True, include full decision trail for debugging.
        adaptive: If True, compute adaptive thresholds from score distribution.

    Returns:
        {
            "matched":     [(m, u), ...],  # identical features
            "changed":     [(m, u), ...],  # same feature, values differ
            "master_only": [m, ...],       # present in master, missing in user
            "user_only":   [u, ...],       # present in user, missing in master
        }

    With audit=True, additionally returns:
        {
            ...,
            "audit": {
                "decisions":          [...],
                "uncertain_matches":  [...],
                "rejected_matches":   [...],
                "thresholds_used":    {"exact": float, "close": float, "mode": str},
                "score_distribution": {"mean": float, "std": float, "min": float, "max": float},
                "metrics":            {"fp_candidates": N, "fn_candidates": N},
            }
        }
    """
    # ── Canonicalize both sides ────────────────────────────────────────
    c_master = canonicalize_features(master)
    c_user = canonicalize_features(user)

    # ── Pre-compute full score matrix for adaptive thresholds ──��───────
    all_scores = []
    score_matrix = {}  # (m_idx, u_idx) -> score
    for m_idx, m in enumerate(c_master):
        for u_idx, u in enumerate(c_user):
            score = similarity_score(m, u)
            if score > 0.0:
                score_matrix[(m_idx, u_idx)] = score
                all_scores.append(score)

    # ── Compute thresholds ─────────────────────────────────────────────
    exact_t, close_t, threshold_mode = _compute_thresholds(all_scores, adaptive)

    # ── Match using best-score greedy assignment ──────────��────────────
    used_user = set()
    matched = []
    changed = []
    unmatched_master = []

    decisions = []
    uncertain = []
    rejected = []

    for m_idx, m in enumerate(c_master):
        best_idx = None

        # Gather candidates for this master feature
        candidates = []
        for u_idx, u in enumerate(c_user):
            if u_idx in used_user:
                continue
            score = score_matrix.get((m_idx, u_idx), 0.0)
            if score > 0.0:
                candidates.append((u_idx, u, score))

        candidates.sort(key=lambda x: x[2], reverse=True)

        for u_idx, u, score in candidates:
            decision = {
                "master_idx": m_idx,
                "user_idx": u_idx,
                "master_raw": master[m_idx]["raw"],
                "user_raw": user[u_idx]["raw"],
                "score": round(score, 4),
                "exact_threshold": round(exact_t, 4),
                "close_threshold": round(close_t, 4),
            }

            if score >= exact_t:
                matched.append((master[m_idx], user[u_idx]))
                used_user.add(u_idx)
                decision["action"] = "exact_match"
                if audit:
                    decision["explanation"] = explain_decision(
                        master[m_idx], user[u_idx], score, "exact_match",
                        all_scores=all_scores,
                    )
                    decisions.append(decision)
                best_idx = u_idx
                break
            elif score >= close_t:
                changed.append((master[m_idx], user[u_idx]))
                used_user.add(u_idx)
                decision["action"] = "changed"
                if audit:
                    decision["explanation"] = explain_decision(
                        master[m_idx], user[u_idx], score, "changed",
                        all_scores=all_scores,
                    )
                    decisions.append(decision)
                    if score < close_t + 0.1:
                        decision["flag"] = "near_close_threshold"
                        uncertain.append(decision)
                best_idx = u_idx
                break
            else:
                decision["action"] = "rejected"
                if audit:
                    rejected.append(decision)

        if best_idx is None:
            unmatched_master.append(master[m_idx])
            if audit:
                decisions.append({
                    "master_idx": m_idx,
                    "master_raw": master[m_idx]["raw"],
                    "action": "unmatched",
                    "best_candidate_score": round(candidates[0][2], 4) if candidates else 0.0,
                    "best_candidate_raw": user[candidates[0][0]]["raw"] if candidates else None,
                })

    user_only = [user[i] for i in range(len(user)) if i not in used_user]

    result = {
        "matched": matched,
        "changed": changed,
        "master_only": unmatched_master,
        "user_only": user_only,
    }

    if audit:
        fp_candidates = len([d for d in decisions
                            if d["action"] == "changed"
                            and d.get("score", 1.0) < close_t + 0.15])
        fn_candidates = len([r for r in rejected
                            if r["score"] > close_t - 0.15])

        score_dist = {}
        if all_scores:
            mean = sum(all_scores) / len(all_scores)
            variance = sum((s - mean) ** 2 for s in all_scores) / len(all_scores)
            std = variance ** 0.5
            score_dist = {
                "mean": round(mean, 4),
                "std": round(std, 4),
                "min": round(min(all_scores), 4),
                "max": round(max(all_scores), 4),
                "count": len(all_scores),
            }

        result["audit"] = {
            "decisions": decisions,
            "uncertain_matches": uncertain,
            "rejected_matches": rejected,
            "thresholds_used": {
                "exact": round(exact_t, 4),
                "close": round(close_t, 4),
                "mode": threshold_mode,
            },
            "score_distribution": score_dist,
            "metrics": {
                "fp_candidates": fp_candidates,
                "fn_candidates": fn_candidates,
                "total_comparisons": len(decisions) + len(rejected),
            },
        }

    return result


def _compute_thresholds(
    scores: list[float], adaptive: bool
) -> tuple[float, float, str]:
    """
    Compute exact and close thresholds.

    Adaptive mode uses percentile-based thresholds (robust to skewed
    and bimodal score distributions common in mixed feature sets).
    Falls back to static defaults when data is insufficient.

    Returns: (exact_threshold, close_threshold, mode_label)
    """
    if not adaptive or len(scores) < _ADAPTIVE_MIN_SAMPLES:
        return EXACT_THRESHOLD, CLOSE_THRESHOLD, "static"

    sorted_scores = sorted(scores)
    n = len(sorted_scores)

    # Check variance — if all scores are near-identical, use static
    mean = sum(sorted_scores) / n
    variance = sum((s - mean) ** 2 for s in sorted_scores) / n
    if variance < 0.0001:
        return EXACT_THRESHOLD, CLOSE_THRESHOLD, "static_low_variance"

    # Percentile-based thresholds (robust to skew and bimodal distributions)
    p85 = sorted_scores[min(n - 1, int(n * 0.85))]
    p40 = sorted_scores[min(n - 1, int(n * 0.40))]

    adaptive_exact = min(0.98, max(0.85, p85))
    adaptive_close = min(0.80, max(0.40, p40))

    # Safety: exact must be > close + gap
    if adaptive_exact - adaptive_close < 0.15:
        adaptive_exact = adaptive_close + 0.15

    return adaptive_exact, adaptive_close, "adaptive_percentile"


# ═══════════════════════════════════════════════════════════════════════
# EXPLAINABILITY ENGINE
# ═══════════════════════════════════════════════════════════════════════
# Generates human-readable, auditor-grade reasoning for each decision.
# ═══════════════════════════════════════════════════════════════════════

def explain_decision(
    master: dict,
    user: Optional[dict],
    score: float,
    action: str,
    all_scores: Optional[list[float]] = None,
) -> dict:
    """
    Generate a structured, auditor-grade explanation for a match decision.

    Args:
        master:     The master feature.
        user:       The matched user feature (None if unmatched/extra).
        score:      The similarity score for this pair.
        action:     "exact_match", "changed", "unmatched", "extra".
        all_scores: Full score distribution for calibrated confidence.

    Returns:
        {
            "feature": str,
            "match": str | None,
            "score": float,
            "decision": str,
            "confidence": str,          # calibrated against distribution
            "confidence_pct": float,    # percentile rank (0-100)
            "factor_scores": {...},     # per-factor breakdown
            "reasons": [str, ...],
        }
    """
    reasons = []
    factor_scores = {}
    c_master = canonicalize(master)
    c_user = canonicalize(user) if user else None

    ftype = master["type"]

    # Get factor-level breakdown if we have a user feature
    if user:
        detailed = similarity_score_detailed(c_master, c_user)
        factor_scores = detailed["factors"]

    if action == "exact_match":
        reasons.append(f"Feature type '{ftype}' identical")
        if ftype == "gdt":
            reasons.append(f"Datums equivalent after canonicalization: {c_master.get('datums')}")
            reasons.append(f"Tolerance identical: {c_master.get('tolerance')}mm")
            reasons.append(f"Subtype identical: {c_master.get('subtype')}")
            if c_master.get("modifier"):
                reasons.append(f"Modifier identical: {c_master.get('modifier')}")
        elif ftype == "hole":
            reasons.append(f"Diameter identical: {c_master['diameter']}mm")
            reasons.append(f"Tolerance identical: {c_master.get('tolerance')}")
        elif ftype == "dimension":
            reasons.append(f"Value identical: {c_master['value']}mm")
            if c_master.get("tolerance"):
                reasons.append(f"Tolerance identical: {c_master['tolerance']}")
        elif ftype == "chamfer":
            reasons.append(f"Length identical: {c_master['length']}mm")
            reasons.append(f"Angle identical: {c_master['angle']}deg")
        elif ftype in ("radius", "angle"):
            reasons.append(f"Value identical: {c_master['value']}")

    elif action == "changed" and c_user:
        reasons.append(f"Feature type '{ftype}' matched -- values differ")
        # Add factor-level detail for each changed factor
        if ftype == "gdt":
            if c_master.get("tolerance") != c_user.get("tolerance"):
                reasons.append(f"Tolerance changed: {c_master['tolerance']} -> {c_user['tolerance']}mm")
            if c_master.get("datums") != c_user.get("datums"):
                reasons.append(f"Datum references changed: {c_master['datums']} -> {c_user['datums']}")
            if c_master.get("subtype") != c_user.get("subtype"):
                reasons.append(f"GD&T subtype changed: {c_master['subtype']} -> {c_user['subtype']}")
            if c_master.get("modifier") != c_user.get("modifier"):
                reasons.append(f"Modifier changed: {c_master.get('modifier')} -> {c_user.get('modifier')}")
        elif ftype == "hole":
            if abs(c_master["diameter"] - c_user["diameter"]) >= 0.001:
                reasons.append(f"Diameter changed: {c_master['diameter']} -> {c_user['diameter']}mm")
            if c_master.get("tolerance") != c_user.get("tolerance"):
                reasons.append(f"Tolerance changed: {c_master.get('tolerance')} -> {c_user.get('tolerance')}")
        elif ftype == "dimension":
            if abs(c_master["value"] - c_user["value"]) >= 0.001:
                reasons.append(f"Value changed: {c_master['value']} -> {c_user['value']}mm")
            if c_master.get("tolerance") != c_user.get("tolerance"):
                reasons.append(f"Tolerance changed: {c_master.get('tolerance')} -> {c_user.get('tolerance')}")
        elif ftype == "chamfer":
            if abs(c_master["length"] - c_user["length"]) >= 0.001:
                reasons.append(f"Length changed: {c_master['length']} -> {c_user['length']}mm")
            if abs(c_master["angle"] - c_user["angle"]) >= 0.5:
                reasons.append(f"Angle changed: {c_master['angle']} -> {c_user['angle']}deg")
        elif ftype in ("radius", "angle"):
            reasons.append(f"Value changed: {c_master['value']} -> {c_user['value']}")

    elif action == "unmatched":
        reasons.append(f"No matching '{ftype}' found in user drawing")
        reasons.append(f"Feature may have been removed or renamed")

    elif action == "extra":
        reasons.append(f"No matching '{ftype}' found in master drawing")
        reasons.append(f"Feature may be newly added")

    # Calibrated confidence — percentile rank within score distribution
    confidence_pct = _calibrate_confidence(score, all_scores)
    confidence_label = _confidence_label(confidence_pct)

    return {
        "feature": master.get("raw", ""),
        "match": user.get("raw", "") if user else None,
        "score": round(score, 4),
        "decision": action,
        "confidence": confidence_label,
        "confidence_pct": round(confidence_pct, 1),
        "factor_scores": factor_scores,
        "reasons": reasons,
    }


def _calibrate_confidence(score: float, all_scores: Optional[list[float]]) -> float:
    """
    Compute calibrated confidence as percentile rank within score distribution.
    Returns 0–100 (percentile). Falls back to fixed bands if no distribution.
    """
    if not all_scores or len(all_scores) < 3:
        # Fallback: fixed mapping
        return score * 100.0

    sorted_scores = sorted(all_scores)
    n = len(sorted_scores)
    # Count how many scores are below this score
    below = sum(1 for s in sorted_scores if s < score)
    return (below / n) * 100.0


def _confidence_label(pct: float) -> str:
    """Map percentile to qualitative confidence label."""
    if pct >= 90:
        return "very_high"
    if pct >= 70:
        return "high"
    if pct >= 40:
        return "medium"
    if pct >= 15:
        return "low"
    return "very_low"


# ═══════════════════════════════════════════════════════════════════════
# STEP 2 — MATCH RULES
# ═══════════════════════════════════════════════════════════════════════

def is_same_feature_type(f1: dict, f2: dict) -> bool:
    """Two features can only be compared if they share the same type."""
    return f1["type"] == f2["type"]


def is_exact_match(f1: dict, f2: dict) -> bool:
    """Check if two features of the same type are identical."""
    ftype = f1["type"]

    if ftype == "dimension":
        return (
            abs(f1["value"] - f2["value"]) < 0.01
            and f1.get("tolerance") == f2.get("tolerance")
        )

    if ftype == "hole":
        return (
            abs(f1["diameter"] - f2["diameter"]) < 0.01
            and f1.get("tolerance") == f2.get("tolerance")
        )

    if ftype == "radius":
        return abs(f1["value"] - f2["value"]) < 0.01

    if ftype == "chamfer":
        return (
            abs(f1["length"] - f2["length"]) < 0.01
            and abs(f1["angle"] - f2["angle"]) < 0.5
        )

    if ftype == "angle":
        return abs(f1["value"] - f2["value"]) < 0.5

    if ftype == "gdt":
        return (
            f1.get("subtype") == f2.get("subtype")
            and abs(f1["tolerance"] - f2["tolerance"]) < 0.001
            and sorted(f1.get("datums", [])) == sorted(f2.get("datums", []))
            and f1.get("modifier") == f2.get("modifier")
        )

    return False


def _is_close_match(m: dict, u: dict) -> bool:
    """
    Check if two features are the same entity with changed values.
    Uses looser thresholds than is_exact_match to catch modifications
    rather than treating them as added/removed.
    """
    ftype = m["type"]

    if ftype == "hole":
        # Same hole if diameter is within 20% — tolerance may differ
        return abs(m["diameter"] - u["diameter"]) / max(m["diameter"], 0.01) < 0.2

    if ftype == "dimension":
        # Same dimension if value is within 20%
        return abs(m["value"] - u["value"]) / max(m["value"], 0.01) < 0.2

    if ftype == "radius":
        return abs(m["value"] - u["value"]) / max(m["value"], 0.01) < 0.2

    if ftype == "chamfer":
        # Same chamfer if angle matches (length may change)
        return abs(m["angle"] - u["angle"]) < 1.0

    if ftype == "angle":
        return abs(m["value"] - u["value"]) < 5.0

    if ftype == "gdt":
        # Same GD&T if datums overlap — tolerance/subtype may differ
        m_datums = set(m.get("datums", []))
        u_datums = set(u.get("datums", []))
        return len(m_datums & u_datums) > 0

    return False


# ═══════════════════════════════════════════════════════════════════════
# STEP 3 — SMART CHANGE DETECTION
# ═══════════════════════════════════════════════════════════════════════

def describe_change(f1: dict, f2: dict) -> str:
    """Describe exactly what changed between two matched features."""
    ftype = f1["type"]

    if ftype == "hole":
        parts = []
        if abs(f1["diameter"] - f2["diameter"]) >= 0.01:
            parts.append(f"diameter {f1['diameter']} -> {f2['diameter']}mm")
        if f1.get("tolerance") != f2.get("tolerance"):
            parts.append(f"tolerance {f1.get('tolerance')} -> {f2.get('tolerance')}")
        return "; ".join(parts) if parts else "modified"

    if ftype == "dimension":
        parts = []
        if abs(f1["value"] - f2["value"]) >= 0.01:
            parts.append(f"value {f1['value']} -> {f2['value']}mm")
        if f1.get("tolerance") != f2.get("tolerance"):
            parts.append(f"tolerance {f1.get('tolerance')} -> {f2.get('tolerance')}")
        return "; ".join(parts) if parts else "modified"

    if ftype == "radius":
        return f"radius {f1['value']} -> {f2['value']}mm"

    if ftype == "chamfer":
        parts = []
        if abs(f1["length"] - f2["length"]) >= 0.01:
            parts.append(f"length {f1['length']} -> {f2['length']}mm")
        if abs(f1["angle"] - f2["angle"]) >= 0.5:
            parts.append(f"angle {f1['angle']} -> {f2['angle']}deg")
        return "; ".join(parts) if parts else "modified"

    if ftype == "angle":
        return f"angle {f1['value']} -> {f2['value']}deg"

    if ftype == "gdt":
        parts = []
        if f1.get("subtype") != f2.get("subtype"):
            parts.append(f"type {f1.get('subtype')} -> {f2.get('subtype')}")
        if abs(f1["tolerance"] - f2["tolerance"]) >= 0.001:
            parts.append(f"tolerance {f1['tolerance']} -> {f2['tolerance']}mm")
        if sorted(f1.get("datums", [])) != sorted(f2.get("datums", [])):
            parts.append(f"datums {f1.get('datums')} -> {f2.get('datums')}")
        if f1.get("modifier") != f2.get("modifier"):
            parts.append(f"modifier {f1.get('modifier')} -> {f2.get('modifier')}")
        return "; ".join(parts) if parts else "modified"

    return "modified"


def classify_severity(f1: dict, f2: dict) -> str:
    """Classify the engineering severity of a change."""
    ftype = f1["type"]

    if ftype == "hole":
        dia_delta = abs(f1["diameter"] - f2["diameter"])
        if dia_delta > 1.0:
            return "critical"
        if f1.get("tolerance") != f2.get("tolerance"):
            return "critical"
        if dia_delta > 0.01:
            return "warning"
        return "minor"

    if ftype == "dimension":
        val_delta = abs(f1["value"] - f2["value"])
        if val_delta > 5.0:
            return "critical"
        if f1.get("tolerance") != f2.get("tolerance"):
            return "critical"
        if val_delta > 1.0:
            return "warning"
        if val_delta > 0.01:
            return "minor"
        return "minor"

    if ftype == "chamfer":
        if abs(f1["length"] - f2["length"]) > 0.5:
            return "warning"
        if abs(f1["angle"] - f2["angle"]) > 1.0:
            return "warning"
        return "minor"

    if ftype == "radius":
        if abs(f1["value"] - f2["value"]) > 1.0:
            return "warning"
        return "minor"

    if ftype == "gdt":
        # Datum reference changed → always critical (assembly reference shift)
        if sorted(f1.get("datums", [])) != sorted(f2.get("datums", [])):
            return "critical"
        # Tolerance tightened → critical (manufacturing cost/reject risk)
        if f2["tolerance"] < f1["tolerance"]:
            return "critical"
        # Tolerance loosened → warning (verify fit requirements)
        if f2["tolerance"] > f1["tolerance"]:
            return "warning"
        # Modifier changed (MMC/LMC/RFS) → critical
        if f1.get("modifier") != f2.get("modifier"):
            return "critical"
        return "minor"

    return "minor"


# ═══════════════════════════════════════════════════════════════════════
# STEP 4 — ENGINEERING REPORT GENERATOR
# ═══════════════════════════════════════════════════════════════════════

def generate_comparison_report(result: dict) -> list[dict]:
    """
    Convert raw comparison result into a structured engineering report.

    Each entry:
        {
            "status": "match" | "changed" | "missing" | "extra",
            "severity": "critical" | "warning" | "minor" | "info",
            "feature": <raw text>,
            "detail": <human-readable description>,
            "master": <feature dict or None>,
            "user": <feature dict or None>,
        }
    """
    report = []

    for m, u in result["matched"]:
        report.append({
            "status": "match",
            "severity": "info",
            "feature": m["raw"],
            "detail": f"MATCH: {m['raw']}",
            "master": m,
            "user": u,
        })

    for m, u in result["changed"]:
        change_desc = describe_change(m, u)
        severity = classify_severity(m, u)
        report.append({
            "status": "changed",
            "severity": severity,
            "feature": m["raw"],
            "detail": f"CHANGE: {m['raw']} -> {u['raw']} ({change_desc})",
            "master": m,
            "user": u,
        })

    for m in result["master_only"]:
        report.append({
            "status": "missing",
            "severity": "critical",
            "feature": m["raw"],
            "detail": f"MISSING IN USER: {m['raw']}",
            "master": m,
            "user": None,
        })

    for u in result["user_only"]:
        report.append({
            "status": "extra",
            "severity": "warning",
            "feature": u["raw"],
            "detail": f"EXTRA IN USER: {u['raw']}",
            "master": None,
            "user": u,
        })

    return report


def format_report_text(report: list[dict]) -> list[str]:
    """Convert structured report into human-readable text lines."""
    _ICONS = {
        "match": "MATCH",
        "changed": "CHANGE",
        "missing": "MISSING",
        "extra": "EXTRA",
    }
    lines = []
    for entry in report:
        icon = _ICONS.get(entry["status"], "?")
        sev = entry["severity"].upper()
        lines.append(f"[{icon}] [{sev}] {entry['detail']}")
    return lines


def summarize_report(report: list[dict]) -> dict:
    """Generate summary statistics from a comparison report."""
    total = len(report)
    by_status = {}
    by_severity = {}
    for entry in report:
        by_status[entry["status"]] = by_status.get(entry["status"], 0) + 1
        by_severity[entry["severity"]] = by_severity.get(entry["severity"], 0) + 1

    return {
        "total_features": total,
        "matched": by_status.get("match", 0),
        "changed": by_status.get("changed", 0),
        "missing": by_status.get("missing", 0),
        "extra": by_status.get("extra", 0),
        "critical": by_severity.get("critical", 0),
        "warning": by_severity.get("warning", 0),
        "minor": by_severity.get("minor", 0),
        "verdict": (
            "PASS" if by_status.get("changed", 0) + by_status.get("missing", 0) + by_status.get("extra", 0) == 0
            else "FAIL" if by_severity.get("critical", 0) > 0
            else "REVIEW"
        ),
    }


# ═══════════════════════════════════════════════════════════════════════
# STEP 5 — VIEW-LEVEL COMPARISON
# ═══════════════════════════════════════════════════════════════════════

def compare_views(master_views: dict, user_views: dict) -> dict:
    """
    Compare features across multiple drawing views.

    Args:
        master_views: {"FRONT": [features], "SIDE": [features], ...}
        user_views:   {"FRONT": [features], "SIDE": [features], ...}

    Returns:
        {
            "views": {
                "FRONT": {"result": ..., "report": ..., "summary": ...},
                ...
            },
            "overall_summary": {...},
            "overall_verdict": "PASS" | "FAIL" | "REVIEW",
        }
    """
    views_output = {}

    all_views = set(list(master_views.keys()) + list(user_views.keys()))

    for view_name in sorted(all_views):
        m_feats = master_views.get(view_name, [])
        u_feats = user_views.get(view_name, [])

        result = compare_features(m_feats, u_feats)
        report = generate_comparison_report(result)
        summary = summarize_report(report)

        views_output[view_name] = {
            "result": result,
            "report": report,
            "summary": summary,
        }

    # Aggregate across all views
    total_critical = sum(v["summary"]["critical"] for v in views_output.values())
    total_warning = sum(v["summary"]["warning"] for v in views_output.values())
    total_changed = sum(v["summary"]["changed"] for v in views_output.values())
    total_missing = sum(v["summary"]["missing"] for v in views_output.values())
    total_extra = sum(v["summary"]["extra"] for v in views_output.values())
    total_matched = sum(v["summary"]["matched"] for v in views_output.values())
    total_features = sum(v["summary"]["total_features"] for v in views_output.values())

    if total_critical > 0:
        overall_verdict = "FAIL"
    elif total_changed + total_missing + total_extra > 0:
        overall_verdict = "REVIEW"
    else:
        overall_verdict = "PASS"

    return {
        "views": views_output,
        "overall_summary": {
            "total_features": total_features,
            "matched": total_matched,
            "changed": total_changed,
            "missing": total_missing,
            "extra": total_extra,
            "critical": total_critical,
            "warning": total_warning,
        },
        "overall_verdict": overall_verdict,
    }


# ── Legacy aliases (backward compat with existing callers) ──────────────

def match_typed_features(master: list[dict], user: list[dict]) -> dict:
    """Legacy wrapper — use compare_features() for the full pipeline."""
    result = compare_features(master, user)
    return {
        "matched": result["matched"],
        "master_only": result["master_only"],
        "user_only": result["user_only"],
    }


def match_holes(h1: dict, h2: dict) -> bool:
    """Check if two holes are equivalent (diameter + tolerance)."""
    return (
        abs(h1["diameter"] - h2["diameter"]) < 0.01
        and h1.get("tolerance") == h2.get("tolerance")
    )


def match_chamfers(c1: dict, c2: dict) -> bool:
    """Check if two chamfers are equivalent (length + angle)."""
    return (
        abs(c1["length"] - c2["length"]) < 0.01
        and abs(c1["angle"] - c2["angle"]) < 0.01
    )


# ════���═══════════════════════════════��══════════════════════════════════
# FEEDBACK LOOP — Self-improving comparison via human labels
# ═══════════════════════════════════════════════════════════════════════
# Records match decisions + human corrections. Over time, this data
# can be used to calibrate thresholds and retrain scoring weights.
#
# Usage:
#   store = FeedbackStore("/path/to/feedback.json")
#   store.record_accepted(master_feat, user_feat, score, "engineer_name")
#   store.record_rejected(master_feat, user_feat, score, "engineer_name")
#   thresholds = store.suggest_thresholds()
# ══════════════════════════════��════════════════════════════════════════

import json as _json
import os as _os
from datetime import datetime as _datetime


class FeedbackStore:
    """
    Persistent store for human feedback on match decisions.
    Enables data-driven threshold calibration.
    """

    def __init__(self, path: str = "/app/data/feedback.json"):
        self._path = path
        self._data = self._load()

    def _load(self) -> dict:
        if _os.path.exists(self._path):
            try:
                with open(self._path, "r") as f:
                    return _json.load(f)
            except (ValueError, IOError):
                pass
        return {"accepted": [], "rejected": [], "version": 1}

    def _save(self) -> None:
        _os.makedirs(_os.path.dirname(self._path), exist_ok=True)
        with open(self._path, "w") as f:
            _json.dump(self._data, f, indent=2, default=str)

    def record_accepted(
        self, master: dict, user: dict, score: float, reviewer: str = ""
    ) -> None:
        """Record that a match decision was CORRECT (human agreed)."""
        self._data["accepted"].append({
            "master_raw": master.get("raw", ""),
            "user_raw": user.get("raw", ""),
            "master_type": master.get("type", ""),
            "user_type": user.get("type", ""),
            "score": round(score, 4),
            "reviewer": reviewer,
            "timestamp": _datetime.utcnow().isoformat(),
        })
        self._save()

    def record_rejected(
        self, master: dict, user: dict, score: float, reviewer: str = "",
        reason: str = "",
    ) -> None:
        """Record that a match decision was WRONG (human disagreed)."""
        self._data["rejected"].append({
            "master_raw": master.get("raw", ""),
            "user_raw": user.get("raw", ""),
            "master_type": master.get("type", ""),
            "user_type": user.get("type", ""),
            "score": round(score, 4),
            "reviewer": reviewer,
            "reason": reason,
            "timestamp": _datetime.utcnow().isoformat(),
        })
        self._save()

    def suggest_thresholds(self) -> dict:
        """
        Analyze feedback history and suggest optimal thresholds.

        Logic:
        - accepted scores → should be ABOVE close_threshold
        - rejected scores → should be BELOW close_threshold
        - Find the boundary that minimizes misclassifications
        """
        accepted_scores = [e["score"] for e in self._data["accepted"]]
        rejected_scores = [e["score"] for e in self._data["rejected"]]

        if not accepted_scores and not rejected_scores:
            return {
                "exact": EXACT_THRESHOLD,
                "close": CLOSE_THRESHOLD,
                "confidence": "no_data",
                "samples": 0,
            }

        # Find optimal close threshold: maximize separation
        all_labeled = (
            [(s, True) for s in accepted_scores]
            + [(s, False) for s in rejected_scores]
        )
        all_labeled.sort(key=lambda x: x[0])

        best_threshold = CLOSE_THRESHOLD
        best_accuracy = 0.0
        total = len(all_labeled)

        # Sweep candidate thresholds
        candidate_thresholds = sorted(set(s for s, _ in all_labeled))
        for t in candidate_thresholds:
            correct = sum(
                1 for s, is_match in all_labeled
                if (s >= t and is_match) or (s < t and not is_match)
            )
            accuracy = correct / total
            if accuracy > best_accuracy:
                best_accuracy = accuracy
                best_threshold = t

        # Exact threshold: highest accepted score - small margin
        suggested_exact = max(accepted_scores) - 0.02 if accepted_scores else EXACT_THRESHOLD
        suggested_exact = min(0.98, max(0.85, suggested_exact))

        confidence = "high" if total >= 20 else "medium" if total >= 5 else "low"

        return {
            "exact": round(suggested_exact, 4),
            "close": round(best_threshold, 4),
            "accuracy": round(best_accuracy, 4),
            "confidence": confidence,
            "samples": total,
            "accepted_count": len(accepted_scores),
            "rejected_count": len(rejected_scores),
        }

    def get_stats(self) -> dict:
        """Return summary statistics of collected feedback."""
        accepted = self._data["accepted"]
        rejected = self._data["rejected"]
        return {
            "total": len(accepted) + len(rejected),
            "accepted": len(accepted),
            "rejected": len(rejected),
            "avg_accepted_score": (
                round(sum(e["score"] for e in accepted) / len(accepted), 4)
                if accepted else None
            ),
            "avg_rejected_score": (
                round(sum(e["score"] for e in rejected) / len(rejected), 4)
                if rejected else None
            ),
        }
