"""
Pipeline Tracer — Full trace-level debug for the comparison pipeline.

Follows every feature through extraction → parsing → grouping → matching → filtering.
Answers: "Where did this change get lost?"

Usage:
    python pipeline_tracer.py Master.pdf user_modified.pdf
"""

import sys
import re
from typing import List

sys.path.insert(0, "/app")

import fitz
from app.services.pdf_text_extractor import extract_text_from_pdf
from app.services.feature_extractor import extract_features
from app.services.gdt_extractor import extract_gdt
from app.services.tolerance_extractor import extract_tolerances
from app.services.plain_dimension_extractor import extract_plain_dimensions
from app.services.feature_grouper import group_features
from app.services.feature_normalizer import normalize_features
from app.services.feature_comparator import compare_features


def trace_pipeline(master_path: str, user_path: str):
    """Run full pipeline with trace logging at every stage."""

    print(f"\n{'='*70}")
    print(f"  PIPELINE TRACE")
    print(f"  Master: {master_path}")
    print(f"  User:   {user_path}")
    print(f"{'='*70}")

    m_result = _trace_extraction(master_path, "MASTER")
    u_result = _trace_extraction(user_path, "USER")

    _trace_comparison(m_result, u_result)


def _trace_extraction(pdf_path: str, label: str) -> dict:
    """Trace extraction pipeline for a single PDF."""

    print(f"\n{'─'*70}")
    print(f"  [{label}] {pdf_path}")
    print(f"{'─'*70}")

    # ── Stage 1: Raw span analysis ───────────────────────────────────
    doc = fitz.open(pdf_path)
    page = doc[0]
    pw, ph = page.rect.width, page.rect.height
    page_dict = page.get_text("dict")

    horiz_count = 0
    rotated_count = 0
    region_counts = {"top-left": 0, "top-right": 0, "bottom-left": 0, "bottom-right": 0}

    for block in page_dict["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            dx = line.get("dir", (1, 0))[0]
            for span in line["spans"]:
                text = span["text"].strip()
                if not text:
                    continue
                x0, y0, x1, y1 = span["bbox"]
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                q_x = "left" if cx < pw / 2 else "right"
                q_y = "top" if cy < ph / 2 else "bottom"
                region_counts[f"{q_y}-{q_x}"] += 1
                if abs(dx) < 0.5:
                    rotated_count += 1
                else:
                    horiz_count += 1

    doc.close()

    print(f"\n  [1] RAW SPANS")
    print(f"      Horizontal: {horiz_count}")
    print(f"      Rotated:    {rotated_count}")
    print(f"      Regions:    {dict(region_counts)}")

    # ── Stage 2: Text extraction ─────────────────────────────────────
    lines = extract_text_from_pdf(pdf_path)
    print(f"\n  [2] TEXT EXTRACTION")
    print(f"      Lines: {len(lines)}")

    # ── Stage 3: Feature extraction ──────────────────────────────────
    extracted = extract_features(lines)
    gdt_result = extract_gdt(lines)
    tol_result = extract_tolerances(lines)

    already = set()
    for hp in extracted["hole_patterns"]:
        if hp.get("pcd"):
            already.add(hp["pcd"])
        if hp.get("diameter"):
            already.add(hp["diameter"])
    pdim_result = extract_plain_dimensions(lines, already)

    print(f"\n  [3] RAW FEATURES (before grouping)")
    print(f"      PCD:          {len(extracted['pcd'])}")
    print(f"      Hole patterns:{len(extracted['hole_patterns'])}")
    print(f"      Threads:      {len(extracted['threads'])}")
    print(f"      Fits:         {len(extracted['fits'])}  {[f['value'] for f in extracted['fits']]}")
    print(f"      Diameters:    {len(extracted['diameters'])}")
    print(f"      GD&T:         {len(gdt_result['gdt'])}")
    for g in gdt_result["gdt"]:
        print(f"        {g['symbol']:18s} tol={g['tolerance']}  datums={g.get('datums',[])}  dim={g.get('dimension')}")
    print(f"      Datums:       {len(gdt_result['datums'])}  {[d['label'] for d in gdt_result['datums']]}")
    print(f"      Tolerances:   {len(tol_result['tolerances'])}")
    for t in tol_result["tolerances"]:
        print(f"        {t['subtype']:15s} nom={t.get('nominal')}  upper={t['upper']}  lower={t['lower']}")
    print(f"      Plain dims:   {len(pdim_result['plain_dimensions'])}")
    for d in pdim_result["plain_dimensions"]:
        print(f"        {d['value']:8.1f}  class={d['classification']:12s}  evidence={d['evidence']}")

    raw_total = (
        len(extracted["hole_patterns"])
        + len(extracted["threads"])
        + len(extracted["fits"])
        + len(extracted["diameters"])
        + len(gdt_result["gdt"])
        + len(gdt_result["datums"])
        + len(tol_result["tolerances"])
        + len(pdim_result["plain_dimensions"])
    )

    # ── Stage 4: Grouping ────────────────────────────────────────────
    extracted["gdt"] = gdt_result["gdt"]
    extracted["datums"] = gdt_result["datums"]
    extracted["tolerances"] = tol_result["tolerances"]
    extracted["plain_dimensions"] = pdim_result["plain_dimensions"]

    grouped = group_features(extracted, lines)
    grouped_total = len(grouped["features"])

    print(f"\n  [4] GROUPING")
    print(f"      Raw total:    {raw_total}")
    print(f"      Grouped:      {grouped_total}")
    print(f"      Lost:         {raw_total - grouped_total}")

    # ── Stage 5: Normalization ───────────────────────────────────────
    normalized = normalize_features(grouped)

    print(f"\n  [5] NORMALIZED FEATURES ({len(normalized['features'])})")
    for f in normalized["features"]:
        fid = f["id"]
        ftype = f["type"]
        conf = f.get("confidence", "?")
        if ftype == "hole_pattern":
            pcd = f["pcd"]["value"] if f["pcd"] else "?"
            thr = f.get("thread", "")
            print(f"      {fid:8s} {ftype:20s} count={f['count']} pcd={pcd} thread={thr}  [{conf}]")
        elif ftype == "iso_fit":
            print(f"      {fid:8s} {ftype:20s} {f['raw']}  [{conf}]")
        elif ftype == "gdt":
            tol = f["tolerance"]["value"] if f["tolerance"] else "?"
            print(f"      {fid:8s} {ftype:20s} {f['symbol']:15s} tol={tol} datums={f['datums']}  [{conf}]")
        elif ftype == "datum":
            print(f"      {fid:8s} {ftype:20s} {f['label']}  [{conf}]")
        elif ftype == "tolerance":
            nom = f["nominal"]["value"] if f["nominal"] else "?"
            print(f"      {fid:8s} {ftype:20s} nom={nom} +{f['upper']}/{f['lower']}  [{conf}]")
        elif ftype == "linear_dimension":
            val = f["value"]["value"] if f["value"] else "?"
            cls = f.get("classification", "?")
            print(f"      {fid:8s} {ftype:20s} {val}mm  class={cls}  [{conf}]")

    return normalized


def _trace_comparison(master: dict, user: dict):
    """Trace the comparison stage with detailed matching logs."""

    print(f"\n{'─'*70}")
    print(f"  COMPARISON TRACE")
    print(f"{'─'*70}")

    m_features = master.get("features", [])
    u_features = user.get("features", [])

    # Group by type
    from collections import defaultdict
    m_by_type = defaultdict(list)
    u_by_type = defaultdict(list)
    for f in m_features:
        m_by_type[f["type"]].append(f)
    for f in u_features:
        u_by_type[f["type"]].append(f)

    all_types = sorted(set(list(m_by_type.keys()) + list(u_by_type.keys())))

    print(f"\n  [6] FEATURE COUNTS BY TYPE")
    for t in all_types:
        mc = len(m_by_type.get(t, []))
        uc = len(u_by_type.get(t, []))
        diff = " <-- DIFFERS" if mc != uc else ""
        print(f"      {t:20s}: master={mc}  user={uc}{diff}")

    # Run actual comparison
    result = compare_features(master, user)

    print(f"\n  [7] MATCHING RESULTS")
    print(f"      Total differences: {result['summary']['total']}")
    print(f"      Critical: {result['summary']['critical']}")
    print(f"      Major:    {result['summary']['major']}")
    print(f"      Minor:    {result['summary']['minor']}")

    if result["differences"]:
        print(f"\n  [8] DIFFERENCES FOUND")
        for d in result["differences"]:
            cls = f"  class={d.get('classification')}" if d.get("classification") else ""
            if d["change"] == "modified":
                print(f"      [{d['severity']:8s}] {d['type']:15s} {d['field']}: {d['master']} -> {d['user']}{cls}")
            else:
                print(f"      [{d['severity']:8s}] {d['type']:15s} {d['change']:8s} {d.get('detail', '')}{cls}")
    else:
        print(f"\n  [8] NO DIFFERENCES FOUND")

    # Show what was matched (no difference)
    diff_ids = set()
    for d in result["differences"]:
        for key in ("master_id", "user_id", "feature_id"):
            if d.get(key):
                diff_ids.add(d[key])

    matched_master = [f for f in m_features if f["id"] not in diff_ids]
    print(f"\n  [9] MATCHED (no change): {len(matched_master)} features")

    # Show unmatched
    unmatched_in_diffs = [d for d in result["differences"] if d["change"] in ("missing", "added")]
    if unmatched_in_diffs:
        print(f"\n  [10] UNMATCHED FEATURES")
        for d in unmatched_in_diffs:
            print(f"       {d['change']:8s} [{d['severity']}] {d['type']} {d.get('detail', '')}")

    print(f"\n{'='*70}")
    print(f"  TRACE COMPLETE")
    print(f"{'='*70}\n")


if __name__ == "__main__":
    master = sys.argv[1] if len(sys.argv) > 1 else "CAD_drwaings/Master.pdf"
    user = sys.argv[2] if len(sys.argv) > 2 else "CAD_drwaings/user_modified.pdf"
    trace_pipeline(master, user)
