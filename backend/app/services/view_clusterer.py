"""
View Clusterer — Detects drawing view regions and assigns features.

Phase 1: Detection — identifies section/detail/notes labels.
Phase 2: Assignment — maps features to nearest cluster by proximity.
Phase 2.5: Region expansion — Voronoi-style assignment where every
           feature goes to its nearest cluster, with a MAIN VIEW
           catch-all for features far from any labeled view.
"""

import re
import math


def normalize_label(text: str) -> str:
    return re.sub(r'\s+', ' ', text.strip().upper())


def detect_clusters(text_blocks: list) -> list:
    """
    Detect engineering view clusters from text blocks.
    Only returns section, detail, and notes clusters.
    """
    clusters = []
    seen_ids = set()

    for block in text_blocks:
        text = (block.get("text") or "").strip()
        if not text:
            continue

        upper = text.upper()
        bbox = block.get("bbox")
        center = block.get("center")

        # SECTION: "SECTION A-A", "SECTIONB-B"
        section_match = re.search(r'SECTION\s*([A-Z])\s*-\s*([A-Z])', upper)
        if section_match:
            label = f"SECTION {section_match.group(1)}-{section_match.group(2)}"
            cid = normalize_label(label)
            if cid not in seen_ids:
                seen_ids.add(cid)
                clusters.append({
                    "id": cid, "label": label, "type": "section",
                    "bbox": bbox, "center": center,
                })
            continue

        # DETAIL: "DETAIL A", "DETAILA", "SEEDETAIL A"
        detail_match = re.search(r'(?:SEE\s*)?DETAIL\s*([A-Z])\b', upper)
        if detail_match and 'SECTION' not in upper:
            letter = detail_match.group(1)
            label = f"DETAIL {letter}"
            cid = normalize_label(label)
            if cid not in seen_ids:
                seen_ids.add(cid)
                clusters.append({
                    "id": cid, "label": label, "type": "detail",
                    "bbox": bbox, "center": center,
                })
            continue

        # NOTES
        if re.match(r'^NOTE', upper):
            cid = "NOTES"
            if cid not in seen_ids:
                seen_ids.add(cid)
                clusters.append({
                    "id": cid, "label": "NOTES", "type": "notes",
                    "bbox": bbox, "center": center,
                })

    return clusters


def assign_features_to_clusters(
    features: list,
    clusters: list,
    page_width_mm: float = 0,
    page_height_mm: float = 0,
    near_threshold_mm: float = 80.0,
    far_threshold_mm: float = 250.0,
) -> tuple[list, list]:
    """
    Assign features to clusters using Voronoi-style nearest-neighbor.

    Strategy:
      - Within near_threshold: assigned to nearest cluster (high confidence)
      - Between near and far: assigned to nearest cluster (low confidence)
      - Beyond far_threshold: assigned to MAIN VIEW catch-all

    Args:
        features:          List of feature dicts with center/bbox in mm.
        clusters:          List of clusters from detect_clusters().
        page_width_mm:     Page width for MAIN VIEW center calculation.
        page_height_mm:    Page height for MAIN VIEW center calculation.
        near_threshold_mm: Distance for high-confidence assignment.
        far_threshold_mm:  Distance beyond which features go to MAIN VIEW.

    Returns:
        (clusters_with_features, unassigned_features)
    """
    # Add MAIN VIEW as catch-all for the primary drawing area
    main_view = {
        "id": "MAIN VIEW",
        "label": "MAIN VIEW",
        "type": "main",
        "bbox": None,
        "center": [page_width_mm / 2, page_height_mm / 2] if page_width_mm else None,
        "features": [],
    }

    for c in clusters:
        c["features"] = []

    labeled_clusters = [c for c in clusters if c.get("center")]

    unassigned = []

    for f in features:
        f_center = _get_feature_center(f)
        if f_center is None:
            unassigned.append(f)
            continue

        # Find nearest labeled cluster
        best_cluster = None
        best_dist = float('inf')

        for c in labeled_clusters:
            c_center = c["center"]
            dist = math.sqrt(
                (f_center[0] - c_center[0]) ** 2 +
                (f_center[1] - c_center[1]) ** 2
            )
            if dist < best_dist:
                best_dist = dist
                best_cluster = c

        if best_cluster and best_dist <= near_threshold_mm:
            # Near a labeled view — high confidence assignment
            f_entry = {**f, "cluster_id": best_cluster["id"], "cluster_confidence": "high"}
            best_cluster["features"].append(f_entry)
        elif best_cluster and best_dist <= far_threshold_mm:
            # In range but not close — low confidence
            f_entry = {**f, "cluster_id": best_cluster["id"], "cluster_confidence": "low"}
            best_cluster["features"].append(f_entry)
        else:
            # Far from any label — belongs to main view
            f_entry = {**f, "cluster_id": "MAIN VIEW", "cluster_confidence": "medium"}
            main_view["features"].append(f_entry)

    # Only include main_view in output if it has features
    result_clusters = list(clusters)
    if main_view["features"]:
        result_clusters.append(main_view)

    return result_clusters, unassigned


def match_clusters(master_clusters: list, user_clusters: list) -> dict:
    """
    Match clusters between master and user drawings by normalized label.

    Returns:
        Dict with "matched" (paired clusters), "unmatched_master", "unmatched_user".
    """
    matched = []
    unmatched_user = list(user_clusters)

    unmatched_master = []

    for mc in master_clusters:
        m_label = normalize_label(mc["label"])
        found = None

        for uc in unmatched_user:
            u_label = normalize_label(uc["label"])
            if m_label == u_label:
                found = uc
                break

        if found:
            matched.append({
                "label": m_label,
                "type": mc.get("type", "unknown"),
                "master": mc,
                "user": found,
                "master_feature_count": len(mc.get("features", [])),
                "user_feature_count": len(found.get("features", [])),
            })
            unmatched_user.remove(found)
        else:
            unmatched_master.append(mc)

    return {
        "matched": matched,
        "matched_labels": [m["label"] for m in matched],
        "unmatched_master": [c["label"] for c in unmatched_master],
        "unmatched_user": [c["label"] for c in unmatched_user],
    }


def _get_feature_center(feature: dict):
    """Extract center coordinates from a feature."""
    if feature.get("center"):
        return feature["center"]
    bbox = feature.get("bbox")
    if bbox and len(bbox) == 4:
        return [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2]
    return None
