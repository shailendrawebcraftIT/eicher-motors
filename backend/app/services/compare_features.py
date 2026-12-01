"""
compare_features.py
Deterministic CAD feature comparison engine.
Compares two normalized feature JSON objects and returns structured change report.
"""


def compute_confidence(change: dict) -> float:
    """
    Calculate confidence score for a detected change.

    Signals:
    - Feature type (dimension=0.2, hole=0.3, tolerance=0.3)
    - Tolerance violation (0.3 bonus)
    - Change type (removed/added = 0.4, modified = 0.2)

    Returns:
        Confidence score between 0.0 and 1.0
    """
    score = 0.0

    # Base score by feature type
    feature_type = change.get("feature", "")
    if "dimension" in feature_type or change.get("feature") == "dimension":
        score += 0.2
    elif "hole" in feature_type or change.get("feature") == "hole":
        score += 0.3
    elif "tolerance" in feature_type or change.get("feature") == "tolerance":
        score += 0.3
    elif "thread" in feature_type or change.get("feature") == "thread":
        score += 0.25

    # Change type weight
    change_type = change.get("change_type", "")
    if change_type in ["removed", "added"]:
        score += 0.4  # Strong signal - something definitely changed
    elif change_type == "modified":
        score += 0.2  # Weaker signal - need more context

    # Tolerance violation = very strong signal
    if "outside tolerance" in change.get("description", ""):
        score += 0.3

    # Severity weight
    severity = change.get("severity", "")
    if severity == "critical":
        score += 0.2
    elif severity == "major":
        score += 0.1

    # Cap at 1.0
    return round(min(score, 1.0), 2)


def confidence_label(score: float) -> str:
    """
    Convert confidence score to human-readable label.

    Args:
        score: Confidence score between 0.0 and 1.0

    Returns:
        "high", "medium", or "low"
    """
    if score >= 0.75:
        return "high"
    elif score >= 0.5:
        return "medium"
    else:
        return "low"


