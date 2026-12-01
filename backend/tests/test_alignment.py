from app.services.alignment_service import AlignmentService

def test_alignment():
    service = AlignmentService()
    
    baseline = [
        {'id': 'b1', 'center': {'x': 100, 'y': 100}, 'radius': 10},
        {'id': 'b2', 'center': {'x': 200, 'y': 200}, 'radius': 10}
    ]
    
    # Candidate is scaled by 0.5 and translated by (10, 20)
    # Original candidate before scale/trans: 100, 100, radius 20
    # Scaled candidate (0.5): 50, 50, radius 10
    # Translated candidate (+10, +20): 60, 70, radius 10
    
    candidate = [
        {'id': 'c1', 'center': {'x': 60, 'y': 70}, 'radius': 5},
        {'id': 'c2', 'center': {'x': 110, 'y': 120}, 'radius': 5}
    ]
    # Candidate avg radius: 5. Baseline avg radius: 10. Scale: 2.0
    # Scaled candidate: c1=(120, 140, 10), c2=(220, 240, 10)
    # Scaled cand centroid: (170, 190)
    # Baseline centroid: (150, 150)
    # tx = 150 - 170 = -20
    # ty = 150 - 190 = -40
    # Aligned: c1=(100, 100, 10), c2=(200, 200, 10) -> Matches baseline!
    
    aligned, params = service.align_drawings(baseline, candidate)
    
    print(f"Alignment params: {params}")
    for i, a in enumerate(aligned):
        print(f"Aligned {i}: {a['center']}, radius: {a['radius']}")
        assert abs(a['center']['x'] - baseline[i]['center']['x']) < 1e-4
        assert abs(a['center']['y'] - baseline[i]['center']['y']) < 1e-4
        assert abs(a['radius'] - baseline[i]['radius']) < 1e-4

if __name__ == "__main__":
    test_alignment()
    print("Alignment test passed!")
