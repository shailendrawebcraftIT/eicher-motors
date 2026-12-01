import re
import logging

logger = logging.getLogger(__name__)


def parse_tolerance(text):
    """
    Parse tolerance notation from dimension text.

    Supports:
    - ± notation: "130 ±0.2" → {"type": "plus_minus", "plus": 0.2, "minus": 0.2}
    - Limit notation: "130 +0.1/-0.05" → {"type": "limit", "plus": 0.1, "minus": 0.05}
    - ISO fit notation: "130 H8" → {"type": "fit", "fit_code": "H8"}

    Args:
        text: Dimension text (e.g., "130 ±0.2", "Ø22.5 +0.2/0")

    Returns:
        dict with tolerance info or None if no tolerance found
    """
    # ± tolerance (e.g., "130 ±0.2", "±0.15")
    pm_match = re.search(r'±\s*(\d+\.?\d*)', text)
    if pm_match:
        tol_val = float(pm_match.group(1))
        return {
            "type": "plus_minus",
            "plus": tol_val,
            "minus": tol_val
        }

    # Limit tolerance (e.g., "+0.1/-0.05", "+0.2/0")
    limit_match = re.search(r'\+(\d+\.?\d*)/[-]?(\d+\.?\d*)', text)
    if limit_match:
        plus_val = float(limit_match.group(1))
        minus_val = float(limit_match.group(2))
        return {
            "type": "limit",
            "plus": plus_val,
            "minus": minus_val
        }

    # ISO fit tolerance (e.g., "H8", "h7", "H11")
    fit_match = re.search(r'([Hh]\d+|[A-Za-z]\d+)', text)
    if fit_match:
        fit_code = fit_match.group(1)
        return {
            "type": "fit",
            "fit_code": fit_code.upper()
        }

    return None


def extract_dimensions(text_blocks):
    """
    Extract numeric dimensions with tolerance from OCR text blocks.

    Args:
        text_blocks: List of OCR text blocks with structure:
                     [{"text": "130 ±0.2", "x": 100, "y": 200, "w": 30, "h": 15}, ...]

    Returns:
        List of dimension features with pixel coordinates and tolerance info
    """
    dimensions = []

    for text in text_blocks:
        content = text.get("text", "").strip()

        if not content:
            continue

        # ── PRE-FILTER: Skip text blocks that are clearly NOT dimensions ──
        # Skip long text (sentences, notes, revision descriptions)
        if len(content) > 30:
            continue

        # Skip text with many alphabetic characters (notes, labels, descriptions)
        alpha_count = sum(1 for c in content if c.isalpha())
        digit_count = sum(1 for c in content if c.isdigit())
        if alpha_count > 6 and alpha_count > digit_count:
            continue

        # Skip date-like patterns (DD/MM/YY, DD.MM.YY)
        if re.match(r'^\d{1,2}[/.]\d{1,2}[/.]\d{2,4}$', content):
            continue

        # Skip part numbers / document codes (contain dashes with letters)
        if re.match(r'^[A-Z]{1,3}-\d', content):
            continue

        # Skip "SECTION X-X" labels
        if 'SECTION' in content.upper():
            continue

        # Try to parse tolerance first (before extracting value)
        tolerance = parse_tolerance(content)

        # Match dimensions with optional prefix and tolerance
        # Patterns: Ø130, R5, 22.5, M8x1.25, 130 ±0.2
        matches = re.findall(r'([ØRM]?)(\d+\.?\d*)', content)

        for prefix, num_str in matches:
            try:
                value = float(num_str)

                # Filter OCR noise - skip invalid/suspicious values
                if value < 0.1:  # Very small numbers (likely noise)
                    continue
                if value == 0.0 or value == 0:  # Zero values (OCR misreads like "O" as "0")
                    continue
                if prefix == "R" and value < 1:  # Radii less than 1mm are usually misreads
                    continue

                # Determine dimension type based on prefix
                dim_type = "dimension"
                if prefix == "Ø":
                    dim_type = "diameter"
                elif prefix == "R":
                    dim_type = "radius"
                elif prefix == "M":
                    dim_type = "thread"

                # Use center of text box for position
                # Text entities from PyMuPDF have "center" [cx, cy] and "bbox" [x0,y0,x1,y1]
                center = text.get("center")
                bbox = text.get("bbox")
                if center:
                    x_px = center[0]
                    y_px = center[1]
                elif bbox:
                    x_px = (bbox[0] + bbox[2]) / 2
                    y_px = (bbox[1] + bbox[3]) / 2
                else:
                    x_px = text.get("x", 0) + text.get("w", 0) / 2
                    y_px = text.get("y", 0) + text.get("h", 0) / 2

                dim_feature = {
                    "type": dim_type,
                    "value": value,
                    "x_px": x_px,
                    "y_px": y_px,
                    "text": content  # Keep original text for debugging
                }

                # Add tolerance if found
                if tolerance:
                    dim_feature["tolerance"] = tolerance

                dimensions.append(dim_feature)

            except ValueError:
                # Skip if conversion fails
                continue

    logger.info(f"Extracted {len(dimensions)} dimensions from {len(text_blocks)} text blocks")

    return dimensions
