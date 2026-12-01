"""
Feature Identity Engine — Global feature identity, optimal 1-to-1 matching,
and cross-view consistency enforcement.

Solves:
  - Ambiguous matches (one master feature matching multiple user features)
  - Duplicate identity across views
  - Cross-view inconsistencies (same feature, different tolerance in two views)

Architecture:
  1. Dual-Layer Identity:
       id_geometry → matching candidates (same hole, tolerance may differ)
       id_full     → exact specification identity (same hole + same tolerance)
  2. Penalty-Aware Hungarian Matching:
       cost = (1 - similarity) + change_penalty
       Biases optimal assignment toward semantically correct pairings.
  3. CrossViewValidator: enforces consistency rules across views
"""

import hashlib

from app.services.feature_extractor import (
    canonicalize,
    canonicalize_features,
    similarity_score,
    explain_decision,
    EXACT_THRESHOLD,
    CLOSE_THRESHOLD,
)


# ═══════════════════════════════════════════════════════════════════════
# 1. DUAL-LAYER GLOBAL FEATURE IDENTITY
# ═══════════════════════════════════════════════════════════════════════
#   id_geometry  → geometry signature (type + primary value)
#                  Same hole Ø10 with H7 or H8 → same id_geometry
#                  Used for: matching candidates, cross-view linking
#
#   id_full      → full specification identity (geometry + tolerance + all params)
#                  Ø10 H7 ≠ Ø10 H8 (different id_full)
#                  Used for: exact identity, change detection
#
#   id_tolerant  → wide bucket for candidate generation
#                  All holes near Ø10 → same bucket
# ═══════════════════════════════════════════════════════════════════════

def _hash(sig: str, length: int = 12) -> str:
    return hashlib.sha256(sig.encode()).hexdigest()[:length]


def feature_id(feature: dict) -> str:
    """Alias for id_geometry (backward compatible)."""
    return id_geometry(feature)


def id_geometry(feature: dict) -> str:
    """
    Geometry-layer identity: type + primary geometric value.
    Tolerance excluded — same physical feature with different specs
    will share this ID. Used for matching and cross-view linking.
    """
    c = canonicalize(feature)
    ftype = c["type"]

    if ftype == "hole":
        sig = f"hole:{c['diameter']}"
    elif ftype == "dimension":
        sig = f"dim:{c['value']}"
    elif ftype == "radius":
        sig = f"rad:{c['value']}"
    elif ftype == "chamfer":
        sig = f"cham:{c['angle']}"
    elif ftype == "angle":
        sig = f"ang:{c['value']}"
    elif ftype == "gdt":
        datums = ",".join(c.get("datums", []))
        sig = f"gdt:{c.get('subtype', 'unk')}:{datums}"
    else:
        sig = f"unknown:{c.get('raw', '')}"

    return _hash(sig, 12)


def id_full(feature: dict) -> str:
    """
    Full specification identity: geometry + tolerance + all parameters.
    Two features with the same id_full are specification-identical.
    Different id_full but same id_geometry → specification changed.
    """
    c = canonicalize(feature)
    ftype = c["type"]

    if ftype == "hole":
        sig = f"hole:{c['diameter']}:{c.get('tolerance', '')}"
    elif ftype == "dimension":
        sig = f"dim:{c['value']}:{c.get('tolerance', '')}"
    elif ftype == "radius":
        sig = f"rad:{c['value']}:{c.get('tolerance', '')}"
    elif ftype == "chamfer":
        sig = f"cham:{c['length']}:{c['angle']}"
    elif ftype == "angle":
        sig = f"ang:{c['value']}"
    elif ftype == "gdt":
        datums = ",".join(c.get("datums", []))
        mod = c.get("modifier", "")
        sig = f"gdt:{c.get('subtype', 'unk')}:{c['tolerance']}:{datums}:{mod}"
    else:
        sig = f"unknown:{c.get('raw', '')}"

    return _hash(sig, 16)


def feature_id_tolerant(feature: dict) -> str:
    """
    Wide bucket identity for candidate generation.
    Groups features that MIGHT be the same entity.
    E.g., all holes within ±5mm → same bucket.
    """
    c = canonicalize(feature)
    ftype = c["type"]

    if ftype == "hole":
        bucket = round(c["diameter"], -1)  # 10mm buckets
        sig = f"hole:~{bucket}"
    elif ftype == "dimension":
        bucket = round(c["value"], -1)
        sig = f"dim:~{bucket}"
    elif ftype == "radius":
        bucket = round(c["value"], 0)
        sig = f"rad:~{bucket}"
    elif ftype == "chamfer":
        sig = f"cham:~{round(c['angle'])}"
    elif ftype == "angle":
        sig = f"ang:~{round(c['value'])}"
    elif ftype == "gdt":
        datums = ",".join(c.get("datums", []))
        sig = f"gdt:{datums}"
    else:
        sig = f"unknown"

    return _hash(sig, 8)


