"""
Cross-View Consistency Validator — Detects internal drawing inconsistencies.

Checks whether the same engineering feature appearing in multiple views
(SECTION A-A, DETAIL B, MAIN VIEW) has consistent values across all views.

Example: If DETAIL A shows "130H8" and SECTION A-A shows "130H7",
that's a cross-view inconsistency — a potential drawing error.
"""

from collections import defaultdict
from app.services.semantic_parser import parse_feature


# Types worth cross-checking (gdt excluded — same datum can have multiple valid callouts)
_ENGINEERING_TYPES = {"iso_fit", "tolerance", "hole_pattern"}

# Max clusters a group can span before being considered ubiquitous noise
_MAX_CLUSTER_SPAN = 4


def validate_cross_view_consistency(clusters: list) -> dict:
    """
    Validate cross-view consistency for a single PDF's clusters.

    Args:
        clusters: List of cluster dicts, each with "features" list.

    Returns:
        Dict with cross_view_issues list and summary stats.
    """
    groups = build_semantic_groups(clusters)
    issues = find_inconsistencies(groups)

    return {
        "cross_view_issues": issues,
        "groups_checked": len(groups),
        "features_scanned": sum(len(c.get("features", [])) for c in clusters),
        "clusters_analyzed": len(clusters),
    }


def build_semantic_groups(clusters: list) -> dict:
    """
    Group features across clusters by semantic identity.

    Each group key = (semantic_type, identity_anchor).
    Each group value = list of {cluster_id, text, parsed, center}.
    """
    groups = defaultdict(list)

    for cluster in clusters:
        cluster_id = cluster.get("id") or cluster.get("label", "UNKNOWN")
        seen_in_cluster = set()  # deduplicate within cluster

        for feat in cluster.get("features", []):
            text = (feat.get("text") or "").strip()
            if not text or len(text) < 2:
                continue

            parsed = parse_feature(text)
            if not parsed:
                continue

            sem_type = parsed.get("semantic_type", "")
            if sem_type not in _ENGINEERING_TYPES:
                continue

            # Build identity key
            identity = _get_identity_key(parsed)
            if identity is None:
                continue

            # Deduplicate: same text in same cluster = skip
            dedup_key = (cluster_id, text)
            if dedup_key in seen_in_cluster:
                continue
            seen_in_cluster.add(dedup_key)

            group_key = (sem_type, identity)
            groups[group_key].append({
                "cluster_id": cluster_id,
                "text": text,
                "parsed": parsed,
                "center": feat.get("center"),
            })

    return dict(groups)


def find_inconsistencies(groups: dict) -> list:
    """
    For groups spanning 2+ clusters, check value consistency.

    Returns list of issue dicts.
    """
    issues = []

    for (sem_type, identity), items in groups.items():
        # Only check groups that span multiple clusters
        cluster_ids = set(item["cluster_id"] for item in items)
        if len(cluster_ids) < 2:
            continue

        # Skip ubiquitous values (appear in too many clusters = likely noise)
        if len(cluster_ids) > _MAX_CLUSTER_SPAN:
            continue

        # Check consistency based on type
        issue = _check_group_consistency(sem_type, identity, items)
        if issue:
            issues.append(issue)

    return issues


def _get_identity_key(parsed: dict):
    """
    Extract the identity anchor from a parsed feature.
    This is the value that identifies "which feature" it is.
    """
    sem_type = parsed.get("semantic_type", "")

    if sem_type == "iso_fit":
        dim = parsed.get("dimension")
        return dim if dim else None

    if sem_type == "gdt":
        # GD&T excluded from cross-view check (multiple callouts can share datums)
        return None

    if sem_type == "tolerance":
        nominal = parsed.get("nominal")
        return nominal if nominal is not None else None

    if sem_type == "hole_pattern":
        pcd = parsed.get("pcd")
        return pcd if pcd else None

    return None


