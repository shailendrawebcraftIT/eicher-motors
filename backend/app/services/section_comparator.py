"""
Step 4 — Section-based feature matching for CAD comparison.

Compares master vs user drawings section-by-section:
    SECTION_AA ↔ SECTION_AA
    DETAIL_A   ↔ DETAIL_A
No cross-section matching.

Uses:
  - section_label_extractor for segmentation (Steps 1-3)
  - semantic_parser.parse_feature for typed feature extraction
  - scipy Hungarian algorithm for optimal 1:1 matching
"""

import math
import re

import numpy as np
from scipy.optimize import linear_sum_assignment

from .semantic_parser import parse_feature
from .text_extractor import extract_text_entities, merge_text_spans
from .section_label_extractor import (
    extract_section_labels,
    pick_actual_labels,
    build_section_regions,
    adjust_detail_regions,
    add_main_view_region,
    get_label_centers,
    assign_features_to_sections,
)

# ---------------------------------------------------------------------------
# Step 4.1 — Extract typed features with spatial positions from a PDF
# ---------------------------------------------------------------------------


def extract_typed_features(pdf_path: str) -> list[dict]:
    """Extract semantically typed features with centroids from a PDF.

    Runs text extraction -> span merging -> semantic parsing on each span.

    Returns:
        List of feature dicts, each with at minimum:
            - "semantic_type": str (dimension, radius, gdt, iso_fit, etc.)
            - "centroid": (x, y) in PDF points
            - "raw_text": original span text
            + type-specific keys (value, tolerance, datums, etc.)
    """
    raw_spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(raw_spans)
    merged = _merge_radius_fragments(merged)
    merged = _merge_fit_fragments(merged)

    features = []
    for span in merged:
        parsed = parse_feature(span["text"])
        if parsed:
            parsed["centroid"] = (
                (span["bbox"][0] + span["bbox"][2]) / 2,
                (span["bbox"][1] + span["bbox"][3]) / 2,
            )
            parsed["raw_text"] = span["text"]
            features.append(parsed)

    features = merge_fragments(features)
    features = [f for f in features if is_valid_feature(f, features)]
    features = fix_orphan_radii(features)
    fuse_dimension_tolerance(features)
    features = filter_noise_dimensions(features)
    features = remove_angle_noise(features)

    # Hard gate: no junk dimensions survive
    assert all(
        f.get("value", 0) <= _MAX_DIMENSION
        for f in features
        if f.get("semantic_type") == "dimension" and f.get("value") is not None
    ), "BUG: dimension > 400 survived filtering"

    # Deterministic ordering: same input → same output always
    features.sort(key=lambda f: (
        f.get("semantic_type", ""),
        f.get("centroid", (0, 0))[1],
        f.get("centroid", (0, 0))[0],
        f.get("raw_text", ""),
    ))

    return features


# ---------------------------------------------------------------------------
# Step 4.1b — Dimension validation and fragment merging
# ---------------------------------------------------------------------------

# Maximum plausible dimension value for this domain (hub/shaft drawings)
_MAX_DIMENSION = 400.0


def is_valid_feature(f: dict, all_features: list[dict] = None) -> bool:
    """Reject OCR noise and impossible dimension values.

    Rules:
        - Plain dimensions > 400 are rejected (domain constraint)
        - Leading-zero orphans like '03', '04.6' are rejected
        - Bare dimensions that spatially overlap a GD&T/tolerance span
          are rejected (they're fragments of the annotation)
    """
    st = f.get("semantic_type", "")

    # Always keep non-dimension types (gdt, iso_fit, hole_pattern, etc.)
    if st not in ("dimension",):
        return True

    val = f.get("value")
    if val is None:
        return False

    raw = f.get("raw_text", "").strip()

    # Reject leading-zero orphans: '03', '04.6' — fragments
    if re.match(r"^0\d", raw):
        return False

    # Reject implausibly large bare dimensions
    if val > _MAX_DIMENSION:
        return False

    # Reject bare dimensions that overlap spatially with GD&T/tolerance
    # (they're fragments of the annotation, not standalone dimensions)
    if all_features and f.get("centroid"):
        fx, fy = f["centroid"]
        for other in all_features:
            if other is f:
                continue
            ost = other.get("semantic_type", "")
            if ost not in ("gdt", "tolerance", "tolerance_limit", "iso_fit"):
                continue
            oc = other.get("centroid")
            if not oc:
                continue
            # Very close = likely same annotation block
            if abs(fx - oc[0]) < 30 and abs(fy - oc[1]) < 30:
                return False

    return True


def remove_angle_noise(features: list[dict]) -> list[dict]:
    """Drop dimension features that are actually chamfer / angle fragments.

    A bare integer like '30' or '45' that sits next to a '°' or 'x'/'×'
    span is almost always part of a chamfer callout (e.g. '1×30°') and
    not a real engineering dimension. The whitelist is restricted to the
    common angle values to keep this fix surgical — a stray '37' next to
    a degree symbol is more likely OCR drift than a chamfer and won't be
    touched.
    """
    if not features:
        return features

    ANGLE_VALUES = {15, 30, 45, 60, 90}

    def _is_angle_fragment(f, pool):
        if f.get("semantic_type") != "dimension":
            return False
        text = (f.get("raw_text") or "").strip()
        if not text.isdigit():
            return False
        try:
            val = int(text)
        except ValueError:
            return False
        if val not in ANGLE_VALUES:
            return False
        fc = f.get("centroid")
        if not fc:
            return False
        for o in pool:
            if o is f:
                continue
            oc = o.get("centroid")
            if not oc:
                continue
            if abs(fc[0] - oc[0]) >= 80 or abs(fc[1] - oc[1]) >= 80:
                continue
            ot = (o.get("raw_text") or "")
            if "°" in ot or "x" in ot.lower() or "×" in ot:
                return True
        return False

    return [f for f in features if not _is_angle_fragment(f, features)]


def filter_noise_dimensions(features: list[dict]) -> list[dict]:
    """Drop plain dimensions that have no structural engineering context.

    Filtering is based on SEMANTIC ROLE + STRUCTURE, never value size.
    A real engineering dimension is always part of a chain or stack —
    it has at least two engineering-typed neighbors in the same row or
    column. Floating OCR fragments (e.g. '31' from chamfer notation)
    sit alone and get removed.

    Always-keep types:
        tolerance, tolerance_limit, gdt, iso_fit, hole_pattern,
        radius, diameter, thread

    Validated type:
        dimension — must have a parsed value AND be structural
    """
    if not features:
        return features

    KEEP_TYPES = {
        "tolerance", "tolerance_limit", "gdt", "iso_fit",
        "hole_pattern", "radius", "diameter", "thread",
    }
    NEIGHBOR_TYPES = {
        "dimension", "tolerance", "tolerance_limit",
        "gdt", "iso_fit", "radius", "diameter",
    }
    SYMBOL_CHARS = ("Ø", "ø", "R", "M", "±")

    def _is_structural(f, pool):
        """A dimension is structural if it sits in a chain — at least
        two engineering-typed neighbors share its row OR its column."""
        fc = f.get("centroid")
        if not fc:
            return False
        n = 0
        for other in pool:
            if other is f:
                continue
            if other.get("semantic_type") not in NEIGHBOR_TYPES:
                continue
            oc = other.get("centroid")
            if not oc:
                continue
            dx = abs(fc[0] - oc[0])
            dy = abs(fc[1] - oc[1])
            # Same vertical chain (column) OR horizontal chain (row)
            if dx < 60 or dy < 60:
                n += 1
                if n >= 2:
                    return True
        return False

    cleaned = []
    for f in features:
        stype = f.get("semantic_type")

        # Always keep engineering-critical types
        if stype in KEEP_TYPES:
            cleaned.append(f)
            continue

        if stype != "dimension":
            cleaned.append(f)
            continue

        # Dimension validation
        if f.get("value") is None:
            continue

        # Symbol prefix in raw text — definitely a real callout
        raw = (f.get("raw_text") or "").strip()
        if any(s in raw for s in SYMBOL_CHARS):
            cleaned.append(f)
            continue

        # Fused tolerance from fuse_dimension_tolerance() — definitely real
        if ("attached_upper" in f
                or "attached_lower" in f
                or "attached_tolerance_pm" in f):
            cleaned.append(f)
            continue

        # Structural test: must belong to a chain/stack
        if _is_structural(f, features):
            cleaned.append(f)
            continue

        # Floating fragment — drop
    return cleaned


