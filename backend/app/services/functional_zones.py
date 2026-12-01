"""
Functional Zone Classification + Impact Analysis.

Tags features with their functional zone (bearing, mounting, structural, etc.)
and evaluates whether a change in that zone affects part function.
"""

import re


# ── Zone classification by text content ──────────────────────────────────

_ZONE_PATTERNS = [
    # (pattern, zone_id, zone_label)
    (r'BEARING|SEATING\s*FACE|H[78]\b|h[78]\b', "bearing_interface", "Bearing interface"),
    (r'PCD|HOLES?\b|EQUI\s*SPACED|TAP\s*M', "mounting_interface", "Mounting interface"),
    (r'BRAKE|DRUM|SITTING\s*FACE', "braking_interface", "Braking interface"),
    (r'WALL\s*THICK|MIN\s*WALL|THICKNESS', "structural", "Structural"),
    (r'CHAMFER|DEBURR|EDGE', "surface_finish", "Surface finish"),
    (r'THREAD|M\d+[xX]', "thread_interface", "Thread interface"),
    (r'SPLINE|GEAR|MODULE|TEETH', "power_transmission", "Power transmission"),
]


def classify_zone(text: str, cluster_label: str = "") -> dict:
    """
    Classify a feature's functional zone based on its text content
    and the cluster it belongs to.

    Returns:
        {"zone": str, "zone_label": str}
    """
    combined = f"{text} {cluster_label}".upper()

    for pattern, zone_id, zone_label in _ZONE_PATTERNS:
        if re.search(pattern, combined):
            return {"zone": zone_id, "zone_label": zone_label}

    return {"zone": "general", "zone_label": "General"}


def classify_cluster_zone(cluster: dict) -> dict:
    """
    Determine the primary functional zone of a cluster based on
    all its features' text content.
    """
    zone_counts = {}
    for feat in cluster.get("features", []):
        text = feat.get("text", "")
        z = classify_zone(text, cluster.get("label", ""))
        zid = z["zone"]
        if zid != "general":
            zone_counts[zid] = zone_counts.get(zid, 0) + 1

    if not zone_counts:
        return {"zone": "general", "zone_label": "General"}

    # Return the most common non-general zone
    top_zone = max(zone_counts, key=zone_counts.get)
    for _, zid, zlabel in _ZONE_PATTERNS:
        if zid == top_zone:
            return {"zone": top_zone, "zone_label": zlabel}

    return {"zone": "general", "zone_label": "General"}


# ── Impact analysis ──────────────────────────────────────────────────────

_IMPACT_RULES = {
    "bearing_interface": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Bearing fit affected — rotational performance and life at risk",
        },
        "warning": {
            "impact": "HIGH",
            "reason": "Bearing specification changed — verify clearance and preload",
        },
    },
    "mounting_interface": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Mounting geometry changed — assembly fitment failure risk",
        },
        "warning": {
            "impact": "HIGH",
            "reason": "Mounting specification changed — verify bolt pattern alignment",
        },
    },
    "braking_interface": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Braking surface specification changed — safety critical",
        },
        "warning": {
            "impact": "HIGH",
            "reason": "Braking interface modified — verify drum/disc contact",
        },
    },
    "structural": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Structural integrity may be compromised — FEA review needed",
        },
        "warning": {
            "impact": "MEDIUM",
            "reason": "Structural specification changed — verify load path",
        },
    },
    "thread_interface": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Thread specification changed — fastener compatibility at risk",
        },
        "warning": {
            "impact": "MEDIUM",
            "reason": "Thread region modified — verify engagement depth",
        },
    },
    "power_transmission": {
        "critical": {
            "impact": "CRITICAL",
            "reason": "Power transmission geometry changed — torque path affected",
        },
        "warning": {
            "impact": "HIGH",
            "reason": "Gear/spline specification changed — verify mesh and backlash",
        },
    },
    "surface_finish": {
        "critical": {
            "impact": "MEDIUM",
            "reason": "Surface finish requirement changed — verify process capability",
        },
        "warning": {
            "impact": "LOW",
            "reason": "Minor surface specification change",
        },
    },
}


def evaluate_functional_impact(change: dict, zone: str) -> dict:
    """
    Evaluate the functional impact of a change within a zone.

    Args:
        change: Dict with "severity" field.
        zone:   Functional zone ID.

    Returns:
        {"impact": str, "reason": str}
    """
    severity = change.get("severity", "minor")

    zone_rules = _IMPACT_RULES.get(zone, {})
    rule = zone_rules.get(severity)

    if rule:
        return rule

    # Default by severity
    if severity == "critical":
        return {"impact": "HIGH", "reason": "Critical change in general area — manual review recommended"}
    if severity == "warning":
        return {"impact": "MEDIUM", "reason": "Change detected — verify design intent"}

    return {"impact": "LOW", "reason": "Minor change — no functional impact expected"}
