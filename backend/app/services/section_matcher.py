"""
Section-Aware Matching — Context-aware candidate filtering before
optimal matching, with fallback global matching for leftovers.

Pipeline:
  1. Detect/assign sections (view-based, spatial, or explicit)
  2. Run Hungarian optimal matching per section
  3. Collect unmatched features from all sections
  4. Run fallback global matching on leftovers
  5. Merge results + deduplicate by geometry ID
  6. Compute per-section + overall confidence

Integrates cleanly on top of:
  - feature_identity.optimal_match (penalty-aware Hungarian)
  - feature_identity.optimal_compare (full pipeline)
  - feature_identity.compute_stability
  - feature_identity.system_confidence
"""

from app.services.feature_identity import (
    optimal_match,
    optimal_compare,
    compute_stability,
    validate_matching,
    system_confidence,
    id_geometry,
    assign_ids,
    _CHANGE_PENALTIES,
)
from app.services.feature_extractor import (
    canonicalize,
    explain_decision,
    similarity_score,
    EXACT_THRESHOLD,
    CLOSE_THRESHOLD,
)


# ═══════════════════════════════════════════════════════════════════════
# SECTION DETECTION + GROUPING
# ═══════════════════════════════════════════════════════════════════════

# Minimum features per section before it gets merged into GLOBAL
_MIN_SECTION_SIZE = 2

# Penalty for matching across sections (soft — allows fallback)
_SECTION_MISMATCH_PENALTY = 0.20


def assign_section(feature: dict) -> str:
    """
    Determine which section a feature belongs to.

    Priority:
      1. Explicit 'section' field (if set by upstream parser)
      2. 'view' field (FRONT, SIDE, TOP, etc.)
      3. Spatial clustering (future: by center coordinates)
      4. Default: GLOBAL
    """
    if feature.get("section"):
        return feature["section"].upper()
    if feature.get("view"):
        return feature["view"].upper()
    return "GLOBAL"


def group_by_section(features: list[dict]) -> dict[str, list[dict]]:
    """
    Group features into sections. Small sections (< _MIN_SECTION_SIZE)
    get merged into GLOBAL to avoid degenerate matching.
    """
    sections: dict[str, list[dict]] = {}
    for f in features:
        sec = assign_section(f)
        sections.setdefault(sec, []).append(f)

    # Merge small sections into GLOBAL
    merged = {}
    global_pool = list(sections.get("GLOBAL", []))

    for sec, feats in sections.items():
        if sec == "GLOBAL":
            continue
        if len(feats) < _MIN_SECTION_SIZE:
            global_pool.extend(feats)
        else:
            merged[sec] = feats

    if global_pool:
        merged["GLOBAL"] = global_pool

    return merged


# ═══════════════════════════════════════════════════════════════════════
# SECTION-AWARE MATCHING
# ═══════════════════════════════════════════════════════════════════════