def fuse_dimension_tolerance(features: list[dict]) -> None:
    """Bind every dimension to its nearest tolerance / tolerance_limit span.

    In drawings, '22.5' and '±0.2' are extracted as two independent features
    but represent ONE atomic engineering callout. This pass copies the
    nearest tolerance values onto the dimension as `attached_tolerance`,
    `attached_upper`, `attached_lower`. classify_match then compares these
    so a tolerance change flags the dimension itself, even if the tolerance
    span happens to drift and pair with the wrong sibling at match time.

    The tolerance feature is left in the list — this is additive metadata,
    not a structural rewrite.
    """
    if not features:
        return

    tols = [
        f for f in features
        if f.get("semantic_type") in ("tolerance", "tolerance_limit")
        and f.get("centroid") is not None
    ]
    if not tols:
        return

    for f in features:
        if f.get("semantic_type") not in ("dimension", "diameter", "radius"):
            continue
        # Skip sub-1mm "dimensions" — they are almost always GD&T
        # tolerance values misclassified as dimensions (e.g. '0.03',
        # '0.08', '0.5'). Fusing a compound tolerance onto them creates
        # phantom MODIFIED entries that don't represent real dimension-
        # level changes. Real engineering dimensions in this domain are
        # always >= 1 mm.
        fval = f.get("value")
        if fval is not None and fval < 1.0 \
                and f.get("semantic_type") == "dimension":
            continue
        fc = f.get("centroid")
        if not fc:
            continue
        best = None
        best_score = 1e9
        for t in tols:
            tc = t["centroid"]
            dx = abs(fc[0] - tc[0])
            dy = abs(fc[1] - tc[1])

            # Bounds depend on tolerance kind:
            #  - compound 'tolerance' with explicit nominal: 60×60 box
            #    is fine because the nominal-match guard below filters
            #    out wrong targets
            #  - bare 'tolerance_limit' (single signed value): uses a
            #    much tighter 30×30 box. Single-value limits are easy
            #    to mis-attach because they have no nominal anchor and
            #    several dimensions usually sit within 60 pt.
            t_nom = t.get("nominal")
            t_kind = t.get("semantic_type")
            if t_kind == "tolerance_limit":
                if dx >= 30 or dy >= 30:
                    continue
            else:
                if dx >= 60 or dy >= 60:
                    continue

            # Strong constraint: if the tolerance carries an explicit
            # nominal (like '130-0.149' → nominal=130), only fuse to
            # dimensions whose value matches that nominal. Otherwise the
            # tolerance binds to whatever happens to be closest, which
            # is usually a tiny GD&T-area fragment.
            if t_nom is not None:
                if fval is None or abs(fval - t_nom) > 0.5:
                    continue
            score = dx + dy
            if score < best_score:
                best_score = score
                best = t
        if best is None:
            continue

        # Copy whichever fields the tolerance carries
        if "plus_minus" in best:
            f["attached_tolerance_pm"] = best["plus_minus"]
        if "upper" in best:
            f["attached_upper"] = best["upper"]
        if "lower" in best:
            f["attached_lower"] = best["lower"]
        if "value" in best and best.get("semantic_type") == "tolerance_limit":
            # asymmetric single-limit: tag as both upper or lower depending on sign
            v = best["value"]
            if v >= 0:
                f["attached_upper"] = max(f.get("attached_upper", v), v)
            else:
                f["attached_lower"] = min(f.get("attached_lower", v), v)
        f["attached_tolerance_raw"] = best.get("raw_text", "")

    # Second pass: also fuse the nearest GD&T callout (e.g. '0.08 P-Q')
    # onto each dimension. A change to a concentricity value or to the
    # datum letters then surfaces as a CRITICAL diff on the dimension
    # itself, instead of as a separate GD&T row that the user has to
    # mentally cross-reference.
    gdts = [
        f for f in features
        if f.get("semantic_type") == "gdt"
        and f.get("centroid") is not None
    ]
    if not gdts:
        return

    for f in features:
        if f.get("semantic_type") not in ("dimension", "diameter", "radius"):
            continue
        fc = f.get("centroid")
        if not fc:
            continue
        best = None
        best_score = 1e9
        for g in gdts:
            gc = g["centroid"]
            dx = abs(fc[0] - gc[0])
            dy = abs(fc[1] - gc[1])
            # GD&T usually sits directly under or beside the dimension —
            # allow a slightly taller search box than the tolerance pass.
            if dx >= 80 or dy >= 100:
                continue
            score = dx + dy
            if score < best_score:
                best_score = score
                best = g
        if best is None:
            continue
        f["attached_gdt_tolerance"] = best.get("tolerance")
        f["attached_gdt_datums"] = tuple(best.get("datums") or ())
        f["attached_gdt_raw"] = best.get("raw_text", "")


def fix_orphan_radii(features: list[dict]) -> list[dict]:
    """Promote orphan numeric dimensions to radii when a sibling radius
    sits within ~60pt.

    OCR sometimes drops the leading 'R' on a radius callout entirely
    (no fragment to merge), leaving a bare number that the parser tags
    as a plain dimension. If a real radius sits in the same neighborhood
    AND the orphan value is in the realistic radius range, retype it so
    matching against the master's R-callout succeeds.
    """
    if not features:
        return features

    radii = [f for f in features
             if f.get("semantic_type") == "radius"
             and f.get("centroid") is not None]
    if not radii:
        return features

    for f in features:
        if f.get("semantic_type") != "dimension":
            continue
        val = f.get("value")
        if val is None or not (0 < val < 500):
            continue
        fc = f.get("centroid")
        if not fc:
            continue
        for r in radii:
            rc = r["centroid"]
            if abs(fc[0] - rc[0]) < 60 and abs(fc[1] - rc[1]) < 60:
                f["semantic_type"] = "radius"
                f["raw_text"] = f"R{int(val) if val == int(val) else val}"
                f["inferred_radius"] = True
                break

    return features


def _merge_fit_fragments(spans: list[dict]) -> list[dict]:
    """Merge ISO-fit callouts that OCR splits into two spans.

    Patterns reassembled:
        '80'  + 'H8'   → '80H8'
        '140' + 'h7'   → '140h7'
        '100' + 'R7'   → '100R7'

    The fit-letter span must be EXACTLY one letter + one or two digits
    (e.g. 'H8', 'h7', 'R7', 'g6'), so it can't accidentally swallow a
    radius or thread callout.
    """
    if len(spans) < 2:
        return spans

    def _bbox_center(b):
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    used = set()
    out = []

    for i, s1 in enumerate(spans):
        if i in used:
            continue
        t1 = (s1.get("text") or "").strip()
        if not t1.isdigit():
            continue
        c1 = _bbox_center(s1["bbox"])
        best_j = None
        best_dist = 60.0
        for j, s2 in enumerate(spans):
            if j == i or j in used:
                continue
            t2 = (s2.get("text") or "").strip()
            if not re.match(r"^[A-Za-z]\d{1,2}$", t2):
                continue
            c2 = _bbox_center(s2["bbox"])
            dx = abs(c1[0] - c2[0])
            dy = abs(c1[1] - c2[1])
            # fit letter sits to the right of the digit, on the same line
            if dx >= best_dist or dy >= 20:
                continue
            best_dist = dx
            best_j = j

        if best_j is not None:
            s2 = spans[best_j]
            t2 = s2["text"].strip()
            merged_text = f"{t1}{t2}"
            b1 = s1["bbox"]
            b2 = s2["bbox"]
            new_bbox = (
                min(b1[0], b2[0]),
                min(b1[1], b2[1]),
                max(b1[2], b2[2]),
                max(b1[3], b2[3]),
            )
            out.append({**s1, "text": merged_text, "bbox": new_bbox})
            used.add(i)
            used.add(best_j)

    for k, s in enumerate(spans):
        if k not in used:
            out.append(s)

    return out


