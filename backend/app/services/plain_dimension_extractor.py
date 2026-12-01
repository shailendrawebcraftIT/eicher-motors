"""
Step 6D — Plain Dimension Recovery.

Detects numeric dimensions that lack explicit prefixes (Ø, R, M).
Uses contextual heuristics to avoid false positives:
  - "dim + tolerance" patterns (e.g., "66.4 0.05") → high confidence
  - Standalone numbers near GD&T/dimension context → medium confidence
  - Never guesses — only accepts numbers with supporting evidence
"""

import re
from typing import List


# Numbers already captured by other extractors (skip these)
_SKIP_CONTEXTS = {
    "PCD", "HOLES", "HOLE", "TAP", "THREAD", "CHAMFER", "SECTION",
    "DETAIL", "SCALE", "CASTING", "MATERIAL", "DATE", "SHT", "CLASS",
    "REVISION", "RELEASE", "PAINT", "DEBURR", "SURFACE", "TOLERANCE",
    "HARDNESS", "NOTE", "PART", "DRG", "STAMP", "BRANDING", "EICHER",
    "BEARING", "VIEW", "REFERENCE", "GROOVE", "WALL", "WT", "WEIGHT",
    "FINISH", "ROUGHNESS", "SPECIFIED", "UNLESS", "CORE", "MINOR",
    "MAJOR", "CRITICAL", "DESCRIPTION", "APPD", "CHD", "DRN",
    "HB", "EFFECTIVE", "DEPTH", "SAND", "MOULD", "1ST", "2ND",
    "DIMN", "CITICAL", "MARK", "ADDED",
}


def extract_plain_dimensions(
    lines: List[str],
    already_captured: set[float] | None = None,
) -> dict:
    """
    Extract plain numeric dimensions from text lines.

    Args:
        lines:            Clean text lines from pdf_text_extractor.
        already_captured: Set of numeric values already captured by other
                         extractors (PCD values, hole diameters, etc.)
                         These will be skipped.

    Returns:
        Dict with "plain_dimensions" list.
    """
    if already_captured is None:
        already_captured = set()

    dimensions = []

    for i, line in enumerate(lines):
        stripped = line.strip()

        # ── Pattern 1: dimension + tolerance (e.g., "66.4 0.05") ─────
        # This is the highest confidence pattern: a dimension followed by
        # a small GD&T tolerance value on the same line
        dim_tol = re.match(r'^(\d+\.?\d*)\s+(\d+\.\d+)$', stripped)
        if dim_tol:
            dim_val = float(dim_tol.group(1))
            tol_val = float(dim_tol.group(2))
            # Tolerance should be small (<1mm typically), dimension reasonable
            if tol_val < 1.0 and dim_val >= 5 and dim_val not in already_captured:
                # Skip if in title block / tolerance table context
                # Use wider window to catch scattered title block text
                context = _get_context(lines, i, window=7).upper()
                if any(kw in context for kw in _SKIP_CONTEXTS):
                    continue
                dimensions.append({
                    "type": "linear_dimension",
                    "value": dim_val,
                    "tolerance_value": tol_val,
                    "confidence": "high",
                    "source": "text",
                    "evidence": "dimension_with_tolerance",
                    "classification": "functional",
                    "line_index": i,
                })
                continue

        # ── Pattern 2: standalone number with context ────────────────
        standalone = re.match(r'^(\d+\.?\d*)$', stripped)
        if not standalone:
            continue

        val = float(standalone.group(1))

        # Skip already captured values
        if val in already_captured:
            continue

        # Skip unreasonable ranges
        if val < 10 or val > 1000:
            continue

        # Skip if in a context that's not dimension-related
        context = _get_context(lines, i, window=5).upper()
        if any(kw in context for kw in _SKIP_CONTEXTS):
            continue

        # Scoring: contextual evidence for being a dimension
        score = 0
        evidence = []

        # Near a GD&T callout (tolerance value on adjacent line)
        nearby_text = _get_context(lines, i, window=1)
        if re.search(r'\d+\.\d+\s+[A-Z]', nearby_text):
            score += 2
            evidence.append("near_gdt")

        # Near other confirmed dimensions (clustering)
        nearby_full = _get_context(lines, i, window=3)
        dim_count = len(re.findall(r'\b\d{2,3}\.?\d*\b', nearby_full))
        if dim_count >= 2:
            score += 1
            evidence.append("dimension_cluster")

        # Value is in a common engineering dimension range (20-500mm)
        if 20 <= val <= 500:
            score += 1
            evidence.append("plausible_range")

        # Only accept if score >= 2
        if score >= 2:
            # Classify: near_gdt → functional, otherwise → reference
            classification = "functional" if "near_gdt" in evidence else "reference"
            dimensions.append({
                "type": "linear_dimension",
                "value": val,
                "tolerance_value": None,
                "confidence": "medium",
                "source": "inferred_text",
                "evidence": "+".join(evidence),
                "classification": classification,
                "line_index": i,
            })

    # Deduplicate by value
    seen = set()
    unique = []
    for d in dimensions:
        if d["value"] not in seen:
            seen.add(d["value"])
            unique.append(d)

    return {"plain_dimensions": unique}


def _get_context(lines: List[str], center: int, window: int = 2) -> str:
    """Get text from lines around a center index."""
    start = max(0, center - window)
    end = min(len(lines), center + window + 1)
    return " ".join(lines[start:end])


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf
    from app.services.feature_extractor import extract_features

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 6D: Plain Dimension Recovery — {pdf_path}")
    print(f"{'='*60}\n")

    lines = extract_text_from_pdf(pdf_path)

    # Get already-captured values from Step 2
    extracted = extract_features(lines)
    already = set()
    for hp in extracted["hole_patterns"]:
        if hp.get("pcd"):
            already.add(hp["pcd"])
        if hp.get("diameter"):
            already.add(hp["diameter"])
    for d in extracted["diameters"]:
        already.add(d["value"])

    print(f"  Already captured: {sorted(already)}")

    result = extract_plain_dimensions(lines, already)
    dims = result["plain_dimensions"]

    print(f"  New dimensions found: {len(dims)}\n")
    for d in dims:
        tol = f" tol={d['tolerance_value']}" if d['tolerance_value'] else ""
        print(f"  {d['value']:8.1f} mm  [{d['confidence']:6s}] {d['evidence']}{tol}")

    print(json.dumps(result, indent=2))
