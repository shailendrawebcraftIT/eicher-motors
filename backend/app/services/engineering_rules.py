"""
Engineering Rules Engine — Evaluates the severity and manufacturing
impact of detected engineering changes.

Classifies each change as:
  - critical: violates design intent, manufacturing/assembly risk
  - warning: borderline, needs review
  - minor: acceptable variation
  - info: informational, no action needed
"""


def evaluate_change(change: dict) -> dict:
    """
    Evaluate a semantic change and assign severity + reason.

    Args:
        change: Dict with "category", "master_semantic", "user_semantic",
                "master_text", "user_text", "description"

    Returns:
        Dict with "severity" and "reason".
    """
    category = change.get("category", "")
    m_sem = change.get("master_semantic") or {}
    u_sem = change.get("user_semantic") or {}
    m_type = m_sem.get("semantic_type", "")
    u_type = u_sem.get("semantic_type", "")

    # ── GD&T tolerance changes ──────────────────────────────────────
    if category == "gdt" or m_type == "gdt" or u_type == "gdt":
        m_tol = m_sem.get("tolerance")
        u_tol = u_sem.get("tolerance")

        if m_tol is not None and u_tol is not None:
            if u_tol < m_tol:
                return {
                    "severity": "critical",
                    "reason": "Tolerance tightened — manufacturing cost and rejection risk increased",
                }
            elif u_tol > m_tol:
                return {
                    "severity": "warning",
                    "reason": "Tolerance loosened — verify fit and functional requirements",
                }

        # GD&T removed
        if m_sem and not u_sem:
            return {
                "severity": "warning",
                "reason": "GD&T callout removed — verify design intent preserved",
            }

        # GD&T added
        if not m_sem and u_sem:
            return {
                "severity": "info",
                "reason": "New GD&T callout added — additional quality control",
            }

    # ── ISO Fit changes ─────────────────────────────────────────────
    if category == "iso_fit" or m_type == "iso_fit" or u_type == "iso_fit":
        m_dim = m_sem.get("dimension")
        u_dim = u_sem.get("dimension")
        m_fit = m_sem.get("fit_code", "")
        u_fit = u_sem.get("fit_code", "")

        if m_dim and u_dim and m_dim != u_dim:
            return {
                "severity": "critical",
                "reason": f"Fit dimension changed ({m_dim} → {u_dim}mm) — assembly interference risk",
            }

        if m_fit and u_fit and m_fit != u_fit:
            return {
                "severity": "critical",
                "reason": f"Fit class changed ({m_fit} → {u_fit}) — clearance/interference affected",
            }

        if m_sem and not u_sem:
            return {
                "severity": "critical",
                "reason": "ISO fit removed — critical assembly specification lost",
            }

    # ── Tolerance (nominal + deviation) ─────────────────────────────
    if category == "tolerance" or m_type == "tolerance" or u_type == "tolerance":
        m_lower = m_sem.get("lower")
        u_lower = u_sem.get("lower")

        if m_lower is not None and u_lower is not None:
            if abs(u_lower) > abs(m_lower):
                return {
                    "severity": "warning",
                    "reason": "Tolerance band widened — looser specification",
                }
            elif abs(u_lower) < abs(m_lower):
                return {
                    "severity": "critical",
                    "reason": "Tolerance band tightened — higher precision required",
                }

        if m_sem and not u_sem:
            return {
                "severity": "warning",
                "reason": "Tolerance specification removed",
            }

    # ── Dimension changes ───────────────────────────────────────────
    if category == "dimension" or m_type == "dimension" or u_type == "dimension":
        m_val = m_sem.get("value")
        u_val = u_sem.get("value")

        # Dimension removed
        if m_val and not u_val:
            return {
                "severity": "warning",
                "reason": f"Dimension {m_val}mm removed — design intent may be unclear",
            }

        # Dimension added
        if not m_val and u_val:
            return {
                "severity": "info",
                "reason": f"New dimension {u_val}mm added",
            }

        # Value changed
        if m_val and u_val:
            delta = abs(u_val - m_val)
            if delta > 5.0:
                return {
                    "severity": "critical",
                    "reason": f"Major dimension change ({delta:.1f}mm shift) — verify geometry",
                }
            elif delta > 1.0:
                return {
                    "severity": "warning",
                    "reason": f"Dimension shifted by {delta:.1f}mm",
                }
            else:
                return {
                    "severity": "minor",
                    "reason": f"Small dimensional variation ({delta:.2f}mm)",
                }

    # ── Hole pattern changes ────────────────────────────────────────
    if m_type == "hole_pattern" or u_type == "hole_pattern":
        m_count = m_sem.get("count")
        u_count = u_sem.get("count")
        m_pcd = m_sem.get("pcd")
        u_pcd = u_sem.get("pcd")

        if m_count and u_count and m_count != u_count:
            return {
                "severity": "critical",
                "reason": f"Hole count changed ({m_count} → {u_count}) — assembly impact",
            }
        if m_pcd and u_pcd and abs(m_pcd - u_pcd) > 0.1:
            return {
                "severity": "critical",
                "reason": f"PCD changed ({m_pcd} → {u_pcd}mm) — fitment failure risk",
            }

    # ── Default ─────────────────────────────────────────────────────
    return {
        "severity": "minor",
        "reason": "Unclassified change — manual review recommended",
    }
