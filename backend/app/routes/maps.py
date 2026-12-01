import os
import shutil
import tempfile
import time
from pathlib import Path
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from app.core.config import get_settings
from app.db.mongodb import get_db
from app.deps import get_admin_user, get_current_user
from app.schemas.maps import OriginalMapResponse, ValidationHistoryResponse, ValidationResponse
from app.services.map_service import MapService
from app.services.pdf_renderer import render_pdf_to_image
from app.services.image_alignment import align_images
from app.services.image_diff import compute_visual_diff
from app.services.geometry_pipeline import extract_clean_geometry
from app.services.dimension_classifier import classify_dimension_text
from app.services.global_rules_extractor import extract_global_rules
from app.services.features.feature_detector import detect_features
from app.services.linking.dimension_feature_linker import link_dimensions_to_features
from app.services.features.pattern_detector import detect_hole_patterns
from app.services.linking.pattern_dimension_linker import link_pattern_to_dimensions
from app.services.validation.tolerance_engine import compute_tolerance_range
from app.services.validation.measurement_engine import compute_measurements
from app.services.validation.validation_engine import validate_all
from app.services.visual_feature_mapper import map_diff_to_features, compute_classification_summary

router = APIRouter(prefix='/maps', tags=['maps'])


def _compute_gdt_text_diffs(v1: dict, v2: dict) -> dict | None:
    """Extract GD&T-like text and compute diffs as a safety net."""
    import re

    def _gdt_texts(feature_json):
        texts = set()
        for dim in feature_json.get("key_dimensions", []):
            raw = dim.get("raw_text", "")
            # GD&T patterns: "0.35 P-Q", "0.08 P", tolerance blocks
            if re.match(r'^[\d.]+\s+[A-Z](?:\s*-\s*[A-Z])*$', raw.strip()):
                texts.add(raw.strip())
        return texts

    try:
        m_gdt = _gdt_texts(v1)
        u_gdt = _gdt_texts(v2)
        only_m = sorted(m_gdt - u_gdt)
        only_u = sorted(u_gdt - m_gdt)
        if not only_m and not only_u:
            return None
        return {
            "only_master": only_m,
            "only_user": only_u,
            "count": len(only_m) + len(only_u),
        }
    except Exception:
        return None
settings = get_settings()


def get_map_service(db=Depends(get_db)) -> MapService:
    return MapService(db)


def ensure_size_limit(upload: UploadFile) -> None:
    max_size = settings.max_upload_size_mb * 1024 * 1024
    content_length = upload.headers.get('content-length')
    if content_length and content_length.isdigit() and int(content_length) > max_size:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f'File exceeds {settings.max_upload_size_mb} MB limit',
        )


@router.post('/upload-original', response_model=OriginalMapResponse)
async def upload_original_map(
    file: UploadFile = File(...),
    admin_user=Depends(get_admin_user),
    service: MapService = Depends(get_map_service),
):
    ensure_size_limit(file)
    return await service.upload_original_map(file, owner_id=admin_user['id'], upload_root=settings.upload_path())


@router.post('/validate', response_model=ValidationResponse)
async def validate_map(
    file: UploadFile = File(...),
    current_user=Depends(get_current_user),
    service: MapService = Depends(get_map_service),
):
    ensure_size_limit(file)
    return await service.validate_uploaded_map(file, user_id=current_user['id'], upload_root=settings.upload_path())


@router.get('/history', response_model=list[ValidationHistoryResponse])
async def validation_history(current_user=Depends(get_current_user), service: MapService = Depends(get_map_service)):
    return await service.validation_history(current_user['id'])


@router.post('/review')
async def review_comparison(
    comparison_id: str = Form(...),
    status: str = Form(...),  # "approved" or "rejected"
    reviewer: str = Form(...),
    reviewer_email: str = Form(default=""),
    comments: str = Form(default=""),
    db=Depends(get_db)
):
    """
    Submit approval/rejection decision for a comparison.
    Creates audit trail with reviewer, decision, timestamp.
    """
    from datetime import datetime, timezone

    if status not in ["approved", "rejected"]:
        raise HTTPException(status_code=400, detail="Status must be 'approved' or 'rejected'")

    update_result = await db.comparisons.update_one(
        {"comparison_id": comparison_id},
        {
            "$set": {
                "status": status,
                "reviewer": reviewer,
                "reviewer_email": reviewer_email,
                "comments": comments or None,
                "reviewed_at": datetime.now(timezone.utc),
            }
        }
    )

    if update_result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Comparison not found")

    return {
        "success": True,
        "comparison_id": comparison_id,
        "status": status,
        "reviewer": reviewer,
    }


@router.get('/history')
async def get_history(
    status_filter: str = "all",  # "all" | "pending" | "approved" | "rejected"
    db=Depends(get_db)
):
    """
    Get comparison history with optional status filter.
    Returns audit trail with reviewer info.
    """
    query = {}
    if status_filter != "all":
        query["status"] = status_filter

    cursor = db.comparisons.find(query).sort("created_at", -1).limit(50)
    history = []
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])
        history.append(doc)

    return {
        "history": history,
        "count": len(history),
        "filter": status_filter
    }


@router.get('/supplier-stats')
async def get_supplier_stats(db=Depends(get_db)):
    """
    Supplier quality ranking and analytics.
    Aggregates comparisons by supplier, calculates avg score, issue counts.
    """
    pipeline = [
        {
            "$group": {
                "_id": "$supplier",
                "avg_score": {"$avg": "$quality_score"},
                "total_parts": {"$sum": 1},
                "critical_count": {"$sum": "$summary.critical"},
                "major_count": {"$sum": "$summary.major"},
                "minor_count": {"$sum": "$summary.minor"},
                "total_changes": {"$sum": "$summary.total_changes"},
                "with_changes": {
                    "$sum": {"$cond": ["$has_engineering_changes", 1, 0]}
                },
            }
        },
        {"$sort": {"avg_score": -1}}  # Best suppliers first
    ]

    cursor = db.comparisons.aggregate(pipeline)
    suppliers = await cursor.to_list(length=None)

    # Calculate top issues across all suppliers
    all_comparisons_cursor = db.comparisons.find(
        {"has_engineering_changes": True},
        {"summary": 1, "comparison_report": 1}
    ).limit(100)

    issue_counts = {}
    async for doc in all_comparisons_cursor:
        report = doc.get("comparison_report", {}).get("report", {})
        for severity in ["critical", "major", "minor"]:
            for item in report.get(severity, []):
                desc = item.get("description", "Unknown")
                issue_counts[desc] = issue_counts.get(desc, 0) + 1

    top_issues_sorted = sorted(issue_counts.items(), key=lambda x: x[1], reverse=True)

    # Take top 5 issues
    top_issues_list = []
    for i, (desc, count) in enumerate(top_issues_sorted):
        if i >= 5:
            break
        top_issues_list.append([desc, count])

    return {
        "suppliers": suppliers,
        "top_issues": top_issues_list,
        "total_suppliers": len(suppliers)
    }


@router.get('/dashboard')
async def get_dashboard(db=Depends(get_db)):
    """
    Dashboard API: recent comparisons, stats, and activity summary.
    """
    # Fetch recent comparisons (last 20)
    cursor = db.comparisons.find().sort("created_at", -1).limit(20)
    recent = []
    async for doc in cursor:
        doc["_id"] = str(doc["_id"])  # Convert ObjectId to string
        recent.append(doc)

    # Compute stats
    total = await db.comparisons.count_documents({})
    with_changes = await db.comparisons.count_documents({"has_engineering_changes": True})
    without_changes = total - with_changes

    # Aggregate diff classification stats
    pipeline = [
        {"$group": {
            "_id": None,
            "total_visual_diffs": {"$sum": "$visual_diff_count"},
            "total_feature_diffs": {"$sum": "$diff_classification.feature"},
            "total_annotation_diffs": {"$sum": "$diff_classification.annotation"},
            "total_layout_diffs": {"$sum": "$diff_classification.layout"},
        }}
    ]
    agg_cursor = db.comparisons.aggregate(pipeline)
    agg_result = await agg_cursor.to_list(length=1)
    diff_stats = agg_result[0] if agg_result else {}

    return {
        "stats": {
            "total_validations": total,
            "with_engineering_changes": with_changes,
            "without_engineering_changes": without_changes,
            "total_visual_diffs": diff_stats.get("total_visual_diffs", 0),
            "total_feature_diffs": diff_stats.get("total_feature_diffs", 0),
            "total_annotation_diffs": diff_stats.get("total_annotation_diffs", 0),
            "total_layout_diffs": diff_stats.get("total_layout_diffs", 0),
        },
        "recent": recent
    }


