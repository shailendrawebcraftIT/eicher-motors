import logging
from typing import List, Dict, Tuple

logger = logging.getLogger(__name__)

class AlignmentService:
    def align_drawings(
        self, 
        baseline_circles: List[Dict], 
        candidate_circles: List[Dict]
    ) -> Tuple[List[Dict], Dict]:
        """
        Aligns candidate circles to baseline circles using scale and translation.
        
        Logic:
        1) Compute average radius of baseline circles.
        2) Compute average radius of candidate circles.
        3) Compute scale_factor = baseline_avg_radius / candidate_avg_radius.
        4) Scale ALL candidate circles: c.x *= scale_factor, c.y *= scale_factor, c.r *= scale_factor.
        5) Compute centroids of baseline and scaled candidate circles.
        6) Compute translation delta (tx, ty).
        7) Apply translation to candidate circles.
        """
        if not baseline_circles or not candidate_circles:
            return candidate_circles, {"tx": 0, "ty": 0, "scale": 1.0}

        # 1-3. Scale calculation
        try:
            total_r_base = sum(c['radius'] for c in baseline_circles)
            total_r_cand = sum(c['radius'] for c in candidate_circles)
            
            avg_r_base = total_r_base / len(baseline_circles)
            avg_r_cand = total_r_cand / len(candidate_circles)
            
            if avg_r_cand == 0:
                scale_factor = 1.0
            else:
                scale_factor = avg_r_base / avg_r_cand
        except ZeroDivisionError:
            scale_factor = 1.0

        # 4. Apply scale
        scaled_candidates = []
        for c in candidate_circles:
            scaled_candidates.append({
                **c,
                'center': {
                    'x': c['center']['x'] * scale_factor,
                    'y': c['center']['y'] * scale_factor
                },
                'radius': c['radius'] * scale_factor
            })

        # 5-6. Centroid translation calculation
        try:
            cx_base = sum(c['center']['x'] for c in baseline_circles) / len(baseline_circles)
            cy_base = sum(c['center']['y'] for c in baseline_circles) / len(baseline_circles)
            
            cx_cand = sum(c['center']['x'] for c in scaled_candidates) / len(scaled_candidates)
            cy_cand = sum(c['center']['y'] for c in scaled_candidates) / len(scaled_candidates)
            
            tx = cx_base - cx_cand
            ty = cy_base - cy_cand
        except ZeroDivisionError:
            tx, ty = 0, 0

        # 7. Apply translation
        aligned_candidates = []
        for c in scaled_candidates:
            aligned_candidates.append({
                **c,
                'center': {
                    'x': c['center']['x'] + tx,
                    'y': c['center']['y'] + ty
                }
            })

        logger.info(f"Alignment computed: scale={scale_factor:.4f}, tx={tx:.2f}, ty={ty:.2f}")
        
        return aligned_candidates, {
            "tx": float(tx),
            "ty": float(ty),
            "scale": float(scale_factor)
        }
