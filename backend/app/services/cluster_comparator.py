"""
Cluster Comparator — Compares features within matched clusters using
strict 1-to-1 semantic feature matching.

Pipeline:
  1. Extract + normalize + parse features from both sides
  2. Match features by semantic identity (not raw text)
  3. Compare matched pairs for value changes
  4. Flag unmatched features as added/removed
  5. Apply engineering rules + functional impact + explanations
"""

import re
from app.services.semantic_parser import parse_feature, describe_semantic_change
from app.services.engineering_rules import evaluate_change
from app.services.functional_zones import classify_cluster_zone, evaluate_functional_impact
from app.services.explanation_engine import generate_explanation, generate_cluster_explanation


# Maximum valid dimension value for this domain (mm)
_MAX_DIMENSION_MM = 400


def compare_clusters(matched_clusters: list) -> list:
    results = []

    for pair in matched_clusters:
        label = pair["label"]
        ctype = pair.get("type", "unknown")

        master_feats = pair["master"].get("features", [])
        user_feats = pair["user"].get("features", [])

        # Step 1: Extract, normalize, parse into semantic features
        m_parsed = _parse_features(master_feats)
        u_parsed = _parse_features(user_feats)

        # Step 2: Match features 1-to-1 by semantic identity
        pairs, unmatched_m, unmatched_u = _match_features(m_parsed, u_parsed)

        # Step 3: Compare matched pairs + build differences
        differences = []
        modifications = []

        for m_feat, u_feat in pairs:
            if m_feat["text"] == u_feat["text"]:
                continue  # identical — no change

            mod = _build_modification(m_feat, u_feat)
            if mod:
                modifications.append(mod)

        # Step 4: Unmatched = added/removed
        for m_feat in unmatched_m:
            cat = m_feat.get("category", "annotation")
            if cat in ("noise", "label"):
                continue
            differences.append({
                "text": m_feat["text"],
                "change": "removed",
                "category": cat,
                "semantic": m_feat.get("semantic"),
                "description": describe_semantic_change(m_feat.get("semantic"), None)
                               if m_feat.get("semantic") else f"{cat} removed",
            })

        for u_feat in unmatched_u:
            cat = u_feat.get("category", "annotation")
            if cat in ("noise", "label"):
                continue
            differences.append({
                "text": u_feat["text"],
                "change": "added",
                "category": cat,
                "semantic": u_feat.get("semantic"),
                "description": describe_semantic_change(None, u_feat.get("semantic"))
                               if u_feat.get("semantic") else f"{cat} added",
            })

        # Step 5: Apply engineering rules
        zone_info = classify_cluster_zone(pair["master"])
        zone = zone_info["zone"]
        zone_label = zone_info["zone_label"]

        for mod in modifications:
            ev = evaluate_change(mod)
            mod["severity"] = ev["severity"]
            mod["reason"] = ev["reason"]
            imp = evaluate_functional_impact(mod, zone)
            mod["impact"] = imp["impact"]
            mod["impact_reason"] = imp["reason"]
            mod["explanation"] = generate_explanation(mod, zone_label)

        for d in differences:
            ev = evaluate_change({
                "category": d["category"],
                "master_semantic": d["semantic"] if d["change"] == "removed" else None,
                "user_semantic": d["semantic"] if d["change"] == "added" else None,
            })
            d["severity"] = ev["severity"]
            d["reason"] = ev["reason"]
            imp = evaluate_functional_impact(d, zone)
            d["impact"] = imp["impact"]
            d["impact_reason"] = imp["reason"]
            d["explanation"] = generate_explanation(d, zone_label)

        # Severity summary
        all_severities = (
            [m.get("severity", "minor") for m in modifications]
            + [d.get("severity", "minor") for d in differences]
        )
        severity_summary = {
            "critical": sum(1 for s in all_severities if s == "critical"),
            "warning": sum(1 for s in all_severities if s == "warning"),
            "minor": sum(1 for s in all_severities if s == "minor"),
            "info": sum(1 for s in all_severities if s == "info"),
        }

        eng_diffs = sum(
            1 for d in differences
            if d["category"] in ("dimension", "tolerance", "gdt", "iso_fit")
        ) + len(modifications)

        # Status based on highest severity
        all_impacts = [m.get("impact", "LOW") for m in modifications] + [d.get("impact", "LOW") for d in differences]
        impact_order = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1}
        max_impact = max(all_impacts, key=lambda x: impact_order.get(x, 0)) if all_impacts else "LOW"

        if severity_summary["critical"] > 0:
            status = "CRITICAL"
            confidence = "high"
        elif severity_summary["warning"] > 0:
            status = "WARNING"
            confidence = "medium"
        elif eng_diffs > 0:
            status = "ENGINEERING_CHANGE"
            confidence = "medium"
        elif differences:
            status = "TEXT_CHANGE"
            confidence = "low"
        else:
            status = "MATCH"
            confidence = "high"

        cluster_entry = {
            "label": label,
            "type": ctype,
            "master_count": len(master_feats),
            "user_count": len(user_feats),
            "status": status,
            "confidence": confidence,
            "severity_summary": severity_summary,
            "zone": zone,
            "zone_label": zone_label,
            "functional_impact": max_impact if status != "MATCH" else "NONE",
            "total_diffs": len(differences) + len(modifications),
            "engineering_diffs": eng_diffs,
            "differences": differences,
            "modifications": modifications,
        }
        cluster_entry["explanation"] = generate_cluster_explanation(cluster_entry)
        results.append(cluster_entry)

    return results