def _merge_radius_fragments(spans: list[dict]) -> list[dict]:
    """Merge OCR-split radius callouts at the raw-span level.

    Engineering callouts like 'R10' are extracted in many broken forms:
        'R1' + '0'      → R10
        'R'  + '10'     → R10
        'R 10'          → R10  (internal whitespace)
        'R1' + '0.5'    → R10.5

    The fragment '0' fails parse_dimension's len>=2 check, so the radius
    silently becomes 'R1' or disappears. This pass operates on the raw
    merged spans BEFORE parsing and is the single source of truth for
    radius reconstruction — every downstream stage reads what we emit.
    """
    if len(spans) < 2:
        return spans

    # Pass 0: collapse internal whitespace inside any 'R \d…' span
    norm_spans = []
    for s in spans:
        t = (s.get("text") or "").strip()
        if re.match(r"^R\s+\d", t):
            new_t = "R" + re.sub(r"\s+", "", t[1:])
            norm_spans.append({**s, "text": new_t})
        else:
            norm_spans.append(s)
    spans = norm_spans

    used = set()
    out = []

    def _bbox_center(b):
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    # Pass 1: locate every 'R'-prefixed fragment that LOOKS partial
    # (R alone, R + 1 digit, or R + 1 digit + dot) and try to attach a
    # nearby digit-only span to complete it.
    #
    # Tail-fragment precedence:
    #   1. A fractional tail like '.5' / '.25' is preferred over a
    #      bare integer because it's an unambiguous completion of the
    #      decimal portion ('R1' + '.5' → 'R1.5'). Without this rule,
    #      the merger picks the closest neighbour by max(dx, dy) and
    #      can grab a bare '17' from below, producing the bogus 'R117'
    #      that masks both the real 'R1.5' AND the real 'R17'.
    #   2. Otherwise pick the bare integer closest to the 'R' anchor.
    _FRAC_RE = re.compile(r"^\.\d{1,3}$")
    _INT_RE = re.compile(r"^\d+(\.\d+)?$")

    for i, s1 in enumerate(spans):
        if i in used:
            continue
        t1 = (s1.get("text") or "").strip().replace(" ", "")
        if not re.match(r"^R\d{0,2}\.?$", t1):
            continue

        c1 = _bbox_center(s1["bbox"])

        # ── Tier A: fractional tail (.5 / .25) within tight radius ──
        frac_j = None
        frac_dist = 25.0
        for j, s2 in enumerate(spans):
            if j == i or j in used:
                continue
            t2 = (s2.get("text") or "").strip()
            if not _FRAC_RE.match(t2):
                continue
            c2 = _bbox_center(s2["bbox"])
            dx = abs(c1[0] - c2[0])
            dy = abs(c1[1] - c2[1])
            d = max(dx, dy)
            if dx < 25 and dy < 25 and d < frac_dist:
                frac_dist = d
                frac_j = j

        # ── Tier B: bare integer fragment ──
        best_j = frac_j
        if best_j is None:
            best_dist = 50.0
            for j, s2 in enumerate(spans):
                if j == i or j in used:
                    continue
                t2 = (s2.get("text") or "").strip()
                if not _INT_RE.match(t2):
                    continue
                if len(t2.replace(".", "")) > 3:
                    continue
                c2 = _bbox_center(s2["bbox"])
                dx = abs(c1[0] - c2[0])
                dy = abs(c1[1] - c2[1])
                if dx < best_dist and dy < best_dist:
                    best_dist = max(dx, dy)
                    best_j = j

        if best_j is not None:
            s2 = spans[best_j]
            t2 = s2["text"].strip()
            merged_text = f"R{t1[1:]}{t2}"
            # sanity-check it parses to a plausible radius
            try:
                _v = float(merged_text[1:])
                if not (0 < _v < 1000):
                    continue
            except ValueError:
                continue
            b1 = s1["bbox"]
            b2 = s2["bbox"]
            new_bbox = (
                min(b1[0], b2[0]),
                min(b1[1], b2[1]),
                max(b1[2], b2[2]),
                max(b1[3], b2[3]),
            )
            out.append({**s1, "text": merged_text, "bbox": new_bbox})
            used.add(i)
            used.add(best_j)

    # Append everything not consumed, preserving original order
    for k, s in enumerate(spans):
        if k not in used:
            out.append(s)

    return out


def merge_fragments(features: list[dict]) -> list[dict]:
    """Merge spatially adjacent decimal fragments into whole dimensions.

    Detects patterns like:
        '280' + '.8' -> 280.8  (integer + decimal fraction)

    Only merges when:
        - Both are dimension type
        - Spatially close (< 50pt)
        - First is integer, second starts with '.'
    """
    if len(features) < 2:
        return features

    used = set()
    merged = []

    for i, f1 in enumerate(features):
        if i in used:
            continue

        if f1.get("semantic_type") != "dimension":
            merged.append(f1)
            continue

        raw1 = f1.get("raw_text", "").strip()
        c1 = f1.get("centroid")

        # Try to find a decimal fragment to merge with
        best_j = None
        best_dist = 50.0  # max merge distance

        for j, f2 in enumerate(features):
            if j <= i or j in used:
                continue
            if f2.get("semantic_type") != "dimension":
                continue

            raw2 = f2.get("raw_text", "").strip()
            c2 = f2.get("centroid")

            if not (c1 and c2):
                continue

            dist = math.dist(c1, c2)
            if dist >= best_dist:
                continue

            # Pattern: integer + decimal fraction
            if raw1.replace("-", "").isdigit() and raw2.startswith("."):
                best_j = j
                best_dist = dist

        if best_j is not None:
            f2 = features[best_j]
            raw2 = f2.get("raw_text", "").strip()
            try:
                merged_val = float(raw1 + raw2)
                merged.append({
                    "semantic_type": "dimension",
                    "value": merged_val,
                    "centroid": c1,
                    "raw_text": raw1 + raw2,
                })
                used.add(i)
                used.add(best_j)
                continue
            except ValueError:
                pass

        if i not in used:
            merged.append(f1)

    # Add any remaining unused features
    for j in range(len(features)):
        if j not in used and features[j] not in merged:
            merged.append(features[j])

    return merged


# ---------------------------------------------------------------------------
# Step 4.2 — Segment a PDF into section -> features
# ---------------------------------------------------------------------------


