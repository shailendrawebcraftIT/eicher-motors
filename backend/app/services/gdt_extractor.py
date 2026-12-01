"""
Step 6A — GD&T (Geometric Dimensioning & Tolerancing) Extraction.

Extracts GD&T callouts from engineering drawing text lines:
  - Position tolerance (e.g., "0.1 P-Q")
  - Concentricity (e.g., "CONCENTRICITY 0.35")
  - Runout (e.g., "0.3R P-Q")
  - Flatness, parallelism, perpendicularity, circularity
  - Datum references (P, Q, A, B, etc.)

Does NOT disturb the existing pipeline — plugs into Step 2/3 flow.
"""

import re
from typing import List


# GD&T symbol keywords found in text-based drawings
_GDT_KEYWORDS = {
    "POSITION": "position",
    "CONCENTRICITY": "concentricity",
    "FLATNESS": "flatness",
    "PARALLELISM": "parallelism",
    "PERPENDICULARITY": "perpendicularity",
    "CIRCULARITY": "circularity",
    "CYLINDRICITY": "cylindricity",
    "RUNOUT": "runout",
    "TOTAL RUNOUT": "total_runout",
    "SYMMETRY": "symmetry",
    "PROFILE": "profile",
}


def extract_gdt(lines: List[str]) -> dict:
    """
    Extract GD&T features from text lines.

    Args:
        lines: Clean text lines from pdf_text_extractor.

    Returns:
        Dict with "gdt" list and "datums" list.
    """
    gdt_features = []
    datums = set()

    for i, line in enumerate(lines):
        upper = line.upper().strip()

        # ── Named GD&T symbols (CONCENTRICITY 0.35, POSITION TOL 0.15) ──
        for keyword, symbol in _GDT_KEYWORDS.items():
            if keyword in upper:
                feature = _parse_named_gdt(line, lines, i, symbol)
                if feature:
                    gdt_features.append(feature)
                    datums.update(feature.get("datums", []))

        # ── Tolerance with datum refs: "0.05 P-Q", "0.08 P", "0.1 P-Q" ──
        # Pattern: tolerance_value + datum_letters
        gdt_match = re.match(
            r'^(\d+\.?\d*)\s+([A-Z](?:\s*[-]\s*[A-Z])*)\s*$',
            line.strip()
        )
        if gdt_match:
            tol_val = float(gdt_match.group(1))
            datum_str = gdt_match.group(2)

            # Filter out false positives
            if tol_val >= 1.0:  # GD&T tolerances are typically < 1mm
                continue

            datum_refs = _parse_datum_refs(datum_str)
            if datum_refs:
                feature = {
                    "type": "gdt",
                    "symbol": "position",  # Most common for this pattern
                    "tolerance": tol_val,
                    "datums": datum_refs,
                    "confidence": "high",
                    "source": "text",
                    "line_index": i,
                }
                # Avoid duplicate by tolerance+datums
                if not _is_duplicate_gdt(feature, gdt_features):
                    gdt_features.append(feature)
                    datums.update(datum_refs)

        # ── Runout pattern: "0.3R P-Q" ──────────────────────────────────
        runout_match = re.match(
            r'^(\d+\.?\d*)\s*R\s+([A-Z](?:\s*[-]\s*[A-Z])*)\s*$',
            line.strip()
        )
        if runout_match:
            tol_val = float(runout_match.group(1))
            datum_str = runout_match.group(2)
            if tol_val <= 5.0:
                datum_refs = _parse_datum_refs(datum_str)
                if datum_refs:
                    feature = {
                        "type": "gdt",
                        "symbol": "runout",
                        "tolerance": tol_val,
                        "datums": datum_refs,
                        "confidence": "high",
                        "source": "text",
                        "line_index": i,
                    }
                    if not _is_duplicate_gdt(feature, gdt_features):
                        gdt_features.append(feature)
                        datums.update(datum_refs)

    # Build datum list
    datum_list = [
        {"label": d, "confidence": "high", "source": "text"}
        for d in sorted(datums)
    ]

    return {"gdt": gdt_features, "datums": datum_list}


def _parse_named_gdt(line: str, lines: List[str], idx: int, symbol: str) -> dict | None:
    """Parse a named GD&T feature like 'CONCENTRICITY 0.35WAS0.4 ON DIA 155'."""
    upper = line.upper()

    # Extract tolerance value after the keyword
    keyword_pos = upper.find(symbol.upper().replace("_", " "))
    if keyword_pos == -1:
        # Try original keywords
        for kw, sym in _GDT_KEYWORDS.items():
            if sym == symbol and kw in upper:
                keyword_pos = upper.find(kw)
                break

    if keyword_pos == -1:
        return None

    after = line[keyword_pos:]

    # Match tolerance value: "CONCENTRICITY 0.35" or "CONCENTRICITY\n0.08"
    tol_match = re.search(r'(\d+\.?\d*)', after)
    if not tol_match:
        # Check next line for the value
        if idx + 1 < len(lines):
            tol_match = re.match(r'^\s*(\d+\.?\d*)', lines[idx + 1])
        if not tol_match:
            return None

    tol_val = float(tol_match.group(1))
    if tol_val > 5.0:  # GD&T tolerances are typically small
        return None

    # Look for datum references in context
    context = " ".join(lines[max(0, idx-1):min(len(lines), idx+3)])
    datum_refs = []
    datum_match = re.search(r'\b([A-Z](?:\s*[-]\s*[A-Z])*)\s*$', context.strip())
    if datum_match:
        candidate = datum_match.group(1)
        refs = _parse_datum_refs(candidate)
        if refs:
            datum_refs = refs

    # Look for associated dimension ("ON DIA 155", "ON DIA 334.6")
    dim_match = re.search(r'ON\s+DIA\s+(\d+\.?\d*)', after, re.IGNORECASE)
    dimension = float(dim_match.group(1)) if dim_match else None

    return {
        "type": "gdt",
        "symbol": symbol,
        "tolerance": tol_val,
        "datums": datum_refs,
        "dimension": dimension,
        "confidence": "high",
        "source": "text",
        "line_index": idx,
    }


def _parse_datum_refs(datum_str: str) -> list:
    """Parse datum reference string like 'P-Q' or 'A B' into list ['P','Q']."""
    # Split by dash or space
    parts = re.split(r'[\s-]+', datum_str.strip())
    refs = []
    for p in parts:
        p = p.strip()
        # Valid datum: single uppercase letter (A-Z)
        if len(p) == 1 and p.isalpha() and p.isupper():
            # Filter out common false positives
            if p not in ("I", "O"):  # Too ambiguous
                refs.append(p)
    return refs


def _is_duplicate_gdt(new: dict, existing: list) -> bool:
    """Check if a GD&T feature is already captured."""
    for e in existing:
        if (e["symbol"] == new["symbol"]
                and abs(e["tolerance"] - new["tolerance"]) < 0.001
                and e["datums"] == new["datums"]):
            return True
    return False


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 6A: GD&T Extraction — {pdf_path}")
    print(f"{'='*60}\n")

    lines = extract_text_from_pdf(pdf_path)
    result = extract_gdt(lines)

    print(f"  GD&T features: {len(result['gdt'])}")
    print(f"  Datums: {[d['label'] for d in result['datums']]}\n")
    print(json.dumps(result, indent=2))
