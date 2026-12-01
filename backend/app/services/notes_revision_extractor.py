"""
Step 6 — Notes and Revision block extraction & comparison.

Extracts:
  - NOTE block (manufacturing instructions)
  - REVISION block (engineering change log)

Compares between master and user drawings for changes.
"""

import re

from .text_extractor import extract_text_entities, merge_text_spans

# ---------------------------------------------------------------------------
# Step 6.1 — Extract notes block
# ---------------------------------------------------------------------------

# Spatial bounds (PDF points) — notes are bottom-right, x > 2600
_NOTES_MIN_X = 2600.0
_NOTES_MIN_Y = 1900.0
_NOTES_MAX_Y = 2200.0


def extract_notes(merged_spans: list[dict]) -> list[str]:
    """Extract the NOTE block from merged text spans.

    Detects 'NOTE' header, then captures all text below it
    within the notes region until the block ends.

    Returns:
        List of note strings (one per numbered note), cleaned up.
    """
    # Collect spans in the notes region, sorted by Y then X
    note_spans = []
    for s in merged_spans:
        cx, cy = s["center"]
        if cx > _NOTES_MIN_X and _NOTES_MIN_Y < cy < _NOTES_MAX_Y:
            note_spans.append(s)

    note_spans.sort(key=lambda s: (s["center"][1], s["bbox"][0]))

    # Find the NOTE header
    start_idx = None
    for i, s in enumerate(note_spans):
        if "NOTE" in s["text"].upper():
            start_idx = i
            break

    if start_idx is None:
        return []

    # Merge spans on same Y line, then collect lines after header
    raw_lines = _merge_spans_to_lines(note_spans[start_idx + 1:])

    # Parse into numbered notes
    notes = _parse_numbered_notes(raw_lines)
    return notes


# ---------------------------------------------------------------------------
# Step 6.2 — Extract revision block
# ---------------------------------------------------------------------------

# Revision block is top-right, x > 2700, y < 200
_REV_MIN_X = 2700.0
_REV_MAX_Y = 200.0
_REV_HEADER_Y = 60.0  # everything above this is column headers


def extract_revision_entries(merged_spans: list[dict]) -> list[dict]:
    """Extract revision entries from the revision block.

    Returns:
        List of dicts:
            - "revision": revision letter (A, B, etc.)
            - "eco": ECO number
            - "date": date string
            - "changes": list of change description strings
    """
    # Collect spans in revision region
    rev_spans = []
    for s in merged_spans:
        cx, cy = s["center"]
        if cx > _REV_MIN_X and cy < _REV_MAX_Y and cy > _REV_HEADER_Y:
            rev_spans.append(s)

    rev_spans.sort(key=lambda s: (s["center"][1], s["bbox"][0]))

    if not rev_spans:
        return []

    # Merge into lines
    raw_lines = _merge_spans_to_lines(rev_spans)

    # Parse revision entries
    return _parse_revision_entries(raw_lines)


def extract_revision_changes(merged_spans: list[dict]) -> list[str]:
    """Extract just the change descriptions from the revision block.

    Returns flat list of change strings like:
        'CHAMFER 4X45° WAS 2X45°'
        'DIMN 100H8 DIMN DELETED'
        'POSITION TOL 0.15 WAS 0.2 ON DIA 22.5'
    """
    entries = extract_revision_entries(merged_spans)
    changes = []
    for entry in entries:
        changes.extend(entry.get("changes", []))
    changes = [_scrub_revision_change(c) for c in changes]
    changes = _stitch_orphan_dimension_tails(changes)
    return _split_compound_changes(changes)


_DATE_RE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./]\d{2,4}\b")
_ECO_RE = re.compile(r"\bCA-\d{2}-\d+(?:[A-Z]\d+(?:,\s*[A-Z]\d+)*)?\b")
_TRAILING_CODE_RE = re.compile(r"\b(?:PG|VP|MS|CHD|DRN|APPD|AD)\b\.?")


def _scrub_revision_change(text: str) -> str:
    """Strip date stamps, ECO codes, and approver-initial fragments
    that landed inside a revision change line."""
    t = text
    t = _DATE_RE.sub("", t)
    t = _ECO_RE.sub("", t)
    t = _TRAILING_CODE_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip(" ,;:")
    return t