def segment_pdf(pdf_path: str) -> dict[str, list[dict]]:
    """Full pipeline: PDF -> sections -> typed features per section.

    Returns:
        Dict mapping section label to list of typed feature dicts.
    """
    import fitz

    raw_spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(raw_spans)

    # Section detection
    all_labels = extract_section_labels(merged)

    # Build simple centroid features for disambiguation
    centroid_feats = []
    for s in merged:
        if re.search(r"[\dØø±]", s["text"]) and len(s["text"]) < 30:
            cx = (s["bbox"][0] + s["bbox"][2]) / 2
            cy = (s["bbox"][1] + s["bbox"][3]) / 2
            centroid_feats.append({"centroid": (cx, cy)})

    unique_labels = pick_actual_labels(all_labels, centroid_feats)

    doc = fitz.open(pdf_path)
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    doc.close()

    regions = build_section_regions(unique_labels, pw, ph)
    regions = adjust_detail_regions(regions, unique_labels)
    regions = add_main_view_region(regions, pw, ph)

    # Build label centers — include MAIN_VIEW center from its region
    label_centers = get_label_centers(unique_labels)
    for r in regions:
        if r["label"] not in label_centers:
            rx0, ry0, rx1, ry1 = r["bbox"]
            label_centers[r["label"]] = ((rx0 + rx1) / 2, (ry0 + ry1) / 2)

    # Extract typed features
    typed_features = extract_typed_features(pdf_path)

    # Tag critical marks from revision block
    from .notes_revision_extractor import extract_revision_changes
    rev_changes = extract_revision_changes(merged)
    critical_dims = extract_critical_dimensions(rev_changes)
    if critical_dims:
        tag_critical_marks(typed_features, critical_dims)

    # Detect vector symbol marks (critical/major circles on drawing)
    symbol_marks = detect_symbol_marks(pdf_path)
    if symbol_marks:
        tag_symbol_marks(typed_features, symbol_marks)

    # Assign to sections. CRITICAL: features whose centroid falls
    # outside every detected section region must NOT be silently
    # dropped — they're real engineering callouts and the matcher
    # needs to see them. When views are repositioned on the
    # candidate, the recomputed region bboxes land elsewhere and
    # most features end up "unassigned" relative to the new
    # regions. Funnel those into an UNASSIGNED bucket so the
    # global text-identity pre-pass in match_all_sections() can
    # still pair them with their master counterparts.
    section_features, unassigned = assign_features_to_sections(
        typed_features, regions, label_centers
    )
    if unassigned:
        section_features.setdefault("UNASSIGNED", []).extend(unassigned)

    return section_features


# ---------------------------------------------------------------------------
# Step 4.3 — Feature similarity scoring
# ---------------------------------------------------------------------------


def feature_similarity(f1: dict, f2: dict) -> float:
    """Compute similarity between two typed features (0.0 to 1.0).

    Scoring weights for most types:
        - semantic_type match:    required (0 if mismatch)
        - value similarity:       0.50
        - tolerance/detail match: 0.20
        - spatial proximity:      0.20
        - exact text match:       0.10

    For tolerance / tolerance_limit features the value-similarity weight
    is dropped (a tolerance whose value changed is exactly the kind of
    edit we want to detect, so penalising the value gap would push the
    pair below the matching threshold and turn a real MODIFIED into a
    MISSING+NEW). Spatial proximity is weighted heavily instead.
    """
    t1 = f1.get("semantic_type", "")
    t2 = f2.get("semantic_type", "")

    if t1 != t2:
        return 0.0

    is_tol = t1 in ("tolerance", "tolerance_limit")
    score = 0.0

    # --- Value similarity (0.50 max for non-tolerance, 0 for tolerance) ---
    if not is_tol:
        v1 = _get_numeric_value(f1)
        v2 = _get_numeric_value(f2)
        if v1 is not None and v2 is not None:
            if v1 == 0 and v2 == 0:
                score += 0.50
            elif v1 == v2:
                score += 0.50
            else:
                denom = max(abs(v1), abs(v2))
                diff_pct = abs(v1 - v2) / denom if denom else 0
                score += max(0.0, 1.0 - diff_pct * 10) * 0.50

    # --- Tolerance / detail match (0.20 max) ---
    if t1 == "iso_fit":
        if f1.get("fit_code") == f2.get("fit_code"):
            score += 0.20
    elif t1 == "gdt":
        if f1.get("datums") == f2.get("datums"):
            score += 0.10
        if _close(f1.get("tolerance"), f2.get("tolerance")):
            score += 0.10
    elif is_tol:
        if _close(f1.get("lower"), f2.get("lower")):
            score += 0.10
        if _close(f1.get("value"), f2.get("value")):
            score += 0.10
    elif t1 == "hole_pattern":
        if f1.get("count") == f2.get("count"):
            score += 0.20

    # --- Spatial proximity ---
    # Tolerance features get a much heavier proximity weight (0.70)
    # because tolerance values are intended to change between revisions
    # — proximity is the only reliable identity signal.
    c1 = f1.get("centroid")
    c2 = f2.get("centroid")
    if c1 and c2:
        dist = math.dist(c1, c2)
        prox_weight = 0.70 if is_tol else 0.20
        score += max(0.0, 1.0 - dist / 500.0) * prox_weight

    # --- Exact text match (0.10 max) ---
    if f1.get("raw_text", "").strip() == f2.get("raw_text", "").strip():
        score += 0.10

    return score


def _get_numeric_value(f: dict):
    """Extract primary numeric value from a feature."""
    if "value" in f and isinstance(f["value"], (int, float)):
        return float(f["value"])
    if "nominal" in f and isinstance(f["nominal"], (int, float)):
        return float(f["nominal"])
    if "dimension" in f and isinstance(f["dimension"], (int, float)):
        return float(f["dimension"])
    return None


def _close(a, b, tol=0.001):
    """Check if two optional numeric values are close."""
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


# ---------------------------------------------------------------------------
# Step 4.4 — Hungarian matching per section
# ---------------------------------------------------------------------------


def match_section(master_feats: list[dict],
                  user_feats: list[dict],
                  threshold: float = 0.30,
                  ) -> tuple[list[tuple], list[dict], list[dict]]:
    """Match features within a single section using Hungarian algorithm.

    Args:
        master_feats: features from master drawing section.
        user_feats:   features from user drawing section.
        threshold:    minimum similarity to accept a match (0-1).

    Returns:
        (matches, unmatched_master, unmatched_user)
        - matches: list of (master_feat, user_feat, similarity) tuples
        - unmatched_master: master features with no match
        - unmatched_user: user features with no match
    """
    if not master_feats or not user_feats:
        return [], list(master_feats), list(user_feats)

    nm = len(master_feats)
    nu = len(user_feats)

    # Build cost matrix (Hungarian minimizes cost = 1 - similarity)
    cost = np.zeros((nm, nu))
    for i, mf in enumerate(master_feats):
        for j, uf in enumerate(user_feats):
            cost[i, j] = 1.0 - feature_similarity(mf, uf)

    row_ind, col_ind = linear_sum_assignment(cost)

    matches = []
    matched_master = set()
    matched_user = set()

    for r, c in zip(row_ind, col_ind):
        sim = 1.0 - cost[r, c]
        if sim >= threshold:
            matches.append((master_feats[r], user_feats[c], sim))
            matched_master.add(r)
            matched_user.add(c)

    unmatched_master = [master_feats[i] for i in range(nm)
                        if i not in matched_master]
    unmatched_user = [user_feats[j] for j in range(nu)
                      if j not in matched_user]

    return matches, unmatched_master, unmatched_user


# ---------------------------------------------------------------------------
# Step 4.5 — Match all sections
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Step 4.4 — Global text-identity pre-pass
# ---------------------------------------------------------------------------
#
# When the candidate drawing only differs from the master in *layout*
# (views repositioned, sections moved, dimension labels reflowed) the
# spatial Hungarian matcher inside match_section() reports a flood of
# false MISSING+NEW pairs. The features still exist on the candidate
# — they just live in different page coordinates, so the per-section
# proximity score collapses below the matching threshold.
#
# The fix is a global, position-blind first pass: any feature whose
# semantic identity is *exactly* the same on both sides (same type,
# same raw text, same fused tolerance/GD&T metadata) is paired up
# regardless of section, and removed from the spatial pool. Only the
# residue runs through the existing per-section matcher, so true
# engineering edits still get caught with full spatial context.
#
# Multi-occurrence safety: if the same signature appears N times on
# both sides we pair them N-for-N (the user only cares that all N
# identical callouts survived). If counts differ, the signature is
# left alone for the spatial matcher to disambiguate.

def _strict_identity_signature(f: dict) -> tuple:
    """Tier-1 (strict): full semantic identity. Two features with the
    same strict signature are guaranteed to produce ZERO change tags
    in classify_match — they're indistinguishable engineering callouts.
    """
    raw = (f.get("raw_text") or "").strip()
    raw_norm = re.sub(r"\s+", " ", raw).upper()
    return (
        f.get("semantic_type") or "",
        raw_norm,
        f.get("value"),
        f.get("nominal"),
        f.get("dimension"),
        f.get("tolerance"),
        f.get("upper"),
        f.get("lower"),
        f.get("fit_code"),
        tuple(f.get("datums") or ()),
        f.get("attached_gdt_tolerance"),
        tuple(f.get("attached_gdt_datums") or ()),
        f.get("attached_tolerance_pm"),
        f.get("attached_upper"),
        f.get("attached_lower"),
        f.get("count"),
    )