def compare_features(v1: dict, v2: dict) -> dict:
    changes = []

    # ─── HELPERS ──────────────────────────────────────────────────────────────

    def add_change(feature, description, change_type, severity, location=None):
        change_obj = {
            "feature": feature,
            "description": description,
            "change_type": change_type,
            "severity": severity,
        }

        # Attach spatial data for zoom-to-change
        if location:
            change_obj["location"] = location

        # Add confidence scoring
        change_obj["confidence"] = compute_confidence(change_obj)
        change_obj["confidence_level"] = confidence_label(change_obj["confidence"])

        changes.append(change_obj)

    def parse_tolerance(tol):
        """Normalize tolerance string for stable comparison."""
        if tol is None:
            return None
        return str(tol).strip().replace(" ", "").lower()

    def safe_float(val):
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    def is_tightened(t1, t2):
        """
        Heuristic: shorter tolerance string usually means tighter tolerance
        e.g. "+-0.05" vs "+-0.15"  →  the smaller numeric value is tighter.
        Falls back to string length if numeric parse fails.
        """
        try:
            n1 = float(t1.replace("+-", "").replace("+", "").split("/")[0])
            n2 = float(t2.replace("+-", "").replace("+", "").split("/")[0])
            return abs(n2) < abs(n1)
        except (AttributeError, ValueError, IndexError):
            return len(t2) < len(t1)

    def is_gdt(feature_name: str) -> bool:
        return feature_name.startswith("gd_")

    def gdt_severity(old: float, new: float) -> str:
        """
        GD&T values are relative tolerances — use ratio, not absolute delta.
        Any degradation ≥2× is major; zero baseline is always critical.
        """
        if old == 0:
            return "critical"
        ratio = new / old
        return "major" if ratio >= 2.0 else "minor"

    def dim_severity(v1_val, v2_val):
        """Minor for small numeric drift (<0.5 mm), major for significant change."""
        try:
            return "minor" if abs(v1_val - v2_val) < 0.5 else "major"
        except TypeError:
            return "major"

    def is_within_tolerance(baseline_val, new_val, tolerance_spec):
        """
        Check if new value is within baseline tolerance range.

        Args:
            baseline_val: Original dimension value
            new_val: New dimension value
            tolerance_spec: Dict with tolerance info from dimension_extractor
                           {"type": "plus_minus", "plus": 0.2, "minus": 0.2}
                           or {"type": "limit", "plus": 0.1, "minus": 0.05}
                           or {"type": "fit", "fit_code": "H8"}

        Returns:
            True if within tolerance, False otherwise
        """
        if not tolerance_spec:
            # No tolerance specified - use default threshold
            return abs(new_val - baseline_val) <= 0.1

        tol_type = tolerance_spec.get("type")

        if tol_type == "plus_minus":
            tol_val = tolerance_spec.get("plus", 0)
            lower = baseline_val - tol_val
            upper = baseline_val + tol_val
            return lower <= new_val <= upper

        elif tol_type == "limit":
            plus_tol = tolerance_spec.get("plus", 0)
            minus_tol = tolerance_spec.get("minus", 0)
            lower = baseline_val - minus_tol
            upper = baseline_val + plus_tol
            return lower <= new_val <= upper

        elif tol_type == "fit":
            # ISO fit tolerance - use conservative 0.1mm threshold for now
            # TODO: lookup actual fit tolerance tables
            return abs(new_val - baseline_val) <= 0.1

        # Unknown tolerance type - use default
        return abs(new_val - baseline_val) <= 0.1

    # ─── 1. HOLES ─────────────────────────────────────────────────────────────

    def match_holes(holes1, holes2):
        """
        Match holes using a two-tier strategy:
        1. Pattern holes (PCD > 0): match by PCD value
        2. Individual holes (PCD = 0): match by diameter + spatial proximity
        Returns (matched_pairs, only_in_1, only_in_2)
        """
        # Split into pattern holes (PCD > 0) and individual holes (PCD = 0)
        pat1 = [h for h in holes1 if safe_float(h.get("pcd", 0)) > 0.1]
        pat2 = [h for h in holes2 if safe_float(h.get("pcd", 0)) > 0.1]
        ind1 = [h for h in holes1 if safe_float(h.get("pcd", 0)) <= 0.1]
        ind2 = [h for h in holes2 if safe_float(h.get("pcd", 0)) <= 0.1]

        pairs = []
        only_in_1 = []

        # ── Tier 1: Match pattern holes by PCD ──
        used_pat2 = set()
        for h1 in pat1:
            pcd1 = safe_float(h1.get("pcd"))
            matched = None
            for i, h2 in enumerate(pat2):
                if i in used_pat2:
                    continue
                pcd2 = safe_float(h2.get("pcd"))
                if pcd1 is not None and pcd2 is not None and abs(pcd1 - pcd2) < 1.0:
                    matched = (i, h2)
                    break
            if matched:
                used_pat2.add(matched[0])
                pairs.append((h1, matched[1]))
            else:
                only_in_1.append(h1)
        only_in_2_pat = [h for i, h in enumerate(pat2) if i not in used_pat2]

        # ── Tier 2: Aggregate bucket comparison for individual holes ──
        # Instead of matching hole-to-hole, compare diameter distributions.
        # This is resilient to detection count variance and cross-view duplicates.

        def _bucket_key(diameter, buckets, tol_pct=0.10, min_tol=2.0):
            """Find existing bucket for this diameter, or return diameter as new key."""
            for key in buckets:
                tol = max(key * tol_pct, min_tol)
                if abs(diameter - key) <= tol:
                    return key
            return diameter

        # Fast-path: if sorted diameter lists match within tolerance, skip entirely
        d1_sorted = sorted(safe_float(h.get("diameter", 0)) or 0 for h in ind1)
        d2_sorted = sorted(safe_float(h.get("diameter", 0)) or 0 for h in ind2)

        if len(d1_sorted) == len(d2_sorted) and len(d1_sorted) > 0:
            all_match = all(
                abs(a - b) <= max(a * 0.10, 2.0)
                for a, b in zip(d1_sorted, d2_sorted)
            )
            if all_match:
                # Diameter distributions identical — pair them all, zero changes
                for h1, h2 in zip(
                    sorted(ind1, key=lambda h: safe_float(h.get("diameter", 0)) or 0),
                    sorted(ind2, key=lambda h: safe_float(h.get("diameter", 0)) or 0),
                ):
                    pairs.append((h1, h2))
                only_in_2_ind = []
                # Skip bucket comparison
                only_in_2 = only_in_2_pat + only_in_2_ind
                return pairs, only_in_1, only_in_2

        # Build diameter buckets for each side
        buckets_1 = {}
        for h in ind1:
            d = safe_float(h.get("diameter"))
            if d is None or d <= 0:
                continue
            key = _bucket_key(d, buckets_1)
            buckets_1.setdefault(key, []).append(h)

        buckets_2 = {}
        for h in ind2:
            d = safe_float(h.get("diameter"))
            if d is None or d <= 0:
                continue
            key = _bucket_key(d, buckets_2)
            buckets_2.setdefault(key, []).append(h)

        # Match buckets across sides (fuzzy key matching)
        matched_b2_keys = set()
        for k1, g1 in buckets_1.items():
            # Find matching bucket in side 2
            matched_key = None
            for k2 in buckets_2:
                if k2 in matched_b2_keys:
                    continue
                tol = max(k1 * 0.10, 2.0)
                if abs(k1 - k2) <= tol:
                    matched_key = k2
                    break

            if matched_key is not None:
                matched_b2_keys.add(matched_key)
                g2 = buckets_2[matched_key]
                # Pair as many as possible
                n = min(len(g1), len(g2))
                for i in range(n):
                    pairs.append((g1[i], g2[i]))
                for i in range(n, len(g1)):
                    only_in_1.append(g1[i])
                # g2 extras handled below
            else:
                only_in_1.extend(g1)

        # Unmatched from side 2
        only_in_2_ind = []
        for k2, g2 in buckets_2.items():
            if k2 in matched_b2_keys:
                g1_key = None
                for k1 in buckets_1:
                    tol = max(k1 * 0.10, 2.0)
                    if abs(k1 - k2) <= tol:
                        g1_key = k1
                        break
                if g1_key is not None:
                    n = min(len(buckets_1[g1_key]), len(g2))
                    only_in_2_ind.extend(g2[n:])
            else:
                only_in_2_ind.extend(g2)

        only_in_2 = only_in_2_pat + only_in_2_ind
        return pairs, only_in_1, only_in_2

    holes1 = v1.get("holes", [])
    holes2 = v2.get("holes", [])

    # Debug: log hole data
    print(f"\n=== HOLE MATCHING DEBUG ===")
    print(f"Baseline holes: {len(holes1)} (patterns: {sum(1 for h in holes1 if safe_float(h.get('pcd',0)) > 0.1)}, individual: {sum(1 for h in holes1 if safe_float(h.get('pcd',0)) <= 0.1)})")
    print(f"Candidate holes: {len(holes2)} (patterns: {sum(1 for h in holes2 if safe_float(h.get('pcd',0)) > 0.1)}, individual: {sum(1 for h in holes2 if safe_float(h.get('pcd',0)) <= 0.1)})")

    def _hole_location(h):
        """Extract spatial location from a hole entry."""
        x = h.get("x_px")
        y = h.get("y_px")
        if x is not None and y is not None and (x != 0 or y != 0):
            return {"x_px": x, "y_px": y}
        center = h.get("center_mm")
        if center:
            return {"center_mm": center, "radius_mm": h.get("radius_mm", 0)}
        return None

    pairs, removed_holes, added_holes = match_holes(holes1, holes2)

    print(f"Matched pairs: {len(pairs)}, Removed: {len(removed_holes)}, Added: {len(added_holes)}")
    for h1, h2 in pairs[:3]:
        loc1 = _hole_location(h1)
        print(f"  PAIR: dia={h1.get('diameter')} x_px={h1.get('x_px')}, y_px={h1.get('y_px')}, center_mm={h1.get('center_mm')} → loc={loc1}")
    print(f"=== END HOLE MATCHING ===\n")

    for h in removed_holes:
        add_change(
            "hole",
            f"Hole pattern on PCD {h.get('pcd')} "
            f"(count={h.get('count')}, dia={h.get('diameter')}) removed",
            "removed",
            "critical",
            location=_hole_location(h),
        )

    for h in added_holes:
        add_change(
            "hole",
            f"New hole pattern on PCD {h.get('pcd')} "
            f"(count={h.get('count')}, dia={h.get('diameter')}) added",
            "added",
            "major",
            location=_hole_location(h),
        )

    for h1, h2 in pairs:
        pcd1 = safe_float(h1.get("pcd"))
        pcd2 = safe_float(h2.get("pcd"))
        label = f"PCD {h1.get('pcd')}"
        loc = _hole_location(h1) or _hole_location(h2)

        # PCD shift (pattern change) — use relative tolerance for large values
        if pcd1 is not None and pcd2 is not None and abs(pcd1 - pcd2) > max(0.5, pcd1 * 0.01):
            add_change(
                "pattern",
                f"PCD changed from {pcd1} to {pcd2}",
                "modified",
                "major",
                location=loc,
            )

        # Count
        c1, c2 = h1.get("count"), h2.get("count")
        if c1 is not None and c2 is not None and c1 != c2:
            severity = "critical" if c2 < c1 else "major"
            add_change(
                "hole",
                f"{label}: hole count changed from {c1} to {c2}",
                "modified",
                severity,
                location=loc,
            )

        # Diameter — handle numeric change and unknown↔known transition
        raw_d1, raw_d2 = h1.get("diameter"), h2.get("diameter")
        d1, d2 = safe_float(raw_d1), safe_float(raw_d2)

        if raw_d1 == "unknown" or raw_d2 == "unknown":
            if raw_d1 != raw_d2:
                add_change(
                    "hole",
                    f"{label}: diameter changed from '{raw_d1}' to '{raw_d2}'",
                    "modified",
                    "major",
                    location=loc,
                )
        elif d1 is not None and d2 is not None:
            # Use relative tolerance: 5% or 8mm — must match the matching tolerance
            # to avoid reporting changes for detection variance
            dia_tol = max(8.0, d1 * 0.05)
            if abs(d1 - d2) > dia_tol:
                add_change(
                    "hole",
                    f"{label}: diameter changed from {d1} to {d2}",
                    "modified",
                    "major",
                    location=loc,
                )

        # Tolerance
        t1 = parse_tolerance(h1.get("tolerance"))
        t2 = parse_tolerance(h2.get("tolerance"))
        if t1 != t2 and not (t1 is None and t2 is None):
            severity = "critical" if is_tightened(t1, t2) else "major"
            add_change(
                "tolerance",
                f"{label} hole tolerance changed from '{t1}' to '{t2}'",
                "modified",
                severity,
                location=loc,
            )

        # Thread
        th1, th2 = h1.get("thread"), h2.get("thread")
        if th1 != th2 and not (th1 is None and th2 is None):
            add_change(
                "thread",
                f"{label}: thread changed from '{th1}' to '{th2}'",
                "modified",
                "critical",
                location=loc,
            )

    # ─── 2. KEY DIMENSIONS (proximity-matched) ──────────────────────────────

    def _dim_location(entry):
        """Extract spatial location from a dimension entry."""
        x = entry.get("x_px")
        y = entry.get("y_px")
        if x is not None and y is not None:
            return {"x_px": x, "y_px": y}
        return None

    def _dim_type(entry):
        """Get the dimension type (diameter, radius, etc.)."""
        return entry.get("type", "")

    def _match_dimensions(dims1_list, dims2_list, proximity_px=200):
        """
        Match dimensions by type + value + spatial proximity.
        Strategy: value match is the strongest signal, position is secondary.
        This prevents false positives from sub-pixel rendering differences.
        Returns: (matched_pairs, only_in_1, only_in_2)
        """
        used2 = set()
        pairs = []
        only_in_1 = []

        for i, d1 in enumerate(dims1_list):
            best_match = None
            best_score = -1  # Higher is better

            x1 = d1.get("x_px", 0)
            y1 = d1.get("y_px", 0)
            t1 = _dim_type(d1)
            v1 = safe_float(d1.get("value"))

            for j, d2 in enumerate(dims2_list):
                if j in used2:
                    continue
                # Must be same type
                if _dim_type(d2) != t1:
                    continue

                x2 = d2.get("x_px", 0)
                y2 = d2.get("y_px", 0)
                v2 = safe_float(d2.get("value"))
                dist = ((x1 - x2) ** 2 + (y1 - y2) ** 2) ** 0.5

                # Skip if too far (allow wider range since value match is strong)
                if dist > proximity_px:
                    continue

                # Score: value match is 100 points, proximity adds up to 50
                score = 0
                if v1 is not None and v2 is not None:
                    if abs(v1 - v2) < 0.01:
                        score += 100  # Exact value match — very strong
                    elif abs(v1 - v2) < 1.0:
                        score += 50   # Close value
                    else:
                        score += 10   # Different value but same type + nearby

                # Closer = higher position score (max 50 at dist=0)
                score += max(0, 50 - dist)

                if score > best_score:
                    best_score = score
                    best_match = j

            if best_match is not None:
                used2.add(best_match)
                pairs.append((d1, dims2_list[best_match]))
            else:
                only_in_1.append(d1)

        only_in_2 = [d2 for j, d2 in enumerate(dims2_list) if j not in used2]

        # Fallback: match remaining unmatched by exact value + same type (position-independent)
        still_unmatched_1 = []
        for d1 in only_in_1:
            v1 = safe_float(d1.get("value"))
            t1 = _dim_type(d1)
            matched = False
            for k, d2 in enumerate(only_in_2):
                v2 = safe_float(d2.get("value"))
                if v2 is not None and v1 is not None and abs(v1 - v2) < 0.01 and _dim_type(d2) == t1:
                    pairs.append((d1, d2))
                    only_in_2.pop(k)
                    matched = True
                    break
            if not matched:
                still_unmatched_1.append(d1)
        only_in_1 = still_unmatched_1

        return pairs, only_in_1, only_in_2

    dims1_list = v1.get("key_dimensions", [])
    dims2_list = v2.get("key_dimensions", [])
    dim_pairs, dims_removed, dims_added = _match_dimensions(dims1_list, dims2_list)

    # Debug: log matching results
    print(f"\n=== DIMENSION MATCHING DEBUG ===")
    print(f"Baseline dims: {len(dims1_list)}, Candidate dims: {len(dims2_list)}")
    print(f"Matched pairs: {len(dim_pairs)}, Removed: {len(dims_removed)}, Added: {len(dims_added)}")
    for d1, d2 in dim_pairs:
        print(f"  PAIR: {d1.get('feature')} (val={d1.get('value')}) <-> {d2.get('feature')} (val={d2.get('value')})")
    for d in dims_removed:
        print(f"  REMOVED: {d.get('feature')} (val={d.get('value')})")
    for d in dims_added:
        print(f"  ADDED: {d.get('feature')} (val={d.get('value')})")
    print(f"=== END DIMENSION MATCHING ===\n")

    # Suppress dimension add/remove noise if match rate is high (>90%)
    total_dims = max(len(dims1_list), len(dims2_list), 1)
    match_rate = len(dim_pairs) / total_dims
    if match_rate > 0.90 and (len(dims_removed) + len(dims_added)) <= 5:
        print(f"  Match rate {match_rate:.0%} with only {len(dims_removed)+len(dims_added)} unmatched — suppressing as noise")
        dims_removed = []
        dims_added = []

    for d in dims_removed:
        add_change(
            "dimension",
            f"Dimension '{d.get('feature')}' (value={d.get('value')}) removed",
            "removed",
            "critical",
            location=_dim_location(d),
        )

    for d in dims_added:
        add_change(
            "dimension",
            f"Dimension '{d.get('feature')}' (value={d.get('value')}) added",
            "added",
            "major",
            location=_dim_location(d),
        )

    for d1_entry, d2_entry in dim_pairs:
        key = d1_entry.get("feature", "unknown")
        loc = _dim_location(d1_entry) or _dim_location(d2_entry)

        # Value change - with tolerance-aware comparison
        v1_val = safe_float(d1_entry.get("value"))
        v2_val = safe_float(d2_entry.get("value"))

        # Use engineering tolerance: 2% or 0.3mm absolute, whichever is larger
        if v1_val is not None and v2_val is not None and abs(v1_val - v2_val) > max(0.3, v1_val * 0.02):
            # Get tolerance spec (dict format from dimension_extractor)
            tol_spec = d1_entry.get("tolerance")

            # Check if change is outside tolerance range
            if isinstance(tol_spec, dict):
                within_tolerance = is_within_tolerance(v1_val, v2_val, tol_spec)

                if not within_tolerance:
                    severity = gdt_severity(v1_val, v2_val) if is_gdt(key) else "major"
                    add_change(
                        "dimension",
                        f"'{key}' value changed from {v1_val} to {v2_val} (outside tolerance)",
                        "modified",
                        severity,
                        location=loc,
                    )
            else:
                # No tolerance spec - use old logic (fixed threshold)
                severity = gdt_severity(v1_val, v2_val) if is_gdt(key) else dim_severity(v1_val, v2_val)
                add_change(
                    "dimension",
                    f"'{key}' value changed from {v1_val} to {v2_val}",
                    "modified",
                    severity,
                    location=loc,
                )

        # Tolerance change
        t1 = d1_entry.get("tolerance")
        t2 = d2_entry.get("tolerance")

        if isinstance(t1, dict) and isinstance(t2, dict):
            if t1 != t2:
                add_change(
                    "tolerance",
                    f"'{key}' tolerance changed from {t1} to {t2}",
                    "modified",
                    "critical",
                    location=loc,
                )
        elif isinstance(t1, str) and isinstance(t2, str):
            t1_parsed = parse_tolerance(t1)
            t2_parsed = parse_tolerance(t2)
            if t1_parsed != t2_parsed and not (t1_parsed is None and t2_parsed is None):
                severity = "critical" if is_tightened(t1_parsed, t2_parsed) else "major"
                add_change(
                    "tolerance",
                    f"'{key}' tolerance changed from '{t1_parsed}' to '{t2_parsed}'",
                    "modified",
                    severity,
                    location=loc,
                )

    # ─── 3. THREADS ───────────────────────────────────────────────────────────

    def index_threads(threads):
        return {t["type"]: t for t in threads if "type" in t}

    th1_map = index_threads(v1.get("threads", []))
    th2_map = index_threads(v2.get("threads", []))

    for t in sorted(set(th1_map) - set(th2_map)):
        add_change("thread", f"Thread '{t}' removed", "removed", "critical")

    for t in sorted(set(th2_map) - set(th1_map)):
        add_change("thread", f"Thread '{t}' added", "added", "major")

    for t in sorted(set(th1_map) & set(th2_map)):
        c1 = th1_map[t].get("count")
        c2 = th2_map[t].get("count")
        if c1 is not None and c2 is not None and c1 != c2:
            severity = "critical" if c2 < c1 else "major"
            add_change(
                "thread",
                f"Thread '{t}' count changed from {c1} to {c2}",
                "modified",
                severity,
            )

    # ─── 4. ANOMALY DETECTION ────────────────────────────────────────────────
    # If too many "removed" + "added" → likely parsing/matching noise
    # Real engineering changes are typically 1-10, not 20+

    # Dimensions anomaly
    dim_removed = sum(1 for c in changes if c["feature"] == "dimension" and c["change_type"] == "removed")
    dim_added = sum(1 for c in changes if c["feature"] == "dimension" and c["change_type"] == "added")
    if dim_removed + dim_added > 10:
        print(f"⚠️  ANOMALY: {dim_removed} removed + {dim_added} added dimensions — suppressing")
        changes = [c for c in changes if not (
            c["feature"] == "dimension" and c["change_type"] in ("removed", "added")
        )]

    # Holes anomaly
    hole_removed = sum(1 for c in changes if c["feature"] == "hole" and c["change_type"] == "removed")
    hole_added = sum(1 for c in changes if c["feature"] == "hole" and c["change_type"] == "added")
    if hole_removed + hole_added > 8:
        print(f"⚠️  ANOMALY: {hole_removed} removed + {hole_added} added holes — suppressing")
        changes = [c for c in changes if not (
            c["feature"] == "hole" and c["change_type"] in ("removed", "added")
        )]

    # ─── 5. SUMMARY ───────────────────────────────────────────────────────────

    severity_counts = {"critical": 0, "major": 0, "minor": 0}
    for c in changes:
        severity_counts[c["severity"]] += 1

    return {
        "summary": {
            "total_changes": len(changes),
            "critical": severity_counts["critical"],
            "major": severity_counts["major"],
            "minor": severity_counts["minor"],
        },
        "changes": changes,
    }


