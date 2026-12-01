"""
pdf_export.py
Generates a client-ready PDF comparison report using PyMuPDF (fitz).
No external dependencies beyond what is already installed.
"""

from __future__ import annotations

import io
from datetime import datetime
from typing import Any

import fitz  # PyMuPDF

# ─── DESIGN TOKENS ────────────────────────────────────────────────────────────

PAGE_W, PAGE_H = 595, 842          # A4 portrait
MARGIN_X       = 50
MARGIN_TOP     = 60
MARGIN_BOTTOM  = 40
COL_W          = PAGE_W - MARGIN_X * 2

# Colors (r, g, b)  0-1 range
C_BG        = (0.06, 0.06, 0.07)   # near-black background
C_SURFACE   = (0.11, 0.11, 0.13)   # card background
C_BORDER    = (0.20, 0.20, 0.22)   # subtle border
C_PRIMARY   = (0.68, 0.78, 1.00)   # brand blue
C_TEXT      = (0.88, 0.88, 0.90)   # body text
C_MUTED     = (0.52, 0.52, 0.56)   # secondary text
C_CRITICAL  = (0.94, 0.27, 0.27)   # red
C_MAJOR     = (0.98, 0.45, 0.09)   # orange
C_MINOR     = (0.92, 0.70, 0.03)   # yellow
C_GREEN     = (0.06, 0.73, 0.51)   # pass green
C_WHITE     = (1.00, 1.00, 1.00)

SEV_COLOR = {"critical": C_CRITICAL, "major": C_MAJOR, "minor": C_MINOR}


# ─── DRAWING HELPERS ──────────────────────────────────────────────────────────

def _rect(page, x, y, w, h, fill=None, stroke=None, stroke_width=0.5, radius=4):
    r = fitz.Rect(x, y, x + w, y + h)
    kw: dict[str, Any] = {"fill": fill, "color": stroke, "width": stroke_width}
    if radius:
        page.draw_rect(r, **kw)
    else:
        page.draw_rect(r, **kw)


def _text(page, x, y, text, size=9, color=C_TEXT, bold=False):
    font = "hebo" if bold else "helv"
    page.insert_text((x, y), text, fontname=font, fontsize=size, color=color)


def _wrapped_text(page, x, y, text, max_width, size=8.5, color=C_TEXT, line_height=13):
    """Insert text wrapping at max_width. Returns final y position."""
    words     = str(text).split()
    line      = ""
    cur_y     = y
    avg_char_w = size * 0.52           # rough character width estimate

    for word in words:
        candidate = f"{line} {word}".strip()
        if len(candidate) * avg_char_w > max_width and line:
            _text(page, x, cur_y, line, size=size, color=color)
            cur_y += line_height
            line   = word
        else:
            line = candidate

    if line:
        _text(page, x, cur_y, line, size=size, color=color)
        cur_y += line_height

    return cur_y


def _hline(page, x, y, w, color=C_BORDER, width=0.5):
    page.draw_line((x, y), (x + w, y), color=color, width=width)


# ─── PAGE FACTORY ─────────────────────────────────────────────────────────────