def assign_ids(features: list[dict]) -> list[dict]:
    """
    Assign all three identity layers to a list of features.
    Returns new list — originals not mutated.
    """
    result = []
    for f in features:
        enriched = dict(f)
        enriched["fid"] = id_geometry(f)
        enriched["fid_full"] = id_full(f)
        enriched["fid_tolerant"] = feature_id_tolerant(f)
        result.append(enriched)
    return result


# ═══════════════════════════════════════════════════════════════════════
# 2. HUNGARIAN OPTIMAL MATCHING
# ═══════════════════════════════════════════════════════════════════════
# Finds the globally optimal 1-to-1 assignment that maximizes total
# similarity score. Prevents greedy matching errors where an early
# suboptimal pairing blocks a better match downstream.
#
# Uses the Hungarian algorithm (O(n^3)), implemented without numpy
# for portability within the Docker container.
# ═══════════════════════════════════════════════════════════════════════

# ── Penalty weights for change types ──────────────────────────────────
# Applied on top of (1-similarity) cost to bias matching toward
# semantically correct pairings, not just numerically close ones.
_CHANGE_PENALTIES = {
    "geometry":  0.30,   # different physical entity (prefer same hole over same tolerance)
    "tolerance": 0.15,   # tolerance change = meaningful engineering change
    "datum":     0.40,   # datum change = assembly reference shift (very costly)
    "modifier":  0.35,   # MMC/LMC change = functional impact
    "type":      0.80,   # type mismatch = almost certainly wrong pairing
    "subtype":   0.25,   # GD&T subtype change (position→flatness)
}


def _compute_penalty(f1: dict, f2: dict) -> float:
    """
    Compute a penalty for pairing two features based on what changed.
    Returns 0.0 (no penalty) to ~0.8 (severe mismatch penalty).

    Uses dual-layer identity: if geometry IDs differ, applies a geometry
    penalty to prefer pairing features that represent the same physical
    entity (same hole with changed tolerance > different hole same tolerance).
    """
    if f1["type"] != f2["type"]:
        return _CHANGE_PENALTIES["type"]

    penalty = 0.0

    # Geometry identity mismatch: different physical entity
    # This is the key insight — prefer pairing by geometry, not by tolerance
    if id_geometry(f1) != id_geometry(f2):
        penalty += _CHANGE_PENALTIES.get("geometry", 0.30)

    c1 = canonicalize(f1)
    c2 = canonicalize(f2)

    if c1.get("tolerance") != c2.get("tolerance"):
        if c1.get("tolerance") is not None or c2.get("tolerance") is not None:
            penalty += _CHANGE_PENALTIES["tolerance"]

    if c1["type"] == "gdt":
        if sorted(c1.get("datums", [])) != sorted(c2.get("datums", [])):
            penalty += _CHANGE_PENALTIES["datum"]
        if c1.get("modifier") != c2.get("modifier"):
            if c1.get("modifier") is not None or c2.get("modifier") is not None:
                penalty += _CHANGE_PENALTIES["modifier"]
        if c1.get("subtype") != c2.get("subtype"):
            penalty += _CHANGE_PENALTIES["subtype"]

    return min(penalty, 0.8)  # cap to avoid exceeding cost=1.0


# ═══════════════════════════════════════════════════════════════════════
# HARD CONSTRAINTS — Impossible matches get INF cost (pre-Hungarian)
# ═══════════════════════════════════════════════════════════════════════
# These are NOT soft penalties — they completely block pairings that
# are structurally impossible. Reduces search space + prevents
# pathological matches.
# ═══════════════════════════════════════════════════════════════════════

_COMPATIBLE_TYPES = {
    # Each type can only match itself
    "hole":      {"hole"},
    "dimension": {"dimension"},
    "radius":    {"radius"},
    "chamfer":   {"chamfer"},
    "angle":     {"angle"},
    "gdt":       {"gdt"},
}