def _stitch_orphan_dimension_tails(changes: list[str]) -> list[str]:
    """Stitch a leading bare dimension token onto the previous change.

    Example before:
        ['POSITION TOL 0.15 WAS 0.2 ON DIA',
         '22.5, CONCENTRICITY 0.35 WAS 0.4 ON DIA 155, ...']

    The '22.5,' is actually the trailing dimension reference of the
    POSITION TOL line that wrapped onto the next visual row. After
    stitching:
        ['POSITION TOL 0.15 WAS 0.2 ON DIA 22.5',
         'CONCENTRICITY 0.35 WAS 0.4 ON DIA 155, ...']
    """
    out = []
    leading_dim = re.compile(r"^(\d+(?:\.\d+)?)\s*[,;]\s*(.+)$")
    ends_in_dia = re.compile(r"\bON\s+DIA\s*$", re.IGNORECASE)
    for c in changes:
        m = leading_dim.match(c)
        if m and out and ends_in_dia.search(out[-1]):
            dim, rest = m.group(1), m.group(2)
            out[-1] = (out[-1] + " " + dim).strip()
            out.append(rest.strip())
        else:
            out.append(c)
    return out


def _split_compound_changes(changes: list[str]) -> list[str]:
    """Split a single revision line that bundles multiple distinct changes.

    OCR sometimes joins consecutive revision lines together, e.g.

        '22.5, CONCENTRICITY 0.35 WAS 0.4 ON DIA 155,
         CONCENTRICITY 0.08 WAS 0.06 ON DIA 334.6'

    which is actually three changes:
        - POSITION TOL ... ON DIA 22.5 (the leading '22.5,' is the
          tail of the previous line)
        - CONCENTRICITY 0.35 WAS 0.4 ON DIA 155
        - CONCENTRICITY 0.08 WAS 0.06 ON DIA 334.6

    Splits on ',' before tolerance/concentricity/position keywords and on
    'AND'/'&' between dimension references.
    """
    out = []
    splitter = re.compile(
        r",\s*(?=(?:CONCENTRICITY|POSITION|RUNOUT|TOL\b|TOLERANCE|"
        r"PARALLELISM|PERPENDICULARITY|FLATNESS|CIRCULARITY))",
        re.IGNORECASE,
    )
    for c in changes:
        parts = splitter.split(c)
        for p in parts:
            p = p.strip().rstrip(",").strip()
            if p:
                out.append(p)
    return out


# ---------------------------------------------------------------------------
# Step 6.3 — Notes comparison
# ---------------------------------------------------------------------------


def normalize_note(text: str) -> str:
    """Normalize note text for comparison."""
    t = text.upper().strip()
    # Remove punctuation noise
    t = re.sub(r"[.,;:!]", "", t)
    # Collapse whitespace
    t = re.sub(r"\s+", " ", t)
    return t


def compare_notes(master_notes: list[str],
                  user_notes: list[str]) -> dict:
    """Compare notes between master and user.

    Returns:
        {
            "missing": notes in master but not user,
            "new": notes in user but not master,
            "match_count": number of matching notes,
        }
    """
    m_norm = {normalize_note(n): n for n in master_notes}
    u_norm = {normalize_note(n): n for n in user_notes}

    m_keys = set(m_norm.keys())
    u_keys = set(u_norm.keys())

    missing = [m_norm[k] for k in (m_keys - u_keys)]
    new = [u_norm[k] for k in (u_keys - m_keys)]

    return {
        "missing": missing,
        "new": new,
        "match_count": len(m_keys & u_keys),
    }


# ---------------------------------------------------------------------------
# Step 6.4 — Revision change classification
# ---------------------------------------------------------------------------


def classify_revision_change(text: str) -> str:
    """Classify a single revision change entry by severity."""
    t = text.upper()

    # Highest priority: explicit critical mark addition
    # ('CITICAL' is a recurring typo in real revision blocks)
    if ("CRITICAL" in t or "CITICAL" in t) and "MARK" in t:
        return "CRITICAL"

    # CRITICAL: tolerance, GD&T, fit changes
    if any(kw in t for kw in [
        "TOL", "CONCENTRICITY", "POSITION", "RUNOUT",
        "P-Q", "DATUM", "H7", "H8", "H6", "R7", "R6",
    ]):
        return "CRITICAL"

    # CRITICAL: deleted/removed controlled features
    if "DELETED" in t and any(kw in t for kw in ["DIMN", "DIM ", "TOL"]):
        return "CRITICAL"

    # MAJOR: dimension, geometry changes
    if any(kw in t for kw in [
        "DIMN", "DIM ", "CHAMFER", "RADIUS", "DIAMETER",
        "DELETED", "ADDED", "CHANGED",
    ]):
        return "MAJOR"

    # MINOR: notes, formatting
    if any(kw in t for kw in ["NOTE"]):
        return "MINOR"

    return "MAJOR"  # default for unrecognized changes


def classify_all_revisions(changes: list[str]) -> list[dict]:
    """Classify all revision changes.

    Returns list of {"text": ..., "severity": ...} dicts.
    """
    return [
        {"text": c, "severity": classify_revision_change(c)}
        for c in changes
    ]


