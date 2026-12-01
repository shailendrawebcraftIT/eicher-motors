"""
Adaptive Baseline — Drawing-specific statistical baselines for
intelligent noise filtering and confidence tuning.

Instead of hardcoded thresholds (">500mm = noise"), this module
builds per-drawing baselines from extracted features and uses
statistical bounds to classify outliers.
"""

import math
from app.services.semantic_parser import parse_feature


def build_baseline(clusters: list) -> dict:
    """
    Build a statistical baseline from all features across clusters.

    Returns:
        Dict with dimension_stats, feature_counts, and cluster_quality.
    """
    all_values = []
    type_counts = {}
    cluster_qualities = []

    for cluster in clusters:
        feats = cluster.get("features", [])
        parseable = 0

        for f in feats:
            text = (f.get("text") or "").strip()
            if not text or len(text) < 2:
                continue

            parsed = parse_feature(text)
            if parsed:
                parseable += 1
                sem_type = parsed.get("semantic_type", "unknown")
                type_counts[sem_type] = type_counts.get(sem_type, 0) + 1

                val = parsed.get("value") or parsed.get("dimension") or parsed.get("nominal")
                if val is not None and isinstance(val, (int, float)) and val > 0:
                    all_values.append(val)

        # Cluster quality = ratio of parseable features
        total = len(feats)
        quality = round(parseable / total * 100, 1) if total > 0 else 0
        cluster_qualities.append({
            "label": cluster.get("label", cluster.get("id", "?")),
            "total_features": total,
            "parseable_features": parseable,
            "quality_pct": quality,
        })

    dim_stats = _compute_stats(all_values) if all_values else {}

    return {
        "dimension_stats": dim_stats,
        "type_distribution": type_counts,
        "cluster_quality": cluster_qualities,
        "total_features": sum(len(c.get("features", [])) for c in clusters),
        "total_parseable": sum(q["parseable_features"] for q in cluster_qualities),
    }


def compute_overall_quality(baseline: dict) -> dict:
    """
    Compute an overall analysis quality score.

    Returns:
        Dict with score (0-100), level (high/medium/low), and notes.
    """
    total = baseline.get("total_features", 0)
    parseable = baseline.get("total_parseable", 0)

    if total == 0:
        return {"score": 0, "level": "none", "notes": "No features extracted"}

    ratio = parseable / total

    # Engineering drawings have many annotation/label text blocks that are
    # intentionally not parseable as features. Quality is based on whether
    # we found a meaningful number of engineering features, not the ratio.
    # A good extraction finds 50+ parseable features from a dense drawing.
    feature_score = min(100, round(parseable / 50 * 100))  # 50 features = 100%
    coverage_score = round(ratio * 100)
    score = round(feature_score * 0.7 + coverage_score * 0.3)  # weighted

    if score >= 60:
        level = "high"
        notes = f"High confidence — {parseable} engineering features extracted"
    elif score >= 30:
        level = "medium"
        notes = f"Medium confidence — {parseable} features from {total} text blocks"
    else:
        level = "low"
        notes = f"Low confidence — only {parseable} parseable features found"

    return {
        "score": score,
        "level": level,
        "notes": notes,
        "parseable_ratio": round(ratio, 3),
        "total_features": total,
        "parseable_features": parseable,
    }


def is_outlier(value: float, baseline: dict) -> bool:
    """
    Check if a numeric value is an outlier relative to the drawing baseline.
    Replaces hardcoded thresholds like ">500mm".
    """
    stats = baseline.get("dimension_stats", {})
    if not stats:
        # Fallback to static threshold if no baseline
        return value > 500

    median = stats.get("median", 0)
    iqr = stats.get("iqr", 0)

    if median <= 0:
        return value > 500

    # Outlier: beyond 3x IQR from Q3 (Tukey's fence)
    q3 = stats.get("q3", median)
    upper_fence = q3 + 3 * iqr if iqr > 0 else median * 5

    return value > upper_fence


def adjust_confidence(value: float, baseline: dict) -> str:
    """
    Adjust confidence based on how the value relates to the drawing baseline.
    """
    if is_outlier(value, baseline):
        return "low"

    stats = baseline.get("dimension_stats", {})
    if not stats:
        return "medium"

    median = stats.get("median", 0)
    if median <= 0:
        return "medium"

    # Within 0.1x to 3x of median = high confidence
    if 0.1 * median <= value <= 3 * median:
        return "high"

    return "medium"


def _compute_stats(values: list) -> dict:
    """Compute robust statistics for a list of numeric values."""
    if not values:
        return {}

    sorted_vals = sorted(values)
    n = len(sorted_vals)

    median = sorted_vals[n // 2]
    q1 = sorted_vals[n // 4] if n >= 4 else sorted_vals[0]
    q3 = sorted_vals[3 * n // 4] if n >= 4 else sorted_vals[-1]
    iqr = q3 - q1

    mean = sum(sorted_vals) / n
    variance = sum((v - mean) ** 2 for v in sorted_vals) / n
    std = math.sqrt(variance) if variance > 0 else 0

    return {
        "count": n,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "mean": round(mean, 2),
        "median": round(median, 2),
        "std": round(std, 2),
        "q1": round(q1, 2),
        "q3": round(q3, 2),
        "iqr": round(iqr, 2),
    }