# ═══════════════════════════════════════════════════════════════════════
# Feature parsing + matching
# ═══════════════════════════════════════════════════════════════════════

def _parse_features(raw_features: list) -> list:
    """Extract, normalize, parse, and classify all features."""
    result = []
    seen = set()

    for f in raw_features:
        text = _normalize_text((f.get("text") or "").strip())
        if not text or len(text) < 2:
            continue
        if text in seen:
            continue
        seen.add(text)

        if not _is_valid_text(text):
            continue

        semantic = parse_feature(text)
        category = _classify_text(text)

        # Hard filter: reject dimensions > _MAX_DIMENSION_MM
        # BUT never filter tolerances, GD&T, or fits (sacred rule)
        if category == "dimension" and semantic:
            val = semantic.get("value", 0)
            if val > _MAX_DIMENSION_MM:
                continue

        result.append({
            "text": text,
            "semantic": semantic,
            "category": category,
            "center": f.get("center"),
        })

    return result


def _match_features(m_list: list, u_list: list):
    """
    Match features 1-to-1 by semantic identity.
    Returns (pairs, unmatched_master, unmatched_user).
    """
    pairs = []
    used_u = set()
    unmatched_m = []

    for m in m_list:
        best_idx = None
        for i, u in enumerate(u_list):
            if i in used_u:
                continue
            if _is_same_feature(m, u):
                best_idx = i
                break

        if best_idx is not None:
            pairs.append((m, u_list[best_idx]))
            used_u.add(best_idx)
        else:
            unmatched_m.append(m)

    unmatched_u = [u for i, u in enumerate(u_list) if i not in used_u]
    return pairs, unmatched_m, unmatched_u


def _normalize_text(t: str) -> str:
    """Strip whitespace/dashes and uppercase for tolerant text matching."""
    if not t:
        return ""
    return t.replace(" ", "").replace("-", "").upper()


def _is_same_feature(m: dict, u: dict) -> bool:
    """Check if two features represent the same engineering entity."""
    ms = m.get("semantic")
    us = u.get("semantic")

    # Both must be parsed
    if not ms or not us:
        # Fallback: normalized text match for unparsed features
        return _normalize_text(m["text"]) == _normalize_text(u["text"])

    m_type = ms.get("semantic_type", "")
    u_type = us.get("semantic_type", "")

    # Same type required
    if m_type != u_type:
        return False

    # Dimension: match by approximate value (within 2mm)
    if m_type in ("dimension", "diameter", "radius"):
        m_val = ms.get("value", 0)
        u_val = us.get("value", 0)
        return abs(m_val - u_val) < 2.0

    # GD&T: match by datums (same datums = same callout location)
    if m_type == "gdt":
        return sorted(ms.get("datums", [])) == sorted(us.get("datums", []))

    # ISO fit: match by dimension value
    if m_type == "iso_fit":
        return ms.get("dimension") == us.get("dimension")

    # Tolerance: match by nominal value
    if m_type == "tolerance":
        return ms.get("nominal") == us.get("nominal")

    # Hole pattern: match by PCD
    if m_type == "hole_pattern":
        m_pcd = ms.get("pcd", 0)
        u_pcd = us.get("pcd", 0)
        return abs(m_pcd - u_pcd) < 1.0

    # Thread: match by value string
    if m_type == "thread":
        return ms.get("value") == us.get("value")

    return _normalize_text(m["text"]) == _normalize_text(u["text"])