@router.post('/visual-diff')
async def visual_diff(
    request: Request,
    baseline: UploadFile = File(...),
    candidate: UploadFile = File(...),
    supplier: str = Form(default="Unknown"),
    part_id: str = Form(default=""),
    db=Depends(get_db)
):
    """
    Independent visual diff endpoint.
    Orchestrates PDF rendering, image alignment, and pixel-wise comparison.
    Returns JSON with diff image URL and classified differences metadata.
    Saves comparison to MongoDB for dashboard.
    """
    # 0. Start performance timer
    t_start = time.perf_counter()

    # 1. Save input PDFs to temp files
    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as b_temp:
        shutil.copyfileobj(baseline.file, b_temp)
        b_path = b_temp.name

    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as c_temp:
        shutil.copyfileobj(candidate.file, c_temp)
        c_path = c_temp.name

    try:
        # 2. Render both to PNG
        # Offload sync operations to threadpool to avoid blocking FastAPI event loop
        baseline_png = await run_in_threadpool(render_pdf_to_image, b_path)
        candidate_png = await run_in_threadpool(render_pdf_to_image, c_path)

        # 3. Align candidate to baseline
        aligned_png = await run_in_threadpool(align_images, baseline_png, candidate_png)

        # 4. Extract structural edges (ignore text noise naturally)
        from app.services.structure_diff import extract_structure
        import cv2

        # Load images
        baseline_img = cv2.imread(baseline_png)
        aligned_img = cv2.imread(aligned_png)

        # Extract edges from both images (removes text noise)
        baseline_edges = await run_in_threadpool(extract_structure, baseline_img)
        candidate_edges = await run_in_threadpool(extract_structure, aligned_img)

        # Save edge images to temp files
        baseline_edges_path = tempfile.mktemp(suffix=".png")
        candidate_edges_path = tempfile.mktemp(suffix=".png")

        cv2.imwrite(baseline_edges_path, baseline_edges)
        cv2.imwrite(candidate_edges_path, candidate_edges)

        # 5. Compute visual diff on structural edges, but visualize on original images
        diff_png_temp, metadata = await run_in_threadpool(
            compute_visual_diff,
            baseline_edges_path,  # edges for diff computation
            candidate_edges_path,  # edges for diff computation
            baseline_png,  # original image for visualization
            aligned_png  # aligned original image for visualization
        )

        # Get image dimensions for mapping
        from PIL import Image
        with Image.open(baseline_png) as img:
            page_width_px, page_height_px = img.size
        
        # 5. Create diffs subdirectory in backend/static folder
        import uuid
        session_id = uuid.uuid4().hex
        
        static_dir = Path("static")
        diffs_dir = static_dir / "diffs"
        diffs_dir.mkdir(parents=True, exist_ok=True)
        
        baseline_filename = f"baseline_{session_id}.png"
        candidate_filename = f"candidate_{session_id}.png"
        diff_filename = f"diff_{session_id}.png"
        
        baseline_static_path = diffs_dir / baseline_filename
        candidate_static_path = diffs_dir / candidate_filename
        diff_static_path = diffs_dir / diff_filename
        
        # 6. Copy images to static directory
        shutil.copy(baseline_png, baseline_static_path)
        shutil.copy(aligned_png, candidate_static_path)
        shutil.copy(diff_png_temp, diff_static_path)
        
        # 7. Generate absolute URLs
        baseline_image_url = f"/static/diffs/{baseline_filename}"
        candidate_image_url = f"/static/diffs/{candidate_filename}"
        diff_image_url = f"/static/diffs/{diff_filename}"

        # 8. Vector extraction + classification on BOTH PDFs
        # BASELINE (v1)
        vector_data_v1 = await run_in_threadpool(extract_clean_geometry, b_path)
        classified_dimensions = classify_dimension_text(vector_data_v1["text"])
        global_rules = extract_global_rules(
            vector_data_v1["text"],
            vector_data_v1["meta"]["page_width_mm"],
            vector_data_v1["meta"]["page_height_mm"],
        )
        features_v1 = detect_features(vector_data_v1)

        # Detect view clusters for baseline (v2 clusters created later after v2 extraction)
        from app.services.view_clusterer import detect_clusters, assign_features_to_clusters, match_clusters
        clusters_v1 = detect_clusters(vector_data_v1.get("text", []))
        clusters_v1, unassigned_v1 = assign_features_to_clusters(
            vector_data_v1.get("text", []), clusters_v1,
            page_width_mm=vector_data_v1["meta"]["page_width_mm"],
            page_height_mm=vector_data_v1["meta"]["page_height_mm"],
        )

        # Phase 9: Adaptive baseline + quality scoring (baseline only)
        from app.services.adaptive_baseline import build_baseline, compute_overall_quality
        baseline_v1 = build_baseline(clusters_v1)
        analysis_quality = compute_overall_quality(baseline_v1)

        # Phase 8: Cross-view consistency validation (single-PDF internal check)
        from app.services.cross_view_validator import validate_cross_view_consistency
        cross_view_v1 = validate_cross_view_consistency(clusters_v1)

        # Placeholders — populated after v2 extraction below
        cluster_matching = {"matched_labels": [], "unmatched_master": [], "unmatched_user": []}
        cluster_report = []
        # Serialize for API
        clusters_summary = [
            {
                "id": c["id"], "label": c["label"], "type": c["type"],
                "center": c.get("center"),
                "feature_count": len(c.get("features", [])),
                "sample_texts": [f["text"] for f in c.get("features", [])[:5]],
            }
            for c in clusters_v1
        ]

        # Convert features from mm to pixel coordinates for visual diff mapping
        from app.services.coordinate_converter import convert_mm_to_px
        features_v1 = convert_mm_to_px(
            features_v1,
            page_width_px,
            page_height_px,
            vector_data_v1["meta"]["page_width_mm"],
            vector_data_v1["meta"]["page_height_mm"]
        )

        linked_features = link_dimensions_to_features(features_v1, classified_dimensions)
        patterns_v1 = detect_hole_patterns(features_v1)
        pattern_links = link_pattern_to_dimensions(patterns_v1, classified_dimensions, vector_data_v1["text"])

        for dim in classified_dimensions:
            dim["tolerance_range"] = compute_tolerance_range(dim)

        measurements = compute_measurements(features_v1, patterns_v1)
        validation = validate_all(classified_dimensions, linked_features, pattern_links, measurements)

        # CANDIDATE (v2) — extract features for comparison
        vector_data_v2 = await run_in_threadpool(extract_clean_geometry, c_path)
        features_v2 = detect_features(vector_data_v2)

        # Convert candidate features to pixel coordinates too
        features_v2 = convert_mm_to_px(
            features_v2,
            page_width_px,
            page_height_px,
            vector_data_v2["meta"]["page_width_mm"],
            vector_data_v2["meta"]["page_height_mm"]
        )

        patterns_v2 = detect_hole_patterns(features_v2)

        # Cluster v2 + match with v1 (now that vector_data_v2 exists)
        clusters_v2 = detect_clusters(vector_data_v2.get("text", []))
        clusters_v2, _unassigned_v2 = assign_features_to_clusters(
            vector_data_v2.get("text", []), clusters_v2,
            page_width_mm=vector_data_v2["meta"]["page_width_mm"],
            page_height_mm=vector_data_v2["meta"]["page_height_mm"],
        )
        cluster_matching = match_clusters(clusters_v1, clusters_v2)

        # Phase 4: Compare features within each matched cluster
        from app.services.cluster_comparator import compare_clusters
        cluster_report = compare_clusters(cluster_matching["matched"])

        # 8a. Map visual diffs to features (KEY STEP - filters noise)
        from app.services.feature_mapper import map_diff_to_features

        # Extract bboxes from metadata
        diff_boxes = [d["bbox"] for d in metadata]

        # DEBUG: Log feature extraction results
        print(f"\n=== FEATURE MAPPING DEBUG ===")
        print(f"Visual diff boxes detected: {len(diff_boxes)}")
        print(f"Baseline features extracted: {len(features_v1)}")
        print(f"Candidate features extracted: {len(features_v2)}")

        # Log first few features to check structure
        if features_v1:
            print(f"\nBaseline feature sample (first 3):")
            for i, f in enumerate(features_v1[:3]):
                print(f"  Feature {i}: type={f.get('type')}, center={f.get('center')}, x_px={f.get('x_px')}, y_px={f.get('y_px')}")

        if features_v2:
            print(f"\nCandidate feature sample (first 3):")
            for i, f in enumerate(features_v2[:3]):
                print(f"  Feature {i}: type={f.get('type')}, center={f.get('center')}, x_px={f.get('x_px')}, y_px={f.get('y_px')}")

        # Map diffs to both baseline and candidate features
        mapped_baseline = map_diff_to_features(diff_boxes, features_v1)
        mapped_candidate = map_diff_to_features(diff_boxes, features_v2)

        # DEBUG: Log mapping results
        print(f"\nMapping results:")
        for i in range(len(diff_boxes)):
            diff = diff_boxes[i]
            mb = mapped_baseline[i]
            mc = mapped_candidate[i]
            print(f"  Diff {i}: bbox={diff}, baseline_match={mb['has_feature']}, candidate_match={mc['has_feature']}")

        # Filter: keep only diffs that overlap with features in EITHER image
        feature_mapped_metadata = []
        for i, diff in enumerate(metadata):
            has_feature_v1 = mapped_baseline[i]["has_feature"]
            has_feature_v2 = mapped_candidate[i]["has_feature"]

            if has_feature_v1 or has_feature_v2:
                # This diff overlaps with an engineering feature
                feature_mapped_metadata.append(diff)

        total_visual_diffs_before_filter = len(metadata)
        print(f"\nFiltering: {total_visual_diffs_before_filter} diffs → {len(feature_mapped_metadata)} feature-mapped diffs")
        print(f"=== END DEBUG ===\n")

        # Replace metadata with feature-filtered diffs
        metadata = feature_mapped_metadata

        # 8b. Normalize features into comparison-ready format
        page_width_mm = vector_data_v1["meta"]["page_width_mm"]
        page_height_mm = vector_data_v1["meta"]["page_height_mm"]

        def normalize_features(feats, pats):
            """Convert internal feature representation to comparison JSON schema"""
            holes = []
            threads = []
            key_dimensions = []

            for f in feats:
                if f.get("type") == "hole":
                    holes.append({
                        "diameter": f.get("diameter", f.get("radius", 0) * 2),
                        "count": 1,
                        "pcd": 0,  # Single hole has no PCD
                        "tolerance": f.get("tolerance"),
                        "thread": f.get("thread_spec"),
                        # Spatial data for zoom-to-change
                        "x_px": f.get("x_px", 0),
                        "y_px": f.get("y_px", 0),
                        "center_mm": f.get("center"),
                        "radius_mm": f.get("radius", 0),
                    })
                    if f.get("thread_spec"):
                        threads.append({"type": f["thread_spec"], "count": 1})

                # Extract dimension features (from dimension_extractor)
                elif f.get("type") in ["dimension", "diameter", "radius", "thread"]:
                    dim_type = f.get("type")
                    value = f.get("value")
                    tolerance = f.get("tolerance")

                    x_px = f.get("x_px", 0)
                    y_px = f.get("y_px", 0)

                    # ── NOISE FILTER: Skip non-engineering values ──
                    try:
                        v = float(value) if value is not None else None
                    except (ValueError, TypeError):
                        v = None

                    if v is None:
                        continue

                    # Skip zero-coordinate extractions (parsing failure)
                    if x_px == 0 and y_px == 0:
                        continue

                    # Skip values outside engineering dimension range
                    if v < 0.5 or v > 999:
                        continue

                    # Skip year-like integers (2000-2099)
                    if v == int(v) and 2000 <= int(v) <= 2099:
                        continue

                    # Skip single-digit integers (labels, not dimensions)
                    if v == int(v) and v <= 9:
                        continue

                    # Normalize value to 2 decimal places
                    value = round(v, 2)

                    feature_name = f"{dim_type}_{int(x_px)}_{int(y_px)}"

                    key_dimensions.append({
                        "feature": feature_name,
                        "value": value,
                        "type": dim_type,
                        "tolerance": tolerance,
                        "x_px": x_px,
                        "y_px": y_px,
                    })

            # Add patterns (which are groups of holes with PCD)
            # Need page dims for mm→px conversion (captured in outer scope)
            for p in pats:
                if p.get("type") == "pcd_pattern":
                    center = p.get("center", [0, 0])
                    # Convert pattern center mm → px for click-to-focus
                    pat_x_px = 0
                    pat_y_px = 0
                    if center and len(center) >= 2 and page_width_px and page_width_mm:
                        scale_x = page_width_px / page_width_mm
                        scale_y = page_height_px / page_height_mm
                        pat_x_px = center[0] * scale_x
                        pat_y_px = page_height_px - (center[1] * scale_y)

                    holes.append({
                        "diameter": p.get("hole_diameter", 0),
                        "count": p.get("count", 0),
                        "pcd": p.get("pcd", 0),
                        "tolerance": p.get("tolerance"),
                        "thread": None,
                        # Spatial data for zoom-to-change
                        "x_px": pat_x_px,
                        "y_px": pat_y_px,
                        "center_mm": center,
                    })

            # Debug: verify dimension coordinates
            print(f"\n=== NORMALIZED DIMENSIONS ({len(key_dimensions)} total) ===")
            for kd in key_dimensions[:5]:
                print(f"  {kd['feature']}: val={kd['value']}, x_px={kd['x_px']:.1f}, y_px={kd['y_px']:.1f}")
            if len(key_dimensions) > 5:
                print(f"  ... and {len(key_dimensions) - 5} more")
            print(f"=== END DIMENSIONS ===\n")

            return {
                "holes": holes,
                "threads": threads,
                "key_dimensions": key_dimensions
            }

        # ── NEW: Geometry-Text Fusion ──
        # Geometry defines WHERE features are, text defines WHAT they measure
        from app.services.geometry_text_fusion import fuse_geometry_and_text, normalize_fused_features
        from app.services.dimension_extractor import extract_dimensions

        # Extract raw dimension texts from both PDFs
        dims_v1 = extract_dimensions(vector_data_v1.get("text", []))
        dims_v2 = extract_dimensions(vector_data_v2.get("text", []))

        # Convert dimension mm coords to px (same as features)
        from app.services.coordinate_converter import convert_mm_to_px as cvt
        dims_v1 = cvt(dims_v1, page_width_px, page_height_px, page_width_mm, page_height_mm)
        dims_v2 = cvt(dims_v2, page_width_px, page_height_px,
                       vector_data_v2["meta"]["page_width_mm"],
                       vector_data_v2["meta"]["page_height_mm"])

        # Fuse geometry + text
        fused_v1 = fuse_geometry_and_text(features_v1, dims_v1)
        fused_v2 = fuse_geometry_and_text(features_v2, dims_v2)

        print(f"\n=== FUSION RESULTS ===")
        print(f"V1: {len(fused_v1)} fused features")
        print(f"V2: {len(fused_v2)} fused features")
        attached_v1 = sum(1 for f in fused_v1 if f.get("dimension_value") and f["type"] == "hole")
        print(f"V1 holes with text: {attached_v1}/{sum(1 for f in fused_v1 if f['type']=='hole')}")
        print(f"=== END FUSION ===\n")

        # Normalize into comparison format
        feature_v1_json = normalize_fused_features(fused_v1)
        feature_v2_json = normalize_fused_features(fused_v2)

        # Add patterns
        for p in patterns_v1:
            if p.get("type") == "pcd_pattern":
                center = p.get("center", [0, 0])
                pat_x_px = center[0] * (page_width_px / page_width_mm) if page_width_mm else 0
                pat_y_px = (page_height_px - center[1] * (page_height_px / page_height_mm)) if page_height_mm else 0
                feature_v1_json["holes"].append({
                    "diameter": p.get("hole_diameter", 0),
                    "count": p.get("count", 0),
                    "pcd": p.get("pcd", 0),
                    "tolerance": p.get("tolerance"),
                    "thread": None,
                    "x_px": pat_x_px,
                    "y_px": pat_y_px,
                    "center_mm": center,
                })
        for p in patterns_v2:
            if p.get("type") == "pcd_pattern":
                center = p.get("center", [0, 0])
                pat_x_px = center[0] * (page_width_px / vector_data_v2["meta"]["page_width_mm"]) if vector_data_v2["meta"]["page_width_mm"] else 0
                pat_y_px = (page_height_px - center[1] * (page_height_px / vector_data_v2["meta"]["page_height_mm"])) if vector_data_v2["meta"]["page_height_mm"] else 0
                feature_v2_json["holes"].append({
                    "diameter": p.get("hole_diameter", 0),
                    "count": p.get("count", 0),
                    "pcd": p.get("pcd", 0),
                    "tolerance": p.get("tolerance"),
                    "thread": None,
                    "x_px": pat_x_px,
                    "y_px": pat_y_px,
                    "center_mm": center,
                })

        print(f"Final V1: {len(feature_v1_json['holes'])} holes, {len(feature_v1_json['key_dimensions'])} dims")
        print(f"Final V2: {len(feature_v2_json['holes'])} holes, {len(feature_v2_json['key_dimensions'])} dims")

        # 8c. Run comparison engine
        comparison_report = None
        try:
            from app.services.compare_features import compare_features
            from app.services.report_generator import generate_report

            raw_comparison = compare_features(feature_v1_json, feature_v2_json)
            comparison_report = generate_report(raw_comparison)
        except Exception as e:
            # Non-blocking — visual diff works even if comparison fails
            import traceback
            print(f"Feature comparison failed: {e}")
            traceback.print_exc()

        # 8d. Map visual diff regions to engineering features
        # NOTE: Feature mapping now done earlier (line 346-367) with simpler logic
        # enriched_diffs = map_diff_to_features(...)
        # diff_classification = compute_classification_summary(enriched_diffs)

        # Use metadata directly (already feature-filtered)
        enriched_diffs = metadata
        diff_classification = {"feature": len(metadata), "annotation": 0, "layout": 0, "unknown": 0}

        # 9. Save to MongoDB for dashboard
        from datetime import datetime, timezone
        import uuid

        has_engineering_changes = bool(comparison_report and comparison_report.get("summary", {}).get("total_changes", 0) > 0)
        print(f"comparison_report is None: {comparison_report is None}, has_engineering_changes: {has_engineering_changes}")

        # PRODUCT RULE: If no engineering changes, wipe all visual diffs
        # This ensures frontend NEVER receives boxes when drawings are identical
        print(f"\n{'='*60}")
        print(f"DIFF FILTERING ENFORCEMENT")
        print(f"{'='*60}")
        print(f"Engineering changes detected: {has_engineering_changes}")
        print(f"Total changes in report: {comparison_report.get('summary', {}).get('total_changes', 0) if comparison_report else 'N/A'}")
        print(f"Visual diffs before filter: {len(enriched_diffs)}")

        # Enrich visual diffs with text content and classification
        from app.services.visual_diff_enricher import enrich_visual_diffs
        try:
            enriched_visual = enrich_visual_diffs(
                list(enriched_diffs),
                vector_data_v1.get("text", []),
                vector_data_v2.get("text", []),
                page_width_px, page_height_px,
                vector_data_v1["meta"]["page_width_mm"],
                vector_data_v1["meta"]["page_height_mm"],
            )
        except Exception as e:
            print(f"Visual diff enrichment failed: {e}")
            enriched_visual = list(enriched_diffs)

        # Preserve enriched visual diffs for the "Show Visual Changes" UI layer
        raw_visual_diffs = enriched_visual

        if not has_engineering_changes:
            print(f"⚠️  NO ENGINEERING CHANGES → Wiping {len(enriched_diffs)} diffs from primary layer")
            enriched_diffs = []
            metadata = []
        else:
            print(f"✓ Engineering changes detected → Keeping {len(enriched_diffs)} feature-mapped diffs")

        print(f"Visual diffs after filter: {len(enriched_diffs)}")
        print(f"{'='*60}\n")

        # Calculate supplier quality score (0-100)
        def calculate_quality_score(summary):
            """
            Simple, transparent scoring formula:
            - Start at 100
            - Critical issue: -15 points
            - Major issue: -5 points
            - Minor issue: -1 point
            - Floor at 0
            """
            if not summary:
                return 100

            score = 100 - (
                summary.get("critical", 0) * 15 +
                summary.get("major", 0) * 5 +
                summary.get("minor", 0) * 1
            )
            return max(0, score)

        summary = comparison_report.get("summary") if comparison_report else {"total_changes": 0, "critical": 0, "major": 0, "minor": 0}
        quality_score = calculate_quality_score(summary)

        comparison_doc = {
            "comparison_id": str(uuid.uuid4()),
            "baseline_filename": baseline.filename,
            "candidate_filename": candidate.filename,
            "supplier": supplier,
            "part_id": part_id or baseline.filename.split('.')[0],
            "summary": summary,
            "diff_classification": diff_classification,
            "has_engineering_changes": has_engineering_changes,
            "visual_diff_count": len(enriched_diffs),
            "quality_score": quality_score,
            "created_at": datetime.now(timezone.utc),
            # Approval workflow fields
            "status": "pending",
            "reviewer": None,
            "reviewer_email": None,
            "comments": None,
            "reviewed_at": None,
        }

        try:
            await db.comparisons.insert_one(comparison_doc)
        except Exception as e:
            print(f"MongoDB save failed: {e}")  # Non-blocking

        # 10. Return JSON response — API v1 contract
        analysis_time = round((time.perf_counter() - t_start) * 1000)
        return {
            "api_version": "v1",
            # ── Visual layer ──
            "baseline_image_url": baseline_image_url,
            "candidate_image_url": candidate_image_url,
            "diff_image_url": diff_image_url,
            "differences": enriched_diffs,
            "raw_visual_diffs": raw_visual_diffs,
            "total_visual_diffs_before_filter": total_visual_diffs_before_filter,
            # ── Feature data ──
            "classified_dimensions": classified_dimensions,
            "global_rules": global_rules,
            "features": features_v1,
            "linked_features": linked_features,
            "patterns": patterns_v1,
            "pattern_links": pattern_links,
            "validation": validation,
            "page_width_mm": vector_data_v1["meta"]["page_width_mm"],
            "page_height_mm": vector_data_v1["meta"]["page_height_mm"],
            # ── Engineering comparison ──
            "feature_v1": feature_v1_json,
            "feature_v2": feature_v2_json,
            "comparison_report": comparison_report,
            "has_engineering_changes": has_engineering_changes,
            "diff_classification": diff_classification,
            "gdt_text_diffs": _compute_gdt_text_diffs(feature_v1_json, feature_v2_json) if feature_v1_json and feature_v2_json else None,
            # ── Cluster analysis ──
            "clusters_detected": clusters_summary,
            "cluster_matching": {
                "matched_labels": cluster_matching["matched_labels"],
                "unmatched_master": cluster_matching["unmatched_master"],
                "unmatched_user": cluster_matching["unmatched_user"],
            },
            "cluster_report": cluster_report,
            "cross_view_issues": cross_view_v1.get("cross_view_issues", []),
            # ── Quality + baseline ──
            "analysis_quality": analysis_quality,
            "dimension_baseline": baseline_v1.get("dimension_stats", {}),
            # ── Workflow ──
            "comparison_id": comparison_doc["comparison_id"],
            "supplier": supplier,
            "part_id": part_id,
            "quality_score": quality_score,
            # ── Metadata ──
            "analysis_time_ms": analysis_time,
            "unassigned_feature_count": len(unassigned_v1),
        }

    finally:
        # Cleanup input PDFs
        if os.path.exists(b_path):
            os.remove(b_path)
        if os.path.exists(c_path):
            os.remove(c_path)