class ReportBuilder:
    def __init__(self):
        self.doc   = fitz.open()
        self._page = None
        self._y    = MARGIN_TOP
        self._new_page()

    def _new_page(self):
        self._page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        # Background fill
        self._page.draw_rect(
            fitz.Rect(0, 0, PAGE_W, PAGE_H),
            fill=C_BG, color=None,
        )
        self._y = MARGIN_TOP

    def _check_space(self, needed: int):
        if self._y + needed > PAGE_H - MARGIN_BOTTOM:
            self._footer()
            self._new_page()

    def _footer(self):
        _hline(self._page, MARGIN_X, PAGE_H - MARGIN_BOTTOM, COL_W, color=C_BORDER)
        _text(
            self._page, MARGIN_X, PAGE_H - MARGIN_BOTTOM + 12,
            f"VE Commercial Vehicles Ltd  ·  Generated {datetime.now().strftime('%d %b %Y %H:%M')}",
            size=7, color=C_MUTED,
        )
        _text(
            self._page, PAGE_W - MARGIN_X - 60, PAGE_H - MARGIN_BOTTOM + 12,
            f"Page {self.doc.page_count}",
            size=7, color=C_MUTED,
        )

    # ── Public building blocks ─────────────────────────────────────────────

    def header(self, title: str, subtitle: str = ""):
        p = self._page
        # Blue accent bar
        p.draw_rect(fitz.Rect(MARGIN_X, self._y, MARGIN_X + 4, self._y + 40), fill=C_PRIMARY, color=None)
        _text(p, MARGIN_X + 12, self._y + 16, title,    size=18, color=C_WHITE,   bold=True)
        if subtitle:
            _text(p, MARGIN_X + 12, self._y + 31, subtitle, size=8.5, color=C_MUTED)
        self._y += 52
        _hline(p, MARGIN_X, self._y, COL_W, color=C_PRIMARY, width=0.8)
        self._y += 10

    def summary_row(self, summary: dict):
        self._check_space(56)
        p     = self._page
        cards = [
            ("TOTAL",    str(summary["total_changes"]), C_PRIMARY),
            ("CRITICAL", str(summary["critical"]),      C_CRITICAL),
            ("MAJOR",    str(summary["major"]),         C_MAJOR),
            ("MINOR",    str(summary["minor"]),         C_MINOR),
        ]
        card_w = (COL_W - 9) / 4
        cx     = MARGIN_X
        for label, value, color in cards:
            _rect(p, cx, self._y, card_w, 44, fill=C_SURFACE, stroke=color, stroke_width=0.6)
            _text(p, cx + card_w / 2 - len(value) * 5, self._y + 20, value, size=18, color=color, bold=True)
            _text(p, cx + card_w / 2 - len(label) * 3, self._y + 36, label, size=7,  color=C_MUTED)
            cx += card_w + 3
        self._y += 54

    def section_heading(self, text: str, color=C_PRIMARY):
        self._check_space(28)
        p = self._page
        _rect(p, MARGIN_X, self._y, COL_W, 20, fill=(*color, 0.12), stroke=color, stroke_width=0.5)  # type: ignore[arg-type]
        _text(p, MARGIN_X + 8, self._y + 14, text.upper(), size=8, color=color, bold=True)
        self._y += 26

    def change_item(self, item: dict, color):
        # Estimate height: badge row (16) + wrapped description (~13 per line)
        desc        = item.get("description", "")
        avg_char_w  = 8.5 * 0.52
        chars_wide  = int((COL_W - 28) / avg_char_w)
        lines       = max(1, -(-len(desc) // chars_wide))  # ceiling div
        item_h      = 18 + lines * 14

        self._check_space(item_h + 6)
        p  = self._page
        bx = MARGIN_X

        # Left severity strip
        p.draw_rect(fitz.Rect(bx, self._y, bx + 3, self._y + item_h), fill=color, color=None)

        # Feature badge
        feat_label = item.get("feature", "").upper()
        _rect(p, bx + 8, self._y + 4, len(feat_label) * 5.5 + 8, 12,
              fill=(*color, 0.15), stroke=color, stroke_width=0.4)   # type: ignore[arg-type]
        _text(p, bx + 12, self._y + 14, feat_label, size=6.5, color=color, bold=True)

        # change_type tag
        ct_x = bx + len(feat_label) * 5.5 + 24
        _text(p, ct_x, self._y + 14, item.get("change_type", ""), size=6.5, color=C_MUTED)

        # Region ID reference (if available)
        region_id = item.get("region_id")
        if region_id:
            rid_x = ct_x + len(item.get("change_type", "")) * 4 + 12
            _text(p, rid_x, self._y + 14, f"[{region_id}]", size=6, color=(*color, 0.6))  # type: ignore[arg-type]

        # Description
        self._y = _wrapped_text(
            p, bx + 8, self._y + 22, desc,
            max_width=COL_W - 16, size=8, color=C_TEXT, line_height=13,
        ) + 6

    def spacer(self, h: int = 8):
        self._y += h

    def no_changes(self):
        self._check_space(36)
        p = self._page
        _rect(p, MARGIN_X, self._y, COL_W, 28, fill=(0.04, 0.30, 0.20), stroke=C_GREEN, stroke_width=0.5)
        _text(p, MARGIN_X + 12, self._y + 18, "✓  No differences found — drawings match", size=9, color=C_GREEN, bold=True)
        self._y += 36

    def build(self) -> bytes:
        self._footer()
        buf = io.BytesIO()
        self.doc.save(buf)
        self.doc.close()
        return buf.getvalue()


# ─── PUBLIC API ───────────────────────────────────────────────────────────────

def build_single_pdf(report: dict, part_id: str = "") -> bytes:
    """
    Generate PDF from a single /api/compare report.

    report – { summary, report: { critical[], major[], minor[] }, text_report? }
    """
    rb      = ReportBuilder()
    summary = report["summary"]
    grouped = report.get("report", {})
    ts      = datetime.now().strftime("%d %b %Y  %H:%M")
    subtitle = f"Part: {part_id}  ·  {ts}" if part_id else ts

    rb.header("CAD Drawing Comparison Report", subtitle)
    rb.summary_row(summary)
    rb.spacer(8)

    has_any = summary["total_changes"] > 0
    if not has_any:
        rb.no_changes()
    else:
        for sev in ("critical", "major", "minor"):
            items = grouped.get(sev, [])
            if not items:
                continue
            rb.section_heading(f"{sev} changes  ({len(items)})", color=SEV_COLOR[sev])
            for item in items:
                rb.change_item(item, color=SEV_COLOR[sev])
            rb.spacer(6)

    return rb.build()


def build_batch_pdf(batch: dict) -> bytes:
    """
    Generate PDF from a /api/compare/batch response.

    batch – { summary, parts, analytics }
    """
    from app.services.report_generator import generate_report

    rb      = ReportBuilder()
    summary = batch["summary"]
    ts      = datetime.now().strftime("%d %b %Y  %H:%M")

    rb.header("Batch CAD Comparison Report", f"{summary['total_parts']} parts  ·  {ts}")
    rb.summary_row(summary)
    rb.spacer(6)

    # Analytics — critical parts list
    analytics = batch.get("analytics", {})
    cp = analytics.get("critical_parts", [])
    if cp:
        rb.section_heading("Critical Parts Requiring Attention", color=C_CRITICAL)
        for pid in cp:
            rb.change_item({"feature": "part", "change_type": "critical", "description": pid}, color=C_CRITICAL)
        rb.spacer(6)

    # Per-part detail
    for part in batch.get("parts", []):
        rb.section_heading(f"Part: {part['id']}", color=C_PRIMARY)
        raw_changes = {"summary": part["summary"], "changes": part["changes"]}
        report      = generate_report(raw_changes)
        grouped     = report.get("report", {})

        if part["summary"]["total_changes"] == 0:
            rb.no_changes()
        else:
            for sev in ("critical", "major", "minor"):
                items = grouped.get(sev, [])
                for item in items:
                    rb.change_item(item, color=SEV_COLOR[sev])

        rb.spacer(10)

    return rb.build()