def _build_modification(m_feat: dict, u_feat: dict) -> dict | None:
    """Build a modification record from a matched pair with different values."""
    ms = m_feat.get("semantic")
    us = u_feat.get("semantic")

    if ms and us:
        desc = describe_semantic_change(ms, us)
    else:
        desc = f"{m_feat['category']}: \"{m_feat['text']}\" \u2192 \"{u_feat['text']}\""

    return {
        "category": m_feat.get("category", "unknown"),
        "master_text": m_feat["text"],
        "user_text": u_feat["text"],
        "description": desc,
        "master_semantic": ms,
        "user_semantic": us,
    }


# ═══════════════════════════════════════════════════════════════════════
# Text normalization + validation
# ═══════════════════════════════════════════════════════════════════════

def _normalize_text(text: str) -> str:
    text = re.sub(r'\.$', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    text = re.sub(r'\b0+(\d+\.)', r'\1', text)
    return text


def _is_valid_text(text: str) -> bool:
    if len(text) < 2:
        return False

    # Sacred rule: NEVER filter tolerance/GD&T/fit patterns
    if _is_protected_engineering(text):
        return True

    # Broken OCR: non-valid words
    alpha_runs = re.findall(r'[A-Za-z]{3,}', text)
    for run in alpha_runs:
        if run.upper() not in _VALID_WORDS:
            return False

    # Large numbers (merge artifacts)
    if re.match(r'^\d+\.?\d*$', text):
        try:
            val = float(text)
            if val > _MAX_DIMENSION_MM:
                return False
        except ValueError:
            pass

    # Leading zero fragments
    if re.match(r'^0\d$', text):
        return False

    # Broken patterns
    if text.count('-') >= 2 and text.count('.') >= 2:
        return False
    if '..' in text:
        return False

    return True


def _is_protected_engineering(text: str) -> bool:
    """Tolerance, GD&T, and ISO fit patterns MUST NEVER be filtered."""
    t = text.strip()
    if re.match(r'^[\d.]+\s+[A-Z](?:\s*-\s*[A-Z])*$', t):
        return True
    if re.match(r'^\d+\.?\d*-\d+\.?\d*$', t):
        return True
    if re.match(r'^[±]\d+\.?\d*$', t):
        return True
    if re.match(r'^[+\-]\d+\.?\d*$', t):
        return True
    if re.match(r'^\d+[A-Za-z]\d{1,2}$', t):
        return True
    return False


def _classify_text(text: str) -> str:
    upper = text.upper()
    if re.match(r'^\d+[A-Za-z]\d{1,2}$', text):
        return "iso_fit"
    if re.match(r'^[\d.]+\s+[A-Z](?:\s*-\s*[A-Z])*$', text):
        return "gdt"
    if re.match(r'^\d+\.?\d*-\d+\.?\d*$', text):
        return "tolerance"
    if re.match(r'^[±+\-]\d+\.?\d*$', text):
        return "tolerance"
    if re.match(r'^[ØRM]\d', text):
        return "dimension"
    if re.match(r'^\d+\.?\d*$', text) and len(text) >= 2:
        return "dimension"
    if "SECTION" in upper or "DETAIL" in upper or "SEED" in upper:
        return "label"
    if any(kw in upper for kw in ("CASTING", "CHAMFER", "DEBURR", "SURFACE", "PAINT")):
        return "note"
    if len(text) <= 2 and not text[0].isdigit():
        return "noise"
    return "annotation"


_VALID_WORDS = {
    "SECTION", "DETAIL", "NOTE", "HOLES", "HOLE", "EQUI", "SPACED",
    "PCD", "TAP", "THREAD", "DEPTH", "CHAMFER", "CASTING", "BLOW",
    "SURFACE", "FINISH", "DEBURR", "PAINT", "SCALE", "BEARING",
    "SEATING", "FACE", "SITTING", "BRAKE", "DRUM", "GROOVES",
    "APART", "MIN", "WALL", "THICKNESS", "SPECIFIED", "RADII",
    "MACHINING", "ALLOWANCE", "DRAFT", "ANGLE", "BRANDING",
    "VIEW", "REFERENCE", "TYP", "CLASS", "MOULD", "SAND",
    "MATERIAL", "TREATMENT", "HEAT", "TOLERANCE", "HARDNESS",
    "CRITICAL", "MAJOR", "MINOR", "WEIGHT", "COMMERCIAL",
    "VEHICLES", "DESCRIPTION", "RELEASE", "DRAWING", "NEW",
    "ADDED", "DELETED", "WAS", "DIMN", "POSITION", "CONCENTRICITY",
    "ALL", "UN", "THE", "NOT", "ARE", "AND", "FOR",
}
