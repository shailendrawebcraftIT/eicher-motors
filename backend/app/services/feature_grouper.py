"""
Step 3 — Feature Grouping and Association.

Converts flat extracted features (Step 2) into structured, engineering-aware
feature objects by associating related data:
  - Threads → hole patterns (when on same PCD)
  - ISO fits → standalone fit features
  - Hole patterns → fully resolved with all linked info
"""

import re
from typing import List, Optional


def group_features(extracted: dict, lines: List[str]) -> dict:
    """
    Group extracted features into structured engineering objects.

    Args:
        extracted: Output from feature_extractor.extract_features()
        lines:     Original text lines (for contextual association)

    Returns:
        Dict with "features" list of structured feature objects.
    """
    features = []

    # ── Build hole pattern features ──────────────────────────────────
    hole_patterns = extracted.get("hole_patterns", [])
    threads = extracted.get("threads", [])
    fits = extracted.get("fits", [])

    # Index threads for association
    used_threads = set()

    for hp in hole_patterns:
        feature = {
            "type": "hole_pattern",
            "count": hp["count"],
            "diameter": hp.get("diameter"),
            "pcd": hp.get("pcd"),
            "thread": None,
            "confidence": hp.get("confidence", "high"),
            "source": "text",
        }

        # Try to associate a thread with this hole pattern
        thread_match = _find_thread_for_hole_pattern(hp, threads, lines, used_threads)
        if thread_match:
            feature["thread"] = thread_match
            used_threads.add(thread_match)

        features.append(feature)

    # ── Build standalone thread features (unassociated) ──────────────
    for t in threads:
        t_val = t["value"]
        if t_val not in used_threads:
            features.append({
                "type": "thread",
                "value": t_val,
                "confidence": t.get("confidence", "high"),
                "source": "text",
            })

    # ── Build ISO fit features ───────────────────────────────────────
    for f in fits:
        f_val = f["value"]
        # Parse dimension value and fit code
        m = re.match(r'(\d+)([A-Za-z]\d+)', f_val)
        if m:
            features.append({
                "type": "iso_fit",
                "dimension": float(m.group(1)),
                "fit_code": m.group(2),
                "raw": f_val,
                "confidence": f.get("confidence", "high"),
                "source": "text",
            })

    # ── Build standalone diameter features ───────────────────────────
    for d in extracted.get("diameters", []):
        features.append({
            "type": "diameter",
            "value": d["value"],
            "confidence": d.get("confidence", "high"),
            "source": "text",
        })

    # ── Build GD&T features (from gdt_extractor) ─────────────────────
    for g in extracted.get("gdt", []):
        features.append({
            "type": "gdt",
            "symbol": g["symbol"],
            "tolerance": g["tolerance"],
            "datums": g.get("datums", []),
            "dimension": g.get("dimension"),
            "confidence": g.get("confidence", "high"),
            "source": "text",
        })

    # ── Build datum features ─────────────────────────────────────────
    for d in extracted.get("datums", []):
        features.append({
            "type": "datum",
            "label": d["label"],
            "confidence": d.get("confidence", "high"),
            "source": "text",
        })

    # ── Build tolerance features ─────────────────────────────────────
    for t in extracted.get("tolerances", []):
        features.append({
            "type": "tolerance",
            "subtype": t["subtype"],
            "nominal": t.get("nominal"),
            "upper": t["upper"],
            "lower": t["lower"],
            "value": t.get("value"),
            "confidence": t.get("confidence", "high"),
            "source": "text",
        })

    # ── Build plain dimension features ───────────────────────────────
    for pd in extracted.get("plain_dimensions", []):
        features.append({
            "type": "linear_dimension",
            "value": pd["value"],
            "tolerance_value": pd.get("tolerance_value"),
            "classification": pd.get("classification", "reference"),
            "confidence": pd.get("confidence", "medium"),
            "source": pd.get("source", "inferred_text"),
        })

    return {"features": features}


def _find_thread_for_hole_pattern(
    hole_pattern: dict,
    threads: list,
    lines: List[str],
    used: set,
) -> Optional[str]:
    """
    Find a thread callout that belongs to a hole pattern.

    Strategy:
      1. Look for thread mention near the HOLES line in the text
      2. Only associate if the thread appears in context of the same
         hole count / PCD reference
    """
    count = hole_pattern["count"]

    # Find the line index where this hole pattern was detected
    hole_line_idx = None
    for i, line in enumerate(lines):
        upper = line.upper()
        hole_match = re.search(r'(\d+)\s*[-]?\s*HOLES?', upper)
        if hole_match and int(hole_match.group(1)) == count:
            hole_line_idx = i
            break

    if hole_line_idx is None:
        return None

    # Look at nearby lines (±6) for a thread callout
    start = max(0, hole_line_idx - 6)
    end = min(len(lines), hole_line_idx + 7)
    context = " ".join(lines[start:end])

    for t in threads:
        t_val = t["value"]
        if t_val in used:
            continue
        if t_val in context:
            # Verify the thread context also mentions TAP or THREAD
            context_upper = context.upper()
            if "TAP" in context_upper or "THREAD" in context_upper:
                return t_val

    return None


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    sys.path.insert(0, "/app")
    from app.services.pdf_text_extractor import extract_text_from_pdf
    from app.services.feature_extractor import extract_features

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 3: Feature Grouping — {pdf_path}")
    print(f"{'='*60}\n")

    # Step 1
    lines = extract_text_from_pdf(pdf_path)
    print(f"  Step 1: {len(lines)} text lines")

    # Step 2
    extracted = extract_features(lines)
    print(f"  Step 2: {sum(len(v) for v in extracted.values())} raw features")

    # Step 3
    grouped = group_features(extracted, lines)

    print(f"  Step 3: {len(grouped['features'])} grouped features\n")
    print(json.dumps(grouped, indent=2))

    # Validation
    print(f"\n{'='*60}")
    print("  Validation:")
    feature_types = [f["type"] for f in grouped["features"]]
    checks = {
        "Hole patterns grouped": feature_types.count("hole_pattern") > 0,
        "Thread linked to hole pattern": any(
            f["type"] == "hole_pattern" and f["thread"] is not None
            for f in grouped["features"]
        ),
        "ISO fits present": feature_types.count("iso_fit") > 0,
        "No duplicate threads": feature_types.count("thread") == 0,  # all should be linked
    }
    for check, passed in checks.items():
        status = "PASS" if passed else "WARN"
        print(f"    [{status}] {check}")
    print(f"{'='*60}\n")