# GD&T subtypes that cannot be cross-matched
_INCOMPATIBLE_GDT_PAIRS = {
    frozenset({"position", "flatness"}),
    frozenset({"position", "circularity"}),
    frozenset({"flatness", "cylindricity"}),
    frozenset({"runout", "flatness"}),
    frozenset({"concentricity", "flatness"}),
    frozenset({"angularity", "parallelism"}),
}


def violates_constraints(f1: dict, f2: dict) -> bool:
    """
    Check if pairing f1 and f2 violates hard constraints.
    Returns True if the pairing is impossible.
    """
    t1 = f1["type"]
    t2 = f2["type"]

    # Rule 1: Type compatibility
    compatible = _COMPATIBLE_TYPES.get(t1, {t1})
    if t2 not in compatible:
        return True

    # Rule 2: GD&T subtype incompatibility
    if t1 == "gdt" and t2 == "gdt":
        s1 = (canonicalize(f1).get("subtype") or "").lower()
        s2 = (canonicalize(f2).get("subtype") or "").lower()
        if s1 and s2 and s1 != s2:
            pair = frozenset({s1, s2})
            if pair in _INCOMPATIBLE_GDT_PAIRS:
                return True

    # Rule 3: Extreme geometry mismatch (>5x difference = impossible)
    c1 = canonicalize(f1)
    c2 = canonicalize(f2)
    if t1 == "hole":
        d1, d2 = c1["diameter"], c2["diameter"]
        if max(d1, d2) > 5 * min(d1, d2):
            return True
    elif t1 == "dimension":
        v1, v2 = c1["value"], c2["value"]
        if max(v1, v2) > 5 * min(v1, v2):
            return True

    return False


def optimal_match(
    master: list[dict],
    user: list[dict],
    min_score: float = 0.0,
    use_penalties: bool = True,
) -> dict:
    """
    Find the optimal 1-to-1 feature assignment using the Hungarian algorithm
    with penalty-aware cost matrix.

    Cost = (1 - similarity) + penalty(change_type)

    This biases matching toward semantically correct pairings —
    not just numerically similar ones.

    Args:
        master:        Features from master drawing.
        user:          Features from user drawing.
        min_score:     Minimum similarity score to consider a pairing valid.
        use_penalties: If True, apply change-type penalties to cost matrix.

    Returns:
        {
            "pairs":       [(m_idx, u_idx, score, penalty), ...],
            "unmatched_m": [m_idx, ...],
            "unmatched_u": [u_idx, ...],
            "total_score": float,
        }
    """
    n_m = len(master)
    n_u = len(user)

    if n_m == 0 or n_u == 0:
        return {
            "pairs": [],
            "unmatched_m": list(range(n_m)),
            "unmatched_u": list(range(n_u)),
            "total_score": 0.0,
        }

    # Canonicalize for scoring
    c_master = canonicalize_features(master)
    c_user = canonicalize_features(user)

    # Build cost matrix: cost = (1 - similarity) + penalty
    # Hard constraints set cost = INF to block impossible pairings.
    n = max(n_m, n_u)  # pad to square
    INF_COST = 1e9     # hard constraint violation
    HIGH_COST = 2.0    # unpairable (padded cells)
    cost = [[HIGH_COST] * n for _ in range(n)]
    score_cache = {}
    penalty_cache = {}
    all_scores = []
    blocked = set()    # (i, j) pairs blocked by hard constraints

    for i in range(n_m):
        for j in range(n_u):
            # Hard constraints check — before scoring
            if violates_constraints(master[i], user[j]):
                cost[i][j] = INF_COST
                score_cache[(i, j)] = 0.0
                penalty_cache[(i, j)] = 0.0
                blocked.add((i, j))
                continue

            s = similarity_score(c_master[i], c_user[j])
            score_cache[(i, j)] = s
            if s > 0:
                all_scores.append(s)

            p = _compute_penalty(master[i], user[j]) if use_penalties else 0.0
            penalty_cache[(i, j)] = p

            cost[i][j] = (1.0 - s) + p

    # Run Hungarian algorithm
    assignment = _hungarian(cost)

    # Extract valid pairs
    pairs = []
    matched_m = set()
    matched_u = set()

    for i, j in assignment:
        if i >= n_m or j >= n_u:
            continue
        score = score_cache.get((i, j), 0.0)
        penalty = penalty_cache.get((i, j), 0.0)
        if score >= min_score:
            pairs.append((i, j, round(score, 4), round(penalty, 4)))
            matched_m.add(i)
            matched_u.add(j)

    unmatched_m = [i for i in range(n_m) if i not in matched_m]
    unmatched_u = [j for j in range(n_u) if j not in matched_u]
    total_score = sum(s for _, _, s, _ in pairs)

    return {
        "pairs": pairs,
        "unmatched_m": unmatched_m,
        "unmatched_u": unmatched_u,
        "total_score": round(total_score, 4),
        "all_scores": all_scores,
    }


