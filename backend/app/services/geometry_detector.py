"""
Step 6E — Geometry Detection via OpenCV.

Detects geometric features from rendered PDF images:
  - Circles (holes, bores) via Hough Circle Transform
  - Groups circles by radius for pattern detection
  - Cross-references with text-extracted features

Geometry features have "low" confidence by default.
When validated against text features, confidence increases.
"""

import io
import fitz
import numpy as np
import cv2


# ── Configuration ────────────────────────────────────────────────────────
_RENDER_ZOOM = 3.0        # PDF render zoom factor
_MIN_RADIUS_PX = 15       # Minimum circle radius in pixels (~1.8mm)
_MAX_RADIUS_PX = 600      # Maximum circle radius in pixels
_HOUGH_DP = 1.5           # Inverse ratio of accumulator resolution
_HOUGH_MIN_DIST = 80      # Minimum distance between circle centers
_HOUGH_PARAM1 = 120       # Canny edge threshold (high = strict edges only)
_HOUGH_PARAM2 = 120       # Accumulator threshold (high = only strong circles)
_RADIUS_GROUP_TOL = 0.10  # Relative tolerance for grouping circles by radius
_MAX_PATTERN_COUNT = 30   # Max realistic hole count in a pattern


def detect_geometry(pdf_path: str) -> dict:
    """
    Detect geometric features from a PDF drawing.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        Dict with "circles" list and "circle_groups" list.
    """
    img = _render_pdf(pdf_path)
    circles = _detect_circles(img)
    groups = _group_by_radius(circles)

    # Convert pixel measurements to mm (approximate)
    # PDF at 72 DPI, rendered at _RENDER_ZOOM → pixels_per_point = _RENDER_ZOOM
    # 1 point = 1/72 inch = 0.3528 mm
    px_to_mm = 0.3528 / _RENDER_ZOOM

    circles_mm = []
    for c in circles:
        circles_mm.append({
            "type": "geometry_circle",
            "center_px": [float(c[0]), float(c[1])],
            "radius_px": float(c[2]),
            "radius_mm": round(float(c[2]) * px_to_mm, 2),
            "diameter_mm": round(float(c[2]) * 2 * px_to_mm, 2),
            "confidence": "low",
            "source": "geometry",
        })

    groups_mm = []
    for g in groups:
        groups_mm.append({
            "type": "geometry_circle_group",
            "count": g["count"],
            "radius_mm": round(g["avg_radius_px"] * px_to_mm, 2),
            "diameter_mm": round(g["avg_radius_px"] * 2 * px_to_mm, 2),
            "centers_px": g["centers"],
            "confidence": "low",
            "source": "geometry",
        })

    return {
        "circles": circles_mm,
        "circle_groups": groups_mm,
        "image_size": [img.shape[1], img.shape[0]],
        "px_to_mm": px_to_mm,
    }


def _render_pdf(pdf_path: str) -> np.ndarray:
    """Render first page of PDF to a grayscale numpy array."""
    doc = fitz.open(pdf_path)
    page = doc[0]
    mat = fitz.Matrix(_RENDER_ZOOM, _RENDER_ZOOM)
    pix = page.get_pixmap(matrix=mat)
    img_bytes = pix.tobytes("png")
    doc.close()

    img_array = np.frombuffer(
        io.BytesIO(img_bytes).read(), dtype=np.uint8
    )
    img = cv2.imdecode(img_array, cv2.IMREAD_GRAYSCALE)
    return img


def _detect_circles(img: np.ndarray) -> list:
    """Detect circles using Hough Circle Transform with noise reduction."""
    # Adaptive thresholding to get clean binary edges
    blurred = cv2.GaussianBlur(img, (7, 7), 2.0)

    # Use bilateral filter to preserve edges while removing texture noise
    filtered = cv2.bilateralFilter(blurred, 9, 75, 75)

    circles = cv2.HoughCircles(
        filtered,
        cv2.HOUGH_GRADIENT,
        dp=_HOUGH_DP,
        minDist=_HOUGH_MIN_DIST,
        param1=_HOUGH_PARAM1,
        param2=_HOUGH_PARAM2,
        minRadius=_MIN_RADIUS_PX,
        maxRadius=_MAX_RADIUS_PX,
    )

    if circles is None:
        return []

    return circles[0].tolist()


def _group_by_radius(circles: list) -> list:
    """Group circles with similar radii (likely same feature type)."""
    if not circles:
        return []

    # Sort by radius
    sorted_circles = sorted(circles, key=lambda c: c[2])

    groups = []
    current_group = [sorted_circles[0]]

    for c in sorted_circles[1:]:
        avg_r = sum(cc[2] for cc in current_group) / len(current_group)
        if abs(c[2] - avg_r) / max(avg_r, 1) <= _RADIUS_GROUP_TOL:
            current_group.append(c)
        else:
            groups.append(_summarize_group(current_group))
            current_group = [c]
    groups.append(_summarize_group(current_group))

    return groups


def _summarize_group(circles: list) -> dict:
    """Summarize a group of circles with similar radii."""
    radii = [c[2] for c in circles]
    return {
        "count": len(circles),
        "avg_radius_px": sum(radii) / len(radii),
        "min_radius_px": min(radii),
        "max_radius_px": max(radii),
        "centers": [[float(c[0]), float(c[1])] for c in circles],
    }


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    import json

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"

    print(f"\n{'='*60}")
    print(f"  Step 6E: Geometry Detection — {pdf_path}")
    print(f"{'='*60}\n")

    result = detect_geometry(pdf_path)

    print(f"  Image size: {result['image_size']} px")
    print(f"  Scale: {result['px_to_mm']:.4f} mm/px")
    print(f"  Circles detected: {len(result['circles'])}")
    print(f"  Circle groups: {len(result['circle_groups'])}")

    print(f"\n  Groups (by radius):")
    for g in sorted(result["circle_groups"], key=lambda x: x["count"], reverse=True):
        print(f"    count={g['count']:3d}  r={g['radius_mm']:7.2f} mm  d={g['diameter_mm']:7.2f} mm")

    # Show only groups with realistic hole pattern counts
    print(f"\n  Potential hole patterns (3-30 circles):")
    for g in result["circle_groups"]:
        if 3 <= g["count"] <= 30:
            print(f"    {g['count']} circles  Ø{g['diameter_mm']:.1f} mm  r={g['radius_mm']:.1f} mm")