# Backwards-compat shim — older callers / tests may import this name.
_feature_identity_signature = _strict_identity_signature


def _primary_numeric(f: dict):
    """Most stable identity number for a feature, rounded to absorb
    float noise. Returns None if the feature has no numeric anchor.
    """
    for k in ("value", "nominal", "dimension"):
        v = f.get(k)
        if isinstance(v, (int, float)):
            return round(float(v), 3)
    return None


def _loose_identity_signature(f: dict):
    """Tier-2 (loose): identify a feature by (semantic_type, primary value)
    or, for non-numeric features, by normalized raw_text.

    This pairs callouts whose text content drifted between extracts but
    whose engineering value is identical (e.g. master "Ø193" vs candidate
    "193", or master fused-tolerance vs candidate bare dimension).
    Pairs found here are still passed through classify_match, so any
    real attached-field differences still surface as MODIFIED entries.
    """
    st = f.get("semantic_type") or ""
    pv = _primary_numeric(f)
    if pv is not None:
        return ("VAL", st, pv)

    # GD&T / iso_fit / tolerance with no primary numeric — fall back
    # to the cleaned raw text.
    raw = (f.get("raw_text") or "").strip()
    if not raw:
        return None
    raw_norm = re.sub(r"\s+", " ", raw).upper()

    # For GD&T the tolerance value + datums make the identity stable.
    if st == "gdt":
        return ("GDT", raw_norm,
                f.get("tolerance"),
                tuple(f.get("datums") or ()))
    if st == "iso_fit":
        return ("FIT", raw_norm, f.get("fit_code"), f.get("dimension"))
    if st in ("tolerance", "tolerance_limit"):
        return ("TOL", raw_norm, f.get("nominal"), f.get("lower"), f.get("upper"))
    return ("TXT", st, raw_norm)


def _bucket_pairs(
    master_sections: dict[str, list[dict]],
    user_sections: dict[str, list[dict]],
    paired_m: set[int],
    paired_u: set[int],
    sig_fn,
) -> list[tuple[dict, dict, str]]:
    """Generic N-for-N bucketing pre-pass.

    Buckets master + user features by `sig_fn`, then pairs each
    signature N-for-N (where N = min(master_count, user_count)),
    skipping anything already paired by an earlier pass.

    Section attribution: when one side has a real section label and
    the other has UNASSIGNED, the pair is attributed to the real
    section so the UI doesn't end up with a stray UNASSIGNED card.
    """
    from collections import defaultdict

    m_buckets: dict[object, list[tuple[str, dict]]] = defaultdict(list)
    for sec, feats in master_sections.items():
        for f in feats:
            if id(f) in paired_m:
                continue
            sig = sig_fn(f)
            if sig is None:
                continue
            m_buckets[sig].append((sec, f))

    u_buckets: dict[object, list[tuple[str, dict]]] = defaultdict(list)
    for sec, feats in user_sections.items():
        for f in feats:
            if id(f) in paired_u:
                continue
            sig = sig_fn(f)
            if sig is None:
                continue
            u_buckets[sig].append((sec, f))

    pairs: list[tuple[dict, dict, str]] = []
    for sig, m_list in m_buckets.items():
        u_list = u_buckets.get(sig)
        if not u_list:
            continue
        # Reject placeholder signatures whose payload is entirely empty
        if isinstance(sig, tuple) and all(
            v in (None, "", (), 0) for v in sig
        ):
            continue
        n = min(len(m_list), len(u_list))
        for i in range(n):
            m_sec, m_feat = m_list[i]
            u_sec, u_feat = u_list[i]
            # Prefer a real section over the UNASSIGNED safety bucket.
            attributed = m_sec
            if attributed == "UNASSIGNED" and u_sec != "UNASSIGNED":
                attributed = u_sec
            pairs.append((m_feat, u_feat, attributed))
            paired_m.add(id(m_feat))
            paired_u.add(id(u_feat))
    return pairs


def _global_text_identity_pairs(
    master_sections: dict[str, list[dict]],
    user_sections: dict[str, list[dict]],
) -> tuple[
    list[tuple[dict, dict, str]],
    list[tuple[dict, dict, str]],
    set[int],
    set[int],
]:
    """Two-tier global pairing.

    Returns:
        (strict_pairs, loose_pairs, paired_master_ids, paired_user_ids)

    Strict pairs are guaranteed unchanged. Loose pairs may surface
    real attached-field changes via classify_match.
    """
    paired_m: set[int] = set()
    paired_u: set[int] = set()

    # Tier 1: full identity (no false-positive risk).
    strict = _bucket_pairs(
        master_sections, user_sections,
        paired_m, paired_u,
        _strict_identity_signature,
    )

    # Tier 2: numeric/text loose identity on the residue. This is
    # what catches the layout-only case where the candidate's parser
    # produced subtly different raw_text or fused metadata for the
    # same dimension value.
    loose = _bucket_pairs(
        master_sections, user_sections,
        paired_m, paired_u,
        _loose_identity_signature,
    )

    return strict, loose, paired_m, paired_u


def match_all_sections(
    master_sections: dict[str, list[dict]],
    user_sections: dict[str, list[dict]],
) -> dict[str, dict]:
    """Run section-by-section matching between master and user.

    Pipeline:
      1. Global text-identity pre-pass — pair up features whose semantic
         identity is exactly the same on both sides, regardless of which
         section they live in. Layout-only changes (views moved around)
         get fully resolved here.
      2. Per-section Hungarian matching on the remaining (residue)
         features — preserves spatial context for real engineering edits.

    Returns:
        Dict[section_label] -> {
            "matches": [(master_feat, user_feat, similarity), ...],
            "unmatched_master": [...],
            "unmatched_user": [...],
        }
    """
    # ── Step 1: global text-identity pairing (strict + loose tiers) ──
    strict_pairs, loose_pairs, paired_m, paired_u = (
        _global_text_identity_pairs(master_sections, user_sections)
    )

    # Build the section-keyed result skeleton. Each cross-section pair
    # is attributed to the master's original section so the per-section
    # M/U/matched counters stay correct.
    all_sections = set(master_sections.keys()) | set(user_sections.keys())
    results: dict[str, dict] = {
        sec: {"matches": [], "unmatched_master": [], "unmatched_user": []}
        for sec in all_sections
    }
    # Strict pairs: similarity 1.0 — classify_match will see identical
    # fields and emit no MODIFIED entry.
    for m_feat, u_feat, m_sec in strict_pairs:
        results.setdefault(
            m_sec,
            {"matches": [], "unmatched_master": [], "unmatched_user": []},
        )["matches"].append((m_feat, u_feat, 1.0))
    # Loose pairs: similarity 0.95 — same engineering value, so they
    # flow through classify_match. If attached fields happen to differ
    # they surface as MODIFIED, otherwise the pair is silently dropped.
    for m_feat, u_feat, m_sec in loose_pairs:
        results.setdefault(
            m_sec,
            {"matches": [], "unmatched_master": [], "unmatched_user": []},
        )["matches"].append((m_feat, u_feat, 0.95))

    # ── Step 2: per-section spatial matching on residue ──
    for section in sorted(all_sections):
        m_feats = [
            f for f in master_sections.get(section, [])
            if id(f) not in paired_m
        ]
        u_feats = [
            f for f in user_sections.get(section, [])
            if id(f) not in paired_u
        ]
        if not m_feats and not u_feats:
            continue
        matches, um, uu = match_section(m_feats, u_feats)
        bucket = results.setdefault(
            section,
            {"matches": [], "unmatched_master": [], "unmatched_user": []},
        )
        bucket["matches"].extend(matches)
        bucket["unmatched_master"].extend(um)
        bucket["unmatched_user"].extend(uu)

    return results