def _hungarian(cost_matrix: list[list[float]]) -> list[tuple[int, int]]:
    """
    Hungarian algorithm for minimum-cost assignment on a square matrix.
    Returns list of (row, col) assignments.

    Implementation: Kuhn-Munkres with O(n^3) complexity.
    """
    n = len(cost_matrix)
    INF = float("inf")

    # u[i], v[j] = potentials
    u = [0.0] * (n + 1)
    v = [0.0] * (n + 1)
    # p[j] = row assigned to column j (1-indexed)
    p = [0] * (n + 1)
    # way[j] = previous column in alternating path
    way = [0] * (n + 1)

    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [INF] * (n + 1)
        used = [False] * (n + 1)

        while True:
            used[j0] = True
            i0 = p[j0]
            delta = INF
            j1 = -1

            for j in range(1, n + 1):
                if used[j]:
                    continue
                cur = cost_matrix[i0 - 1][j - 1] - u[i0] - v[j]
                if cur < minv[j]:
                    minv[j] = cur
                    way[j] = j0
                if minv[j] < delta:
                    delta = minv[j]
                    j1 = j

            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta

            j0 = j1
            if p[j0] == 0:
                break

        while j0:
            p[j0] = p[way[j0]]
            j0 = way[j0]

    result = []
    for j in range(1, n + 1):
        if p[j] != 0:
            result.append((p[j] - 1, j - 1))  # convert to 0-indexed

    return result


def optimal_compare(
    master: list[dict],
    user: list[dict],
    exact_threshold: float = EXACT_THRESHOLD,
    close_threshold: float = CLOSE_THRESHOLD,
    use_penalties: bool = True,
) -> dict:
    """
    Full comparison using penalty-aware Hungarian optimal matching.

    Returns same structure as feature_extractor.compare_features() but
    guarantees globally optimal 1-to-1 assignment with penalty-biased
    cost matrix and calibrated confidence.
    """
    assignment = optimal_match(
        master, user,
        min_score=close_threshold * 0.5,
        use_penalties=use_penalties,
    )

    all_scores = assignment.get("all_scores", [])

    matched = []
    changed = []
    explanations = []

    for m_idx, u_idx, score, penalty in assignment["pairs"]:
        m, u = master[m_idx], user[u_idx]

        if score >= exact_threshold:
            matched.append((m, u))
            explanations.append(explain_decision(
                m, u, score, "exact_match", all_scores=all_scores,
            ))
        elif score >= close_threshold:
            changed.append((m, u))
            explanations.append(explain_decision(
                m, u, score, "changed", all_scores=all_scores,
            ))
        else:
            assignment["unmatched_m"].append(m_idx)
            assignment["unmatched_u"].append(u_idx)

    master_only = [master[i] for i in sorted(set(assignment["unmatched_m"]))]
    user_only = [user[i] for i in sorted(set(assignment["unmatched_u"]))]

    for m in master_only:
        explanations.append(explain_decision(
            m, None, 0.0, "unmatched", all_scores=all_scores,
        ))
    for u in user_only:
        explanations.append(explain_decision(
            u, None, 0.0, "extra", all_scores=all_scores,
        ))

    return {
        "matched": matched,
        "changed": changed,
        "master_only": master_only,
        "user_only": user_only,
        "total_score": assignment["total_score"],
        "explanations": explanations,
    }


# ═══════════════════════════════════════════════════════════════════════
# MATCHING STABILITY + POST-MATCH VALIDATION
# ═══════════════════════════════════════════════════════════════════════
# Stability: measures how confident each assignment is by comparing
#            best match cost vs second-best alternative.
# Post-match: verifies no duplicate geometry IDs, no broken invariants.
# ═══════════════════════════════════════════════════════════════════════

