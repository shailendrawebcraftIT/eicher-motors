"""
Semantic Parser — Converts raw text features into engineering-meaningful objects.

Parses:
  - Dimensions (value + fit + limits)
  - GD&T callouts (tolerance + datums)
  - Hole patterns (count + PCD + thread)
  - Tolerances (nominal + upper/lower)
"""

import re
from typing import Optional


def parse_feature(text: str) -> Optional[dict]:
    """
    Parse raw text into a semantic engineering object.
    Tries each parser in priority order.
    """
    if not text or len(text) < 2:
        return None

    return (
        parse_hole_pattern(text)
        or parse_gdt(text)
        or parse_iso_fit(text)
        or parse_tolerance(text)
        or parse_dimension(text)
    )


def parse_hole_pattern(text: str) -> Optional[dict]:
    """Detect: '8 HOLES EQUI-SPACED ON PCD 130', '10HOLES'"""
    upper = text.upper()
    count_match = re.search(r'(\d+)\s*[-]?\s*HOLES?', upper)
    if not count_match:
        return None

    result = {
        "semantic_type": "hole_pattern",
        "count": int(count_match.group(1)),
    }

    pcd_match = re.search(r'PCD\s+(\d+\.?\d*)', upper)
    if pcd_match:
        result["pcd"] = float(pcd_match.group(1))

    thread_match = re.search(r'(M\d+(?:[xX]\d+\.?\d*)?)', text)
    if thread_match:
        result["thread"] = thread_match.group(1)

    dia_match = re.search(r'[Øø](\d+\.?\d*)', text)
    if dia_match:
        result["diameter"] = float(dia_match.group(1))

    return result


def parse_gdt(text: str) -> Optional[dict]:
    """Detect: '0.08 P-Q', '5 P', '0.35 P-Q'"""
    match = re.match(r'^(\d+\.?\d*)\s+([A-Z](?:\s*-\s*[A-Z])*)$', text.strip())
    if not match:
        return None

    tol_val = float(match.group(1))
    datum_str = match.group(2)
    datums = [d.strip() for d in re.split(r'\s*-\s*', datum_str) if d.strip()]

    return {
        "semantic_type": "gdt",
        "tolerance": tol_val,
        "datums": datums,
    }


def parse_iso_fit(text: str) -> Optional[dict]:
    """Detect: '130H8', '281h8', '100R7'"""
    match = re.match(r'^(\d+)([A-Za-z])(\d{1,2})$', text.strip())
    if not match:
        return None

    dim_val = int(match.group(1))
    letter = match.group(2)
    grade = int(match.group(3))

    if grade < 1 or grade > 18 or dim_val < 5:
        return None

    return {
        "semantic_type": "iso_fit",
        "dimension": dim_val,
        "fit_code": f"{letter}{grade}",
        "raw": text.strip(),
    }


def parse_tolerance(text: str) -> Optional[dict]:
    """Detect tolerance callouts in many forms.

    Recognised:
        '37-0.5', '130-0.149'           single-deviation
        '±0.05', '(±0.05)'              symmetric
        '+0.14', '-0.05'                single limit
        '(+0.14/-0.05)', '(-0.098/-0.149)'  paren compound
        '+0.14/-0.05'                   bare compound
    """
    s = text.strip()

    # Strip outer parentheses for compound forms
    inner = s
    if inner.startswith("(") and inner.endswith(")"):
        inner = inner[1:-1].strip()

    # Compound: "+0.14/-0.05", "-0.098/-0.149"
    comp_match = re.match(
        r'^([+\-]?)\s*(\d+\.?\d*)\s*/\s*([+\-]?)\s*(\d+\.?\d*)$',
        inner,
    )
    if comp_match:
        s1 = -1 if comp_match.group(1) == "-" else 1
        s2 = -1 if comp_match.group(3) == "-" else 1
        upper_v = s1 * float(comp_match.group(2))
        lower_v = s2 * float(comp_match.group(4))
        # Normalise so upper >= lower
        if upper_v < lower_v:
            upper_v, lower_v = lower_v, upper_v
        return {
            "semantic_type": "tolerance",
            "upper": upper_v,
            "lower": lower_v,
        }

    # Symmetric: "±0.05" (with or without parens)
    pm_match = re.match(r'^[±]\s*(\d+\.?\d*)$', inner)
    if pm_match:
        val = float(pm_match.group(1))
        return {
            "semantic_type": "tolerance",
            "plus_minus": val,
            "upper": val,
            "lower": -val,
        }

    # Nominal with deviation: "37-0.5", "130-0.149"
    nom_match = re.match(r'^(\d+\.?\d*)-(\d+\.?\d*)$', s)
    if nom_match:
        return {
            "semantic_type": "tolerance",
            "nominal": float(nom_match.group(1)),
            "lower": -float(nom_match.group(2)),
        }

    # Single asymmetric limit: "+0.14", "-0.05"
    asym_match = re.match(r'^([+\-])(\d+\.?\d*)$', s)
    if asym_match:
        sign = 1 if asym_match.group(1) == '+' else -1
        return {
            "semantic_type": "tolerance_limit",
            "value": sign * float(asym_match.group(2)),
        }

    return None


