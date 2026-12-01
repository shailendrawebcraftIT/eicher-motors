def map_diff_to_features(diff_boxes, features, margin=10):
    """
    Map visual diff regions to extracted features

    Args:
        diff_boxes: List of tuples (x, y, w, h) in pixels
        features: List of feature dicts with "x_px", "y_px" coordinates
        margin: Tolerance in pixels for overlap detection (default: 10)

    Returns:
        List of mapped diffs with feature references
    """

    mapped = []

    for box in diff_boxes:
        x, y, w, h = box
        matched_feature = None

        for feature in features:
            # Use pixel coordinates added by coordinate_converter
            fx = feature.get("x_px")
            fy = feature.get("y_px")

            if fx is None or fy is None:
                continue

            # Check if feature center lies inside diff box (with margin tolerance)
            if (x - margin <= fx <= x + w + margin and
                y - margin <= fy <= y + h + margin):
                matched_feature = feature
                break

        mapped.append({
            "box": box,
            "feature": matched_feature,
            "has_feature": matched_feature is not None
        })

    return mapped