def classify_note_change(note: str) -> str:
    """Classify severity of a changed note."""
    t = note.upper()
    if any(kw in t for kw in [
        "NOT PERMISSIBLE", "MUST", "SHALL NOT", "MANDATORY",
    ]):
        return "CRITICAL"
    return "MINOR"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_Y_LINE_TOL = 5.0  # points — spans within this Y gap = same line


def _merge_spans_to_lines(spans: list[dict]) -> list[str]:
    """Merge spans into text lines based on Y proximity."""
    if not spans:
        return []

    lines = []
    current_y = spans[0]["center"][1]
    current_texts = [spans[0]["text"]]

    for s in spans[1:]:
        cy = s["center"][1]
        if abs(cy - current_y) <= _Y_LINE_TOL:
            current_texts.append(s["text"])
        else:
            lines.append(" ".join(current_texts))
            current_y = cy
            current_texts = [s["text"]]

    lines.append(" ".join(current_texts))
    return lines


def _fix_glued_text(text: str) -> str:
    """Fix common glued-word patterns in notes/revision text."""
    t = text
    # Insert space before uppercase after lowercase or digit
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", t)
    # Common glued patterns
    t = re.sub(r"(\d)(WAS)", r"\1 \2", t)
    t = re.sub(r"(WAS)(\d)", r"\1 \2", t)
    t = re.sub(r"(TOL)(\d)", r"\1 \2", t)
    t = re.sub(r"(ON)(DIA|DIMN)", r"\1 \2", t)
    t = re.sub(r"(DIMN)(\d)", r"\1 \2", t)
    t = re.sub(r"(MARK)(ADDED)", r"\1 \2", t)
    t = re.sub(r"(ADDED)(ON)", r"\1 \2", t)
    t = re.sub(r"(POSITION)(TOL)", r"\1 \2", t)
    t = re.sub(r"(CONCENTRICITY)(\d)", r"\1 \2", t)
    t = re.sub(r"(CASTING)(TO)", r"\1 \2", t)
    t = re.sub(r"(TOBE)", "TO BE", t)
    t = re.sub(r"(NOTPERMISSIBLE)", "NOT PERMISSIBLE", t)
    t = re.sub(r"(ALLUNSPECIFIED)", "ALL UNSPECIFIED", t)
    t = re.sub(r"(DONOTSCALE)", "DO NOT SCALE", t)
    t = re.sub(r"(OILONMACHINED)", "OIL ON MACHINED", t)
    t = re.sub(r"(EDGESAND)", "EDGES AND", t)
    t = re.sub(r"(SURFACESAND)", "SURFACES AND", t)
    t = re.sub(r"(AREINRa)", "ARE IN Ra", t)
    t = re.sub(r"(ASKIF)", "ASK IF", t)
    t = re.sub(r"(INDOUBT)", "IN DOUBT", t)
    t = re.sub(r"(ALLSHARP)", "ALL SHARP", t)
    t = re.sub(r"(CASTINGDRAFTANGLETO)", "CASTING DRAFT ANGLE TO", t)
    t = re.sub(r"(CASTINGTOINCORPORATE)", "CASTING TO INCORPORATE", t)
    t = re.sub(r"(RADIITO)", "RADII TO", t)
    t = re.sub(r"(CITICAL)", "CRITICAL", t)  # typo in drawing
    # Collapse multiple spaces
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _parse_numbered_notes(lines: list[str]) -> list[str]:
    """Parse lines into numbered note entries, fixing glued text."""
    notes = []
    current = ""

    for line in lines:
        line = _fix_glued_text(line)
        # Check if line starts with a number (new note)
        if re.match(r"^\d+[\.\)]?\s*", line):
            if current:
                notes.append(current.strip())
            # Strip the number prefix
            current = re.sub(r"^\d+[\.\)]?\s*", "", line)
        else:
            current += " " + line

    if current:
        notes.append(current.strip())

    return notes