def compute_stability(
    master: list[dict],
    user: list[dict],
    pairs: list[tuple],
) -> list[dict]:
    """
    Compute matching stability for each assigned pair.

    Stability = 1 - (best_cost / second_best_cost)
    High stability (>0.3) = confident match.
    Low stability (<0.1) = ambiguous, needs review.

    Args:
        master: Master features.
        user:   User features.
        pairs:  Assignment pairs from optimal_match [(m_idx, u_idx, score, penalty), ...].

    Returns:
        List of stability records, one per pair:
        [
            {
                "master_idx": int,
                "user_idx": int,
                "score": float,
                "stability": float,       # 0.0 (ambiguous) to 1.0 (certain)
                "second_best_score": float,
                "label": "stable" | "moderate" | "ambiguous",
            },
            ...
        ]
    """
    c_master = canonicalize_features(master)
    c_user = canonicalize_features(user)

    results = []

    for m_idx, u_idx, score, penalty in pairs:
        # Find second-best score for this master feature
        second_best = 0.0
        for j in range(len(user)):
            if j == u_idx:
                continue
            if violates_constraints(master[m_idx], user[j]):
                continue
            alt_score = similarity_score(c_master[m_idx], c_user[j])
            if alt_score > second_best:
                second_best = alt_score

        # Stability: how much better is the chosen match vs the alternative
        if second_best <= 0.001:
            stability = 1.0  # no viable alternative → perfectly stable
        elif score <= 0.001:
            stability = 0.0
        else:
            # Ratio of gap to best score
            stability = min(1.0, (score - second_best) / score)

        if stability > 0.3:
            label = "stable"
        elif stability > 0.1:
            label = "moderate"
        else:
            label = "ambiguous"

        results.append({
            "master_idx": m_idx,
            "user_idx": u_idx,
            "score": round(score, 4),
            "stability": round(stability, 4),
            "second_best_score": round(second_best, 4),
            "label": label,
        })

    return results


def validate_matching(result: dict) -> list[dict]:
    """
    Post-match validation — check for logical inconsistencies.

    Rules:
        1. No duplicate geometry ID in matched pairs (one entity, one match)
        2. Changed features must actually differ in at least one field
        3. Matched features must actually be identical

    Returns list of validation errors.
    """
    errors = []
    seen_m_geo = {}  # id_geometry → m_idx
    seen_u_geo = {}  # id_geometry → u_idx

    # Check matched pairs
    for m, u in result.get("matched", []):
        mg = id_geometry(m)
        ug = id_geometry(u)

        # Duplicate geometry check
        if mg in seen_m_geo:
            errors.append({
                "type": "duplicate_master_geometry",
                "severity": "warning",
                "detail": f"Master geometry {mg} matched more than once: "
                          f"'{m.get('raw')}' and previous match",
                "fid": mg,
            })
        seen_m_geo[mg] = m

        if ug in seen_u_geo:
            errors.append({
                "type": "duplicate_user_geometry",
                "severity": "warning",
                "detail": f"User geometry {ug} matched more than once: "
                          f"'{u.get('raw')}' and previous match",
                "fid": ug,
            })
        seen_u_geo[ug] = u

        # Matched should have same id_full (truly identical)
        if id_full(m) != id_full(u):
            errors.append({
                "type": "false_exact_match",
                "severity": "info",
                "detail": f"Matched pair '{m.get('raw')}' <-> '{u.get('raw')}' "
                          f"has different full spec IDs — may be a scoring artifact",
                "fid": mg,
            })

    for m, u in result.get("changed", []):
        mg = id_geometry(m)
        ug = id_geometry(u)

        if mg in seen_m_geo:
            errors.append({
                "type": "duplicate_master_geometry",
                "severity": "warning",
                "detail": f"Master geometry {mg} appears in both matched and changed",
                "fid": mg,
            })
        seen_m_geo[mg] = m

        if ug in seen_u_geo:
            errors.append({
                "type": "duplicate_user_geometry",
                "severity": "warning",
                "detail": f"User geometry {ug} appears in both matched and changed",
                "fid": ug,
            })
        seen_u_geo[ug] = u

        # Changed should actually differ
        if id_full(m) == id_full(u):
            errors.append({
                "type": "false_change",
                "severity": "warning",
                "detail": f"Changed pair '{m.get('raw')}' <-> '{u.get('raw')}' "
                          f"has identical full spec IDs — should be matched, not changed",
                "fid": mg,
            })

    return errors


