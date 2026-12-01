def convert_mm_to_px(features, page_width_px, page_height_px, page_width_mm, page_height_mm):
    """
    Add pixel coordinates to features (originally in mm)

    Args:
        features: List of feature dicts with "center": [x_mm, y_mm]
        page_width_px: Page width in pixels
        page_height_px: Page height in pixels
        page_width_mm: Page width in millimeters
        page_height_mm: Page height in millimeters

    Returns:
        Features with added "x_px" and "y_px" fields
    """
    scale_x = page_width_px / page_width_mm
    scale_y = page_height_px / page_height_mm

    for f in features:
        center = f.get("center")
        if center and len(center) >= 2:
            fx_mm, fy_mm = center[0], center[1]
            f["x_px"] = fx_mm * scale_x
            # Y is already flipped (bottom-left origin from coordinate_normalizer)
            # Convert to pixel top-left origin: y_px = page_height_px - (y_mm * scale_y)
            f["y_px"] = page_height_px - (fy_mm * scale_y)
        elif f.get("type") in ("dimension", "diameter", "radius", "thread"):
            # Dimension features have x_px/y_px that are actually in mm from text_extractor
            # Convert them to real pixel coordinates
            x_mm = f.get("x_px", 0)
            y_mm = f.get("y_px", 0)
            if x_mm > 0 or y_mm > 0:
                f["x_px"] = x_mm * scale_x
                # Y is already flipped in coordinate_normalizer
                f["y_px"] = page_height_px - (y_mm * scale_y)

    return features
