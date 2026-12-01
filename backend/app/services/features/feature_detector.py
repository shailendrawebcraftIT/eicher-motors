"""
Phase 2 — Basic feature detection from extracted vector geometry.

Converts raw geometric entities (circles, arcs, lines) into
engineering features with stable IDs and normalized attributes.

Currently supported:
    circle → hole feature
    text → dimension feature
"""

from app.services.dimension_extractor import extract_dimensions


def detect_features(vector_geometry: dict) -> list[dict]:
    """
    Convert raw vector geometry into engineering features.

    Args:
        vector_geometry: Dict with keys "circles", "arcs", "lines", "meta"
                         as produced by extract_clean_geometry().

    Returns:
        List of feature dicts, each containing:
            feature_id, type, center, radius, diameter, bbox, style, source
    """
    features = []

    circles = vector_geometry.get("circles", [])

    for i, circle in enumerate(circles):
        center = circle.get("center", {})
        cx = center.get("x", 0)
        cy = center.get("y", 0)
        radius = circle.get("radius", 0)

        features.append({
            "feature_id": f"feat_hole_{i}",
            "type": "hole",
            "center": [round(cx, 3), round(cy, 3)],
            "radius": round(radius, 3),
            "diameter": round(radius * 2, 3),
            "bbox": circle.get("bbox"),
            "style": circle.get("style", "visible"),
            "source": "vector_circle",
        })

    # Extract dimension features from text entities
    text_entities = vector_geometry.get("text", [])
    if text_entities:
        dimensions = extract_dimensions(text_entities)

        # Add unique feature IDs to dimensions
        for i, dim in enumerate(dimensions):
            dim["feature_id"] = f"feat_dim_{i}"
            dim["source"] = "ocr_text"
            features.append(dim)

    return features