def system_confidence(result: dict, stability: list[dict]) -> dict:
    """
    Compute system-level confidence for an entire comparison.

    Aggregates feature-level scores and stability into a drawing-level verdict.

    Returns:
        {
            "confidence": float (0.0-1.0),
            "label": "high" | "medium" | "low",
            "verdict": "PASS" | "REVIEW" | "FAIL",
            "breakdown": {
                "avg_match_score": float,
                "avg_stability": float,
                "pct_stable": float,
                "pct_ambiguous": float,
                "n_missing": int,
                "n_extra": int,
            }
        }
    """
    matched = result.get("matched", [])
    changed = result.get("changed", [])
    master_only = result.get("master_only", [])
    user_only = result.get("user_only", [])
    total_features = len(matched) + len(changed) + len(master_only) + len(user_only)

    if total_features == 0:
        return {
            "confidence": 1.0,
            "label": "high",
            "verdict": "PASS",
            "breakdown": {},
        }

    # Score-based confidence
    avg_score = (
        result.get("total_score", 0.0) /
        max(len(matched) + len(changed), 1)
    )

    # Stability-based confidence
    stab_values = [s["stability"] for s in stability]
    avg_stability = sum(stab_values) / len(stab_values) if stab_values else 1.0
    pct_stable = sum(1 for s in stability if s["label"] == "stable") / max(len(stability), 1)
    pct_ambiguous = sum(1 for s in stability if s["label"] == "ambiguous") / max(len(stability), 1)

    # Missing/extra penalty
    n_unresolved = len(master_only) + len(user_only)
    unresolved_ratio = n_unresolved / max(total_features, 1)

    # Weighted confidence
    confidence = (
        avg_score * 0.3
        + avg_stability * 0.3
        + pct_stable * 0.2
        + (1.0 - unresolved_ratio) * 0.2
    )
    confidence = max(0.0, min(1.0, confidence))

    # Label and verdict
    if confidence >= 0.75 and len(changed) == 0 and n_unresolved == 0:
        label, verdict = "high", "PASS"
    elif confidence >= 0.5 and pct_ambiguous < 0.3:
        label = "medium"
        verdict = "FAIL" if len(master_only) > 0 or any(
            s["label"] == "ambiguous" for s in stability
            if s["score"] < CLOSE_THRESHOLD + 0.1
        ) else "REVIEW"
    else:
        label, verdict = "low", "FAIL"

    # Override: any changes or missing = cannot be PASS
    if len(changed) > 0 or n_unresolved > 0:
        if verdict == "PASS":
            verdict = "REVIEW"

    return {
        "confidence": round(confidence, 4),
        "label": label,
        "verdict": verdict,
        "breakdown": {
            "avg_match_score": round(avg_score, 4),
            "avg_stability": round(avg_stability, 4),
            "pct_stable": round(pct_stable, 4),
            "pct_ambiguous": round(pct_ambiguous, 4),
            "n_missing": len(master_only),
            "n_extra": len(user_only),
            "n_changed": len(changed),
            "n_matched": len(matched),
        },
    }


# ═══════════════════════════════════════════════════════════════════════
# PENALTY AUTO-TUNING via FeedbackStore
# ═══════════════════════════════════════════════════════════════════════

