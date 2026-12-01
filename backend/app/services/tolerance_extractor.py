"""
Step 6B — Tolerance Extraction.

Extracts tolerance specifications from engineering drawing text:
  - ± tolerances (e.g., "±0.05")
  - Limit dimensions (e.g., "37-0.5", "0.5+0")
  - Asymmetric tolerances (e.g., "+0.2/-0.1")

Works alongside existing dimension_extractor.py without replacing it.
"""

import re
from typing import List


def extract_tolerances(lines: List[str]) -> dict:
    """
    Extract tolerance specifications from text lines.

    Args:
        lines: Clean text lines from pdf_text_extractor.

    Returns:
        Dict with "tolerances" list.
    """
    tolerances = []

    for i, line in enumerate(lines):
        stripped = line.strip()

        # ── ± tolerance: "±0.05", "± 0.2" ───────────────────────────
        for m in re.finditer(r'±\s*(\d+\.?\d*)', stripped):
            tol_val = float(m.group(1))
            if tol_val > 0 and tol_val < 10:  # Reasonable tolerance range
                tolerances.append({
                    "type": "tolerance",
                    "subtype": "plus_minus",
                    "value": tol_val,
                    "upper": tol_val,
                    "lower": -tol_val,
                    "confidence": "high",
                    "source": "text",
                    "line_index": i,
                })

        # ── Asymmetric: "+0.2/-0.1", "+0.2/0", "+0.2 -0.1" ─────────
        # Requires explicit separator (/ or whitespace+-) between upper and lower
        asym_match = re.search(
            r'\+(\d+\.?\d*)\s*/\s*-?\s*(\d+\.?\d*)',
            stripped
        )
        if asym_match:
            upper = float(asym_match.group(1))
            lower = float(asym_match.group(2))
            if upper < 10 and lower < 10:
                tolerances.append({
                    "type": "tolerance",
                    "subtype": "asymmetric",
                    "upper": upper,
                    "lower": -lower if lower > 0 else 0.0,
                    "confidence": "high",
                    "source": "text",
                    "line_index": i,
                })

        # ── Limit dimension: "37-0.5" (nominal minus deviation) ──────
        limit_match = re.match(r'^(\d+\.?\d*)\s*-\s*(\d+\.?\d*)$', stripped)
        if limit_match:
            nominal = float(limit_match.group(1))
            deviation = float(limit_match.group(2))
            # Filter: nominal should be reasonable dimension, deviation small
            if nominal >= 1 and deviation < nominal and deviation < 10:
                tolerances.append({
                    "type": "tolerance",
                    "subtype": "limit_minus",
                    "nominal": nominal,
                    "upper": 0.0,
                    "lower": -deviation,
                    "confidence": "medium",
                    "source": "text",
                    "line_index": i,
                })

        # ── Limit dimension: "0-0.3" (zero to minus) ────────────────
        zero_limit = re.match(r'^0\s*-\s*(\d+\.?\d*)$', stripped)
        if zero_limit:
            deviation = float(zero_limit.group(1))
            if 0 < deviation < 10:
                tolerances.append({
                    "type": "tolerance",
                    "subtype": "limit_minus",
                    "nominal": 0.0,
                    "upper": 0.0,
                    "lower": -deviation,
                    "confidence": "medium",
                    "source": "text",
                    "line_index": i,
                })

    # Deduplicate
    tolerances = _deduplicate(tolerances)

    return {"tolerances": tolerances}


def _deduplicate(tolerances: list) -> list:
    """Remove duplicate tolerance entries."""
    seen = set()
    unique = []
    for t in tolerances:
        key = (t["subtype"], t.get("nominal"), t.get("upper"), t.get("lower"), t.get("value"))
        if key not in seen:
            seen.add(key)
            unique.append(t)
    return unique


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 6B: Tolerance Extraction — {pdf_path}")
    print(f"{'='*60}\n")

    lines = extract_text_from_pdf(pdf_path)
    result = extract_tolerances(lines)

    print(f"  Tolerances found: {len(result['tolerances'])}\n")
    print(json.dumps(result, indent=2))