# ---------------------------------------------------------------------------
# Step 5 — Change classification (CRITICAL / MAJOR / MINOR)
# ---------------------------------------------------------------------------

# Severity levels
CRITICAL = "CRITICAL"
MAJOR = "MAJOR"
MINOR = "MINOR"

# semantic_types that are engineering-critical
_CRITICAL_TYPES = {"gdt", "iso_fit", "tolerance", "tolerance_limit"}


# ---------------------------------------------------------------------------
# Step 5a — Revision-driven critical mark tagging
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Step 5b — Vector symbol detection (critical/major/minor marks)
# ---------------------------------------------------------------------------

# Legend symbol fingerprints: (item_count, has_fill, approx_size)
# Derived from actual PDF analysis of the legend at (2840, 2211)
_SYMBOL_FINGERPRINTS = {
    # 42-line filled polygon + 2x 4-curve circles = double-circle = CRITICAL
    CRITICAL: {"items": 42, "filled": True, "min_size": 9, "max_size": 13},
    # 25-item filled half-shape = half-filled circle = MAJOR
    MAJOR: {"items": 25, "filled": True, "min_size": 4, "max_size": 13},
}


def detect_symbol_marks(pdf_path: str) -> list[dict]:
    """Detect engineering symbol marks (critical/major/minor) from vector paths.

    Looks for specific shape patterns matching the drawing legend.
    Excludes the legend/title block area (y > 2170).

    Returns:
        List of {"class": "CRITICAL"|"MAJOR", "centroid": (x, y)}
    """
    import fitz

    doc = fitz.open(pdf_path)
    page = doc[0]
    ph = page.rect.height
    paths = page.get_drawings()
    doc.close()

    # Title block boundary — symbols below this are legend, not marks
    title_block_y = ph * 0.9

    marks = []
    for p in paths:
        rect = p.get("rect")
        if not rect:
            continue

        w = rect[2] - rect[0]
        h = rect[3] - rect[1]
        sy = (rect[1] + rect[3]) / 2

        # Skip title block / legend area
        if sy > title_block_y:
            continue

        # Skip non-symbol-sized shapes
        if w < 3 or w > 15 or h < 3 or h > 15:
            continue

        items = len(p.get("items", []))
        filled = bool(p.get("fill"))

        # Match against fingerprints (check CRITICAL first — higher priority)
        for sev in (CRITICAL, MAJOR):
            fp = _SYMBOL_FINGERPRINTS[sev]
            if (items == fp["items"]
                    and filled == fp["filled"]
                    and fp["min_size"] <= w <= fp["max_size"]):
                sx = (rect[0] + rect[2]) / 2
                marks.append({"class": sev, "centroid": (sx, sy)})
                break

    return marks


def _cluster_features(features: list[dict],
                      proximity_radius: float = 80.0,
                      column_x_thresh: float = 130.0,
                      column_y_thresh: float = 300.0) -> list[list[dict]]:
    """Group spatially nearby features into clusters.

    Uses two grouping strategies:
        1. Proximity-based: features within radius of any cluster member
        2. Column-based: features in the same vertical column (same X)
           that are part of a dimension chain

    Engineering drawings group related annotations together (dimension +
    tolerance + GD&T). A symbol mark on any member applies to the whole group.
    """
    clusters: list[list[dict]] = []

    for f in features:
        fc = f.get("centroid")
        if not fc:
            clusters.append([f])
            continue

        placed = False
        for cluster in clusters:
            for member in cluster:
                mc = member.get("centroid")
                if not mc:
                    continue
                # Proximity-based grouping
                if math.dist(fc, mc) < proximity_radius:
                    cluster.append(f)
                    placed = True
                    break
                # Column-based grouping: same X band, within vertical range
                if (abs(fc[0] - mc[0]) < column_x_thresh
                        and abs(fc[1] - mc[1]) < column_y_thresh):
                    cluster.append(f)
                    placed = True
                    break
            if placed:
                break

        if not placed:
            clusters.append([f])

    return clusters


def tag_symbol_marks(features: list[dict], marks: list[dict],
                     symbol_radius: float = 70.0,
                     symbol_x_band: float = 220.0,
                     symbol_y_band: float = 400.0,
                     ) -> None:
    """Tag features near symbol marks, propagating to the entire cluster.

    Steps:
        1. Cluster spatially nearby features into groups (proximity + column)
        2. If ANY feature in a cluster is within symbol_radius of a mark,
           ALL features in that cluster get the symbol tag

    This matches engineering practice: a critical mark next to a tolerance
    applies to all related annotations (dimension, tolerance, GD&T, etc.).
    """
    if not marks:
        return

    # Step 0: direct vertical-column propagation. A symbol's column reach is
    # the FULL stack above/below it — engineering drawings stagger dimensions
    # vertically and the cluster heuristic alone misses entries that sit
    # outside the local proximity radius (e.g. '31' 196px right of its mark).
    column_x = symbol_x_band
    column_y = symbol_y_band * 2  # tall column reach
    for m in marks:
        mc = m["centroid"]
        for f in features:
            fc = f.get("centroid")
            if not fc:
                continue
            if abs(fc[0] - mc[0]) < column_x and abs(fc[1] - mc[1]) < column_y:
                cur = f.get("symbol_mark")
                if cur != CRITICAL:
                    f["symbol_mark"] = m["class"]

    # Step 1: cluster features
    clusters = _cluster_features(features)

    # Step 2: for each cluster, check if any member is near a symbol OR
    # already carries a symbol_mark from the column-propagation step above.
    # Use BOTH a tight radius AND an X-band test (engineering drawings stagger
    # annotations vertically, so a symbol can sit far below its dimension).
    for cluster in clusters:
        best_sev = None

        for f in cluster:
            # Honor any pre-tagged member
            existing = f.get("symbol_mark")
            if existing == CRITICAL:
                best_sev = CRITICAL
                break
            if existing and best_sev != CRITICAL:
                best_sev = existing

            fc = f.get("centroid")
            if not fc:
                continue
            for m in marks:
                mc = m["centroid"]
                dist = math.dist(fc, mc)
                in_band = (abs(fc[0] - mc[0]) < symbol_x_band
                           and abs(fc[1] - mc[1]) < symbol_y_band)
                if dist < symbol_radius or in_band:
                    if best_sev != CRITICAL:
                        best_sev = m["class"]

        # Step 3: propagate to all members across the full vertical span
        if best_sev:
            for f in cluster:
                f["symbol_mark"] = best_sev


def extract_critical_dimensions(revision_changes: list[str]) -> set[str]:
    """Parse revision entries to find dimensions tagged as CRITICAL MARK.

    Looks for patterns like:
        'CRITICAL MARK ADDED ON DIMN 100R7'
        'CITICAL MARK ADDED ON DIMN 100R7'  (typo in real drawings)

    Returns set of dimension strings mentioned (e.g. {'100R7'}).
    """
    critical_dims = set()
    for change in revision_changes:
        t = change.upper()
        if "CRIT" not in t and "MARK" not in t:
            continue
        # Extract dimension references after "DIMN" or "DIM "
        m = re.search(r"(?:DIMN?|DIA)\s+(\S+)", t)
        if m:
            critical_dims.add(m.group(1))
    return critical_dims


def tag_critical_marks(features: list[dict],
                       critical_dims: set[str]) -> None:
    """Tag features that match revision-declared critical dimensions.

    Modifies features in-place by adding 'critical_mark': True.
    Uses exact match only — '100R7' matches '100R7', not '10' or 'R7'.
    """
    if not critical_dims:
        return

    for f in features:
        raw = f.get("raw_text", "").strip().upper()
        if raw in critical_dims:
            f["critical_mark"] = True


