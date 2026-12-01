"""
Step 1 — Text Extraction from Engineering Drawing PDFs.

Strategy:
  1. Try direct vector text extraction via PyMuPDF (best quality)
  2. If extracted text is empty or too sparse, fall back to OCR (pytesseract)
  3. Return clean text lines preserving engineering symbols (Ø, ±, etc.)
"""

import fitz
import re
from typing import List

# Minimum number of text lines to consider vector extraction successful
_MIN_VECTOR_LINES = 3


def extract_text_from_pdf(file_path: str, ocr_fallback: bool = True) -> List[str]:
    """
    Extract text from an engineering drawing PDF.

    Attempts vector text extraction first (PyMuPDF).
    Falls back to OCR if vector text is empty or too sparse.

    Args:
        file_path:    Path to the PDF file.
        ocr_fallback: Whether to attempt OCR if vector extraction is weak.

    Returns:
        List of clean, non-empty text lines.
    """
    lines = _extract_vector_text(file_path)

    if len(lines) >= _MIN_VECTOR_LINES:
        return lines

    if ocr_fallback:
        ocr_lines = _extract_ocr_text(file_path)
        if len(ocr_lines) > len(lines):
            return ocr_lines

    return lines


def _extract_vector_text(file_path: str) -> List[str]:
    """
    Extract text directly from PDF vector layer using PyMuPDF.
    Handles both horizontal AND rotated/vertical text.
    Merges fragmented spans (e.g. "Ø" + "50" → "Ø50").
    """
    doc = fitz.open(file_path)
    page = doc[0]
    page_dict = page.get_text("dict")

    # Stage 1: Collect raw spans, separating horizontal from rotated
    horiz_spans = []
    vert_spans = []

    for block in page_dict["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            dx, dy = line.get("dir", (1, 0))
            for span in line["spans"]:
                text = span["text"].strip()
                if not text:
                    continue
                x0, y0, x1, y1 = span["bbox"]
                is_vertical = abs(dx) < 0.5  # vertical or near-vertical

                if is_vertical:
                    vert_spans.append({
                        "text": text,
                        "bbox": [x0, y0, x1, y1],
                        "center_x": (x0 + x1) / 2,
                        "top": min(y0, y1),
                        "bottom": max(y0, y1),
                        "dir_y": dy,
                        "font_size": span.get("size", 0),
                    })
                else:
                    horiz_spans.append({
                        "text": text,
                        "bbox": [x0, y0, x1, y1],
                        "center_y": (y0 + y1) / 2,
                        "left": x0,
                        "right": x1,
                    })

    doc.close()

    # Stage 2A: Merge horizontal spans (existing logic)
    horiz_lines = _merge_horizontal_spans(horiz_spans)

    # Stage 2B: Merge vertical spans into columns
    vert_lines = _merge_vertical_spans(vert_spans)

    # Combine both
    all_lines = horiz_lines + vert_lines

    return _clean_lines(all_lines)


def _merge_horizontal_spans(spans: list) -> List[str]:
    """Merge horizontally adjacent spans on the same line."""
    if not spans:
        return []

    Y_TOL = 3.0
    X_GAP = 15.0

    sorted_spans = sorted(spans, key=lambda s: (s["center_y"], s["left"]))

    lines_groups: list[list[dict]] = []
    current_group = [sorted_spans[0]]

    for span in sorted_spans[1:]:
        if abs(span["center_y"] - current_group[-1]["center_y"]) <= Y_TOL:
            current_group.append(span)
        else:
            lines_groups.append(current_group)
            current_group = [span]
    lines_groups.append(current_group)

    merged_lines = []
    for group in lines_groups:
        group.sort(key=lambda s: s["left"])
        merged_text = group[0]["text"]
        prev_right = group[0]["right"]

        for span in group[1:]:
            gap = span["left"] - prev_right
            if gap <= X_GAP:
                needs_space = gap > 1.5 and not merged_text.endswith(" ")
                merged_text += (" " if needs_space else "") + span["text"]
            else:
                merged_lines.append(merged_text)
                merged_text = span["text"]
            prev_right = span["right"]

        merged_lines.append(merged_text)

    return merged_lines


def _merge_vertical_spans(spans: list) -> List[str]:
    """
    Merge vertically adjacent spans into column-based text lines.
    Vertical text in engineering drawings appears as dimension values,
    GD&T callouts, and annotations along vertical dimension lines.
    """
    if not spans:
        return []

    X_TOL = 5.0   # max horizontal offset to be "same column"
    Y_GAP = 12.0  # max vertical gap to merge within a column

    # Sort by x-position (column), then by y-position (top to bottom)
    # For dir_y < 0 (reading bottom-to-top), reverse the y sort
    sorted_spans = sorted(spans, key=lambda s: (s["center_x"], s["top"]))

    # Group into vertical columns
    columns: list[list[dict]] = []
    current_col = [sorted_spans[0]]

    for span in sorted_spans[1:]:
        if abs(span["center_x"] - current_col[-1]["center_x"]) <= X_TOL:
            current_col.append(span)
        else:
            columns.append(current_col)
            current_col = [span]
    columns.append(current_col)

    merged_lines = []
    for col in columns:
        # Sort by vertical position; if dir_y is negative, read bottom-to-top
        reads_up = any(s.get("dir_y", 0) < -0.5 for s in col)
        col.sort(key=lambda s: s["top"], reverse=reads_up)

        merged_text = col[0]["text"]
        prev_end = col[0]["bottom"] if not reads_up else col[0]["top"]

        for span in col[1:]:
            span_start = span["top"] if not reads_up else span["bottom"]
            gap = abs(span_start - prev_end)

            if gap <= Y_GAP:
                # Guard: don't concatenate two standalone numbers
                if _is_bad_number_merge(merged_text, span["text"]):
                    merged_text += " " + span["text"]
                else:
                    needs_space = gap > 3.0 and not merged_text.endswith(" ")
                    merged_text += (" " if needs_space else "") + span["text"]
            else:
                merged_lines.append(merged_text)
                merged_text = span["text"]

            prev_end = span["bottom"] if not reads_up else span["top"]

        merged_lines.append(merged_text)

    return merged_lines


def _is_bad_number_merge(a: str, b: str, _combined: str = "") -> bool:
    """
    Detect when merging two vertical spans would create a nonsensical number.

    Rule: two standalone numbers should NEVER concatenate into a larger number.
    Only allowed: decimal extension (e.g. "22" + ".5" → "22.5").

    E.g. "80" + "3" = "803" → BAD (two separate dimensions)
         "22" + ".5" = "22.5" → OK (decimal completion)
         "0.08" + "P" → not both numeric, skip
    """
    a_stripped = a.rstrip()
    b_stripped = b.lstrip()

    # Both parts must be numeric for this check to apply
    a_is_num = bool(re.match(r'^[\d.]+$', a_stripped))
    b_is_num = bool(re.match(r'^[\d.]+$', b_stripped))

    if not (a_is_num and b_is_num):
        return False

    try:
        a_val = float(a_stripped)
        b_val = float(b_stripped)
    except ValueError:
        return False

    # ALLOW: decimal extension — "22" + ".5" → "22.5"
    # b starts with "." and is < 1
    if b_stripped.startswith(".") and b_val < 1:
        return False

    # ALLOW: tolerance-style — "0" + ".05" where a is 0
    if a_val == 0 and b_stripped.startswith("."):
        return False

    # Single-digit spans (1 char) are character fragments of a larger number
    # e.g. "1" + "3" + "0" → "130" — always allow these to merge
    a_is_fragment = len(a_stripped.replace(".", "")) <= 1
    b_is_fragment = len(b_stripped.replace(".", "")) <= 1
    if a_is_fragment or b_is_fragment:
        return False

    # BLOCK: two multi-digit numbers concatenating
    # "80" + "3.0" → "803.0" is never valid
    # "130" + "4" → "1304" is never valid
    # Both have 2+ significant digits → they're separate values
    if a_val >= 10 and b_val >= 1:
        return True

    # BLOCK: creates implausibly large value from two real numbers
    try:
        concat_val = float(a_stripped + b_stripped)
        if concat_val > (a_val + b_val) * 5 and concat_val > 500:
            return True
    except ValueError:
        pass

    return False


def _extract_ocr_text(file_path: str) -> List[str]:
    """
    Fall back to OCR using pytesseract on a rendered image of the PDF.
    """
    try:
        import pytesseract
        from PIL import Image
        import io
    except ImportError:
        return []

    doc = fitz.open(file_path)
    page = doc[0]

    # Render at high DPI for better OCR accuracy
    zoom = 3.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat)
    img_bytes = pix.tobytes("png")
    doc.close()

    img = Image.open(io.BytesIO(img_bytes))

    # Convert to grayscale for better OCR
    img = img.convert("L")

    # OCR with engineering-friendly config
    custom_config = r"--oem 3 --psm 6"
    text = pytesseract.image_to_string(img, config=custom_config)

    return _clean_lines(text.splitlines())