def _check_group_consistency(sem_type: str, identity, items: list) -> dict | None:
    """
    Check if all items in a group have consistent variable values.
    Returns an issue dict if inconsistency found, else None.
    """
    if sem_type == "iso_fit":
        return _check_fit_consistency(identity, items)
    if sem_type == "gdt":
        return _check_gdt_consistency(identity, items)
    if sem_type == "tolerance":
        return _check_tolerance_consistency(identity, items)
    if sem_type == "hole_pattern":
        return _check_hole_pattern_consistency(identity, items)
    return None


def _check_fit_consistency(dimension_val, items: list) -> dict | None:
    """Check if ISO fit codes match across clusters."""
    fit_codes = {}
    for item in items:
        code = item["parsed"].get("fit_code", "?")
        fit_codes[item["cluster_id"]] = code

    unique_codes = set(fit_codes.values())
    if len(unique_codes) <= 1:
        return None

    return {
        "feature_type": "iso_fit",
        "identity": f"dimension={dimension_val}mm",
        "field": "fit_code",
        "clusters": [
            {"cluster_id": cid, "text": item["text"], "value": fit_codes[cid]}
            for cid, item in zip(fit_codes.keys(), items)
        ],
        "description": f"ISO fit inconsistency on {dimension_val}mm: "
                       + ", ".join(f"{code} ({cid})" for cid, code in fit_codes.items()),
        "severity": "critical",
    }


def _check_gdt_consistency(datums_tuple, items: list) -> dict | None:
    """Check if GD&T tolerance values match across clusters."""
    tol_values = {}
    for item in items:
        tol = item["parsed"].get("tolerance")
        if tol is not None:
            tol_values[item["cluster_id"]] = tol

    unique_tols = set(tol_values.values())
    if len(unique_tols) <= 1:
        return None

    datum_str = "-".join(datums_tuple)
    return {
        "feature_type": "gdt",
        "identity": f"datums={datum_str}",
        "field": "tolerance",
        "clusters": [
            {"cluster_id": cid, "text": item["text"], "value": tol_values.get(cid)}
            for cid, item in zip(tol_values.keys(), items)
        ],
        "description": f"GD&T tolerance inconsistency (datums {datum_str}): "
                       + ", ".join(f"{val} ({cid})" for cid, val in tol_values.items()),
        "severity": "warning",
    }


def _check_tolerance_consistency(nominal_val, items: list) -> dict | None:
    """Check if tolerance deviations match across clusters."""
    deviations = {}
    for item in items:
        lower = item["parsed"].get("lower")
        pm = item["parsed"].get("plus_minus")
        val = lower if lower is not None else (pm if pm is not None else None)
        if val is not None:
            deviations[item["cluster_id"]] = val

    unique_devs = set(deviations.values())
    if len(unique_devs) <= 1:
        return None

    return {
        "feature_type": "tolerance",
        "identity": f"nominal={nominal_val}mm",
        "field": "deviation",
        "clusters": [
            {"cluster_id": cid, "text": item["text"], "value": deviations.get(cid)}
            for cid, item in zip(deviations.keys(), items)
        ],
        "description": f"Tolerance deviation inconsistency on {nominal_val}mm: "
                       + ", ".join(f"{val} ({cid})" for cid, val in deviations.items()),
        "severity": "warning",
    }


def _check_hole_pattern_consistency(pcd_val, items: list) -> dict | None:
    """Check if hole counts match across clusters."""
    counts = {}
    for item in items:
        count = item["parsed"].get("count")
        if count is not None:
            counts[item["cluster_id"]] = count

    unique_counts = set(counts.values())
    if len(unique_counts) <= 1:
        return None

    return {
        "feature_type": "hole_pattern",
        "identity": f"PCD={pcd_val}mm",
        "field": "count",
        "clusters": [
            {"cluster_id": cid, "text": item["text"], "value": counts.get(cid)}
            for cid, item in zip(counts.keys(), items)
        ],
        "description": f"Hole count inconsistency on PCD {pcd_val}: "
                       + ", ".join(f"{val} holes ({cid})" for cid, val in counts.items()),
        "severity": "critical",
    }