def tune_penalties(feedback_path: str = "/app/data/feedback.json") -> dict:
    """
    Analyze feedback data and suggest adjusted penalty weights.

    Logic:
    - If false positives are high for a change type → increase its penalty
    - If false negatives are high → decrease penalty
    - Returns suggested adjustments relative to current _CHANGE_PENALTIES

    Returns:
        {
            "current": {type: penalty, ...},
            "suggested": {type: penalty, ...},
            "adjustments": {type: delta, ...},
            "confidence": "low" | "medium" | "high",
        }
    """
    from app.services.feature_extractor import FeedbackStore

    store = FeedbackStore(feedback_path)
    stats = store.get_stats()

    suggested = dict(_CHANGE_PENALTIES)
    adjustments = {}

    if stats["total"] < 5:
        return {
            "current": dict(_CHANGE_PENALTIES),
            "suggested": suggested,
            "adjustments": {},
            "confidence": "no_data",
            "reason": f"Only {stats['total']} feedback samples — need at least 5",
        }

    # Analyze rejected matches by type
    rejected = store._data.get("rejected", [])
    accepted = store._data.get("accepted", [])

    # Count rejection reasons by change type
    rejection_types = {}
    for r in rejected:
        reason = (r.get("reason") or "").lower()
        for change_type in _CHANGE_PENALTIES:
            if change_type in reason:
                rejection_types[change_type] = rejection_types.get(change_type, 0) + 1

    # Adjust penalties: more rejections for a type → increase penalty
    total_rejected = max(len(rejected), 1)
    for change_type, count in rejection_types.items():
        rejection_rate = count / total_rejected
        if rejection_rate > 0.3:
            # Significant rejection rate → increase penalty by 20%
            delta = suggested[change_type] * 0.2
            suggested[change_type] = min(0.8, suggested[change_type] + delta)
            adjustments[change_type] = round(delta, 4)
        elif rejection_rate < 0.05 and suggested[change_type] > 0.1:
            # Very low rejection rate → penalty might be too high
            delta = -suggested[change_type] * 0.1
            suggested[change_type] = max(0.05, suggested[change_type] + delta)
            adjustments[change_type] = round(delta, 4)

    # Check if accepted matches have low scores (penalty might be too high overall)
    if accepted:
        avg_accepted_score = sum(e["score"] for e in accepted) / len(accepted)
        if avg_accepted_score < 0.5:
            # Penalties may be pushing too many correct matches below threshold
            for k in suggested:
                suggested[k] = max(0.05, suggested[k] * 0.8)
                adjustments[k] = round(suggested[k] - _CHANGE_PENALTIES[k], 4)

    confidence = "high" if stats["total"] >= 20 else "medium" if stats["total"] >= 10 else "low"

    return {
        "current": dict(_CHANGE_PENALTIES),
        "suggested": {k: round(v, 4) for k, v in suggested.items()},
        "adjustments": adjustments,
        "confidence": confidence,
        "samples": stats["total"],
    }


# ═══════════════════════════════════════════════════════════════════════
# 3. CROSS-VIEW CONSISTENCY VALIDATOR
# ═══════════════════════════════════════════════════════════════════════
# Enforces rules across views:
#   - Same feature ID in two views must have consistent tolerance
#   - GD&T present in one view but missing in another → flag
#   - Dimensional value must agree across views (within tolerance)
# ═══════════════════════════════════════════════════════════════════════

def validate_cross_view(views: dict[str, list[dict]]) -> list[dict]:
    """
    Check for inconsistencies when the same feature appears in multiple views.

    Args:
        views: {"FRONT": [features], "SIDE": [features], ...}
               Features should have 'fid' assigned via assign_ids().

    Returns:
        List of conflict dicts:
        [
            {
                "fid": str,
                "type": "tolerance_mismatch" | "gdt_missing" | "value_mismatch",
                "severity": "critical" | "warning",
                "views": ["FRONT", "SIDE"],
                "detail": str,
                "features": [feat1, feat2],
            },
            ...
        ]
    """
    # Build index: fid → [(view_name, feature), ...]
    fid_index: dict[str, list[tuple[str, dict]]] = {}
    for view_name, features in views.items():
        for f in features:
            fid = f.get("fid") or feature_id(f)
            if fid not in fid_index:
                fid_index[fid] = []
            fid_index[fid].append((view_name, f))

    conflicts = []

    for fid, occurrences in fid_index.items():
        if len(occurrences) < 2:
            continue  # only in one view — nothing to check

        # Check all pairs within the same fid group
        for i in range(len(occurrences)):
            for j in range(i + 1, len(occurrences)):
                v1_name, f1 = occurrences[i]
                v2_name, f2 = occurrences[j]

                c1 = canonicalize(f1)
                c2 = canonicalize(f2)

                # Rule 1: Tolerance must agree across views
                tol1 = c1.get("tolerance")
                tol2 = c2.get("tolerance")
                if tol1 is not None and tol2 is not None and tol1 != tol2:
                    conflicts.append({
                        "fid": fid,
                        "type": "tolerance_mismatch",
                        "severity": "critical",
                        "views": [v1_name, v2_name],
                        "detail": (
                            f"Feature {f1.get('raw', '?')} has tolerance '{tol1}' in {v1_name} "
                            f"but '{tol2}' in {v2_name}"
                        ),
                        "features": [f1, f2],
                    })

                # Rule 2: GD&T datums must agree
                if c1["type"] == "gdt" and c2["type"] == "gdt":
                    if c1.get("datums") != c2.get("datums"):
                        conflicts.append({
                            "fid": fid,
                            "type": "datum_mismatch",
                            "severity": "critical",
                            "views": [v1_name, v2_name],
                            "detail": (
                                f"GD&T datums differ: {c1.get('datums')} in {v1_name} "
                                f"vs {c2.get('datums')} in {v2_name}"
                            ),
                            "features": [f1, f2],
                        })

                    # Tolerance value mismatch within same GD&T callout
                    t1 = c1.get("tolerance", 0)
                    t2 = c2.get("tolerance", 0)
                    if isinstance(t1, (int, float)) and isinstance(t2, (int, float)):
                        if abs(t1 - t2) >= 0.001:
                            conflicts.append({
                                "fid": fid,
                                "type": "gdt_tolerance_mismatch",
                                "severity": "critical",
                                "views": [v1_name, v2_name],
                                "detail": (
                                    f"GD&T tolerance differs: {t1}mm in {v1_name} "
                                    f"vs {t2}mm in {v2_name}"
                                ),
                                "features": [f1, f2],
                            })

                # Rule 3: Dimension values must agree (within 0.01mm)
                if c1["type"] in ("dimension", "hole", "radius"):
                    key = "diameter" if c1["type"] == "hole" else "value"
                    v1 = c1.get(key, 0)
                    v2 = c2.get(key, 0)
                    if abs(v1 - v2) >= 0.01:
                        conflicts.append({
                            "fid": fid,
                            "type": "value_mismatch",
                            "severity": "warning",
                            "views": [v1_name, v2_name],
                            "detail": (
                                f"Feature value differs: {v1}mm in {v1_name} "
                                f"vs {v2}mm in {v2_name}"
                            ),
                            "features": [f1, f2],
                        })

    return conflicts