def _parse_revision_entries(lines: list[str]) -> list[dict]:
    """Parse revision block lines into structured entries."""
    entries = []
    current_entry = None

    for line in lines:
        line = _fix_glued_text(line)

        # Check for ECO/date line (new revision start)
        # Pattern: starts with ECO number like CA-24-...
        eco_match = re.search(r"(CA-\d{2}-\d+)", line)
        date_match = re.search(r"(\d{2}[./]\d{2}[./]\d{2,4})", line)

        if "NEW DRAWING RELEASE" in line.upper():
            if current_entry:
                entries.append(current_entry)
            current_entry = {
                "revision": "A",
                "eco": eco_match.group(1) if eco_match else "",
                "date": date_match.group(1) if date_match else "",
                "changes": ["NEW DRAWING RELEASE"],
            }
            continue

        # Numbered change entry (1. CHAMFER..., 2. DIMN...)
        change_match = re.match(r"^\d+[\.\)]?\s*(.+)", line)
        if change_match and current_entry:
            current_entry["changes"].append(change_match.group(1).strip())
            continue

        # ECO line = new revision
        if eco_match and not change_match:
            if current_entry:
                entries.append(current_entry)
            # Try to find revision letter
            rev_letter = ""
            letter_match = re.match(r"^([A-Z])\s", line)
            if letter_match:
                rev_letter = letter_match.group(1)
            current_entry = {
                "revision": rev_letter,
                "eco": eco_match.group(1),
                "date": date_match.group(1) if date_match else "",
                "changes": [],
            }
            # The same physical line may also carry an inline numbered
            # change after the ECO (e.g. "B CA-25-... 4. POSITION TOL
            # 0.15 WAS 0.2 ON DIA"). Extract any "<n>. <change>" segment
            # and attach it to the new revision.
            inline = re.search(r"\b\d+[\.\)]\s*([A-Z][^0-9]*?(?:\d[^A-Z]*)*)", line)
            if inline:
                tail = line[inline.start():].strip()
                tail = re.sub(r"^\d+[\.\)]\s*", "", tail)
                if tail:
                    current_entry["changes"].append(tail)
            continue

        # Continuation of previous change
        if current_entry and current_entry["changes"] and line.strip():
            current_entry["changes"][-1] += " " + line.strip()

    if current_entry:
        entries.append(current_entry)

    return entries


# ---------------------------------------------------------------------------
# Convenience: full extraction from PDF
# ---------------------------------------------------------------------------


def extract_notes_from_pdf(pdf_path: str) -> list[str]:
    """Extract notes from a PDF file."""
    spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(spans)
    return extract_notes(merged)


def extract_revisions_from_pdf(pdf_path: str) -> list[dict]:
    """Extract revision entries from a PDF file."""
    spans = extract_text_entities(pdf_path)
    merged = merge_text_spans(spans)
    return extract_revision_entries(merged)


# ---------------------------------------------------------------------------
# CLI test entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    master_path = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"
    user_path = sys.argv[2] if len(sys.argv) > 2 else "CAD_drwaings/user_modified.pdf"

    for label, path in [("MASTER", master_path), ("USER", user_path)]:
        print(f"\n{'='*70}")
        print(f"  {label}: {path}")
        print(f"{'='*70}")

        spans = extract_text_entities(path)
        merged = merge_text_spans(spans)

        # Notes
        notes = extract_notes(merged)
        print(f"\n  NOTES ({len(notes)}):")
        for i, n in enumerate(notes, 1):
            print(f"    {i}. {n}")

        # Revisions
        revisions = extract_revision_entries(merged)
        print(f"\n  REVISIONS ({len(revisions)}):")
        for rev in revisions:
            print(f"    Rev {rev['revision']}: {rev['eco']} ({rev['date']})")
            for c in rev["changes"]:
                sev = classify_revision_change(c)
                print(f"      [{sev:8s}] {c}")

    # Compare notes
    print(f"\n{'='*70}")
    print(f"  NOTES COMPARISON")
    print(f"{'='*70}")

    m_spans = extract_text_entities(master_path)
    m_merged = merge_text_spans(m_spans)
    u_spans = extract_text_entities(user_path)
    u_merged = merge_text_spans(u_spans)

    m_notes = extract_notes(m_merged)
    u_notes = extract_notes(u_merged)
    diff = compare_notes(m_notes, u_notes)

    print(f"\n  Matching notes: {diff['match_count']}")
    if diff["missing"]:
        print(f"  Missing from user ({len(diff['missing'])}):")
        for n in diff["missing"]:
            sev = classify_note_change(n)
            print(f"    [{sev}] {n}")
    if diff["new"]:
        print(f"  New in user ({len(diff['new'])}):")
        for n in diff["new"]:
            sev = classify_note_change(n)
            print(f"    [{sev}] {n}")
    if not diff["missing"] and not diff["new"]:
        print(f"  No note changes detected.")

    # Classify revision changes
    print(f"\n{'='*70}")
    print(f"  REVISION CHANGE SUMMARY")
    print(f"{'='*70}")

    m_changes = extract_revision_changes(m_merged)
    classified = classify_all_revisions(m_changes)

    counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0}
    for c in classified:
        counts[c["severity"]] += 1

    print(f"\n  CRITICAL: {counts['CRITICAL']}")
    print(f"  MAJOR:    {counts['MAJOR']}")
    print(f"  MINOR:    {counts['MINOR']}")

    print(f"\n{'='*70}\n")