@router.post('/inspection-report')
async def inspection_report(
    baseline: UploadFile = File(...),
):
    """
    Generate a JSON inspection report for a single drawing.
    Runs the full vector pipeline: extraction, classification,
    feature detection, linking, measurement, and validation.
    """
    from datetime import datetime, timezone
    import uuid as _uuid

    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp:
        shutil.copyfileobj(baseline.file, tmp)
        pdf_path = tmp.name

    try:
        vector_data = await run_in_threadpool(extract_clean_geometry, pdf_path)
        classified_dims = classify_dimension_text(vector_data["text"])
        global_rules = extract_global_rules(
            vector_data["text"],
            vector_data["meta"]["page_width_mm"],
            vector_data["meta"]["page_height_mm"],
        )
        features = detect_features(vector_data)
        linked = link_dimensions_to_features(features, classified_dims)
        patterns = detect_hole_patterns(features)
        pat_links = link_pattern_to_dimensions(patterns, classified_dims, vector_data["text"])

        for dim in classified_dims:
            dim["tolerance_range"] = compute_tolerance_range(dim)

        meas = compute_measurements(features, patterns)
        validation = validate_all(classified_dims, linked, pat_links, meas)

        return {
            "report_id": _uuid.uuid4().hex,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": baseline.filename,
            "summary": validation["summary"],
            "global_rules": global_rules,
            "feature_validations": validation["feature_validations"],
            "pattern_validations": validation["pattern_validations"],
            "features_total": len(features),
            "patterns_total": len(patterns),
            "dimensions_total": len(classified_dims),
            "links_total": len(linked),
        }

    finally:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)