def classify_match(m: dict, u: dict) -> list[str]:
    """Detect what changed between a matched master/user feature pair.

    Returns list of change tags (empty = identical).
    """
    changes = []
    st = m.get("semantic_type", "")

    # Value change
    v1 = _get_numeric_value(m)
    v2 = _get_numeric_value(u)
    if v1 is not None and v2 is not None and v1 != v2:
        changes.append("VALUE_CHANGE")

    # Fused tolerance change: compare attached_* fields on dimensions
    # so a tolerance shift on an unchanged nominal still surfaces.
    if st in ("dimension", "diameter", "radius"):
        for k in ("attached_tolerance_pm", "attached_upper", "attached_lower"):
            mv = m.get(k)
            uv = u.get(k)
            if mv is None and uv is None:
                continue
            if mv is None or uv is None or not _close(mv, uv):
                changes.append("TOLERANCE_CHANGE")
                break

        # Fused GD&T change: a concentricity/tolerance shift or a datum
        # letter change attached to the same dimension is engineering-
        # critical and must surface even if the dimension's value is
        # unchanged.
        m_gtol = m.get("attached_gdt_tolerance")
        u_gtol = u.get("attached_gdt_tolerance")
        if (m_gtol is not None or u_gtol is not None):
            if (m_gtol is None or u_gtol is None
                    or not _close(m_gtol, u_gtol)):
                changes.append("GDT_TOLERANCE_CHANGE")
        m_gdat = m.get("attached_gdt_datums")
        u_gdat = u.get("attached_gdt_datums")
        if (m_gdat or u_gdat) and m_gdat != u_gdat:
            changes.append("GDT_DATUM_CHANGE")

    # GD&T specific
    if st == "gdt":
        if not _close(m.get("tolerance"), u.get("tolerance")):
            changes.append("GDT_TOLERANCE_CHANGE")
        if m.get("datums") != u.get("datums"):
            changes.append("GDT_DATUM_CHANGE")

    # ISO fit specific. A change to a fitted dimension (e.g. 140H8 → 130H8)
    # is engineering-CRITICAL even when the fit code is unchanged — the
    # fitted feature has a tolerance class attached, so any nominal change
    # implies a different tolerance band on a controlled feature.
    if st == "iso_fit":
        if m.get("fit_code") != u.get("fit_code"):
            changes.append("FIT_CHANGE")
        if m.get("dimension") != u.get("dimension"):
            changes.append("FIT_CHANGE")

    # Tolerance specific
    if st in ("tolerance", "tolerance_limit"):
        if not _close(m.get("lower"), u.get("lower")):
            changes.append("TOLERANCE_CHANGE")
        if not _close(m.get("nominal"), u.get("nominal")):
            changes.append("TOLERANCE_CHANGE")

    # Hole pattern
    if st == "hole_pattern":
        if m.get("count") != u.get("count"):
            changes.append("HOLE_COUNT_CHANGE")

    # Text-only diff (raw_text differs but no semantic change detected)
    if not changes and m.get("raw_text", "").strip() != u.get("raw_text", "").strip():
        changes.append("TEXT_CHANGE")

    return changes


def explain_severity(changes: list[str], feature: dict | None = None) -> tuple[str, str, str]:
    """Map change tags to severity and a user-facing explanation.

    Returns:
        (severity, reason_code, reason)

    Priority: symbol_mark > critical_mark > GD&T/fit/tolerance > value change.
    """
    if feature:
        # Highest priority: vector symbol annotation on drawing
        sym = feature.get("symbol_mark")
        if sym in (CRITICAL, MAJOR, MINOR):
            return (
                sym,
                f"symbol_{sym.lower()}",
                f"{sym.title()} symbol governs this feature group",
            )

        # Second: revision-declared critical mark
        if feature.get("critical_mark"):
            return (
                CRITICAL,
                "revision_critical_mark",
                "Revision block marks this feature as critical",
            )

    critical_tags = {
        "GDT_TOLERANCE_CHANGE", "GDT_DATUM_CHANGE",
        "FIT_CHANGE", "TOLERANCE_CHANGE",
    }
    major_tags = {
        "VALUE_CHANGE", "HOLE_COUNT_CHANGE",
    }

    if any(c in critical_tags for c in changes):
        return (
            CRITICAL,
            "critical_semantic_change",
            "GD&T / fit / tolerance change is engineering-critical",
        )
    if any(c in major_tags for c in changes):
        return (
            MAJOR,
            "no_symbol",
            "No critical symbol in this feature group",
        )
    if "TEXT_CHANGE" in changes:
        return (
            MINOR,
            "text_only",
            "Text changed without a semantic engineering change",
        )
    return (
        MINOR,
        "minor_change",
        "Minor change",
    )


def assign_severity(changes: list[str], feature: dict = None) -> str:
    """Backward-compatible severity helper."""
    return explain_severity(changes, feature)[0]


def explain_unmatched(f: dict) -> tuple[str, str, str]:
    """Severity and explanation for a missing or new feature."""
    # Vector symbol annotation (highest)
    sym = f.get("symbol_mark")
    if sym in (CRITICAL, MAJOR, MINOR):
        return (
            sym,
            f"symbol_{sym.lower()}",
            f"{sym.title()} symbol governs this feature group",
        )
    # Revision-declared critical mark
    if f.get("critical_mark"):
        return (
            CRITICAL,
            "revision_critical_mark",
            "Revision block marks this feature as critical",
        )
    st = f.get("semantic_type", "")
    if st in _CRITICAL_TYPES:
        return (
            CRITICAL,
            "critical_feature_type",
            "Missing or new GD&T / fit / tolerance feature is engineering-critical",
        )
    return (
        MAJOR,
        "no_symbol",
        "No critical symbol in this feature group",
    )


def classify_unmatched(f: dict) -> str:
    """Backward-compatible unmatched severity helper."""
    return explain_unmatched(f)[0]


def classify_section(section_result: dict) -> list[dict]:
    """Classify all changes within one section's matching result.

    Returns list of change dicts with severity.
    """
    classified = []

    # Matched pairs — check for modifications
    for m, u, sim in section_result["matches"]:
        changes = classify_match(m, u)
        if changes:
            severity, reason_code, reason = explain_severity(changes, m)
            classified.append({
                "type": "MODIFIED",
                "severity": severity,
                "reason_code": reason_code,
                "reason": reason,
                "changes": changes,
                "master": m,
                "user": u,
                "similarity": sim,
            })

    # Missing from user (in master only)
    for m in section_result["unmatched_master"]:
        severity, reason_code, reason = explain_unmatched(m)
        classified.append({
            "type": "MISSING",
            "severity": severity,
            "reason_code": reason_code,
            "reason": reason,
            "feature": m,
        })

    # New in user (not in master)
    for u in section_result["unmatched_user"]:
        severity, reason_code, reason = explain_unmatched(u)
        classified.append({
            "type": "NEW",
            "severity": severity,
            "reason_code": reason_code,
            "reason": reason,
            "feature": u,
        })

    # Reattach orphan tolerances: pair an unmatched master tolerance with
    # a nearby unmatched user tolerance and present it as a MODIFIED
    # tolerance on the closest matched dimension. This kills the
    # "MISSING ±0.2 / NEW ±0.15" double-entry that the matcher otherwise
    # produces when the tolerance centroid drifts.
    classified = _reattach_unmatched_tolerances(classified, section_result)

    return classified