def parse_dimension(text: str) -> Optional[dict]:
    """Detect: '155', '22.50', 'Ø95', 'R80', 'M8x1.25'"""
    text = text.strip()

    # Prefixed: Ø, R, M
    prefix_match = re.match(r'^([ØøRM])(\d+\.?\d*(?:[xX]\d+\.?\d*)?)$', text)
    if prefix_match:
        prefix = prefix_match.group(1)
        value_str = prefix_match.group(2)
        dim_type = {
            'Ø': 'diameter', 'ø': 'diameter',
            'R': 'radius', 'M': 'thread',
        }.get(prefix, 'dimension')
        return {
            "semantic_type": dim_type,
            "value": float(value_str.split('x')[0].split('X')[0]),
            "raw": text,
        }

    # Pure number
    if re.match(r'^\d+\.?\d*$', text) and len(text) >= 2:
        return {
            "semantic_type": "dimension",
            "value": float(text),
        }

    return None


def describe_semantic_change(master_semantic: dict, user_semantic: dict) -> str:
    """Generate a human-readable description of a semantic change."""
    if not master_semantic and not user_semantic:
        return "Unknown change"

    if not master_semantic:
        st = user_semantic.get("semantic_type", "feature")
        val = user_semantic.get("value") or user_semantic.get("tolerance") or user_semantic.get("raw") or ""
        return f"New {st.replace('_', ' ')}: {val}" if val else f"New {st.replace('_', ' ')} added"

    if not user_semantic:
        st = master_semantic.get("semantic_type", "feature")
        val = master_semantic.get("value") or master_semantic.get("tolerance") or master_semantic.get("raw") or ""
        return f"{st.replace('_', ' ').title()} {val} removed" if val else f"{st.replace('_', ' ').title()} removed"

    st = master_semantic.get("semantic_type", "")

    if st == "gdt":
        m_tol = master_semantic.get("tolerance")
        u_tol = user_semantic.get("tolerance")
        datums = master_semantic.get("datums", [])
        datum_str = "-".join(datums) if datums else ""
        if m_tol and u_tol:
            direction = "tightened" if u_tol < m_tol else "loosened"
            return f"Position tolerance {direction}: {m_tol} \u2192 {u_tol} (datums: {datum_str})"
        return f"GD&T changed (datums: {datum_str})"

    if st == "iso_fit":
        m_fit = master_semantic.get("fit_code", "?")
        u_fit = user_semantic.get("fit_code", "?")
        m_dim = master_semantic.get("dimension", "?")
        u_dim = user_semantic.get("dimension", "?")
        if m_dim != u_dim:
            return f"Fit dimension changed: {m_dim}{m_fit} \u2192 {u_dim}{u_fit}"
        return f"Fit class changed: {m_fit} \u2192 {u_fit}"

    if st == "tolerance":
        m_nom = master_semantic.get("nominal")
        u_nom = user_semantic.get("nominal")
        m_low = master_semantic.get("lower")
        u_low = user_semantic.get("lower")
        if m_nom and u_nom and m_nom == u_nom:
            return f"Tolerance on {m_nom}mm changed: {m_low} \u2192 {u_low}"
        return f"Tolerance changed"

    if st == "dimension":
        m_val = master_semantic.get("value")
        u_val = user_semantic.get("value")
        return f"Dimension changed: {m_val} \u2192 {u_val}mm"

    if st == "hole_pattern":
        changes = []
        if master_semantic.get("count") != user_semantic.get("count"):
            changes.append(f"count {master_semantic.get('count')} \u2192 {user_semantic.get('count')}")
        if master_semantic.get("pcd") != user_semantic.get("pcd"):
            changes.append(f"PCD {master_semantic.get('pcd')} \u2192 {user_semantic.get('pcd')}")
        return f"Hole pattern changed: {', '.join(changes)}" if changes else "Hole pattern modified"

    return f"{st} changed"
