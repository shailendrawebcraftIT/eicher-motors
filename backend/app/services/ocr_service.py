import os
import shutil
import logging
from pathlib import Path
import uuid

from app.core.config import get_settings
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

settings = get_settings()
_pipeline_instance = None
logger = logging.getLogger(__name__)


class OCRPipelineService:
    def __init__(self):
        # Imported at runtime so existing pipeline modules remain source of truth.
        from comparator import ComparisonEngine
        from geometry import GeometryEngine
        from ingest import ingest_pdfs
        from layout import detect_regions, save_region_crops
        from app.services.circle_diff_engine import compare_circles
        from app.services.alignment_service import AlignmentService

        self.compare_circles = compare_circles

        self.ingest_pdfs = ingest_pdfs
        self.detect_regions = detect_regions
        self.save_region_crops = save_region_crops
        self._drawing_ocr_cls = None
        if settings.enable_ocr:
            from ocr_engine import DrawingOCR

            self._drawing_ocr_cls = DrawingOCR
        self.ocr_engine = None
        self.geometry_engine = GeometryEngine()
        self.comparison_engine = ComparisonEngine()
        self.alignment_service = AlignmentService()

    def _get_ocr_engine(self):
        if self.ocr_engine is not None:
            return self.ocr_engine
        if self._drawing_ocr_cls is None:
            return None
        try:
            self.ocr_engine = self._drawing_ocr_cls()
            return self.ocr_engine
        except Exception as exc:
            logger.exception('OCR engine initialization failed; continuing without dimension OCR: %s', exc)
            return None

    def _workspace_dirs(self, base_path: Path) -> tuple[Path, Path, Path]:
        input_dir = base_path / 'input'
        images_dir = base_path / 'images'
        regions_dir = base_path / 'regions'
        input_dir.mkdir(parents=True, exist_ok=True)
        images_dir.mkdir(parents=True, exist_ok=True)
        regions_dir.mkdir(parents=True, exist_ok=True)
        return input_dir, images_dir, regions_dir

    def parse_pdf(self, pdf_path: Path, trace_id: str) -> dict:
        run_dir = settings.upload_path() / trace_id
        if run_dir.exists():
            shutil.rmtree(run_dir)
        input_dir, images_dir, regions_dir = self._workspace_dirs(run_dir)

        working_pdf_path = input_dir / pdf_path.name
        shutil.copy(pdf_path, working_pdf_path)

        # ── Vector-based geometry + text extraction (runs on PDF directly) ──
        logger.info('Running vector extraction for %s', pdf_path.name)
        vector_data = extract_clean_geometry(str(working_pdf_path))
        logger.info('Vector extraction complete: %s', list(vector_data.keys()))

        # ── Classify extracted text into engineering dimension types ──
        classified_dimensions = classify_dimension_text(vector_data["text"])
        logger.info('Dimension classification complete: %d dimensions found', len(classified_dimensions))

        # ── Extract global rules (notes, tolerances, title block) ──
        global_rules = extract_global_rules(
            vector_data["text"],
            vector_data["meta"]["page_width_mm"],
            vector_data["meta"]["page_height_mm"],
        )
        logger.info('Global rules extracted: units=%s, notes=%d, tolerances=%d',
                     global_rules["units"], len(global_rules["notes"]), len(global_rules["tolerances"]))

        # ── Detect engineering features from vector geometry ──
        features = detect_features(vector_data)
        logger.info('Feature detection complete: %d features found', len(features))

        # ── Link diameter dimensions to hole features ──
        linked_features = link_dimensions_to_features(features, classified_dimensions)
        logger.info('Dimension-feature linking complete: %d links established', len(linked_features))

        # ── Detect circular hole patterns (PCD) ──
        patterns = detect_hole_patterns(features)
        logger.info('Pattern detection complete: %d patterns found', len(patterns))

        # ── Link patterns to dimension/text annotations ──
        pattern_links = link_pattern_to_dimensions(patterns, classified_dimensions, vector_data["text"])
        logger.info('Pattern-dimension linking complete: %d links', len(pattern_links))

        # ── Compute tolerance ranges for all classified dimensions ──
        for dim in classified_dimensions:
            dim["tolerance_range"] = compute_tolerance_range(dim)
        logger.info('Tolerance ranges computed for %d dimensions', len(classified_dimensions))

        # ── Compute measurements from features and patterns ──
        measurements = compute_measurements(features, patterns)
        logger.info('Measurements computed: %d features, %d patterns',
                     len(measurements["feature_measurements"]),
                     len(measurements["pattern_measurements"]))

        # ── Validate: compare measured vs expected ──
        validation_results = validate_all(
            classified_dimensions, linked_features, pattern_links, measurements
        )
        logger.info('Validation complete: %d feature checks, %d pattern checks',
                     len(validation_results["feature_validations"]),
                     len(validation_results["pattern_validations"]))

        logger.info('Pipeline start for %s (dpi=%s)', pdf_path.name, settings.ingest_dpi)
        logger.info('Running ingest_pdfs...')
        self.ingest_pdfs(str(input_dir), str(images_dir), dpi=settings.ingest_dpi)
        logger.info('ingest_pdfs completed')
        image_files = sorted([p for p in images_dir.glob('*.png')])
        logger.info('Found %s image files', len(image_files))

        all_dimensions: list[str] = []
        all_circles: list[dict] = []
        feature_graphs: dict[str, list[float]] = {}

        for image in image_files:
            logger.info('Geometry stage for image %s', image.name)
            circles = self.geometry_engine.detect_circles(str(image))
            graph = self.geometry_engine.build_feature_graph(circles)
            all_circles.extend(circles)
            feature_graphs[image.name] = graph

            logger.info('Layout stage for image %s', image.name)
            regions = self.detect_regions(str(image))
            self.save_region_crops(str(image), regions, str(regions_dir))

        region_files = sorted(regions_dir.glob('*.png'))
        ocr_targets = region_files if region_files else image_files

        if settings.enable_ocr:
            ocr_engine = self._get_ocr_engine()
            if ocr_engine is not None:
                for region in ocr_targets:
                    try:
                        extracted = ocr_engine.extract_dimensions(str(region))
                        all_dimensions.extend([item['text'] for item in extracted if item.get('is_dimension')])
                    except Exception as exc:
                        logger.exception('OCR extraction failed for %s: %s', region, exc)
        else:
            logger.info('OCR stage skipped (ENABLE_OCR=false)')

        structured = {
            'dimensions': sorted(list({d.strip() for d in all_dimensions if d.strip()})),
            'classified_dimensions': classified_dimensions,
            'text_entities': vector_data["text"],
            'global_rules': global_rules,
            'features': features,
            'linked_features': linked_features,
            'patterns': patterns,
            'pattern_links': pattern_links,
            'measurements': measurements,
            'validation': validation_results,
            'circles': all_circles,
            'feature_graphs': feature_graphs,
            'vector_geometry': {
                'lines': vector_data["lines"],
                'arcs': vector_data["arcs"],
                'circles': vector_data["circles"],
                'meta': vector_data["meta"],
            },
            'meta': {
                'source_pdf': pdf_path.name,
                'image_count': len(image_files),
                'region_count': len(region_files),
                'trace_id': trace_id,
            },
        }
        return structured

    def compare(self, reference_data: dict, uploaded_data: dict) -> dict:
        # 1. Normalize and Use Deterministic Geometric Matcher
        def normalize_circles(circles):
            normalized = []
            for c in circles:
                center = c.get('center', [0, 0])
                if isinstance(center, (list, tuple)):
                    center_dict = {'x': center[0], 'y': center[1]}
                else:
                    center_dict = center
                    
                normalized.append({
                    'id': c.get('id', str(uuid.uuid4())),
                    'center': center_dict,
                    'radius': c.get('radius', c.get('r', 0)),
                })
            return normalized

        ref_circles = normalize_circles(reference_data.get('circles', []))
        up_circles = normalize_circles(uploaded_data.get('circles', []))
        
        # 1. Align candidate drawing to reference
        aligned_up_circles, alignment_params = self.alignment_service.align_drawings(ref_circles, up_circles)
        
        # 2. Use Deterministic Geometric Matcher
        # Tolerance defaults
        POS_TOLERANCE = 50.0 
        RAD_TOLERANCE = 5.0
        
        diff_result = self.compare_circles(
            ref_circles,
            aligned_up_circles,
            position_tolerance=POS_TOLERANCE,
            radius_tolerance=RAD_TOLERANCE
        )
        
        # 2. visual_data population (maintained for sidebar visualization)
        visual_data = None
        try:
            ref_meta = reference_data.get('meta', {})
            up_meta = uploaded_data.get('meta', {})
            ref_trace = ref_meta.get('trace_id')
            up_trace = up_meta.get('trace_id')
            
            if ref_trace and up_trace:
                logger.info("Generating visual context for geometric diff")
                import cv2
                
                def get_first_image_info(trace_id):
                    trace_dir = settings.upload_path() / trace_id / 'images'
                    if not trace_dir.exists(): return None, None, None
                    images = sorted(list(trace_dir.glob('*.png')))
                    if not images: return None, None, None
                    
                    img_path = images[0]
                    img = cv2.imread(str(img_path))
                    if img is None: return None, None, None
                    h, w = img.shape[:2]
                    url = f"/static/{trace_id}/images/{img_path.name}"
                    return url, w, h

                ref_url, ref_w, ref_h = get_first_image_info(ref_trace)
                up_url, up_w, up_h = get_first_image_info(up_trace)
                
                if ref_url and up_url:
                    ref_lookup = {c['id']: c for c in ref_circles}
                    up_lookup = {c['id']: c for c in aligned_up_circles}
                    
                    legacy_diff = {
                        "missing_circles": [
                            {"x": ref_lookup[d['baseline_id']]['center']['x'], 
                             "y": ref_lookup[d['baseline_id']]['center']['y'], 
                             "r": ref_lookup[d['baseline_id']]['radius']}
                            for d in diff_result['diff_entities'] if d['status'] == 'missing'
                        ],
                        "extra_circles": [
                            {"x": up_lookup[d['candidate_id']]['center']['x'], 
                             "y": up_lookup[d['candidate_id']]['center']['y'], 
                             "r": up_lookup[d['candidate_id']]['radius']}
                            for d in diff_result['diff_entities'] if d['status'] == 'extra'
                        ]
                    }

                    visual_data = {
                        "original_image_url": ref_url,
                        "candidate_image_url": up_url,
                        "image_width": ref_w, 
                        "image_height": ref_h,
                        "alignment": alignment_params,
                        "diff": legacy_diff
                    }

        except Exception as e:
            logger.exception("Visual data population failed: %s", e)

        # 3. Final Production Response
        return {
            'summary': diff_result['summary'],
            'diff_entities': diff_result['diff_entities'],
            'visual': visual_data
        }


def get_pipeline_service() -> OCRPipelineService:
    global _pipeline_instance
    if _pipeline_instance is None:
        _pipeline_instance = OCRPipelineService()
    return _pipeline_instance