def _reattach_unmatched_tolerances(classified: list[dict],
                                   section_result: dict) -> list[dict]:
    TOL_TYPES = ("tolerance", "tolerance_limit")

    missing_tols = [
        c for c in classified
        if c["type"] == "MISSING"
        and c.get("feature", {}).get("semantic_type") in TOL_TYPES
    ]
    new_tols = [
        c for c in classified
        if c["type"] == "NEW"
        and c.get("feature", {}).get("semantic_type") in TOL_TYPES
    ]
    if not missing_tols or not new_tols:
        return classified

    matches = section_result.get("matches", [])
    consumed = set()
    fabricated = []

    def _ctr(c):
        return c["feature"].get("centroid")

    for mc in missing_tols:
        if id(mc) in consumed:
            continue
        m_ctr = _ctr(mc)
        if not m_ctr:
            continue
        best = None
        best_score = 1e9
        for nc in new_tols:
            if id(nc) in consumed:
                continue
            n_ctr = _ctr(nc)
            if not n_ctr:
                continue
            dx = abs(m_ctr[0] - n_ctr[0])
            dy = abs(m_ctr[1] - n_ctr[1])
            if dx >= 80 or dy >= 80:
                continue
            score = dx + dy
            if score < best_score:
                best_score = score
                best = nc
        if best is None:
            continue

        consumed.add(id(mc))
        consumed.add(id(best))

        # Find the nearest matched dimension on the master side.
        # Skip sub-1 mm "dimensions" — they're almost always GD&T
        # tolerance fragments mis-classified as dimensions and would
        # produce confusing fabricated changes like '0.03 -0.098'.
        anchor_m = None
        anchor_u = None
        anchor_dist = 1e9
        for m_feat, u_feat, _sim in matches:
            if m_feat.get("semantic_type") not in ("dimension", "diameter", "radius"):
                continue
            mval = m_feat.get("value")
            if (mval is not None and mval < 1.0
                    and m_feat.get("semantic_type") == "dimension"):
                continue
            ac = m_feat.get("centroid")
            if not ac:
                continue
            d = abs(ac[0] - m_ctr[0]) + abs(ac[1] - m_ctr[1])
            if d < anchor_dist:
                anchor_dist = d
                anchor_m = m_feat
                anchor_u = u_feat

        # If we couldn't find a real dimension to anchor to, drop the
        # reattachment entirely — the orphan tolerance pair will fall
        # through to its standalone MODIFIED handling.
        if anchor_m is None:
            consumed.discard(id(mc))
            consumed.discard(id(best))
            continue

        m_feat_for_entry = anchor_m
        u_feat_for_entry = anchor_u

        fabricated.append({
            "type": "MODIFIED",
            "severity": CRITICAL,
            "reason_code": "tolerance_reattached",
            "reason": "Tolerance change reattached to nearest dimension",
            "changes": ["TOLERANCE_CHANGE"],
            "master": {
                **m_feat_for_entry,
                "raw_text": (m_feat_for_entry.get("raw_text", "")
                             + " " + mc["feature"].get("raw_text", "")).strip(),
            },
            "user": {
                **u_feat_for_entry,
                "raw_text": (u_feat_for_entry.get("raw_text", "")
                             + " " + best["feature"].get("raw_text", "")).strip(),
            },
            "similarity": 1.0,
        })

    if not fabricated:
        return classified

    keep = [c for c in classified if id(c) not in consumed]
    keep.extend(fabricated)
    return keep


def classify_all_sections(results: dict[str, dict]) -> dict[str, list[dict]]:
    """Classify changes across all sections.

    Returns dict mapping section label -> list of classified changes.
    """
    return {
        section: classify_section(result)
        for section, result in results.items()
    }


# ---------------------------------------------------------------------------
# CLI test entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    master_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"
    user_path = sys.argv[2] if len(sys.argv) > 2 else "CAD_drwaings/user_modified.pdf"

    print(f"\n{'='*70}")
    print(f"  Section-Based CAD Comparison")
    print(f"  Master: {master_path}")
    print(f"  User:   {user_path}")
    print(f"{'='*70}")

    # ── Segment both PDFs ──
    print(f"\n  Segmenting master...")
    master_sections = segment_pdf(master_path)
    print(f"  Segmenting user...")
    user_sections = segment_pdf(user_path)

    # ── Show section breakdown ──
    print(f"\n{'='*70}")
    print(f"  Section Feature Counts")
    print(f"{'='*70}\n")
    print(f"  {'Section':<15s}  {'Master':>8s}  {'User':>8s}")
    print(f"  {'-'*15}  {'-'*8}  {'-'*8}")

    all_sections = sorted(
        set(master_sections.keys()) | set(user_sections.keys())
    )
    for sec in all_sections:
        mc = len(master_sections.get(sec, []))
        uc = len(user_sections.get(sec, []))
        print(f"  {sec:<15s}  {mc:>8d}  {uc:>8d}")

    # ── Run matching ──
    print(f"\n{'='*70}")
    print(f"  Section-by-Section Matching Results")
    print(f"{'='*70}\n")

    results = match_all_sections(master_sections, user_sections)

    total_matches = 0
    total_um = 0
    total_uu = 0

    for sec in all_sections:
        r = results[sec]
        nm = len(r["matches"])
        num = len(r["unmatched_master"])
        nuu = len(r["unmatched_user"])
        total_matches += nm
        total_um += num
        total_uu += nuu

        print(f"  {sec}:")
        print(f"    matched:          {nm}")
        print(f"    unmatched_master: {num}")
        print(f"    unmatched_user:   {nuu}")

        # Show match details
        if r["matches"]:
            print(f"    top matches:")
            for mf, uf, sim in sorted(r["matches"], key=lambda x: -x[2])[:5]:
                mt = mf['raw_text']
                ut = uf['raw_text']
                print(f"      [{sim:.2f}] {mt!r:20s} <-> {ut!r}")

        if r["unmatched_master"]:
            print(f"    missing from user:")
            for f in r["unmatched_master"][:3]:
                print(f"      {f['semantic_type']:15s} {f['raw_text']!r}")

        if r["unmatched_user"]:
            print(f"    new in user:")
            for f in r["unmatched_user"][:3]:
                print(f"      {f['semantic_type']:15s} {f['raw_text']!r}")

        print()

    print(f"{'='*70}")
    print(f"  TOTALS: {total_matches} matched, "
          f"{total_um} missing from user, {total_uu} new in user")
    print(f"{'='*70}")

    # ── Step 5: Classification ──
    print(f"\n{'='*70}")
    print(f"  STEP 5 — Change Classification")
    print(f"{'='*70}\n")

    classified = classify_all_sections(results)

    grand = {CRITICAL: 0, MAJOR: 0, MINOR: 0}

    for sec in all_sections:
        changes = classified[sec]
        if not changes:
            print(f"  {sec}: NO CHANGES")
            continue

        counts = {CRITICAL: 0, MAJOR: 0, MINOR: 0}
        for c in changes:
            counts[c["severity"]] += 1
            grand[c["severity"]] += 1

        print(f"  {sec}:")
        for sev in (CRITICAL, MAJOR, MINOR):
            if counts[sev]:
                icon = {"CRITICAL": "[!]", "MAJOR": "[*]", "MINOR": "[-]"}[sev]
                print(f"    {icon} {sev}: {counts[sev]}")

        # Show details
        for c in changes:
            sev = c["severity"]
            if c["type"] == "MODIFIED":
                mt = c["master"]["raw_text"]
                ut = c["user"]["raw_text"]
                tags = ", ".join(c["changes"])
                print(f"        {sev:8s} MODIFIED  {mt!r} -> {ut!r}  ({tags})")
            elif c["type"] == "MISSING":
                ft = c["feature"]["raw_text"]
                st = c["feature"]["semantic_type"]
                print(f"        {sev:8s} MISSING   {st}: {ft!r}")
            elif c["type"] == "NEW":
                ft = c["feature"]["raw_text"]
                st = c["feature"]["semantic_type"]
                print(f"        {sev:8s} NEW       {st}: {ft!r}")
        print()

    print(f"{'='*70}")
    print(f"  SUMMARY")
    print(f"    CRITICAL: {grand[CRITICAL]}")
    print(f"    MAJOR:    {grand[MAJOR]}")
    print(f"    MINOR:    {grand[MINOR]}")
    verdict = "FAIL" if grand[CRITICAL] > 0 else "REVIEW" if grand[MAJOR] > 0 else "PASS"
    print(f"    VERDICT:  {verdict}")
    print(f"{'='*70}\n")