# ─── QUICK SMOKE TEST ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    import json

    v1 = {
        "holes": [
            {"diameter": 22.5, "count": 10, "pcd": 335.0, "tolerance": "+0.2/0", "thread": None},
            {"diameter": "unknown", "count": 8,  "pcd": 130.0, "tolerance": None, "thread": "M8x1.25"},
        ],
        "threads": [{"type": "M8x1.25", "count": 8}],
        "key_dimensions": [
            {"feature": "outer_diameter",  "value": 380.0, "type": "diameter", "tolerance": "0/-0.5"},
            {"feature": "bearing_seat",    "value": 155.0, "type": "diameter", "tolerance": "+0.14/+0.10"},
            {"feature": "flange_width",    "value": 66.4,  "type": "linear",   "tolerance": "+-0.05"},
        ],
    }

    v2 = {
        "holes": [
            {"diameter": 22.5, "count": 8,   "pcd": 335.0, "tolerance": "+0.1/0", "thread": None},  # count ↓, tol tighter
            {"diameter": 10.0, "count": 8,   "pcd": 130.0, "tolerance": None,     "thread": "M8x1.25"},  # dia known now
        ],
        "threads": [{"type": "M8x1.25", "count": 8}],
        "key_dimensions": [
            {"feature": "outer_diameter",  "value": 380.0, "type": "diameter", "tolerance": "0/-0.3"},  # tol tighter
            {"feature": "bearing_seat",    "value": 158.0, "type": "diameter", "tolerance": "+0.14/+0.10"},  # value change
            {"feature": "flange_width",    "value": 66.6,  "type": "linear",   "tolerance": "+-0.05"},  # minor drift
        ],
    }

    result = compare_features(v1, v2)
    print(json.dumps(result, indent=2))