def _clean_lines(lines: List[str]) -> List[str]:
    """
    Strip whitespace, remove empty lines, normalize common OCR artifacts.
    """
    cleaned = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Normalize common OCR misreads of Ø
        line = line.replace("0/", "Ø").replace("O/", "Ø")
        # Fix known merged-word patterns from engineering drawings
        line = _fix_merged_words(line)
        cleaned.append(line)
    return cleaned


def _fix_merged_words(line: str) -> str:
    """
    Insert spaces into known merged-word patterns from PDF span merging.
    E.g. "8-HOLESEQUI-SPACED" → "8-HOLES EQUI-SPACED"
    """
    # Number glued to HOLES: "10HOLES" → "10 HOLES"
    line = re.sub(r'(\d)(HOLES)', r'\1 \2', line)
    # HOLES + next word
    line = re.sub(r'HOLES(EQUI|ON|EQ)', r'HOLES \1', line)
    # EQUISPACED / EQUI-SPACED normalization
    line = re.sub(r'EQUISPACED', 'EQUI SPACED', line)
    line = re.sub(r'EQUI-SPACED', 'EQUI SPACED', line)
    # TAP glued to M (thread)
    line = re.sub(r'TAP(M\d)', r'TAP \1', line)
    # ON PCD glued
    line = re.sub(r'(\d)ON PCD', r'\1 ON PCD', line)
    line = re.sub(r'ON PCD(\d)', r'ON PCD \1', line)
    # DEPTH / LENGTH glued to number
    line = re.sub(r'DEPTH(\d)', r'DEPTH \1', line)
    line = re.sub(r'LENGHT(\d)', r'LENGHT \1', line)
    line = re.sub(r'LENGTH(\d)', r'LENGTH \1', line)
    # HOLE glued to DEPTH
    line = re.sub(r'HOLE(DEPTH)', r'HOLE \1', line)
    # NOS glued
    line = re.sub(r'(\d)NOS', r'\1 NOS', line)
    # GROOVES glued
    line = re.sub(r'GROOVES(EQUI)', r'GROOVES \1', line)
    # AT glued to number
    line = re.sub(r'AT(\d)', r'AT \1', line)
    # DIMN glued
    line = re.sub(r'DIMN(\S)', r'DIMN \1', line)
    # MARK glued
    line = re.sub(r'MARK(ADDED)', r'MARK \1', line)
    line = re.sub(r'ADDED(ON)', r'ADDED \1', line)
    # POSITION glued to TOL
    line = re.sub(r'POSITION(TOL)', r'POSITION \1', line)
    # CONCENTRICITY glued to value
    line = re.sub(r'CONCENTRICITY(\d)', r'CONCENTRICITY \1', line)
    return line