@router.post('/feature-compare')
async def feature_compare(request: Request):
    """
    Full decision-engine comparison between master and user feature sets.

    Runs: extraction -> canonicalization -> Hungarian optimal matching
          -> penalty-aware scoring -> stability -> cross-view validation
          -> system-level confidence

    Request body:
        {
            "master_features": [{"type": "hole", "diameter": 10, ...}, ...],
            "user_features":   [{"type": "hole", "diameter": 10, ...}, ...],
            "master_views":    {"FRONT": [...], "SIDE": [...]},  // optional
            "user_views":      {"FRONT": [...], "SIDE": [...]},  // optional
        }

    Returns full decision engine output for FeatureComparisonPanel.
    """
    from app.services.section_matcher import section_compare_full
    from app.services.feature_identity import assign_ids, full_cross_view_report

    body = await request.json()

    master = body.get("master_features", [])
    user = body.get("user_features", [])
    master_views = body.get("master_views")
    user_views = body.get("user_views")

    # Run section-aware comparison (full pipeline)
    result = section_compare_full(master, user, use_penalties=True)

    # Cross-view validation (if views provided)
    cross_view = None
    if master_views and user_views:
        all_views = {}
        for view_name in set(list(master_views.keys()) + list(user_views.keys())):
            m_feats = assign_ids(master_views.get(view_name, []))
            u_feats = assign_ids(user_views.get(view_name, []))
            all_views[view_name] = m_feats + u_feats
        cross_view = full_cross_view_report(all_views)

    def _serialize_pairs(pairs):
        return [{"master": m, "user": u} for m, u in pairs]

    return {
        "matched": _serialize_pairs(result["matched"]),
        "changed": _serialize_pairs(result["changed"]),
        "master_only": result["master_only"],
        "user_only": result["user_only"],
        "total_score": result["total_score"],
        "explanations": result["explanations"],
        "stability": result["stability"],
        "confidence": result["confidence"],
        "validation": result["validation"],
        "cross_view": cross_view,
        "rejected_pairs": result["rejected_pairs"],
        "sections": result["sections"],
        "fallback_used": result["fallback_used"],
        "fallback_count": result["fallback_count"],
    }