def validate_gdt_coverage(views: dict[str, list[dict]]) -> list[dict]:
    """
    Check if GD&T callouts present in one view are missing in views
    where they should logically appear.

    Returns list of warnings about missing GD&T coverage.
    """
    # Collect all GD&T features across views
    gdt_by_view: dict[str, list[dict]] = {}
    all_gdt_fids: set[str] = set()

    for view_name, features in views.items():
        gdt_feats = [f for f in features if f["type"] == "gdt"]
        gdt_by_view[view_name] = gdt_feats
        for f in gdt_feats:
            fid = f.get("fid") or feature_id(f)
            all_gdt_fids.add(fid)

    warnings = []
    view_names = list(views.keys())

    # For each GD&T, check if it appears in at least one view
    # (cannot require all views — some GD&T only applies to certain views)
    # But flag if a GD&T with datums appears in only one of many views
    if len(view_names) >= 2:
        for view_name, feats in gdt_by_view.items():
            for f in feats:
                fid = f.get("fid") or feature_id(f)
                other_views_with_fid = [
                    vn for vn, vf in gdt_by_view.items()
                    if vn != view_name
                    and any((gf.get("fid") or feature_id(gf)) == fid for gf in vf)
                ]
                if not other_views_with_fid and len(f.get("datums", [])) >= 2:
                    warnings.append({
                        "fid": fid,
                        "type": "gdt_single_view",
                        "severity": "warning",
                        "view": view_name,
                        "detail": (
                            f"GD&T callout '{f.get('raw', '?')}' with datums "
                            f"{f.get('datums')} only appears in {view_name} — "
                            f"verify if coverage in other views is required"
                        ),
                        "feature": f,
                    })

    return warnings


def full_cross_view_report(views: dict[str, list[dict]]) -> dict:
    """
    Run all cross-view validation checks and return a consolidated report.

    Args:
        views: {"FRONT": [features], ...} — features should have 'fid'.

    Returns:
        {
            "conflicts": [...],
            "gdt_warnings": [...],
            "summary": {
                "total_conflicts": int,
                "critical": int,
                "warning": int,
                "verdict": "CONSISTENT" | "INCONSISTENT" | "NEEDS_REVIEW",
            }
        }
    """
    conflicts = validate_cross_view(views)
    gdt_warnings = validate_gdt_coverage(views)

    n_critical = sum(1 for c in conflicts if c["severity"] == "critical")
    n_warning = (
        sum(1 for c in conflicts if c["severity"] == "warning")
        + len(gdt_warnings)
    )

    if n_critical > 0:
        verdict = "INCONSISTENT"
    elif n_warning > 0:
        verdict = "NEEDS_REVIEW"
    else:
        verdict = "CONSISTENT"

    return {
        "conflicts": conflicts,
        "gdt_warnings": gdt_warnings,
        "summary": {
            "total_conflicts": len(conflicts) + len(gdt_warnings),
            "critical": n_critical,
            "warning": n_warning,
            "verdict": verdict,
        },
    }
