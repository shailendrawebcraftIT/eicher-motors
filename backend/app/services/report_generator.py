"""
report_generator.py
Converts raw compare_features() output into engineer-friendly grouped reports.
"""


def generate_report(result: dict) -> dict:
    grouped = {"critical": [], "major": [], "minor": []}

    for change in result.get("changes", []):
        severity = change.get("severity", "minor")
        entry = {
            "feature":     change.get("feature"),
            "description": change.get("description"),
            "change_type": change.get("change_type"),
        }
        # Preserve spatial + confidence data for frontend navigation
        if change.get("location"):
            entry["location"] = change["location"]
        if change.get("confidence") is not None:
            entry["confidence"] = change["confidence"]
        if change.get("confidence_level"):
            entry["confidence_level"] = change["confidence_level"]
        grouped.setdefault(severity, []).append(entry)

    return {
        "summary": result["summary"],
        "report": {
            "critical": grouped["critical"],
            "major":    grouped["major"],
            "minor":    grouped["minor"],
        },
    }


def generate_text_report(report: dict) -> str:
    lines = []

    def section(title, items):
        if not items:
            return
        lines.append(title)
        for i, item in enumerate(items, 1):
            lines.append(f"  {i}. {item['description']}")
        lines.append("")

    s = report["summary"]
    lines.append("=" * 60)
    lines.append("CAD DRAWING COMPARISON REPORT")
    lines.append("=" * 60)
    lines.append(
        f"Total changes: {s['total_changes']}  |  "
        f"Critical: {s['critical']}  |  "
        f"Major: {s['major']}  |  "
        f"Minor: {s['minor']}"
    )
    lines.append("")

    section("CRITICAL CHANGES", report["report"]["critical"])
    section("MAJOR CHANGES",    report["report"]["major"])
    section("MINOR CHANGES",    report["report"]["minor"])

    if s["total_changes"] == 0:
        lines.append("No differences found. Drawings match.")

    lines.append("=" * 60)
    return "\n".join(lines)