@router.post('/feature-feedback')
async def feature_feedback(request: Request):
    """
    Receive structured human feedback on match decisions from the UI.
    Feeds into FeedbackStore for penalty auto-tuning.

    Request body:
        {
            "feature": "O10 H7",
            "match": "O10 H8",
            "score": 0.60,
            "decision": "accept" | "reject",
            "reason_code": "geometry_mismatch" | "wrong_datum" | "threshold_issue" | "parser_error" | "other",
            "reason": "free text note" (optional),
            "reviewer": "engineer_name" (optional)
        }
    """
    from app.services.feature_extractor import FeedbackStore

    body = await request.json()
    store = FeedbackStore("/app/data/feedback.json")

    feature = body.get("feature", "")
    match = body.get("match", "")
    score = float(body.get("score", 0))
    decision = body.get("decision", "")
    reason_code = body.get("reason_code", "")
    reason = body.get("reason", "")
    reviewer = body.get("reviewer", "")

    # Combine reason_code and free text for structured storage
    full_reason = f"{reason_code}: {reason}".strip(": ") if reason_code else reason

    master_dict = {"raw": feature, "type": "unknown"}
    user_dict = {"raw": match, "type": "unknown"}

    if decision == "accept":
        store.record_accepted(master_dict, user_dict, score, reviewer)
    elif decision == "reject":
        store.record_rejected(master_dict, user_dict, score, reviewer, full_reason)
    else:
        raise HTTPException(status_code=400, detail="decision must be 'accept' or 'reject'")

    stats = store.get_stats()

    return {
        "success": True,
        "feedback_count": stats["total"],
        "reason_code": reason_code,
        "message": f"Feedback recorded: {decision}",
    }


@router.get('/feature-feedback/stats')
async def feature_feedback_stats():
    """Return feedback store statistics and suggested threshold adjustments."""
    from app.services.feature_extractor import FeedbackStore
    from app.services.feature_identity import tune_penalties

    store = FeedbackStore("/app/data/feedback.json")
    stats = store.get_stats()
    thresholds = store.suggest_thresholds()
    penalties = tune_penalties("/app/data/feedback.json")

    return {
        "stats": stats,
        "suggested_thresholds": thresholds,
        "suggested_penalties": penalties,
    }


_MAX_PDF_SIZE = 20 * 1024 * 1024  # 20 MB
_ALLOWED_CONTENT_TYPES = {"application/pdf"}


# ───────────────────────────────────────────────────────────────────────
# Orientation alignment helpers (used by /section-compare)
# ───────────────────────────────────────────────────────────────────────

def _quadrant(x: float, y: float, pw: float, ph: float) -> str:
    """Return one of TL/TR/BL/BR for a point on a page of size pw x ph."""
    left = x < pw / 2
    top = y < ph / 2
    if top and left:    return "TL"
    if top and not left: return "TR"
    if not top and left: return "BL"
    return "BR"


# Phrases that virtually always live in the title / revision block on
# Eicher engineering drawings.
_TITLE_BLOCK_ANCHORS = (
    "DRG NO", "DRAWING NO", "PART NO", "PART NUMBER",
    "EICHER", "REVISION", "REV NO", "ECO NO",
    "DRAWN BY", "CHECKED BY", "APPROVED BY", "SCALE",
    "SHEET", "MATERIAL",
)


def _title_block_quadrant_votes(pdf_path: str) -> dict:
    """Collect every title-block anchor hit on page 0 and return
    {quadrant: count}. Robust to false positives because it tallies
    *all* matches across many phrases instead of trusting the first
    one.
    """
    import fitz
    votes = {"TL": 0, "TR": 0, "BL": 0, "BR": 0}
    doc = fitz.open(pdf_path)
    try:
        page = doc[0]
        pw, ph = page.rect.width, page.rect.height
        for phrase in _TITLE_BLOCK_ANCHORS:
            for rect in page.search_for(phrase, quads=False) or []:
                cx = (rect.x0 + rect.x1) / 2
                cy = (rect.y0 + rect.y1) / 2
                votes[_quadrant(cx, cy, pw, ph)] += 1
    finally:
        doc.close()
    return votes


def _dominant_quadrant(votes: dict) -> str | None:
    """Return the quadrant that received clearly the most votes,
    or None if the result is ambiguous (no votes, or the leader
    isn't ahead of the runner-up by at least 2 votes).
    """
    total = sum(votes.values())
    if total < 3:
        return None
    ranked = sorted(votes.items(), key=lambda kv: kv[1], reverse=True)
    top_label, top_n = ranked[0]
    runner_n = ranked[1][1] if len(ranked) > 1 else 0
    if top_n - runner_n < 2:
        return None
    return top_label


def _detect_candidate_rotation(master_pdf: str, candidate_pdf: str) -> int:
    """Return the rotation (in degrees, CW) that should be applied to
    the candidate PDF so that its title block lands in the same
    quadrant as the master's. Conservative on purpose:

      • Both sides must produce an unambiguous title-block quadrant
        (multiple anchor matches with a clear winner). Otherwise we
        return 0 — a false rotation is far worse than a missed one.
      • Only 180° rotations are emitted. 90°/270° swap width and
        height which throws off every downstream coordinate-based
        extractor; we'd rather skip than corrupt the run.
    """
    m_dom = _dominant_quadrant(_title_block_quadrant_votes(master_pdf))
    u_dom = _dominant_quadrant(_title_block_quadrant_votes(candidate_pdf))
    if m_dom is None or u_dom is None:
        return 0
    if m_dom == u_dom:
        return 0
    # The only safe in-place rewrite is a 180° flip — that's when
    # the dominant quadrant lands in the diagonally opposite corner.
    diagonal = {"TL": "BR", "TR": "BL", "BL": "TR", "BR": "TL"}
    if diagonal[m_dom] == u_dom:
        return 180
    return 0


