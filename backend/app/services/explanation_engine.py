"""
Explanation Engine — Generates human-readable, engineer-level explanations
for detected engineering changes.

Converts structured change data into actionable text that explains:
  - What changed
  - Why it matters (manufacturing/assembly impact)
  - What area is affected
  - What action to take
"""


def generate_explanation(change: dict, zone_label: str = "") -> str:
    """
    Generate a comprehensive explanation for an engineering change.

    Args:
        change: Dict with description, severity, reason, impact, impact_reason.
        zone_label: Functional zone label (e.g., "Mounting interface").

    Returns:
        Multi-line explanation string.
    """
    desc = change.get("description", "Change detected")
    severity = change.get("severity", "minor")
    reason = change.get("reason", "")
    impact = change.get("impact", "")
    impact_reason = change.get("impact_reason", "")
    category = change.get("category", "")

    lines = [desc]

    # Severity context
    sev_context = _SEVERITY_CONTEXT.get(severity)
    if sev_context:
        lines.append(sev_context)

    # Engineering reason (from rules engine)
    if reason and reason != desc:
        lines.append(reason)

    # Functional impact
    if impact and impact not in ("LOW", "NONE"):
        lines.append(impact_reason or f"Functional impact: {impact}")

    # Zone context
    if zone_label and zone_label != "General":
        lines.append(f"Affected area: {zone_label}")

    # Action recommendation
    action = _get_action(severity, category, impact)
    if action:
        lines.append(f"Action: {action}")

    return "\n".join(lines)


def generate_cluster_explanation(cluster_result: dict) -> str:
    """
    Generate a summary explanation for an entire cluster's changes.
    """
    label = cluster_result.get("label", "View")
    status = cluster_result.get("status", "MATCH")
    zone = cluster_result.get("zone_label", "")
    eng_diffs = cluster_result.get("engineering_diffs", 0)
    impact = cluster_result.get("functional_impact", "NONE")

    if status == "MATCH":
        return f"{label}: No engineering changes detected. Drawing is consistent."

    lines = [f"{label}: {eng_diffs} engineering change{'s' if eng_diffs != 1 else ''} detected."]

    if impact == "CRITICAL":
        lines.append("CRITICAL functional impact — immediate review required.")
    elif impact == "HIGH":
        lines.append("HIGH functional impact — engineering review recommended.")
    elif impact == "MEDIUM":
        lines.append("Changes detected — verify against design intent.")

    if zone and zone != "General":
        lines.append(f"This view covers the {zone.lower()} area of the component.")

    # Summarize modifications
    for mod in cluster_result.get("modifications", []):
        lines.append(f"  - {mod.get('description', 'Change detected')}")

    return "\n".join(lines)


_SEVERITY_CONTEXT = {
    "critical": "This is a critical engineering change that may affect manufacturing, assembly, or function.",
    "warning": "This change should be reviewed to verify design intent is preserved.",
    "info": "Informational change — no immediate action required.",
}


def _get_action(severity: str, category: str, impact: str) -> str:
    """Recommend specific action based on change characteristics."""
    if severity == "critical" and impact in ("CRITICAL", "HIGH"):
        if category in ("gdt", "tolerance"):
            return "Review with design engineer — tolerance change affects process capability"
        if category == "iso_fit":
            return "Verify fit/clearance calculation — assembly compatibility at risk"
        return "Mandatory engineering review before production release"

    if severity == "critical":
        return "Engineering review required"

    if severity == "warning":
        if category == "dimension":
            return "Verify dimension against 3D model or design intent document"
        if category == "gdt":
            return "Confirm GD&T removal is intentional with design owner"
        return "Review and confirm change is intentional"

    return ""