# ─── Test block ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys

    pdf_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"
    print(f"\n{'='*60}")
    print(f"  Extracting text from: {pdf_path}")
    print(f"{'='*60}\n")

    lines = extract_text_from_pdf(pdf_path)

    if not lines:
        print("  [!] No text extracted. Check if PDF has vector text or try OCR.")
    else:
        print(f"  Found {len(lines)} text lines:\n")
        for i, line in enumerate(lines, 1):
            # Flag lines with engineering symbols
            flags = []
            if "Ø" in line or "ø" in line:
                flags.append("DIA")
            if "±" in line:
                flags.append("TOL")
            if re.search(r"M\d+", line):
                flags.append("THR")
            if re.search(r"R\d+", line):
                flags.append("RAD")

            tag = f"  [{','.join(flags)}]" if flags else ""
            print(f"  {i:3d}. {line}{tag}")

    # Quick validation summary
    print(f"\n{'='*60}")
    all_text = " ".join(lines)
    checks = {
        "Ø (diameter)": "Ø" in all_text or "ø" in all_text,
        "± (tolerance)": "±" in all_text,
        "Numbers present": bool(re.search(r"\d{2,}", all_text)),
        "Words readable": bool(re.search(r"[A-Z]{3,}", all_text)),
    }
    print("  Validation:")
    for check, passed in checks.items():
        status = "PASS" if passed else "FAIL"
        print(f"    [{status}] {check}")
    print(f"{'='*60}\n")