def _rewrite_pdf_with_rotation(pdf_path: str, rotation: int) -> None:
    """Rewrite `pdf_path` in place with `page.set_rotation(rotation)`
    applied to every page. Uses PyMuPDF's lossless rotation flag — text
    spans, bboxes, and vector geometry all come out in the rotated
    coordinate space, so downstream extractors keep working unchanged.
    """
    if not rotation:
        return
    import fitz
    doc = fitz.open(pdf_path)
    try:
        for page in doc:
            page.set_rotation((page.rotation + rotation) % 360)
        # incremental save back over the same path
        tmp_out = pdf_path + ".rot.pdf"
        doc.save(tmp_out, deflate=True)
    finally:
        doc.close()
    os.replace(tmp_out, pdf_path)


@router.post('/section-compare')
async def section_compare(
    master: UploadFile = File(...),
    candidate: UploadFile = File(...),
    supplier: str = Form(default="Unknown"),
    part_id: str = Form(default=""),
    db=Depends(get_db),
):
    """Section-aware CAD comparison: segment -> match -> classify.

    Returns structured JSON with per-section changes, notes, and revisions.
    """
    import logging
    import tempfile
    import os
    import re
    import time

    log = logging.getLogger("section_compare")

    # ── Input validation ──
    for label, upload in [("master", master), ("candidate", candidate)]:
        ct = upload.content_type or ""
        if ct and ct not in _ALLOWED_CONTENT_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"{label}: expected PDF, got {ct}",
            )

    from app.services.section_comparator import (
        segment_pdf, match_all_sections, classify_all_sections,
    )
    from app.services.notes_revision_extractor import (
        extract_notes, extract_revision_entries, extract_revision_changes,
        compare_notes, classify_all_revisions, classify_note_change,
    )
    from app.services.text_extractor import extract_text_entities, merge_text_spans
    from app.services.section_label_extractor import extract_section_regions_from_pdf

    # Save uploads to temp files
    m_tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    u_tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    try:
        m_bytes = await master.read()
        u_bytes = await candidate.read()

        for label, data in [("master", m_bytes), ("candidate", u_bytes)]:
            if len(data) > _MAX_PDF_SIZE:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    detail=f"{label}: file exceeds {_MAX_PDF_SIZE // (1024*1024)} MB limit",
                )
            if not data[:5] == b'%PDF-':
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"{label}: not a valid PDF file",
                )

        m_tmp.write(m_bytes)
        m_tmp.close()
        u_tmp.write(u_bytes)
        u_tmp.close()

        # Run pipeline in threadpool (CPU-bound)
        def _run():
            t0 = time.time()
            warnings = []

            # ── Step 0: orientation alignment ──
            # If the candidate was scanned/saved with a 90/180/270° rotation
            # vs. the master, every centroid lands far from the master and
            # the Hungarian matcher reports a flood of false MISSING+NEW
            # changes. Detect the rotation from the title-block position
            # and rewrite the candidate PDF in-place before segmentation.
            try:
                rot = _detect_candidate_rotation(m_tmp.name, u_tmp.name)
                if rot:
                    log.info("Candidate appears rotated %d° vs master — auto-rotating", rot)
                    _rewrite_pdf_with_rotation(u_tmp.name, rot)
                    warnings.append(f"Candidate auto-rotated {rot}° to align with master")
            except Exception as _re:
                log.warning("orientation detection failed: %s", _re)

            # ── Parallel segmentation ──
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=2) as ex:
                m_future = ex.submit(segment_pdf, m_tmp.name)
                u_future = ex.submit(segment_pdf, u_tmp.name)
                master_sections = m_future.result()
                user_sections = u_future.result()

            log.info("Segmentation completed in %.1fs", time.time() - t0)

            # Graceful degradation: if no sections detected, use GLOBAL
            if not master_sections:
                warnings.append("No sections detected in master — using GLOBAL fallback")
                log.warning("No sections detected in master PDF")
            if not user_sections:
                warnings.append("No sections detected in candidate — using GLOBAL fallback")
                log.warning("No sections detected in candidate PDF")

            # Match & classify
            match_results = match_all_sections(master_sections, user_sections)
            classified = classify_all_sections(match_results)

            # Notes & revision
            m_spans = extract_text_entities(m_tmp.name)
            m_merged = merge_text_spans(m_spans)
            u_spans = extract_text_entities(u_tmp.name)
            u_merged = merge_text_spans(u_spans)

            m_notes = extract_notes(m_merged)
            u_notes = extract_notes(u_merged)
            notes_diff = compare_notes(m_notes, u_notes)

            m_rev_changes = extract_revision_changes(m_merged)
            rev_classified = classify_all_revisions(m_rev_changes)

            m_revisions = extract_revision_entries(m_merged)

            # Render master + candidate PDFs to images for viewer
            from app.services.pdf_renderer import render_pdf_to_image as _render
            master_img_path = _render(m_tmp.name, zoom=2.0)
            candidate_img_path = _render(u_tmp.name, zoom=2.0)

            # Align candidate to master + compute visual diff overlay
            try:
                aligned_path = align_images(master_img_path, candidate_img_path)
            except Exception as _ae:
                log.warning("align_images failed, using raw candidate: %s", _ae)
                aligned_path = candidate_img_path

            try:
                diff_path, _diff_meta = compute_visual_diff(
                    master_img_path, aligned_path,
                    master_img_path, aligned_path,
                )
            except Exception as _de:
                log.warning("compute_visual_diff failed: %s", _de)
                diff_path = master_img_path

            # Page dimensions
            import fitz as _fitz
            _doc = _fitz.open(m_tmp.name)
            _page = _doc[0]
            pw, ph = _page.rect.width, _page.rect.height
            _doc.close()

            # Copy rendered images to static dir for serving
            import shutil as _shutil
            import uuid as _uuid
            _static_dir = Path("static") / "section_compare"
            _static_dir.mkdir(parents=True, exist_ok=True)
            _session = _uuid.uuid4().hex

            _master_name = f"master_{_session}.png"
            _shutil.copy2(master_img_path, _static_dir / _master_name)
            master_img_url = f"/static/section_compare/{_master_name}"

            _cand_name = f"candidate_{_session}.png"
            _shutil.copy2(aligned_path, _static_dir / _cand_name)
            candidate_img_url = f"/static/section_compare/{_cand_name}"

            _diff_name = f"diff_{_session}.png"
            _shutil.copy2(diff_path, _static_dir / _diff_name)
            diff_img_url = f"/static/section_compare/{_diff_name}"

            regions = extract_section_regions_from_pdf(m_tmp.name)

            # Build response
            sections_out = {}
            all_sections = sorted(
                set(master_sections.keys()) | set(user_sections.keys())
            )

            total_critical = 0
            total_major = 0
            total_minor = 0

            def _change_centroid(c):
                if c.get("type") == "MODIFIED":
                    return (c.get("master") or {}).get("centroid")
                return (c.get("feature") or {}).get("centroid")

            def _change_semtype(c):
                if c.get("type") == "MODIFIED":
                    return (c.get("master") or {}).get("semantic_type", "")
                return (c.get("feature") or {}).get("semantic_type", "")

            def _group_changes(changes, bin_x=60, bin_y=100):
                """Bin changes by (semantic_type, x_bin, y_bin) so a single
                engineering callout (dim + tolerance + GD&T stacked together)
                counts as ONE change instead of three. The y bin is taller
                than the x bin to absorb stacked annotations without merging
                horizontally-adjacent independent callouts."""
                groups = {}
                order = []
                for c in changes:
                    ctr = _change_centroid(c) or (0, 0)
                    key = (
                        c.get("type"),
                        _change_semtype(c),
                        round(ctr[0] / bin_x),
                        round(ctr[1] / bin_y),
                    )
                    if key not in groups:
                        groups[key] = []
                        order.append(key)
                    groups[key].append(c)
                return [groups[k] for k in order]

            _SEV_RANK = {"CRITICAL": 3, "MAJOR": 2, "MINOR": 1}

            def _fmt_attached(m_feat, u_feat):
                """Identify which fused field actually differs and build
                (label, master_str, user_str). Returns (None, None, None)
                if nothing differs."""
                m_gtol = m_feat.get("attached_gdt_tolerance")
                u_gtol = u_feat.get("attached_gdt_tolerance")
                m_dat = m_feat.get("attached_gdt_datums") or ()
                u_dat = u_feat.get("attached_gdt_datums") or ()
                if ((m_gtol is not None or u_gtol is not None)
                        and m_gtol != u_gtol) or m_dat != u_dat:
                    md = "-".join(m_dat)
                    ud = "-".join(u_dat)
                    m_str = f"{m_gtol if m_gtol is not None else '—'}" \
                            f"{' ' + md if md else ''}"
                    u_str = f"{u_gtol if u_gtol is not None else '—'}" \
                            f"{' ' + ud if ud else ''}"
                    return ("GD&T", m_str.strip(), u_str.strip())

                for k, label, prefix in (
                    ("attached_tolerance_pm", "Tolerance", "±"),
                    ("attached_upper", "Upper limit", "+"),
                    ("attached_lower", "Lower limit", ""),
                ):
                    mv = m_feat.get(k)
                    uv = u_feat.get(k)
                    if (mv is not None or uv is not None) and mv != uv:
                        return (
                            label,
                            f"{prefix}{mv}" if mv is not None else "—",
                            f"{prefix}{uv}" if uv is not None else "—",
                        )
                return (None, None, None)

            def _enrich_unchanged_text(entry, m_feat, u_feat):
                """If master_text == user_text, expose the differing
                attached field as a separate delta so the UI can render
                only the changed portion (instead of striking out the
                whole unchanged dimension)."""
                if (entry.get("master_text") or "").strip() != \
                   (entry.get("user_text") or "").strip():
                    return
                label, m_str, u_str = _fmt_attached(m_feat, u_feat)
                if label is None:
                    return
                entry["delta_label"] = label
                entry["delta_master"] = m_str
                entry["delta_user"] = u_str

            for sec in all_sections:
                changes = classified.get(sec, [])
                counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0}
                change_list = []

                grouped = _group_changes(changes)
                # Section feature pool for context lookups
                sec_pool = (master_sections.get(sec, [])
                            + user_sections.get(sec, []))

                for group in grouped:
                    # Pick the highest-severity change as the representative
                    rep = max(group, key=lambda x: _SEV_RANK.get(x["severity"], 0))
                    counts[rep["severity"]] += 1
                    c = rep

                    entry = {
                        "section": sec,
                        "severity": c["severity"],
                        "type": c["type"],
                    }
                    if c.get("reason_code"):
                        entry["reason_code"] = c["reason_code"]
                    if c.get("reason"):
                        entry["reason"] = c["reason"]

                    if c["type"] == "MODIFIED":
                        entry["master_text"] = c["master"].get("raw_text", "")
                        entry["user_text"] = c["user"].get("raw_text", "")
                        entry["changes"] = c.get("changes", [])
                        entry["semantic_type"] = c["master"].get("semantic_type", "")
                        if c["master"].get("critical_mark"):
                            entry["critical_mark"] = True
                        if c["master"].get("symbol_mark"):
                            entry["symbol_mark"] = c["master"]["symbol_mark"]
                        ctr = c["master"].get("centroid")
                        if ctr:
                            entry["centroid_norm"] = [ctr[0] / pw, ctr[1] / ph]
                        # When the raw text is identical on both sides, the
                        # change is in the FUSED metadata (attached GD&T,
                        # tolerance limits, etc.) — annotate the displayed
                        # text so the UI's diff view shows the real delta.
                        _enrich_unchanged_text(entry, c["master"], c["user"])
                    else:
                        f = c.get("feature", {})
                        entry["text"] = f.get("raw_text", "")
                        entry["semantic_type"] = f.get("semantic_type", "")
                        if f.get("critical_mark"):
                            entry["critical_mark"] = True
                        if f.get("symbol_mark"):
                            entry["symbol_mark"] = f["symbol_mark"]
                        ctr = f.get("centroid")
                        if ctr:
                            entry["centroid_norm"] = [ctr[0] / pw, ctr[1] / ph]

                    # Attach context: nearby raw texts from the section pool
                    rep_ctr = _change_centroid(c)
                    if rep_ctr and sec_pool:
                        own_texts = {
                            (entry.get("master_text") or "").strip(),
                            (entry.get("user_text") or "").strip(),
                            (entry.get("text") or "").strip(),
                        }
                        nearby = []
                        seen = set()
                        for sf in sec_pool:
                            sc = sf.get("centroid")
                            if not sc:
                                continue
                            if (abs(sc[0] - rep_ctr[0]) < 80
                                    and abs(sc[1] - rep_ctr[1]) < 80):
                                tx = (sf.get("raw_text") or "").strip()
                                if tx and tx not in own_texts and tx not in seen:
                                    seen.add(tx)
                                    nearby.append(tx)
                                    if len(nearby) >= 5:
                                        break
                        if nearby:
                            entry["context"] = nearby

                    # If the spatial group bundles multiple changes, expose
                    # the sibling texts so the UI can show "1 group, 3 items"
                    if len(group) > 1:
                        siblings = []
                        for sib in group:
                            if sib is c:
                                continue
                            if sib.get("type") == "MODIFIED":
                                mt = (sib.get("master") or {}).get("raw_text", "")
                                ut = (sib.get("user") or {}).get("raw_text", "")
                                siblings.append(f"{mt}→{ut}" if ut else mt)
                            else:
                                siblings.append(
                                    (sib.get("feature") or {}).get("raw_text", "")
                                )
                        siblings = [s for s in siblings if s]
                        if siblings:
                            entry["group_size"] = len(group)
                            entry["group_siblings"] = siblings

                    change_list.append(entry)

                total_critical += counts["CRITICAL"]
                total_major += counts["MAJOR"]
                total_minor += counts["MINOR"]

                # UNASSIGNED is an internal safety bucket created by
                # segment_pdf when features fall outside every detected
                # section region. It must contribute to global counts
                # but should never appear as a card in the UI.
                if sec == "UNASSIGNED":
                    continue

                mr = match_results.get(sec, {})
                # The section "M / U / matched" pill should reflect the
                # logical view, not the raw bucket sizes. Cross-section
                # pre-pass pairs land here even when one side originally
                # parsed in UNASSIGNED, so derive M/U from the matches +
                # the actual unmatched lists.
                matches_list = mr.get("matches", [])
                unm_master = mr.get("unmatched_master", [])
                unm_user = mr.get("unmatched_user", [])
                m_count = len(matches_list) + len(unm_master)
                u_count = len(matches_list) + len(unm_user)

                sections_out[sec] = {
                    "master_count": m_count,
                    "user_count": u_count,
                    "matched": len(matches_list),
                    "critical": counts["CRITICAL"],
                    "major": counts["MAJOR"],
                    "minor": counts["MINOR"],
                    "changes": change_list,
                }

            # ── Surface revision-block changes as a REVISION pseudo-section ──
            # The revision block contains explicit, machine-readable
            # statements of every engineering change (e.g. "POSITION TOL
            # 0.15 WAS 0.2 ON DIA 22.5"). These are the most reliable
            # source of ground truth — far more reliable than OCR of GD&T
            # frames. Surface them in sections_out so they show up in the
            # UI alongside geometry-derived diffs.
            rev_counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0}
            rev_change_list = []
            _SKIP_REV = {"NEW DRAWING RELEASE"}
            for rc in rev_classified:
                rtext = (rc.get("text") or "").strip()
                if not rtext or rtext.upper() in _SKIP_REV:
                    continue
                sev = rc.get("severity", "MAJOR")
                if sev not in rev_counts:
                    sev = "MAJOR"
                rev_counts[sev] += 1
                rev_change_list.append({
                    "section": "REVISION",
                    "severity": sev,
                    "type": "REVISION_NOTE",
                    "text": rtext,
                    "reason_code": "revision_block",
                    "reason": "Documented in drawing revision block",
                })

            if rev_change_list:
                total_critical += rev_counts["CRITICAL"]
                total_major += rev_counts["MAJOR"]
                total_minor += rev_counts["MINOR"]
                sections_out["REVISION"] = {
                    "master_count": len(rev_change_list),
                    "user_count": len(rev_change_list),
                    "matched": 0,
                    "critical": rev_counts["CRITICAL"],
                    "major": rev_counts["MAJOR"],
                    "minor": rev_counts["MINOR"],
                    "changes": rev_change_list,
                }

            # ── Dedup: collapse revision notes that describe the same
            # change as a geometric diff. Each removed revision is
            # attached as `evidence` on the matching geometric entry,
            # so the user still sees both sources but the count isn't
            # double-inflated.
            _NUM_RE = re.compile(r"\d+\.?\d*")
            _WAS_RE = re.compile(
                r"(\d+\.?\d*)\s+WAS\s+(\d+\.?\d*)", re.IGNORECASE
            )

            def _numeric_tokens(text):
                if not text:
                    return set()
                return set(_NUM_RE.findall(text))

            def _revision_was_now_pair(rev_text):
                """Pull (now_value, was_value) out of 'X WAS Y' if present."""
                m = _WAS_RE.search(rev_text or "")
                if not m:
                    return None
                return (m.group(1), m.group(2))

            def _revision_matches(rev_text, geo_entry):
                """Conservative dedup: only collapse when we're highly
                confident the revision and geometric entry describe the
                exact same numeric transition.

                A match requires:
                  • the geometric change is MODIFIED, AND
                  • EITHER the master/user values are exactly the
                    revision's (was, now) pair (in either order),
                  • OR at least 2 numeric tokens overlap AND the
                    semantic type aligns with the revision keyword.
                """
                if geo_entry.get("type") != "MODIFIED":
                    return 0
                rev_upper = (rev_text or "").upper()
                rev_tokens = _numeric_tokens(rev_text)
                if not rev_tokens:
                    return 0

                m_tokens = _numeric_tokens(geo_entry.get("master_text", ""))
                u_tokens = _numeric_tokens(geo_entry.get("user_text", ""))
                overlap = rev_tokens & (m_tokens | u_tokens)
                if not overlap:
                    return 0

                # Type alignment
                semtype = geo_entry.get("semantic_type", "")
                if "TOL" in rev_upper or "POSITION" in rev_upper:
                    if semtype not in (
                            "tolerance", "tolerance_limit",
                            "dimension", "diameter"):
                        return 0
                elif any(kw in rev_upper for kw in (
                        "CONCENTRICITY", "RUNOUT", "P-Q", "DATUM",
                        "PARALLELISM", "PERPENDICULARITY")):
                    if semtype not in ("gdt", "dimension", "diameter"):
                        return 0
                elif "CHAMFER" in rev_upper or "RADIUS" in rev_upper:
                    return 0

                # Strong: exact was/now pair appears on both sides
                pair = _revision_was_now_pair(rev_text)
                if pair is not None:
                    a, b = pair
                    sides = [(m_tokens, u_tokens), (u_tokens, m_tokens)]
                    for side1, side2 in sides:
                        if a in side1 and b in side2:
                            return 100
                # Medium: ≥2 distinct token overlap
                if len(overlap) >= 2:
                    return len(overlap) * 10
                # Otherwise: don't collapse — single-token overlap is
                # too noisy (one shared value can be coincidence).
                return 0

            if "REVISION" in sections_out:
                rev_section = sections_out["REVISION"]
                surviving_revs = []
                for rev_entry in rev_section["changes"]:
                    rev_text = rev_entry.get("text", "")
                    best = None
                    best_score = 0
                    for sec_name, sec_data in sections_out.items():
                        if sec_name == "REVISION":
                            continue
                        for geo_entry in sec_data["changes"]:
                            score = _revision_matches(rev_text, geo_entry)
                            if score > best_score:
                                best_score = score
                                best = (sec_name, geo_entry)

                    if best is not None:
                        _, geo_entry = best
                        geo_entry.setdefault("evidence", []).append({
                            "source": "revision",
                            "text": rev_text,
                            "severity": rev_entry.get("severity"),
                        })
                        sev = rev_entry.get("severity", "MAJOR")
                        if sev == "CRITICAL":
                            rev_section["critical"] -= 1
                            total_critical -= 1
                        elif sev == "MAJOR":
                            rev_section["major"] -= 1
                            total_major -= 1
                        elif sev == "MINOR":
                            rev_section["minor"] -= 1
                            total_minor -= 1
                    else:
                        surviving_revs.append(rev_entry)

                if surviving_revs:
                    rev_section["changes"] = surviving_revs
                    rev_section["master_count"] = len(surviving_revs)
                    rev_section["user_count"] = len(surviving_revs)
                else:
                    del sections_out["REVISION"]

            verdict = "FAIL" if total_critical > 0 else (
                "REVIEW" if total_major > 0 else "PASS"
            )

            return {
                "master_image_url": master_img_url,
                "baseline_image_url": master_img_url,
                "candidate_image_url": candidate_img_url,
                "diff_image_url": diff_img_url,
                "sections": sections_out,
                "page": {"width": pw, "height": ph},
                "regions": [
                    {
                        "label": r["label"],
                        "bbox": list(r["bbox"]),
                        "bbox_norm": [
                            r["bbox"][0] / pw, r["bbox"][1] / ph,
                            r["bbox"][2] / pw, r["bbox"][3] / ph,
                        ],
                    }
                    for r in regions
                ],
                "notes": {
                    "master_count": len(m_notes),
                    "user_count": len(u_notes),
                    "match_count": notes_diff["match_count"],
                    "missing": notes_diff["missing"],
                    "new": notes_diff["new"],
                    "missing_severity": [
                        classify_note_change(n) for n in notes_diff["missing"]
                    ],
                },
                "revisions": [
                    {
                        "revision": rev.get("revision", ""),
                        "eco": rev.get("eco", ""),
                        "date": rev.get("date", ""),
                        "changes": rev.get("changes", []),
                    }
                    for rev in m_revisions
                ],
                "revision_severity": [
                    c for c in rev_classified
                ],
                "summary": {
                    "critical": total_critical,
                    "major": total_major,
                    "minor": total_minor,
                    "verdict": verdict,
                },
                "status": "SUCCESS" if not warnings else "PARTIAL",
                "warnings": warnings,
                "timing_ms": round((time.time() - t0) * 1000),
            }

        result = await run_in_threadpool(_run)

        # ── Persist a comparison record so it shows on the Dashboard
        # and can be reviewed via /maps/review.
        try:
            import uuid as _uuid2
            from datetime import datetime, timezone

            _summary = result.get("summary", {}) or {}
            _crit = _summary.get("critical", 0)
            _maj = _summary.get("major", 0)
            _min = _summary.get("minor", 0)
            _quality_score = max(0, 100 - (_crit * 15 + _maj * 5 + _min * 1))
            _has_changes = (_crit + _maj + _min) > 0

            comparison_doc = {
                "comparison_id": str(_uuid2.uuid4()),
                "baseline_filename": master.filename,
                "candidate_filename": candidate.filename,
                "supplier": supplier,
                "part_id": part_id or (master.filename or "drawing").rsplit(".", 1)[0],
                "summary": {
                    "critical": _crit,
                    "major": _maj,
                    "minor": _min,
                    "total_changes": _crit + _maj + _min,
                    "verdict": _summary.get("verdict"),
                },
                "has_engineering_changes": _has_changes,
                "visual_diff_count": _crit + _maj + _min,
                "quality_score": _quality_score,
                "baseline_image_url": result.get("baseline_image_url"),
                "candidate_image_url": result.get("candidate_image_url"),
                "diff_image_url": result.get("diff_image_url"),
                "source": "section_compare",
                "created_at": datetime.now(timezone.utc),
                "status": "pending",
                "reviewer": None,
                "reviewer_email": None,
                "comments": None,
                "reviewed_at": None,
            }
            try:
                await db.comparisons.insert_one(comparison_doc)
                result["comparison_id"] = comparison_doc["comparison_id"]
                result["quality_score"] = _quality_score
            except Exception as _me:
                log.warning("MongoDB save failed for section_compare: %s", _me)
        except Exception as _pe:
            log.warning("Failed to build comparison_doc: %s", _pe)

        return result

    finally:
        os.unlink(m_tmp.name)
        os.unlink(u_tmp.name)
