"""
Visual-to-Feature Mapper
Maps pixel-level visual diff regions to engineering features via spatial overlap.
Classifies diff regions as: feature | annotation | layout | unknown
"""

from typing import List, Dict, Any, Tuple


def bbox_iou(bbox1: List[float], bbox2: List[float]) -> float:
    """
    Compute Intersection over Union (IoU) between two bounding boxes.

    Args:
        bbox1, bbox2: [x, y, w, h] format

    Returns:
        IoU score (0.0 to 1.0)
    """
    x1, y1, w1, h1 = bbox1
    x2, y2, w2, h2 = bbox2

    # Convert to (x1, y1, x2, y2)
    box1 = [x1, y1, x1 + w1, y1 + h1]
    box2 = [x2, y2, x2 + w2, y2 + h2]

    # Intersection
    x_left = max(box1[0], box2[0])
    y_top = max(box1[1], box2[1])
    x_right = min(box1[2], box2[2])
    y_bottom = min(box1[3], box2[3])

    if x_right < x_left or y_bottom < y_top:
        return 0.0

    intersection = (x_right - x_left) * (y_bottom - y_top)

    # Union
    area1 = w1 * h1
    area2 = w2 * h2
    union = area1 + area2 - intersection

    if union == 0:
        return 0.0

    return intersection / union


def map_diff_to_features(
    visual_diffs: List[Dict[str, Any]],
    features: List[Dict[str, Any]],
    page_width_px: float,
    page_height_px: float,
    page_width_mm: float,
    page_height_mm: float,
    iou_threshold: float = 0.1
) -> List[Dict[str, Any]]:
    """
    Map visual diff regions to detected engineering features.

    Args:
        visual_diffs: List of diff regions with bbox [x, y, w, h] in pixels
        features: List of detected features with center/radius in mm
        page_width_px, page_height_px: Image dimensions in pixels
        page_width_mm, page_height_mm: Drawing dimensions in mm
        iou_threshold: Minimum IoU to consider overlap (default 0.1)

    Returns:
        Enhanced visual_diffs with classification and feature links
    """
    # Pixel-to-mm conversion
    px_to_mm_x = page_width_mm / page_width_px
    px_to_mm_y = page_height_mm / page_height_px

    # Convert features from mm to pixel bboxes
    feature_bboxes = []
    for feat in features:
        if feat.get("type") == "hole":
            # Circle feature: center (mm) → bbox (px)
            cx_mm, cy_mm = feat.get("center", [0, 0])
            radius_mm = feat.get("radius", 0)

            # Convert to pixel space (Y-axis flipped for PDF coordinate system)
            cx_px = cx_mm / px_to_mm_x
            cy_px = page_height_px - (cy_mm / px_to_mm_y)
            radius_px = radius_mm / px_to_mm_x

            # Bounding box around circle
            bbox_px = [
                cx_px - radius_px,
                cy_px - radius_px,
                radius_px * 2,
                radius_px * 2
            ]

            feature_bboxes.append({
                "feature_id": feat.get("feature_id"),
                "type": "hole",
                "bbox": bbox_px,
                "diameter": feat.get("diameter", radius_mm * 2),
                "thread": feat.get("thread_spec")
            })

    # Classify each visual diff region
    enriched_diffs = []
    for diff in visual_diffs:
        diff_bbox = diff.get("bbox", [0, 0, 0, 0])

        # Find overlapping features
        overlaps = []
        for feat_bbox in feature_bboxes:
            iou = bbox_iou(diff_bbox, feat_bbox["bbox"])
            if iou > iou_threshold:
                overlaps.append({
                    "feature_id": feat_bbox["feature_id"],
                    "iou": iou,
                    "type": feat_bbox["type"],
                    "diameter": feat_bbox.get("diameter"),
                    "thread": feat_bbox.get("thread")
                })

        # Sort by IoU descending
        overlaps.sort(key=lambda x: x["iou"], reverse=True)

        # Classification logic
        if overlaps:
            # Has feature overlap → classify as "feature"
            classification = "feature"
            linked_feature = overlaps[0]  # Best match
        else:
            # No feature overlap → classify based on size/position
            area = diff.get("area", 0)

            if area < 500:
                # Small regions are likely annotations/text
                classification = "annotation"
            elif area > 10000:
                # Large regions may be layout/section changes
                classification = "layout"
            else:
                classification = "unknown"

            linked_feature = None

        enriched_diffs.append({
            **diff,
            "classification": classification,
            "linked_feature": linked_feature,
            "overlap_count": len(overlaps)
        })

    return enriched_diffs


def compute_classification_summary(enriched_diffs: List[Dict[str, Any]]) -> Dict[str, int]:
    """
    Count diff regions by classification type.

    Returns:
        {"feature": N, "annotation": N, "layout": N, "unknown": N}
    """
    summary = {
        "feature": 0,
        "annotation": 0,
        "layout": 0,
        "unknown": 0
    }

    for diff in enriched_diffs:
        cls = diff.get("classification", "unknown")
        summary[cls] = summary.get(cls, 0) + 1

    return summary