def section_compare(
    master: list[dict],
    user: list[dict],
    exact_threshold: float = EXACT_THRESHOLD,
    close_threshold: float = CLOSE_THRESHOLD,
    use_penalties: bool = True,
) -> dict:
    """
    Full section-aware comparison pipeline.

    1. Groups features by section
    2. Runs optimal matching within each section
    3. Falls back to global matching for unmatched features
    4. Deduplicates by geometry ID
    5. Computes per-section + overall confidence

    Returns:
        {
            "matched": [(m, u), ...],
            "changed": [(m, u), ...],
            "master_only": [...],
            "user_only": [...],
            "total_score": float,
            "explanations": [...],
            "sections": {
                "FRONT": {"matched": N, "changed": N, "missing": N, "extra": N, "verdict": str, "confidence": float},
                ...
            },
            "fallback_used": bool,
            "fallback_count": int,
        }
    """
    m_sections = group_by_section(master)
    u_sections = group_by_section(user)
    all_section_names = sorted(set(list(m_sections.keys()) + list(u_sections.keys())))

    # Track which features have been matched (by original index)
    master_idx_map = {id(f): i for i, f in enumerate(master)}
    user_idx_map = {id(f): i for i, f in enumerate(user)}

    matched_m_ids = set()  # geometry IDs already matched
    matched_u_ids = set()

    all_matched = []
    all_changed = []
    all_explanations = []
    section_results = {}
    total_score = 0.0

    # Collect all scores for calibrated confidence
    all_scores = []

    # ── Phase 1: Per-section matching ─────────────────────────────────
    for sec_name in all_section_names:
        m_sec = m_sections.get(sec_name, [])
        u_sec = u_sections.get(sec_name, [])

        if not m_sec and not u_sec:
            continue

        if not m_sec or not u_sec:
            # One side empty — all features are unmatched
            section_results[sec_name] = {
                "matched": 0,
                "changed": 0,
                "missing": len(m_sec),
                "extra": len(u_sec),
                "verdict": "FAIL" if m_sec else "REVIEW",
                "confidence": 0.0,
            }
            continue

        # Run optimal matching within section
        result = optimal_compare(
            m_sec, u_sec,
            exact_threshold=exact_threshold,
            close_threshold=close_threshold,
            use_penalties=use_penalties,
        )

        # Collect results, tracking geometry IDs
        for m, u in result["matched"]:
            gid = id_geometry(m)
            if gid not in matched_m_ids:
                all_matched.append((m, u))
                matched_m_ids.add(gid)
                matched_u_ids.add(id_geometry(u))

        for m, u in result["changed"]:
            gid = id_geometry(m)
            if gid not in matched_m_ids:
                all_changed.append((m, u))
                matched_m_ids.add(gid)
                matched_u_ids.add(id_geometry(u))

        # Tag explanations with section
        for exp in result.get("explanations", []):
            exp["section"] = sec_name
            all_explanations.append(exp)

        total_score += result.get("total_score", 0)

        # Per-section summary
        sec_total = (
            len(result["matched"]) + len(result["changed"])
            + len(result["master_only"]) + len(result["user_only"])
        )
        sec_conf = result.get("total_score", 0) / max(len(result["matched"]) + len(result["changed"]), 1)

        if result["master_only"] or result["user_only"]:
            sec_verdict = "FAIL" if len(result["master_only"]) > 0 else "REVIEW"
        elif result["changed"]:
            sec_verdict = "REVIEW"
        else:
            sec_verdict = "PASS"

        section_results[sec_name] = {
            "matched": len(result["matched"]),
            "changed": len(result["changed"]),
            "missing": len(result["master_only"]),
            "extra": len(result["user_only"]),
            "verdict": sec_verdict,
            "confidence": round(sec_conf, 4),
        }

    # ── Phase 2: Collect unmatched features ───────────────────────────
    unmatched_m = [f for f in master if id_geometry(f) not in matched_m_ids]
    unmatched_u = [f for f in user if id_geometry(f) not in matched_u_ids]

    # ── Phase 3: Fallback global matching ─────────────────────────────
    fallback_used = False
    fallback_count = 0

    if unmatched_m and unmatched_u:
        fallback_used = True
        fallback_result = optimal_compare(
            unmatched_m, unmatched_u,
            exact_threshold=exact_threshold,
            close_threshold=close_threshold,
            use_penalties=use_penalties,
        )

        for m, u in fallback_result["matched"]:
            gid = id_geometry(m)
            if gid not in matched_m_ids:
                all_matched.append((m, u))
                matched_m_ids.add(gid)
                matched_u_ids.add(id_geometry(u))
                fallback_count += 1

        for m, u in fallback_result["changed"]:
            gid = id_geometry(m)
            if gid not in matched_m_ids:
                all_changed.append((m, u))
                matched_m_ids.add(gid)
                matched_u_ids.add(id_geometry(u))
                fallback_count += 1

        for exp in fallback_result.get("explanations", []):
            exp["section"] = "FALLBACK"
            if exp["decision"] in ("exact_match", "changed"):
                exp["fallback"] = True
            all_explanations.append(exp)

        total_score += fallback_result.get("total_score", 0)

        # Update unmatched after fallback
        unmatched_m = [f for f in master if id_geometry(f) not in matched_m_ids]
        unmatched_u = [f for f in user if id_geometry(f) not in matched_u_ids]

        if fallback_count > 0:
            section_results["FALLBACK"] = {
                "matched": len(fallback_result["matched"]),
                "changed": len(fallback_result["changed"]),
                "missing": len(fallback_result["master_only"]),
                "extra": len(fallback_result["user_only"]),
                "verdict": "REVIEW",
                "confidence": round(
                    fallback_result.get("total_score", 0) /
                    max(len(fallback_result["matched"]) + len(fallback_result["changed"]), 1),
                    4
                ),
            }

    # Add unmatched explanations
    for m in unmatched_m:
        all_explanations.append(explain_decision(m, None, 0.0, "unmatched"))
    for u in unmatched_u:
        all_explanations.append(explain_decision(u, None, 0.0, "extra"))

    # ── Build final result ────────────────────────────────────────────
    return {
        "matched": all_matched,
        "changed": all_changed,
        "master_only": unmatched_m,
        "user_only": unmatched_u,
        "total_score": round(total_score, 4),
        "explanations": all_explanations,
        "sections": section_results,
        "fallback_used": fallback_used,
        "fallback_count": fallback_count,
    }


def section_compare_full(
    master: list[dict],
    user: list[dict],
    **kwargs,
) -> dict:
    """
    Full section-aware pipeline with stability, validation, and confidence.
    Drop-in replacement for the feature-compare endpoint.
    """
    result = section_compare(master, user, **kwargs)

    # Compute stability using flat assignment
    flat_assignment = optimal_match(master, user, use_penalties=True)
    stability = compute_stability(master, user, flat_assignment["pairs"])

    # Post-match validation
    validation_errors = validate_matching(result)

    # System confidence
    conf = system_confidence(result, stability)

    # Build rejected alternatives
    from app.services.feature_extractor import canonicalize_features
    from app.services.feature_identity import _compute_penalty

    c_m = canonicalize_features(master)
    c_u = canonicalize_features(user)
    chosen = set()
    for m, u in result["matched"] + result["changed"]:
        mi = next((i for i, f in enumerate(master) if f is m or f.get("raw") == m.get("raw")), None)
        ui = next((i for i, f in enumerate(user) if f is u or f.get("raw") == u.get("raw")), None)
        if mi is not None and ui is not None:
            chosen.add((mi, ui))

    rejected_pairs = []
    for mi in range(len(master)):
        for ui in range(len(user)):
            if (mi, ui) in chosen:
                continue
            s = similarity_score(c_m[mi], c_u[ui])
            if s > 0.1:
                p = _compute_penalty(master[mi], user[ui])
                rejected_pairs.append({
                    "master_raw": master[mi].get("raw", ""),
                    "user_raw": user[ui].get("raw", ""),
                    "score": round(s, 4),
                    "penalty": round(p, 4),
                    "action": "rejected",
                })

    return {
        **result,
        "stability": stability,
        "confidence": conf,
        "validation": validation_errors,
        "rejected_pairs": rejected_pairs,
    }
