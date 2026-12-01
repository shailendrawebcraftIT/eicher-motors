import math
from typing import List, Dict, Optional

def compare_circles(
    baseline_entities: List[Dict],
    candidate_entities: List[Dict],
    position_tolerance: float,
    radius_tolerance: float
) -> Dict:
    """
    Deterministic circle matching engine.
    
    Logic:
    - For each baseline circle, find the nearest candidate within position_tolerance.
    - If found, calculate delta (dx, dy, dr).
    - If not found, mark as missing.
    - Any candidates not matched are marked as extra.
    """
    matched_baseline_ids = set()
    matched_candidate_ids = set()
    diff_entities = []
    
    def get_coords(center):
        if isinstance(center, dict):
            return center.get('x', 0), center.get('y', 0)
        return center[0], center[1]

    # 1. Matching Baseline to Candidates
    for base in baseline_entities:
        bx, by = get_coords(base['center'])
        br = base['radius']
        
        nearest_cand = None
        min_dist = float('inf')
        
        for cand in candidate_entities:
            if cand['id'] in matched_candidate_ids:
                continue
                
            cx, cy = get_coords(cand['center'])
            
            # Euclidean distance
            dist = math.sqrt((bx - cx)**2 + (by - cy)**2)
            
            if dist <= position_tolerance and dist < min_dist:
                min_dist = dist
                nearest_cand = cand
        
        if nearest_cand:
            matched_candidate_ids.add(nearest_cand['id'])
            matched_baseline_ids.add(base['id'])
            
            ncx, ncy = get_coords(nearest_cand['center'])
            dx = ncx - bx
            dy = ncy - by
            dr = nearest_cand['radius'] - br
            
            # Radii tolerance check (optional status flag could be added here if needed, 
            # but user requested single 'matched' status for proximity)
            diff_entities.append({
                "baseline_id": base['id'],
                "candidate_id": nearest_cand['id'],
                "status": "matched",
                "delta": {
                    "dx": round(dx, 4),
                    "dy": round(dy, 4),
                    "dr": round(dr, 4)
                }
            })
        else:
            diff_entities.append({
                "baseline_id": base['id'],
                "candidate_id": None,
                "status": "missing",
                "delta": None
            })

    # 2. Identify Extra Candidates
    for cand in candidate_entities:
        if cand['id'] not in matched_candidate_ids:
            diff_entities.append({
                "baseline_id": None,
                "candidate_id": cand['id'],
                "status": "extra",
                "delta": None
            })

    # 3. Summary Statistics
    summary = {
        "matched": len(matched_baseline_ids),
        "missing": len(baseline_entities) - len(matched_baseline_ids),
        "extra": len(candidate_entities) - len(matched_candidate_ids)
    }

    return {
        "summary": summary,
        "diff_entities": diff_entities
    }
