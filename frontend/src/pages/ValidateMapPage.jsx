import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch';
import Navbar from '../components/Navbar';
import DimensionPanel from '../components/DimensionPanel';
import ComparisonReport from '../components/ComparisonReport';
import api from '../api/client';

const VIEW_MODES = [
  { key: 'diff', label: 'Diff View' },
  { key: 'baseline', label: 'Baseline' },
  { key: 'candidate', label: 'Candidate' },
];

const SUPPLIERS = [
  'Supplier A',
  'Supplier B',
  'Supplier C',
  'Supplier D',
  'Internal Production',
  'Unknown',
];

export default function ValidateMapPage() {
  const [baselineFile, setBaselineFile] = useState(null);
  const [candidateFile, setCandidateFile] = useState(null);
  const [supplier, setSupplier] = useState('Unknown');
  const [partId, setPartId] = useState('');
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [activeView, setActiveView] = useState('baseline');
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [focusedChange, setFocusedChange] = useState(null); // { x_px, y_px, severity, idx }
  const [focusedChangeIdx, setFocusedChangeIdx] = useState(-1);
  const [selectedDimensionId, setSelectedDimensionId] = useState(null);
  const [hoveredFeatureId, setHoveredFeatureId] = useState(null);
  const [showOnlyIssues, setShowOnlyIssues] = useState(false);
  const [compareReport, setCompareReport] = useState(null);
  const [comparisonId, setComparisonId] = useState(null);
  const [totalVisualDiffsBeforeFilter, setTotalVisualDiffsBeforeFilter] = useState(0);
  const [rawVisualDiffs, setRawVisualDiffs] = useState([]);
  const [showTextChanges, setShowTextChanges] = useState(false);
  const [textChangesExpanded, setTextChangesExpanded] = useState(false);
  const [showVisualDiffs, setShowVisualDiffs] = useState(false);
  const [visualDiffIdx, setVisualDiffIdx] = useState(-1);
  const [clusterReport, setClusterReport] = useState([]);
  const [selectedCluster, setSelectedCluster] = useState(null);
  const [analysisTimeMs, setAnalysisTimeMs] = useState(null);

  const [baselineImageUrl, setBaselineImageUrl] = useState(null);
  const [candidateImageUrl, setCandidateImageUrl] = useState(null);
  const [diffImageUrl, setDiffImageUrl] = useState(null);

  const imageRef = useRef(null);
  const transformComponentRef = useRef(null);
  const fsTransformRef = useRef(null);
  const fsContainerRef = useRef(null);
  const fsFitScaleRef = useRef(0.05);
  const [imageScale, setImageScale] = useState(1);
  const [naturalDimensions, setNaturalDimensions] = useState({ width: 0, height: 0 });
  const [fsViewMode, setFsViewMode] = useState('fit'); // 'fit' | 'zoomed'
  const [fsZoomPct, setFsZoomPct] = useState(100);

  const handleImageLoad = (e) => {
    const { naturalWidth, naturalHeight, offsetWidth } = e.currentTarget;
    setNaturalDimensions({ width: naturalWidth, height: naturalHeight });
    if (naturalWidth > 0) {
      setImageScale(offsetWidth / naturalWidth);
    }
  };

  // Force view reset when no engineering changes detected
  useEffect(() => {
    if (result && !result.has_engineering_changes) {
      setActiveView('baseline');
    }
  }, [result]);

  useEffect(() => {
    const updateScale = () => {
      if (imageRef.current && naturalDimensions.width > 0) {
        setImageScale(imageRef.current.offsetWidth / naturalDimensions.width);
      }
    };
    window.addEventListener('resize', updateScale);
    return () => window.removeEventListener('resize', updateScale);
  }, [naturalDimensions, activeView]);

  // ── Reusable fit-to-screen for fullscreen viewport ──
  const fitToScreen = useCallback((animate = true) => {
    const container = fsContainerRef.current;
    const wrapper = fsTransformRef.current;
    if (!container || !wrapper) return;

    const img = container.querySelector('img');
    if (!img || !img.naturalWidth || !img.naturalHeight) return;

    const cw = container.clientWidth;
    const ch = container.clientHeight;
    const iw = img.naturalWidth;
    const ih = img.naturalHeight;
    const pad = 40;

    const scale = Math.min(
      (cw - pad * 2) / iw,
      (ch - pad * 2) / ih,
      1 // never upscale beyond 1:1
    );

    const tx = (cw - iw * scale) / 2;
    const ty = (ch - ih * scale) / 2;

    // Store fit scale as the zoom floor
    fsFitScaleRef.current = scale;
    setFsViewMode('fit');
    setFsZoomPct(Math.round(scale * 100));

    wrapper.setTransform(tx, ty, scale, animate ? 300 : 0, 'easeOut');
  }, []);

  // Track zoom changes — clamp over-zoom-out and update view mode
  const handleFsTransformed = useCallback((_ref, state) => {
    const { scale } = state;
    const fitScale = fsFitScaleRef.current;

    setFsZoomPct(Math.round(scale * 100));

    // Determine view mode
    if (Math.abs(scale - fitScale) < 0.005) {
      setFsViewMode('fit');
    } else {
      setFsViewMode('zoomed');
    }

    // Clamp: if user zoomed out past fit scale, snap back
    if (scale < fitScale - 0.005) {
      const wrapper = fsTransformRef.current;
      if (wrapper) {
        requestAnimationFrame(() => fitToScreen(true));
      }
    }
  }, [fitToScreen]);

  // When fullscreen image loads, auto-fit (no animation to avoid flash)
  const handleFsImageLoad = useCallback((e) => {
    if (!e.currentTarget.naturalWidth || !e.currentTarget.naturalHeight) return;
    // Double-rAF: first lets browser layout the image, second applies transform
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        fitToScreen(false);
      });
    });
  }, [fitToScreen]);

  // Re-fit on window resize while fullscreen
  useEffect(() => {
    if (!isFullscreen) return;
    const handleResize = () => fitToScreen(false);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [isFullscreen, fitToScreen]);

  // Smooth entry animation + reset state when entering fullscreen
  useEffect(() => {
    if (!isFullscreen) {
      setFsViewMode('fit');
      setFsZoomPct(100);
      return;
    }
    // The image may already be cached — try fitting immediately after mount
    const timer = setTimeout(() => fitToScreen(true), 60);
    return () => clearTimeout(timer);
  }, [isFullscreen, fitToScreen]);

  // Keyboard shortcuts while fullscreen: ESC (close), F (fit)
  useEffect(() => {
    if (!isFullscreen) return;
    const handler = (e) => {
      if (e.key === 'Escape') setIsFullscreen(false);
      if (e.key === 'f' || e.key === 'F') fitToScreen(true);
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [isFullscreen, fitToScreen]);

  const submit = async (e) => {
    e.preventDefault();
    setResult(null);
    setError('');
    setActiveView('baseline');
    setBaselineImageUrl(null);
    setCandidateImageUrl(null);
    setDiffImageUrl(null);

    if (!baselineFile || !candidateFile) {
      setError('Please select both Baseline and Candidate PDF files for validation.');
      return;
    }

    setLoading(true);
    try {
      const formData = new FormData();
      formData.append('baseline', baselineFile);
      formData.append('candidate', candidateFile);
      formData.append('supplier', supplier);
      formData.append('part_id', partId || baselineFile.name.split('.')[0]);

      const res = await api.post('/maps/visual-diff', formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });

      const rawData = res.data;
      console.log("📊 Visual Diff API Response:", rawData);
      console.log("✅ feature_v1 present:", !!rawData.feature_v1);
      console.log("✅ feature_v2 present:", !!rawData.feature_v2);
      console.log("✅ comparison_report present:", !!rawData.comparison_report);
      console.log("🎨 Diff Classification:", rawData.diff_classification);
      console.log("🔧 Has Engineering Changes:", rawData.has_engineering_changes);
      console.log("📦 Differences from backend:", rawData.differences?.length || 0);

      // HARD CONTROL: If no engineering changes, force clean UX
      const hasEngineeringChanges = rawData.has_engineering_changes;

      // 🔒 FRONTEND HARD OVERRIDE - Enforce backend truth
      // Create immutable clean data (NEVER mutate API response)
      const cleanData = {
        ...rawData,
        differences: hasEngineeringChanges ? (rawData.differences || []) : []
      };

      if (!hasEngineeringChanges) {
        console.log("⚠️  FRONTEND OVERRIDE: No engineering changes detected");
        console.log(`   Wiping ${rawData.differences?.length || 0} visual diffs (CV noise)`);
        // Force switch away from diff view (no visual noise allowed)
        setActiveView('baseline');
        console.log("✅ No engineering changes - visual diff disabled, differences wiped");
      }

      // Store comparison ID for review workflow
      if (cleanData.comparison_id) {
        setComparisonId(cleanData.comparison_id);
        console.log("✅ Comparison ID:", cleanData.comparison_id);
      }

      // Store analysis metadata for audit trail + text change layer
      const rawDiffCount = rawData.total_visual_diffs_before_filter || rawData.differences?.length || 0;
      setTotalVisualDiffsBeforeFilter(rawDiffCount);
      // Use raw_visual_diffs (preserved before backend wipe) or fall back to differences
      const rawDiffs = rawData.raw_visual_diffs || rawData.differences || [];
      console.log(`📊 rawVisualDiffs: ${rawDiffs.length} items`);
      setRawVisualDiffs(rawDiffs);
      setAnalysisTimeMs(rawData.analysis_time_ms || null);

      console.log("📊 Final differences count being set:", cleanData.differences?.length || 0);
      setResult(cleanData);
      setBaselineImageUrl(cleanData.baseline_image_url);
      setCandidateImageUrl(cleanData.candidate_image_url);
      setDiffImageUrl(cleanData.diff_image_url);

      // Feature comparison report — available when backend includes feature JSONs
      if (cleanData.feature_v1 && cleanData.feature_v2) {
        try {
          const cmpRes = await api.post('/compare', {
            v1: cleanData.feature_v1,
            v2: cleanData.feature_v2,
            text_report: true,
          });
          setCompareReport(cmpRes.data);
        } catch {
          // non-blocking — visual diff still shows even if compare fails
        }
      } else if (cleanData.comparison_report) {
        setCompareReport(cleanData.comparison_report);
      }

      // Store cluster comparison report
      if (cleanData.cluster_report) {
        setClusterReport(cleanData.cluster_report);
      }
    } catch (err) {
      setError(err?.response?.data?.detail || 'Visual diff process failed.');
    } finally {
      setLoading(false);
    }
  };

  const currentImageUrl = activeView === 'baseline' ? baselineImageUrl
    : activeView === 'candidate' ? candidateImageUrl
      : diffImageUrl;

  const differences = result?.differences || [];
  // Apply type filter
  const dimensions = result?.classified_dimensions || [];
  const globalRules = result?.global_rules || {};
  const features = result?.features || [];
  const linkedFeatures = result?.linked_features || [];
  const patterns = result?.patterns || [];
  const validation = result?.validation || {};
  const valSummary = validation?.summary || { total: 0, pass: 0, warning: 0, fail: 0 };
  const pageWidthMm = result?.page_width_mm || 1;
  const pageHeightMm = result?.page_height_mm || 1;

  // Build dimension↔feature lookups from linked_features
  const linkMap = new Map(linkedFeatures.map(l => [l.dimension_id, l]));
  const featureToDim = new Map(linkedFeatures.map(l => [l.feature_id, l.dimension_id]));
  const linkedFeatureIds = new Set(linkedFeatures.map(l => l.feature_id));

  // Validation lookups: feature_id → result, dimension_id → result, pattern_id → results[]
  const featValMap = new Map((validation?.feature_validations || []).map(v => [v.feature_id, v]));
  const dimValMap = new Map((validation?.feature_validations || []).map(v => [v.dimension_id, v]));
  const patValMap = new Map();
  for (const pv of (validation?.pattern_validations || [])) {
    if (!patValMap.has(pv.pattern_id)) patValMap.set(pv.pattern_id, []);
    patValMap.get(pv.pattern_id).push(pv);
  }

  const selectedLink = selectedDimensionId ? linkMap.get(selectedDimensionId) : null;
  const highlightedFeatureId = selectedLink?.feature_id || null;

  // Bidirectional: hovering a feature highlights its dimension
  const hoveredDimensionId = hoveredFeatureId ? featureToDim.get(hoveredFeatureId) : null;

  // mm → pixel conversion (features are in mm, image is in pixels)
  const mmToPixelX = (mm) => (mm / pageWidthMm) * naturalDimensions.width * imageScale;
  const mmToPixelY = (mm) => ((pageHeightMm - mm) / pageHeightMm) * naturalDimensions.height * imageScale;
  const mmToPixelR = (mm) => (mm / pageWidthMm) * naturalDimensions.width * imageScale;

  // Filter dimensions for "Only Issues" mode
  const filteredDimensions = showOnlyIssues
    ? dimensions.filter(d => {
        const vr = dimValMap.get(d.id);
        return vr && (vr.status === 'FAIL' || vr.status === 'WARNING');
      })
    : dimensions;

  // Click-to-focus: zoom to a feature on the canvas
  const zoomToFeature = useCallback((featId) => {
    const feat = features.find(f => f.feature_id === featId);
    if (!feat || !transformComponentRef.current || !naturalDimensions.width) return;
    const cx = mmToPixelX(feat.center[0]) / imageScale;
    const cy = mmToPixelY(feat.center[1]) / imageScale;
    const { setTransform } = transformComponentRef.current;
    const containerEl = imageRef.current?.parentElement;
    if (!containerEl) return;
    const cw = containerEl.offsetWidth || 800;
    const ch = containerEl.offsetHeight || 600;
    const zoom = 3;
    setTransform(-cx * zoom + cw / 2, -cy * zoom + ch / 2, zoom, 300, 'easeOut');
  }, [features, naturalDimensions, imageScale, pageWidthMm, pageHeightMm]);

  // Export inspection report as JSON download
  const exportReport = useCallback(() => {
    if (!validation?.summary) return;
    const report = {
      timestamp: new Date().toISOString(),
      summary: valSummary,
      global_rules: globalRules,
      feature_validations: validation.feature_validations || [],
      pattern_validations: validation.pattern_validations || [],
      features_total: features.length,
      patterns_total: patterns.length,
      dimensions_total: dimensions.length,
    };
    const blob = new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `inspection-report-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  }, [validation, valSummary, globalRules, features, patterns, dimensions]);

  // Build flat list of all engineering changes (for Next/Previous navigation)
  const allChanges = useMemo(() => {
    if (!compareReport?.report) return [];
    const list = [];
    for (const sev of ['critical', 'major', 'minor']) {
      for (const item of (compareReport.report[sev] || [])) {
        list.push({ ...item, severity: sev });
      }
    }
    return list;
  }, [compareReport]);

  // Focus a specific change by index in allChanges
  const focusChangeByIndex = useCallback((idx) => {
    if (idx < 0 || idx >= allChanges.length) return;
    const item = allChanges[idx];
    const loc = item.location;
    setFocusedChangeIdx(idx);

    // Resolve pixel coordinates — prefer x_px/y_px, fallback to center_mm conversion
    let focusX = null;
    let focusY = null;

    if (loc) {
      if (loc.x_px !== undefined && loc.x_px !== 0) {
        focusX = loc.x_px;
        focusY = loc.y_px;
      } else if (loc.center_mm && naturalDimensions.width > 0) {
        // Convert mm to pixel (with Y-flip for bottom-left origin)
        focusX = (loc.center_mm[0] / pageWidthMm) * naturalDimensions.width;
        focusY = ((pageHeightMm - loc.center_mm[1]) / pageHeightMm) * naturalDimensions.height;
      }
    }

    if (focusX !== null && focusY !== null) {
      console.log('🎯 Focus change:', item.severity, 'at px:', focusX.toFixed(1), focusY.toFixed(1), 'imageScale:', imageScale);
      // Build concise callout label from change description
      const label = item.feature
        ? `${item.change_type || 'changed'} · ${item.feature}`
        : item.change_type || '';
      setFocusedChange({ x_px: focusX, y_px: focusY, severity: item.severity, label });
      if (transformComponentRef.current) {
        const containerEl = imageRef.current?.parentElement;
        if (!containerEl) return;
        const cw = containerEl.offsetWidth || 800;
        const ch = containerEl.offsetHeight || 600;
        const zoom = 2;
        const px = focusX * imageScale;
        const py = focusY * imageScale;
        transformComponentRef.current.setTransform(
          -px * zoom + cw / 2,
          -py * zoom + ch / 2,
          zoom, 300, 'easeOut'
        );
      }
    } else {
      setFocusedChange(null);
      console.log('⚠️ No location for:', item.feature, 'loc:', loc);
    }
  }, [allChanges, imageScale, naturalDimensions, pageWidthMm, pageHeightMm]);

  // Navigate visual diffs with zoom
  const focusVisualDiff = useCallback((idx) => {
    if (idx < 0 || idx >= rawVisualDiffs.length) return;
    setVisualDiffIdx(idx);
    const diff = rawVisualDiffs[idx];
    const bbox = diff.bbox; // [x, y, w, h] in original image pixels
    if (!bbox || !transformComponentRef.current || !imageScale || imageScale <= 0) return;

    // Center of the diff box in the displayed image coordinates
    // bbox values are in original image pixels, imageScale converts to displayed size
    const cx = (bbox[0] + bbox[2] / 2) * imageScale;
    const cy = (bbox[1] + bbox[3] / 2) * imageScale;

    const containerEl = imageRef.current?.parentElement;
    if (!containerEl) return;
    const cw = containerEl.offsetWidth || 800;
    const ch = containerEl.offsetHeight || 600;

    // Zoom level based on diff size — larger diffs need less zoom
    const diffW = bbox[2] * imageScale;
    const diffH = bbox[3] * imageScale;
    const maxDiffDim = Math.max(diffW, diffH, 50);
    const zoom = Math.min(3, Math.max(1.5, Math.min(cw, ch) / (maxDiffDim * 4)));

    // Pan so the center of the diff is at the center of the viewport
    const tx = cw / 2 - cx * zoom;
    const ty = ch / 2 - cy * zoom;

    transformComponentRef.current.setTransform(tx, ty, zoom, 300, 'easeOut');
  }, [rawVisualDiffs, imageScale]);

  // Auto-focus first critical change when report loads
  useEffect(() => {
    if (allChanges.length > 0 && focusedChangeIdx === -1 && imageScale > 0) {
      // Small delay to let the image render first
      const timer = setTimeout(() => focusChangeByIndex(0), 500);
      return () => clearTimeout(timer);
    }
  }, [allChanges, focusedChangeIdx, imageScale, focusChangeByIndex]);

  return (
    <div className="page bp-theme">
      <Navbar />

      <style>{`
        /* ── Calm precision highlight: thin box + crosshair + floating tag ── */
        .vmp-focus-highlight {
          position: absolute;
          pointer-events: none;
          z-index: 20;
          border-radius: 1px;
          transform: translate(-50%, -50%);
          transition: left 0.3s ease, top 0.3s ease, opacity 0.3s ease;
        }
        .vmp-focus-highlight-critical { border: 1.5px solid rgba(239, 68, 68, 0.7); }
        .vmp-focus-highlight-major    { border: 1.5px solid rgba(249, 115, 22, 0.7); }
        .vmp-focus-highlight-minor    { border: 1.5px solid rgba(234, 179, 8, 0.6); }
        /* Corner ticks */
        .vmp-focus-highlight::before,
        .vmp-focus-highlight::after {
          content: '';
          position: absolute;
          width: 6px;
          height: 6px;
          border-color: inherit;
          border-style: solid;
        }
        .vmp-focus-highlight::before { top: -1px; left: -1px; border-width: 1.5px 0 0 1.5px; }
        .vmp-focus-highlight::after  { bottom: -1px; right: -1px; border-width: 0 1.5px 1.5px 0; }
        /* Small crosshair at center */
        .vmp-focus-marker {
          position: absolute;
          width: 5px;
          height: 5px;
          border-radius: 50%;
          transform: translate(-50%, -50%);
          pointer-events: none;
          z-index: 21;
          transition: left 0.3s ease, top 0.3s ease;
        }
        .vmp-focus-marker-critical { background: #ef4444; }
        .vmp-focus-marker-major    { background: #f97316; }
        .vmp-focus-marker-minor    { background: #eab308; }
        /* Floating tag — small, beside the feature, not on top */
        .vmp-focus-callout {
          position: absolute;
          pointer-events: none;
          z-index: 22;
          padding: 2px 6px;
          border-radius: 2px;
          font-family: 'JetBrains Mono', monospace;
          font-size: 8px;
          font-weight: 600;
          letter-spacing: 0.03em;
          white-space: nowrap;
          transition: left 0.3s ease, top 0.3s ease, opacity 0.3s ease;
        }
        .vmp-focus-callout-critical { background: rgba(239,68,68,0.85); color: #fff; }
        .vmp-focus-callout-major    { background: rgba(249,115,22,0.85); color: #fff; }
        .vmp-focus-callout-minor    { background: rgba(234,179,8,0.85); color: #1a1a1a; }
        .vmp-highlight-region {
          position: absolute;
          pointer-events: auto;
          cursor: pointer;
          z-index: 10;
          transition: border-color 0.25s ease, opacity 0.25s ease;
          border: 1.5px dashed transparent;
          border-radius: 1px;
          background: transparent;
        }
        .vmp-highlight-region.type-removed { border-color: rgba(239, 68, 68, 0.45); }
        .vmp-highlight-region.type-added   { border-color: rgba(234, 179, 8, 0.45); }
        .vmp-highlight-region:hover        { border-style: solid; opacity: 1; }
        .vmp-highlight-region.selected     { z-index: 11; border-style: solid; border-width: 1.5px; }
        .vmp-highlight-region.selected.type-removed { border-color: rgba(239, 68, 68, 0.8); }
        .vmp-highlight-region.selected.type-added   { border-color: rgba(234, 179, 8, 0.8); }
        .vmp-highlight-region.hovered { border-style: solid; }

        .vmp-layout {
          display: flex;
          height: calc(100vh - 48px);
          overflow: hidden;
          background: var(--bp-bg);
        }
        .vmp-left {
          width: 300px;
          min-width: 300px;
          display: flex;
          flex-direction: column;
          background: var(--bp-surface-low);
          border-right: 1px solid var(--bp-text-outline-variant);
          overflow: hidden;
        }
        .vmp-center {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
          position: relative;
          background: #0a0a0c;
        }
        .vmp-right {
          width: 320px;
          min-width: 320px;
          display: flex;
          flex-direction: column;
          background: var(--bp-surface-low);
          border-left: 1px solid var(--bp-text-outline-variant);
          overflow: hidden;
        }

        .vmp-panel-header {
          padding: 1.25rem 1.25rem 1rem;
          border-bottom: 1px solid var(--bp-text-outline-variant);
        }
        .vmp-panel-title {
          font-family: 'Manrope', sans-serif;
          font-size: 0.6875rem;
          font-weight: 800;
          text-transform: uppercase;
          letter-spacing: 0.12em;
          color: var(--bp-primary);
          margin: 0;
        }

        .vmp-diff-item {
          padding: 0.625rem 1rem;
          margin: 0.25rem 0.75rem;
          cursor: pointer;
          border-radius: 4px;
          border-left: 2px solid transparent;
          transition: background 0.2s ease, border-color 0.2s ease;
        }
        .vmp-diff-item:hover {
          background: rgba(255, 255, 255, 0.03);
        }
        .vmp-diff-item.active {
          background: rgba(255, 255, 255, 0.04);
        }

        .vmp-badge {
          display: inline-block;
          padding: 2px 8px;
          border-radius: 3px;
          font-size: 0.625rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
        }
        .vmp-badge-removed {
          background: rgba(239, 68, 68, 0.15);
          color: var(--bp-error);
        }
        .vmp-badge-added {
          background: rgba(234, 179, 8, 0.15);
          color: #fbbf24;
        }

        .vmp-tab {
          flex: 1;
          padding: 0.5rem 0;
          border: none;
          border-radius: 4px;
          font-size: 0.625rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          cursor: pointer;
          background: transparent;
          color: var(--bp-text-outline);
          box-shadow: none;
          transition: background 0.15s, color 0.15s;
        }
        .vmp-tab:hover {
          background: var(--bp-surface-high);
          color: var(--bp-text-on-surface);
          transform: none;
          box-shadow: none;
        }
        .vmp-tab.active {
          background: var(--bp-primary-container);
          color: #fff;
          box-shadow: none;
        }

        .vmp-view-btn {
          padding: 0.4rem 1rem;
          border: 1px solid var(--bp-text-outline-variant);
          border-radius: 4px;
          font-size: 0.6875rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          cursor: pointer;
          background: rgba(42, 42, 44, 0.9);
          color: var(--bp-text-outline);
          box-shadow: none;
          transition: background 0.15s, color 0.15s;
        }
        .vmp-view-btn:hover {
          background: var(--bp-surface-highest);
          color: var(--bp-text-on-surface);
          transform: none;
          box-shadow: none;
        }
        .vmp-view-btn.active {
          background: var(--bp-primary-container);
          color: #fff;
          border-color: var(--bp-primary-container);
          box-shadow: none;
        }

        .vmp-prop-row {
          display: flex;
          justify-content: space-between;
          font-size: 0.75rem;
          padding: 0.375rem 0;
        }
        .vmp-prop-row span:first-child { color: var(--bp-text-outline); }
        .vmp-prop-row span:last-child { font-family: 'JetBrains Mono', monospace; color: var(--bp-text-on-surface); }

        .vmp-stat-card {
          flex: 1;
          text-align: center;
          padding: 0.75rem 0.5rem;
          background: var(--bp-surface-lowest);
          border-radius: 4px;
        }
        .vmp-stat-value {
          font-size: 1.5rem;
          font-weight: 800;
          font-family: 'Manrope', sans-serif;
        }
        .vmp-stat-label {
          font-size: 0.5625rem;
          text-transform: uppercase;
          letter-spacing: 0.08em;
          color: var(--bp-text-outline);
          margin-top: 2px;
        }

        .vmp-upload-zone {
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          height: 100%;
          gap: 2rem;
          padding: 3rem;
        }
        .vmp-upload-card {
          width: 100%;
          max-width: 520px;
          background: var(--bp-surface-low);
          border-radius: 8px;
          padding: 2rem;
          display: flex;
          flex-direction: column;
          gap: 1.5rem;
        }
        .vmp-file-label {
          display: flex;
          align-items: center;
          gap: 0.75rem;
          padding: 0.875rem 1rem;
          background: var(--bp-surface-high);
          border: 1px solid var(--bp-text-outline-variant);
          border-radius: 6px;
          cursor: pointer;
          transition: border-color 0.2s;
        }
        .vmp-file-label:hover {
          border-color: var(--bp-primary);
        }
        .vmp-file-label .icon {
          font-size: 1.25rem;
          flex-shrink: 0;
        }
        .vmp-file-label .name {
          font-size: 0.75rem;
          font-weight: 600;
          color: var(--bp-text-on-surface);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
          flex: 1;
        }

        .vmp-submit-btn {
          width: 100%;
          padding: 0.875rem;
          background: linear-gradient(135deg, var(--bp-primary), var(--bp-primary-container));
          color: #002e68;
          border: none;
          border-radius: 6px;
          font-weight: 700;
          font-size: 0.8125rem;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          cursor: pointer;
          transition: filter 0.2s, box-shadow 0.2s;
          box-shadow: none;
        }
        .vmp-submit-btn:hover:not(:disabled) {
          filter: brightness(1.1);
          box-shadow: 0 0 20px rgba(173, 199, 255, 0.3);
          transform: none;
        }
        .vmp-submit-btn:disabled {
          opacity: 0.4;
          cursor: not-allowed;
          filter: grayscale(0.5);
        }

        .vmp-legend {
          padding: 0.625rem 1rem;
          border-top: 1px solid var(--bp-text-outline-variant);
          display: flex;
          justify-content: center;
          gap: 1.5rem;
          background: var(--bp-surface-low);
          font-size: 0.6875rem;
          color: var(--bp-text-outline);
        }
        .vmp-legend-dot {
          display: inline-block;
          width: 8px;
          height: 8px;
          border-radius: 2px;
          margin-right: 6px;
          vertical-align: middle;
        }

        /* ── Fullscreen overlay ── */
        .vmp-fs-overlay {
          position: fixed;
          inset: 0;
          z-index: 9999;
          background: #0a0a0c;
          display: flex;
          flex-direction: column;
          overflow: hidden;
        }
        .vmp-fs-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          padding: 0.75rem 1.25rem;
          background: var(--bg-secondary, #111113);
          border-bottom: 1px solid var(--border, rgba(255,255,255,0.06));
          flex-shrink: 0;
        }
        .vmp-fs-viewport {
          flex: 1;
          position: relative;
          overflow: hidden;
          background: #060608;
          cursor: grab;
        }
        .vmp-fs-viewport:active {
          cursor: grabbing;
        }
        .vmp-fs-viewport .react-transform-wrapper {
          width: 100% !important;
          height: 100% !important;
        }
        .vmp-fs-viewport .react-transform-component {
          width: 100% !important;
          height: 100% !important;
        }
        .vmp-fs-controls {
          position: absolute;
          bottom: 1.25rem;
          right: 1.25rem;
          z-index: 10;
          display: flex;
          gap: 0.375rem;
          background: rgba(10, 10, 12, 0.9);
          backdrop-filter: blur(8px);
          padding: 0.375rem;
          border-radius: 6px;
          border: 1px solid var(--border, rgba(255,255,255,0.06));
        }
        .vmp-fs-legend {
          position: absolute;
          bottom: 1.25rem;
          left: 1.25rem;
          z-index: 10;
          display: flex;
          gap: 1rem;
          background: rgba(10, 10, 12, 0.9);
          backdrop-filter: blur(8px);
          padding: 0.5rem 0.875rem;
          border-radius: 6px;
          border: 1px solid var(--border, rgba(255,255,255,0.06));
          font-size: 0.6875rem;
          color: var(--text-secondary, #71717a);
        }

        /* View state indicator — top-left */
        .vmp-fs-indicator {
          position: absolute;
          top: 0.875rem;
          left: 0.875rem;
          z-index: 10;
          display: flex;
          align-items: center;
          gap: 0.375rem;
          background: rgba(10, 10, 12, 0.85);
          backdrop-filter: blur(8px);
          padding: 0.3rem 0.75rem;
          border-radius: 4px;
          border: 1px solid var(--border, rgba(255,255,255,0.06));
          font-family: 'JetBrains Mono', monospace;
          font-size: 0.5625rem;
          font-weight: 600;
          letter-spacing: 0.06em;
          text-transform: uppercase;
          color: var(--text-tertiary, #52525b);
          pointer-events: none;
          user-select: none;
        }
        .vmp-fs-indicator-mode {
          color: var(--accent-blue, #6d9eff);
        }
        .vmp-fs-indicator-sep {
          opacity: 0.3;
        }
        .vmp-fs-indicator-pct {
          color: var(--text-secondary, #71717a);
          min-width: 2.5em;
          text-align: right;
        }

        /* Center crosshair */
        .vmp-fs-crosshair {
          position: absolute;
          top: 50%;
          left: 50%;
          width: 16px;
          height: 16px;
          transform: translate(-50%, -50%);
          z-index: 5;
          pointer-events: none;
          opacity: 0.12;
        }
        .vmp-fs-crosshair::before,
        .vmp-fs-crosshair::after {
          content: '';
          position: absolute;
          background: #fff;
          border-radius: 1px;
        }
        .vmp-fs-crosshair::before {
          top: 50%;
          left: 0;
          right: 0;
          height: 1px;
          transform: translateY(-0.5px);
        }
        .vmp-fs-crosshair::after {
          left: 50%;
          top: 0;
          bottom: 0;
          width: 1px;
          transform: translateX(-0.5px);
        }
      `}</style>

      {!result ? (
        /* ═══ UPLOAD STATE ═══ */
        <div className="vmp-layout">
          <div className="vmp-center">
            <div className="vmp-upload-zone">
              <div style={{ textAlign: 'center', marginBottom: '0.5rem' }}>
                <div style={{ fontSize: '3rem', color: 'rgba(173, 199, 255, 0.15)', marginBottom: '1rem' }}>&#x2B21;</div>
                <h1 className="bp-headline-md" style={{ margin: '0 0 0.5rem', color: 'var(--bp-text-on-surface)' }}>
                  Visual Diff Analysis
                </h1>
                <p className="bp-label-sm" style={{ letterSpacing: '0.15em' }}>
                  Upload two engineering PDFs to detect visual differences
                </p>
              </div>

              <div className="vmp-upload-card">
                <div>
                  <label className="bp-label-sm" style={{ display: 'block', marginBottom: '0.5rem', color: 'var(--bp-text-outline)' }}>
                    Baseline (Reference)
                  </label>
                  <label className="vmp-file-label">
                    <span className="icon" style={{ color: baselineFile ? 'var(--bp-tertiary)' : 'var(--bp-text-outline)' }}>
                      {baselineFile ? '\u2714' : '\u21A5'}
                    </span>
                    <span className="name">{baselineFile ? baselineFile.name : 'Select baseline PDF...'}</span>
                    <input type="file" accept="application/pdf" style={{ display: 'none' }}
                      onChange={(e) => setBaselineFile(e.target.files?.[0])} />
                  </label>
                </div>

                <div>
                  <label className="bp-label-sm" style={{ display: 'block', marginBottom: '0.5rem', color: 'var(--bp-text-outline)' }}>
                    Candidate (To Compare)
                  </label>
                  <label className="vmp-file-label">
                    <span className="icon" style={{ color: candidateFile ? 'var(--bp-tertiary)' : 'var(--bp-text-outline)' }}>
                      {candidateFile ? '\u2714' : '\u21A5'}
                    </span>
                    <span className="name">{candidateFile ? candidateFile.name : 'Select candidate PDF...'}</span>
                    <input type="file" accept="application/pdf" style={{ display: 'none' }}
                      onChange={(e) => setCandidateFile(e.target.files?.[0])} />
                  </label>
                </div>

                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem' }}>
                  <div>
                    <label className="bp-label-sm" style={{ display: 'block', marginBottom: '0.5rem', color: 'var(--bp-text-outline)' }}>
                      Supplier
                    </label>
                    <select
                      value={supplier}
                      onChange={(e) => setSupplier(e.target.value)}
                      style={{
                        width: '100%', padding: '0.75rem', borderRadius: '6px',
                        background: 'var(--bp-surface-high)',
                        border: '1px solid var(--bp-text-outline-variant)',
                        color: 'var(--bp-text-on-surface)', fontSize: '0.75rem', fontWeight: 600,
                        cursor: 'pointer'
                      }}
                    >
                      {SUPPLIERS.map(s => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </div>
                  <div>
                    <label className="bp-label-sm" style={{ display: 'block', marginBottom: '0.5rem', color: 'var(--bp-text-outline)' }}>
                      Part ID (Optional)
                    </label>
                    <input
                      type="text"
                      value={partId}
                      onChange={(e) => setPartId(e.target.value)}
                      placeholder="Auto-detected from filename"
                      style={{
                        width: '100%', padding: '0.75rem', borderRadius: '6px',
                        background: 'var(--bp-surface-high)',
                        border: '1px solid var(--bp-text-outline-variant)',
                        color: 'var(--bp-text-on-surface)', fontSize: '0.75rem',
                      }}
                    />
                  </div>
                </div>

                {error && (
                  <p style={{ color: 'var(--bp-error)', fontSize: '0.6875rem', fontWeight: 700, textTransform: 'uppercase', margin: 0 }}>
                    {error}
                  </p>
                )}

                <button className="vmp-submit-btn" onClick={submit} disabled={!baselineFile || !candidateFile || loading}>
                  {loading ? 'Analyzing Visual Differences...' : 'Run Comparison'}
                </button>

                {loading && (
                  <p style={{ textAlign: 'center', fontSize: '0.6875rem', color: 'var(--bp-text-outline)', margin: 0, animation: 'vmp-pulse 1.5s infinite' }}>
                    Rendering PDFs, aligning images, computing pixel diff...
                  </p>
                )}
              </div>
            </div>
          </div>
        </div>
      ) : (
        /* ═══ RESULTS — 3-PANEL LAYOUT ═══ */
        <div className="vmp-layout">

          {/* ─── LEFT PANEL: Engineering Change Navigator ─── */}
          <div className="vmp-left">
            <div className="vmp-panel-header">
              {/* ── Tri-layer summary ── */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.375rem' }}>

                {/* Layer 1: Engineering Changes */}
                {(() => {
                  const engCount = compareReport?.summary?.total_changes || 0;
                  const hasCritical = (compareReport?.summary?.critical || 0) > 0;
                  const hasMajor = (compareReport?.summary?.major || 0) > 0;
                  return (
                    <div style={{
                      display: 'flex', alignItems: 'center', gap: '0.5rem',
                      padding: '0.4rem 0.5rem',
                      borderRadius: '4px',
                      background: engCount > 0
                        ? (hasCritical ? 'rgba(239,68,68,0.06)' : hasMajor ? 'rgba(249,115,22,0.05)' : 'rgba(234,179,8,0.04)')
                        : 'rgba(16,185,129,0.05)',
                    }}>
                      <span style={{
                        width: '6px', height: '6px', borderRadius: '50%', flexShrink: 0,
                        background: engCount > 0
                          ? (hasCritical ? '#ef4444' : hasMajor ? '#f97316' : '#eab308')
                          : '#10b981',
                      }} />
                      <span style={{
                        fontSize: '0.6875rem', fontWeight: 700,
                        color: 'var(--bp-text-on-surface)', flex: 1,
                      }}>
                        {engCount > 0 ? `${engCount} Engineering` : 'No engineering issues'}
                      </span>
                      {engCount > 0 && (
                        <span style={{ fontSize: '0.5rem', fontWeight: 600, color: 'var(--bp-text-outline)' }}>
                          {[
                            compareReport.summary.critical > 0 && `${compareReport.summary.critical}C`,
                            compareReport.summary.major > 0 && `${compareReport.summary.major}M`,
                            compareReport.summary.minor > 0 && `${compareReport.summary.minor}m`,
                          ].filter(Boolean).join(' ')}
                        </span>
                      )}
                    </div>
                  );
                })()}

                {/* Layer 2: Text Structure Differences */}
                {(() => {
                  // Text diffs = lines that differ in content (from rawVisualDiffs)
                  const textCount = rawVisualDiffs.length;
                  if (textCount === 0) return null;
                  return (
                    <div
                      onClick={() => { setShowTextChanges(!showTextChanges); if (!showTextChanges) setTextChangesExpanded(true); }}
                      style={{
                        display: 'flex', alignItems: 'center', gap: '0.5rem',
                        padding: '0.35rem 0.5rem',
                        borderRadius: '4px',
                        cursor: 'pointer',
                        transition: 'background 0.15s',
                        background: showTextChanges ? 'rgba(100,149,237,0.06)' : 'transparent',
                      }}
                      onMouseEnter={(e) => { if (!showTextChanges) e.currentTarget.style.background = 'rgba(255,255,255,0.03)'; }}
                      onMouseLeave={(e) => { if (!showTextChanges) e.currentTarget.style.background = 'transparent'; }}
                    >
                      <span style={{
                        width: '6px', height: '6px', borderRadius: '1px', flexShrink: 0,
                        background: 'rgba(100,149,237,0.5)',
                      }} />
                      <span style={{
                        fontSize: '0.5625rem', fontWeight: 600,
                        color: showTextChanges ? 'rgba(100,149,237,0.8)' : 'rgba(255,255,255,0.35)',
                        flex: 1,
                      }}>
                        {textCount} Text / Annotation
                      </span>
                      <span style={{
                        fontSize: '0.4375rem', fontWeight: 600,
                        color: 'rgba(255,255,255,0.25)',
                        textTransform: 'uppercase',
                      }}>
                        {showTextChanges ? 'on' : 'off'}
                      </span>
                    </div>
                  );
                })()}

                {/* Layer 3: Visual / Pixel Differences */}
                {totalVisualDiffsBeforeFilter > 0 && (
                  <div style={{
                    display: 'flex', alignItems: 'center', gap: '0.5rem',
                    padding: '0.35rem 0.5rem',
                  }}>
                    <span style={{
                      width: '6px', height: '6px', borderRadius: '1px', flexShrink: 0,
                      background: 'rgba(255,255,255,0.15)',
                    }} />
                    <span style={{
                      fontSize: '0.5rem', fontWeight: 500,
                      color: 'rgba(255,255,255,0.2)',
                    }}>
                      {totalVisualDiffsBeforeFilter} Visual (rendering)
                    </span>
                  </div>
                )}
                {/* Confidence summary line */}
                <div style={{
                  padding: '0.25rem 0.5rem',
                  fontSize: '0.4375rem',
                  fontWeight: 600,
                  letterSpacing: '0.05em',
                  textTransform: 'uppercase',
                  color: 'rgba(255,255,255,0.2)',
                }}>
                  Confidence: {
                    (compareReport?.summary?.total_changes || 0) === 0 && totalVisualDiffsBeforeFilter > 0
                      ? 'High \u2014 all differences classified as non-engineering'
                      : (compareReport?.summary?.critical || 0) > 0
                        ? 'Verified \u2014 critical changes require review'
                        : 'High \u2014 engineering features fully matched'
                  }
                </div>
              </div>
            </div>

            {/* Cluster View Comparison */}
            {clusterReport.length > 0 && (
              <div style={{
                borderBottom: '1px solid rgba(255,255,255,0.06)',
                padding: '0.5rem 0',
              }}>
                <div style={{
                  padding: '0.25rem 1rem',
                  fontSize: '0.5rem', fontWeight: 700,
                  textTransform: 'uppercase', letterSpacing: '0.08em',
                  color: 'var(--bp-text-outline)',
                  marginBottom: '0.25rem',
                }}>
                  View Comparison
                </div>
                {clusterReport.map((c, idx) => {
                  const isMatch = c.status === 'MATCH';
                  const isSelected = selectedCluster?.label === c.label;
                  const isCritical = c.status === 'CRITICAL' || c.functional_impact === 'CRITICAL';
                  const isWarning = c.status === 'WARNING' || c.functional_impact === 'HIGH';
                  const dotColor = isMatch ? '#10b981' : isCritical ? '#ef4444' : isWarning ? '#f97316' : '#eab308';
                  const borderColor = isSelected ? dotColor : 'transparent';
                  return (
                    <div
                      key={idx}
                      onClick={() => setSelectedCluster(isSelected ? null : c)}
                      style={{
                        padding: '0.35rem 1rem',
                        cursor: 'pointer',
                        display: 'flex',
                        alignItems: 'center',
                        gap: '0.4rem',
                        borderLeft: `2px solid ${borderColor}`,
                        background: isSelected ? 'rgba(255,255,255,0.03)' : 'transparent',
                        transition: 'background 0.15s',
                      }}
                      onMouseEnter={(e) => { if (!isSelected) e.currentTarget.style.background = 'rgba(255,255,255,0.02)'; }}
                      onMouseLeave={(e) => { if (!isSelected) e.currentTarget.style.background = 'transparent'; }}
                    >
                      <span style={{
                        width: '5px', height: '5px', borderRadius: '50%',
                        background: dotColor,
                        flexShrink: 0,
                      }} />
                      <span style={{
                        fontSize: '0.5625rem', fontWeight: 600,
                        color: isSelected ? 'var(--bp-text-on-surface)' : 'var(--bp-text-on-surface-variant)',
                        flex: 1,
                      }}>
                        {c.label}
                      </span>
                      {/* Zone label */}
                      {c.zone_label && c.zone_label !== 'General' && (
                        <span style={{
                          fontSize: '0.375rem', fontWeight: 500,
                          color: 'rgba(255,255,255,0.2)',
                          textTransform: 'uppercase', letterSpacing: '0.03em',
                        }}>
                          {c.zone_label}
                        </span>
                      )}
                      {isMatch ? (
                        <span style={{ fontSize: '0.4375rem', color: '#10b981', fontWeight: 600 }}>MATCH</span>
                      ) : (
                        <span style={{
                          fontSize: '0.4375rem', fontWeight: 700,
                          color: dotColor,
                          fontFamily: "'JetBrains Mono', monospace",
                        }}>
                          {c.functional_impact === 'CRITICAL' ? 'CRIT'
                            : c.functional_impact === 'HIGH' ? 'HIGH'
                            : isCritical ? 'CRIT' : isWarning ? 'WARN' : c.status}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {/* Cluster detail — pair-based comparison table */}
            {selectedCluster && selectedCluster.status !== 'MATCH' && (
              <div style={{
                borderBottom: '1px solid rgba(255,255,255,0.06)',
                padding: '0.5rem 0.75rem',
              }}>
                {/* Header */}
                <div style={{
                  fontSize: '0.5625rem', fontWeight: 700,
                  color: 'var(--bp-text-on-surface)',
                  marginBottom: '0.25rem',
                  display: 'flex', alignItems: 'center', gap: '0.35rem',
                }}>
                  <span style={{
                    color: selectedCluster.status === 'CRITICAL' ? '#ef4444' : '#f97316',
                  }}>{'\u25CF'}</span>
                  {selectedCluster.label}
                  {selectedCluster.zone_label && selectedCluster.zone_label !== 'General' && (
                    <span style={{ fontSize: '0.375rem', color: 'rgba(255,255,255,0.25)', textTransform: 'uppercase' }}>
                      {selectedCluster.zone_label}
                    </span>
                  )}
                </div>

                {/* Impact badge */}
                {selectedCluster.functional_impact && !['NONE', 'LOW'].includes(selectedCluster.functional_impact) && (
                  <div style={{
                    padding: '0.15rem 0.35rem', marginBottom: '0.3rem',
                    borderRadius: '2px', fontSize: '0.4375rem', fontWeight: 600,
                    display: 'inline-flex', alignItems: 'center', gap: '0.25rem',
                    background: selectedCluster.functional_impact === 'CRITICAL' ? 'rgba(239,68,68,0.08)' : 'rgba(249,115,22,0.06)',
                    color: selectedCluster.functional_impact === 'CRITICAL' ? '#ef4444' : '#f97316',
                  }}>
                    {selectedCluster.functional_impact === 'CRITICAL' ? '\u26A0' : '\u2139'} {selectedCluster.functional_impact} IMPACT
                  </div>
                )}

                {/* Table header */}
                <div style={{
                  fontSize: '0.4375rem', fontWeight: 600,
                  color: 'rgba(255,255,255,0.25)',
                  display: 'grid', gridTemplateColumns: '1fr 1fr auto',
                  gap: '0.15rem', padding: '0.2rem 0',
                  borderBottom: '1px solid rgba(255,255,255,0.06)',
                  marginBottom: '0.15rem',
                  textTransform: 'uppercase', letterSpacing: '0.05em',
                }}>
                  <span>Master</span>
                  <span>User</span>
                  <span>Result</span>
                </div>

                {/* Paired modifications */}
                {selectedCluster.modifications?.map((mod, i) => {
                  const sevColor = mod.severity === 'critical' ? '#ef4444' : mod.severity === 'warning' ? '#f97316' : '#eab308';
                  return (
                    <div key={`pair-${i}`}>
                      <div style={{
                        display: 'grid', gridTemplateColumns: '1fr 1fr auto',
                        gap: '0.15rem', padding: '0.2rem 0',
                        fontSize: '0.5rem', fontFamily: "'JetBrains Mono', monospace",
                        borderBottom: '1px solid rgba(255,255,255,0.03)',
                      }}>
                        <span style={{ color: '#60a5fa' }}>{mod.master_text}</span>
                        <span style={{ color: '#f87171' }}>{mod.user_text}</span>
                        <span style={{ color: sevColor, fontWeight: 700, fontSize: '0.4375rem' }}>
                          {mod.severity === 'critical' ? '\u26A0' : '\u25B2'} {mod.severity.toUpperCase()}
                        </span>
                      </div>
                      <div style={{ padding: '0.1rem 0 0.2rem', fontSize: '0.4375rem', color: `${sevColor}90`, lineHeight: 1.4 }}>
                        {mod.description}
                        {mod.reason && <div style={{ color: 'rgba(255,255,255,0.2)', marginTop: '0.05rem' }}>{mod.reason}</div>}
                      </div>
                    </div>
                  );
                })}

                {/* Removed from master */}
                {selectedCluster.differences?.filter(d => d.change === 'removed' && !['annotation', 'label', 'noise'].includes(d.category)).map((d, i) => (
                  <div key={`rm-${i}`} style={{
                    display: 'grid', gridTemplateColumns: '1fr 1fr auto',
                    gap: '0.15rem', padding: '0.2rem 0',
                    fontSize: '0.5rem', fontFamily: "'JetBrains Mono', monospace",
                    borderBottom: '1px solid rgba(255,255,255,0.03)',
                  }}>
                    <span style={{ color: '#60a5fa' }}>{d.text}</span>
                    <span style={{ color: 'rgba(255,255,255,0.15)' }}>{'\u2014'}</span>
                    <span style={{ color: d.severity === 'warning' ? '#f97316' : '#ef4444', fontWeight: 700, fontSize: '0.4375rem' }}>REMOVED</span>
                  </div>
                ))}

                {/* Added in user */}
                {selectedCluster.differences?.filter(d => d.change === 'added' && !['annotation', 'label', 'noise'].includes(d.category)).map((d, i) => (
                  <div key={`add-${i}`} style={{
                    display: 'grid', gridTemplateColumns: '1fr 1fr auto',
                    gap: '0.15rem', padding: '0.2rem 0',
                    fontSize: '0.5rem', fontFamily: "'JetBrains Mono', monospace",
                    borderBottom: '1px solid rgba(255,255,255,0.03)',
                  }}>
                    <span style={{ color: 'rgba(255,255,255,0.15)' }}>{'\u2014'}</span>
                    <span style={{ color: '#4ade80' }}>{d.text}</span>
                    <span style={{ color: d.severity === 'info' ? '#4ade80' : '#f97316', fontWeight: 700, fontSize: '0.4375rem' }}>ADDED</span>
                  </div>
                ))}
              </div>
            )}

            {/* Engineering change list */}
            <div style={{ flex: 1, overflowY: 'auto' }}>
              {!compareReport?.summary?.total_changes ? (
                <div style={{ padding: '2rem 1.25rem', textAlign: 'center' }}>
                  <div style={{
                    width: '28px', height: '28px', borderRadius: '50%',
                    background: 'rgba(16, 185, 129, 0.08)',
                    border: '1px solid rgba(16, 185, 129, 0.15)',
                    display: 'flex', alignItems: 'center', justifyContent: 'center',
                    margin: '0 auto 0.625rem',
                    fontSize: '0.75rem', color: '#10b981',
                  }}>{'\u2713'}</div>
                  <p style={{
                    fontSize: '0.6875rem', fontWeight: 600,
                    color: 'var(--bp-text-on-surface)', marginBottom: '0.2rem',
                  }}>
                    Drawings match
                  </p>
                  <p style={{
                    fontSize: '0.5rem', color: 'rgba(255,255,255,0.3)', lineHeight: 1.5,
                  }}>
                    No engineering differences detected.
                    {rawVisualDiffs.length > 0 && (
                      <> {rawVisualDiffs.length} text/visual differences were analyzed and classified as non-engineering.</>
                    )}
                  </p>
                </div>
              ) : (
                (() => {
                  let globalIdx = 0;
                  return ['critical', 'major', 'minor'].map(severity => {
                    const items = compareReport?.report?.[severity] || [];
                    if (items.length === 0) return null;
                    const sColor = severity === 'critical' ? '#ef4444' : severity === 'major' ? '#f97316' : '#eab308';
                    const sIcon = severity === 'critical' ? '\u25CF' : severity === 'major' ? '\u25B2' : '\u25C6';
                    const startIdx = globalIdx;
                    globalIdx += items.length;
                    return (
                      <div key={severity} style={{ marginBottom: '0.25rem' }}>
                        {/* Severity group header — minimal */}
                        <div style={{
                          padding: '0.5rem 1rem',
                          fontSize: '0.5625rem',
                          fontWeight: 700,
                          textTransform: 'uppercase',
                          letterSpacing: '0.08em',
                          color: 'var(--bp-text-outline)',
                          display: 'flex',
                          alignItems: 'center',
                          gap: '0.4rem',
                        }}>
                          <span style={{ color: sColor, fontSize: '0.5rem' }}>{sIcon}</span>
                          {severity}
                          <span style={{
                            marginLeft: 'auto',
                            fontSize: '0.5rem',
                            color: sColor,
                            fontFamily: "'JetBrains Mono', monospace",
                          }}>{items.length}</span>
                        </div>
                        {items.map((item, idx) => {
                          const changeIdx = startIdx + idx;
                          const isActive = focusedChangeIdx === changeIdx;
                          const hasLoc = item.location && item.location.x_px !== undefined;
                          // Count how many other items share the same feature type + change
                          const sameFeature = items.filter(
                            it => it.feature === item.feature && it.change_type === item.change_type
                          ).length;
                          const occurrences = sameFeature > 1 ? sameFeature : (hasLoc ? 1 : null);
                          return (
                            <div
                              key={`${severity}-${idx}`}
                              className={`vmp-diff-item ${isActive ? 'active' : ''}`}
                              onClick={() => focusChangeByIndex(changeIdx)}
                              style={{
                                borderLeftColor: isActive ? sColor : 'transparent',
                              }}
                            >
                              {/* Feature + change type — compact inline */}
                              <div style={{
                                display: 'flex',
                                alignItems: 'center',
                                gap: '0.35rem',
                                marginBottom: '0.2rem',
                              }}>
                                <span style={{
                                  width: '4px', height: '4px', borderRadius: '50%',
                                  background: sColor, flexShrink: 0,
                                }} />
                                <span style={{
                                  fontSize: '0.6875rem',
                                  fontWeight: 600,
                                  color: isActive ? 'var(--bp-text-on-surface)' : 'var(--bp-text-on-surface-variant)',
                                }}>
                                  {item.feature}
                                </span>
                                <span style={{
                                  fontSize: '0.5rem', fontWeight: 600,
                                  color: item.change_type === 'removed' ? '#ef4444' : item.change_type === 'added' ? '#4ade80' : 'var(--bp-text-outline)',
                                  opacity: 0.8,
                                  textTransform: 'uppercase',
                                  letterSpacing: '0.03em',
                                }}>
                                  {item.change_type}
                                </span>
                                {occurrences && occurrences > 1 && (
                                  <span style={{
                                    marginLeft: 'auto',
                                    fontSize: '0.4375rem',
                                    fontWeight: 600,
                                    color: 'rgba(255,255,255,0.25)',
                                    fontFamily: "'JetBrains Mono', monospace",
                                  }}>
                                    {occurrences}x
                                  </span>
                                )}
                              </div>
                              {/* Structured description */}
                              <div style={{
                                paddingLeft: '0.9rem', marginTop: '0.1rem',
                                fontSize: '0.59375rem',
                                lineHeight: 1.6,
                                color: isActive ? 'rgba(255,255,255,0.7)' : 'rgba(255,255,255,0.4)',
                                fontFamily: "'JetBrains Mono', monospace",
                              }}>
                                {/* Parse "from X to Y" into styled values */}
                                {(() => {
                                  const desc = item.description || '';
                                  const fromTo = desc.match(/from\s+(.+?)\s+to\s+(.+?)(?:\s|$)/i);
                                  if (fromTo) {
                                    const prefix = desc.slice(0, fromTo.index);
                                    return (
                                      <>
                                        {prefix && <span>{prefix}</span>}
                                        <span style={{ color: '#60a5fa' }}>{fromTo[1]}</span>
                                        <span style={{ color: 'rgba(255,255,255,0.3)' }}>{' \u2192 '}</span>
                                        <span style={{ color: '#f87171' }}>{fromTo[2]}</span>
                                      </>
                                    );
                                  }
                                  return desc;
                                })()}
                              </div>
                              {/* Confidence + feature context */}
                              {(item.confidence_level || item.feature === 'gdt') && (
                                <div style={{
                                  paddingLeft: '0.9rem', marginTop: '0.1rem',
                                  display: 'flex', gap: '0.5rem',
                                  fontSize: '0.4375rem', fontWeight: 500,
                                  color: 'rgba(255,255,255,0.2)',
                                }}>
                                  {item.confidence_level && <span>confidence: {item.confidence_level}</span>}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    );
                  });
                })()
              )}

              {/* ── GD&T Text Differences (Fallback Layer) ── */}
              {result?.gdt_text_diffs && result.gdt_text_diffs.count > 0 && (() => {
                // Group GD&T diffs by datum pattern for cleaner display
                const allItems = [
                  ...(result.gdt_text_diffs.only_master || []).map(t => ({ text: t, side: 'master' })),
                  ...(result.gdt_text_diffs.only_user || []).map(t => ({ text: t, side: 'user' })),
                ];
                // Extract datum suffix (e.g., "P-Q" from "0.35 P-Q")
                const groups = {};
                for (const item of allItems) {
                  const m = item.text.match(/^([\d.]+)\s+(.+)$/);
                  const datums = m ? m[2] : 'other';
                  if (!groups[datums]) groups[datums] = [];
                  groups[datums].push({ value: m ? m[1] : item.text, side: item.side });
                }
                return (
                  <div style={{ borderTop: '1px solid rgba(139,92,246,0.1)', padding: '0.5rem 0.75rem' }}>
                    <div style={{
                      fontSize: '0.5rem', fontWeight: 700,
                      textTransform: 'uppercase', letterSpacing: '0.06em',
                      color: 'rgba(139,92,246,0.6)',
                      marginBottom: '0.25rem',
                      display: 'flex', alignItems: 'center', gap: '0.35rem',
                    }}>
                      <span style={{
                        width: '5px', height: '5px', borderRadius: '1px',
                        background: 'rgba(139,92,246,0.5)',
                      }} />
                      GD&T Text Differences
                      <span style={{
                        marginLeft: 'auto',
                        fontFamily: "'JetBrains Mono', monospace",
                        fontSize: '0.4375rem',
                      }}>{result.gdt_text_diffs.count}</span>
                    </div>

                    {/* Grouped by datum reference */}
                    {Object.entries(groups).map(([datums, items]) => (
                      <div key={datums} style={{ marginBottom: '0.25rem' }}>
                        <div style={{
                          fontSize: '0.4375rem', fontWeight: 600,
                          color: 'rgba(139,92,246,0.4)',
                          marginBottom: '0.1rem', paddingLeft: '0.25rem',
                        }}>
                          Datums: {datums}
                        </div>
                        {items.map((item, i) => (
                          <div key={`${datums}-${i}`} style={{
                            padding: '0.15rem 0.5rem',
                            fontSize: '0.5rem',
                            fontFamily: "'JetBrains Mono', monospace",
                            color: item.side === 'master' ? 'rgba(239,68,68,0.6)' : 'rgba(74,222,128,0.6)',
                            borderLeft: `1.5px solid ${item.side === 'master' ? 'rgba(239,68,68,0.3)' : 'rgba(74,222,128,0.3)'}`,
                            borderRadius: '0 2px 2px 0',
                          }}>
                            {item.side === 'master' ? '\u2212' : '+'} {item.value}
                          </div>
                        ))}
                      </div>
                    ))}

                    {/* Fallback label */}
                    <div style={{
                      fontSize: '0.375rem', color: 'rgba(255,255,255,0.15)',
                      marginTop: '0.2rem', paddingLeft: '0.25rem',
                    }}>
                      Detected via text fallback (not structured feature)
                    </div>
                  </div>
                );
              })()}

              {/* Explanatory micro-copy */}
              {(compareReport?.summary?.total_changes || 0) > 0 && (rawVisualDiffs.length > 0 || totalVisualDiffsBeforeFilter > 0) && (
                <div style={{
                  padding: '0.5rem 1rem',
                  fontSize: '0.4375rem',
                  lineHeight: 1.6,
                  color: 'rgba(255,255,255,0.2)',
                  borderTop: '1px solid rgba(255,255,255,0.04)',
                }}>
                  Each engineering change may appear in multiple drawing views.
                  {totalVisualDiffsBeforeFilter > 0 && (
                    <> {totalVisualDiffsBeforeFilter} visual differences were analyzed and classified.</>
                  )}
                </div>
              )}

              {/* ── Text / Annotation Changes (Secondary Layer) ── */}
              {showTextChanges && rawVisualDiffs.length > 0 && (
                <div style={{ borderTop: '1px solid rgba(255,255,255,0.06)' }}>
                  <div
                    onClick={() => setTextChangesExpanded(!textChangesExpanded)}
                    style={{
                      padding: '0.5rem 1rem',
                      fontSize: '0.5625rem',
                      fontWeight: 600,
                      color: 'rgba(255,255,255,0.35)',
                      cursor: 'pointer',
                      display: 'flex',
                      alignItems: 'center',
                      gap: '0.4rem',
                      userSelect: 'none',
                      transition: 'color 0.15s',
                    }}
                    onMouseEnter={(e) => e.currentTarget.style.color = 'rgba(255,255,255,0.5)'}
                    onMouseLeave={(e) => e.currentTarget.style.color = 'rgba(255,255,255,0.35)'}
                  >
                    <span style={{
                      fontSize: '0.5rem',
                      transition: 'transform 0.2s',
                      transform: textChangesExpanded ? 'rotate(90deg)' : 'rotate(0deg)',
                      display: 'inline-block',
                    }}>{'\u25B6'}</span>
                    TEXT / ANNOTATION CHANGES
                    <span style={{
                      marginLeft: 'auto',
                      fontFamily: "'JetBrains Mono', monospace",
                      fontSize: '0.5rem',
                    }}>{rawVisualDiffs.length}</span>
                  </div>

                  {textChangesExpanded && (
                    <div style={{
                      maxHeight: '200px',
                      overflowY: 'auto',
                      padding: '0 0.5rem 0.5rem',
                    }}>
                      {rawVisualDiffs.slice(0, 50).map((diff, idx) => (
                        <div
                          key={`textdiff-${idx}`}
                          style={{
                            padding: '0.35rem 0.5rem',
                            margin: '0.125rem 0',
                            fontSize: '0.5rem',
                            fontFamily: "'JetBrains Mono', monospace",
                            color: 'rgba(255,255,255,0.3)',
                            borderLeft: '1.5px solid rgba(100, 149, 237, 0.3)',
                            borderRadius: '0 2px 2px 0',
                            background: 'rgba(100, 149, 237, 0.03)',
                            lineHeight: 1.5,
                          }}
                        >
                          {diff.description || diff.change_type || `Region ${idx + 1}`}
                          {diff.location && (
                            <span style={{ marginLeft: '0.5rem', opacity: 0.5 }}>
                              ({Math.round(diff.location.x_px || 0)}, {Math.round(diff.location.y_px || 0)})
                            </span>
                          )}
                        </div>
                      ))}
                      {rawVisualDiffs.length > 50 && (
                        <div style={{
                          padding: '0.35rem 0.5rem',
                          fontSize: '0.5rem',
                          color: 'rgba(255,255,255,0.25)',
                          textAlign: 'center',
                        }}>
                          + {rawVisualDiffs.length - 50} more
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Navigation + Actions */}
            <div style={{ padding: '0.625rem 1rem', borderTop: '1px solid var(--bp-text-outline-variant)', display: 'flex', flexDirection: 'column', gap: '0.375rem' }}>
              {/* Step navigation */}
              {allChanges.length > 0 && (
                <div style={{
                  display: 'flex', alignItems: 'center', gap: '0.25rem',
                  background: 'rgba(255,255,255,0.02)', borderRadius: '4px', padding: '0.25rem',
                }}>
                  <button
                    className="vmp-tab"
                    disabled={focusedChangeIdx <= 0}
                    onClick={() => focusChangeByIndex(focusedChangeIdx - 1)}
                    style={{
                      flex: 0, padding: '0.3rem 0.75rem', fontSize: '0.5625rem',
                      opacity: focusedChangeIdx <= 0 ? 0.25 : 0.7,
                    }}
                  >
                    {'\u2190'}
                  </button>
                  <span style={{
                    flex: 1, textAlign: 'center',
                    fontSize: '0.625rem', fontFamily: "'JetBrains Mono', monospace",
                    fontWeight: 700, color: 'var(--bp-text-on-surface-variant)',
                  }}>
                    {focusedChangeIdx >= 0 ? focusedChangeIdx + 1 : '\u2013'} / {allChanges.length}
                  </span>
                  <button
                    className="vmp-tab"
                    disabled={focusedChangeIdx >= allChanges.length - 1}
                    onClick={() => focusChangeByIndex(focusedChangeIdx + 1)}
                    style={{
                      flex: 0, padding: '0.3rem 0.75rem', fontSize: '0.5625rem',
                      opacity: focusedChangeIdx >= allChanges.length - 1 ? 0.25 : 0.7,
                    }}
                  >
                    {'\u2192'}
                  </button>
                </div>
              )}

              {/* Export report */}
              <button
                className="vmp-tab"
                onClick={() => {
                  const engChanges = compareReport?.summary?.total_changes || 0;
                  const textDiffs = rawVisualDiffs.length;
                  const visualDiffs = totalVisualDiffsBeforeFilter;
                  const lines = [
                    'ENGINEERING CHANGE REPORT',
                    '=' .repeat(40),
                    `Date: ${new Date().toISOString().split('T')[0]}`,
                    `Baseline: ${baselineFile?.name || 'N/A'}`,
                    `Candidate: ${candidateFile?.name || 'N/A'}`,
                    '',
                    'SUMMARY',
                    '-'.repeat(40),
                    `Engineering Changes: ${engChanges}`,
                    `  Critical: ${compareReport?.summary?.critical || 0}`,
                    `  Major: ${compareReport?.summary?.major || 0}`,
                    `  Minor: ${compareReport?.summary?.minor || 0}`,
                    `Text/Annotation Differences: ${textDiffs}`,
                    `Visual/Rendering Differences: ${visualDiffs}`,
                    '',
                  ];
                  if (engChanges > 0) {
                    lines.push('ENGINEERING CHANGES', '-'.repeat(40));
                    for (const sev of ['critical', 'major', 'minor']) {
                      for (const item of (compareReport?.report?.[sev] || [])) {
                        lines.push(`  [${sev.toUpperCase()}] ${item.feature} - ${item.change_type}: ${item.description}`);
                      }
                    }
                    lines.push('');
                  }
                  lines.push(
                    'CLASSIFICATION NOTE',
                    '-'.repeat(40),
                    `${textDiffs + visualDiffs} non-engineering differences were detected and classified.`,
                    'These include text formatting, span ordering, and rendering variations.',
                    'They do not represent engineering changes.',
                    '',
                    'Generated by Engineering Change Detection System',
                  );
                  const blob = new Blob([lines.join('\n')], { type: 'text/plain' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `change-report-${new Date().toISOString().split('T')[0]}.txt`;
                  a.click();
                  URL.revokeObjectURL(url);
                }}
                style={{
                  padding: '0.4rem', fontSize: '0.5625rem',
                  color: 'var(--bp-text-outline)',
                }}
              >
                {'\u2193'} Export Report
              </button>

              <button
                className="vmp-submit-btn"
                onClick={() => { setResult(null); setError(''); setCompareReport(null); setFocusedChange(null); setFocusedChangeIdx(-1); setRawVisualDiffs([]); setShowTextChanges(false); setTextChangesExpanded(false); setShowVisualDiffs(false); setVisualDiffIdx(-1); setClusterReport([]); setSelectedCluster(null); }}
                style={{ fontSize: '0.6875rem', padding: '0.625rem' }}
              >
                New Comparison
              </button>
            </div>
          </div>

          {/* ─── CENTER PANEL: Canvas / Diff Viewer ─── */}
          <div className="vmp-center">
            {/* Top bar: View toggles + fullscreen */}
            <div style={{
              position: 'absolute', top: '1rem', left: '1rem', right: '1rem', zIndex: 10,
              display: 'flex', justifyContent: 'space-between', alignItems: 'center',
            }}>
              <div style={{ display: 'flex', gap: '3px' }}>
                {VIEW_MODES.map(mode => {
                  // Disable diff view if no engineering changes
                  const isDisabled = mode.key === 'diff' && !result?.has_engineering_changes;

                  return (
                    <button
                      key={mode.key}
                      className={`vmp-view-btn ${activeView === mode.key ? 'active' : ''}`}
                      onClick={() => !isDisabled && setActiveView(mode.key)}
                      disabled={isDisabled}
                      title={isDisabled ? 'Diff view disabled (no engineering changes)' : ''}
                      style={{
                        opacity: isDisabled ? 0.4 : 1,
                        cursor: isDisabled ? 'not-allowed' : 'pointer',
                      }}
                    >
                      {mode.label}
                    </button>
                  );
                })}
              </div>
              <div style={{ display: 'flex', gap: '3px' }}>
                {(rawVisualDiffs.length > 0 || totalVisualDiffsBeforeFilter > 0) && (
                  <button
                    className={`vmp-view-btn ${showVisualDiffs ? 'active' : ''}`}
                    onClick={() => {
                      if (rawVisualDiffs.length === 0) return; // no data to show
                      const next = !showVisualDiffs;
                      setShowVisualDiffs(next);
                      if (next && visualDiffIdx < 0) {
                        setVisualDiffIdx(0);
                        setTimeout(() => focusVisualDiff(0), 100);
                      }
                    }}
                    style={{
                      opacity: rawVisualDiffs.length > 0 ? 1 : 0.4,
                      cursor: rawVisualDiffs.length > 0 ? 'pointer' : 'not-allowed',
                    }}
                    title={rawVisualDiffs.length > 0
                      ? `${rawVisualDiffs.length} visual differences — click to highlight`
                      : `${totalVisualDiffsBeforeFilter} visual diffs detected (no bbox data)`
                    }
                  >
                    {'\u25C9'} Visual ({rawVisualDiffs.length || totalVisualDiffsBeforeFilter})
                  </button>
                )}
                <button
                  className="vmp-view-btn"
                  onClick={() => setIsFullscreen(true)}
                >
                  &#x26F6; Fullscreen
                </button>
              </div>
            </div>

            {/* Image viewer */}
            <div style={{ flex: 1, position: 'relative', overflow: 'hidden' }}>
              <TransformWrapper
                ref={transformComponentRef}
                initialScale={1}
                minScale={0.3}
                maxScale={6}
              >
                <TransformComponent wrapperStyle={{ width: '100%', height: '100%', background: '#0a0a0c' }}>
                  <div style={{ position: 'relative', width: '100%' }}>
                    {currentImageUrl && (
                      <img
                        ref={imageRef}
                        src={currentImageUrl}
                        onLoad={handleImageLoad}
                        onError={(e) => console.error("Image failed to load:", e.currentTarget.src)}
                        alt={`${activeView} view`}
                        style={{ width: '100%', height: 'auto', display: 'block' }}
                      />
                    )}

                    {/* CV bounding boxes removed — only engineering features shown */}

                    {/* Calm focus: thin box + crosshair + floating tag offset to the right */}
                    {focusedChange && imageScale > 0 && (() => {
                      const cx = focusedChange.x_px * imageScale;
                      const cy = focusedChange.y_px * imageScale;
                      const sev = focusedChange.severity || 'major';
                      const boxW = 40;
                      const boxH = 28;
                      const label = focusedChange.label || '';
                      return (
                        <>
                          <div
                            className={`vmp-focus-highlight vmp-focus-highlight-${sev}`}
                            style={{ left: cx, top: cy, width: boxW, height: boxH }}
                          />
                          <div
                            className={`vmp-focus-marker vmp-focus-marker-${sev}`}
                            style={{ left: cx, top: cy }}
                          />
                          {label && (
                            <div
                              className={`vmp-focus-callout vmp-focus-callout-${sev}`}
                              style={{
                                left: cx + boxW / 2 + 6,
                                top: cy - 6,
                              }}
                            >
                              {label}
                            </div>
                          )}
                        </>
                      );
                    })()}

                    {/* Visual diff bounding box overlays */}
                    {showVisualDiffs && imageScale > 0 && rawVisualDiffs.map((diff, idx) => {
                      const [bx, by, bw, bh] = diff.bbox || [0, 0, 0, 0];
                      if (!bw || !bh) return null;
                      const isActive = idx === visualDiffIdx;
                      const isRemoved = diff.type === 'Removed';
                      const color = isRemoved ? 'rgba(239,68,68,' : 'rgba(74,222,128,';
                      return (
                        <div
                          key={`vdiff-${diff.id}`}
                          onClick={() => { setVisualDiffIdx(idx); focusVisualDiff(idx); }}
                          style={{
                            position: 'absolute',
                            left: bx * imageScale,
                            top: by * imageScale,
                            width: bw * imageScale,
                            height: bh * imageScale,
                            border: `${isActive ? '2px' : '1px'} ${isActive ? 'solid' : 'dashed'} ${color}${isActive ? '0.8)' : '0.35)'}`,
                            borderRadius: '2px',
                            background: isActive ? `${color}0.08)` : 'transparent',
                            cursor: 'pointer',
                            pointerEvents: 'auto',
                            zIndex: isActive ? 15 : 8,
                            transition: 'border-color 0.2s, background 0.2s',
                          }}
                          title={`${diff.type} (${diff.confidence})`}
                        >
                          {isActive && (
                            <span style={{
                              position: 'absolute',
                              top: '-18px', left: '0',
                              fontSize: '7px', fontWeight: 600,
                              fontFamily: "'JetBrains Mono', monospace",
                              color: isRemoved ? '#ef4444' : '#4ade80',
                              background: 'rgba(0,0,0,0.8)',
                              padding: '2px 5px',
                              borderRadius: '2px',
                              whiteSpace: 'nowrap',
                              maxWidth: '200px',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                            }}>
                              {diff.change_category || diff.type} {'\u00B7'} {diff.change_description ? diff.change_description.slice(0, 40) : diff.confidence}
                            </span>
                          )}
                        </div>
                      );
                    })}

                    {/* Feature circle overlays (validation-aware) */}
                    {naturalDimensions.width > 0 && features.map((feat) => {
                      if (feat.type !== 'hole') return null;
                      const isHighlighted = feat.feature_id === highlightedFeatureId;
                      const isHovered = feat.feature_id === hoveredFeatureId;
                      const isLinked = linkedFeatureIds.has(feat.feature_id);
                      const fv = featValMap.get(feat.feature_id);
                      const valStatus = fv?.status;
                      const cx = mmToPixelX(feat.center[0]);
                      const cy = mmToPixelY(feat.center[1]);
                      const r = mmToPixelR(feat.radius);
                      if (r < 1) return null;

                      // Validation-aware colors with intensity based on boundary_ratio
                      const br = fv?.boundary_ratio || 0;
                      // Intensity: 0.4 base + up to 0.6 based on how far outside tolerance
                      const intensity = valStatus === 'FAIL' ? Math.min(1, 0.4 + br * 0.3) : 1;
                      const statusColors = {
                        PASS: { border: '#10b981', bg: `rgba(16, 185, 129, 0.1)`, glow: 'rgba(16, 185, 129, 0.4)' },
                        WARNING: { border: '#f59e0b', bg: `rgba(245, 158, 11, ${0.05 + br * 0.1})`, glow: 'rgba(245, 158, 11, 0.4)' },
                        FAIL: { border: '#ef4444', bg: `rgba(239, 68, 68, ${0.08 + intensity * 0.12})`, glow: `rgba(239, 68, 68, ${0.3 + intensity * 0.4})` },
                      };
                      const vc = valStatus ? statusColors[valStatus] : null;

                      const borderColor = isHighlighted || isHovered
                        ? '#8b5cf6'
                        : vc ? vc.border : isLinked ? 'rgba(139, 92, 246, 0.5)' : 'rgba(234, 179, 8, 0.4)';
                      const bgColor = isHighlighted
                        ? 'rgba(139, 92, 246, 0.15)'
                        : isHovered ? 'rgba(139, 92, 246, 0.08)' : vc ? vc.bg : 'transparent';
                      const shadow = isHighlighted
                        ? '0 0 12px rgba(139, 92, 246, 0.6), 0 0 24px rgba(139, 92, 246, 0.3)'
                        : isHovered ? '0 0 8px rgba(139, 92, 246, 0.4)'
                        : valStatus === 'FAIL' ? `0 0 ${8 + br * 8}px ${vc.glow}, 0 0 ${16 + br * 16}px ${vc.glow}` : 'none';

                      const borderW = valStatus === 'FAIL' ? `${2 + Math.min(br, 1)}px` : valStatus === 'WARNING' ? '2px' : isLinked ? '2px' : '1px';
                      const borderS = valStatus === 'WARNING' ? 'dashed' : isLinked ? 'solid' : 'dotted';

                      return (
                        <div
                          key={`feat-${feat.feature_id}`}
                          title={fv ? `${fv.status}: measured ${fv.measured}, expected ${fv.expected.min}\u2013${fv.expected.max}, dev ${fv.deviation} ${fv.direction}${fv.reason ? ` (${fv.reason})` : ''}` : ''}
                          onMouseEnter={() => setHoveredFeatureId(feat.feature_id)}
                          onMouseLeave={() => setHoveredFeatureId(null)}
                          onClick={() => {
                            const dimId = featureToDim.get(feat.feature_id);
                            if (dimId) setSelectedDimensionId(dimId);
                          }}
                          style={{
                            position: 'absolute',
                            left: cx - r,
                            top: cy - r,
                            width: r * 2,
                            height: r * 2,
                            borderRadius: '50%',
                            borderWidth: borderW,
                            borderStyle: borderS,
                            borderColor,
                            background: bgColor,
                            boxShadow: shadow,
                            opacity: !isLinked && !vc ? 0.35 : 1,
                            pointerEvents: isLinked ? 'auto' : 'none',
                            cursor: isLinked ? 'pointer' : 'default',
                            transition: 'all 0.3s ease',
                            zIndex: isHighlighted ? 5 : isHovered ? 4 : valStatus === 'FAIL' ? 3 : 1,
                          }}
                        />
                      );
                    })}

                    {/* PCD pattern center markers (validation-aware) */}
                    {naturalDimensions.width > 0 && patterns.map((pat) => {
                      const cx = mmToPixelX(pat.center[0]);
                      const cy = mmToPixelY(pat.center[1]);
                      const r = mmToPixelR(pat.pcd / 2);
                      if (r < 2) return null;

                      const pvs = patValMap.get(pat.pattern_id) || [];
                      const hasFail = pvs.some(v => v.status === 'FAIL');
                      const hasWarn = pvs.some(v => v.status === 'WARNING');
                      const pcdColor = hasFail ? '#ef4444' : hasWarn ? '#f59e0b' : '#10b981';

                      return (
                        <div
                          key={`pcd-${pat.pattern_id}`}
                          title={pvs.map(v => `${v.type}: ${v.status}${v.deviation ? ` (${v.direction} ${v.deviation})` : ''}`).join(' | ')}
                          style={{
                            position: 'absolute',
                            left: cx - r,
                            top: cy - r,
                            width: r * 2,
                            height: r * 2,
                            borderRadius: '50%',
                            border: `${hasFail ? '2px' : '1px'} dashed ${pcdColor}`,
                            pointerEvents: 'none',
                            zIndex: 0,
                          }}
                        />
                      );
                    })}
                  </div>
                </TransformComponent>
              </TransformWrapper>
            </div>

            {/* Visual diff navigation bar with explanation */}
            {showVisualDiffs && rawVisualDiffs.length > 0 && (() => {
              const current = rawVisualDiffs[visualDiffIdx] || {};
              const desc = current.change_description || `${current.type || ''} \u00B7 ${current.confidence || ''}`;
              const cat = current.change_category || 'visual';
              const sig = current.engineering_significance || 'info';
              const sigColor = sig === 'high' ? '#ef4444' : sig === 'medium' ? '#f97316' : sig === 'low' ? '#eab308' : 'rgba(255,255,255,0.25)';
              return (
                <div style={{
                  padding: '0.4rem 1rem',
                  borderTop: '1px solid rgba(255,255,255,0.06)',
                  background: 'rgba(255,255,255,0.02)',
                }}>
                  {/* Nav row */}
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.2rem' }}>
                    <button
                      className="vmp-tab"
                      disabled={visualDiffIdx <= 0}
                      onClick={() => focusVisualDiff(visualDiffIdx - 1)}
                      style={{ flex: 0, padding: '0.25rem 0.5rem', fontSize: '0.5rem', opacity: visualDiffIdx <= 0 ? 0.25 : 0.7 }}
                    >{'\u2190'}</button>
                    <span style={{
                      fontFamily: "'JetBrains Mono', monospace",
                      fontWeight: 700, fontSize: '0.5625rem',
                      color: 'var(--bp-text-on-surface-variant)',
                      minWidth: '4rem', textAlign: 'center',
                    }}>
                      {visualDiffIdx >= 0 ? visualDiffIdx + 1 : '\u2013'} / {rawVisualDiffs.length}
                    </span>
                    <button
                      className="vmp-tab"
                      disabled={visualDiffIdx >= rawVisualDiffs.length - 1}
                      onClick={() => focusVisualDiff(visualDiffIdx + 1)}
                      style={{ flex: 0, padding: '0.25rem 0.5rem', fontSize: '0.5rem', opacity: visualDiffIdx >= rawVisualDiffs.length - 1 ? 0.25 : 0.7 }}
                    >{'\u2192'}</button>
                    {/* Category badge */}
                    <span style={{
                      fontSize: '0.4375rem', fontWeight: 700,
                      textTransform: 'uppercase', letterSpacing: '0.04em',
                      padding: '1px 5px', borderRadius: '2px',
                      background: `${sigColor}18`,
                      color: sigColor,
                      marginLeft: 'auto',
                    }}>
                      {cat}
                    </span>
                  </div>
                  {/* Description row */}
                  <div style={{
                    fontSize: '0.5rem',
                    fontFamily: "'JetBrains Mono', monospace",
                    color: 'rgba(255,255,255,0.4)',
                    paddingLeft: '2.5rem',
                    lineHeight: 1.5,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}>
                    {desc}
                  </div>
                </div>
              );
            })()}

            {/* Feature legend */}
            <div className="vmp-legend">
              <span><span className="vmp-legend-dot" style={{ background: '#10b981' }} />Pass</span>
              <span><span className="vmp-legend-dot" style={{ background: '#f59e0b' }} />Warning</span>
              <span><span className="vmp-legend-dot" style={{ background: '#ef4444' }} />Fail</span>
              <span><span className="vmp-legend-dot" style={{ background: 'rgba(139, 92, 246, 0.5)' }} />Linked</span>
              <span style={{ marginLeft: 'auto', fontSize: '0.625rem' }}>
                {features.length} feature{features.length !== 1 ? 's' : ''} detected
              </span>
            </div>

            {/* Audit Trail Line */}
            <div style={{
              padding: '0.4rem 1rem',
              borderTop: '1px solid var(--bp-text-outline-variant)',
              display: 'flex',
              justifyContent: 'center',
              gap: '0.5rem',
              background: 'var(--bp-surface-lowest)',
              fontSize: '0.5625rem',
              fontFamily: "'JetBrains Mono', monospace",
              color: 'var(--bp-text-outline)',
              letterSpacing: '0.02em',
            }}>
              {analysisTimeMs !== null && (
                <span>Analysis completed in {(analysisTimeMs / 1000).toFixed(1)}s</span>
              )}
              {analysisTimeMs !== null && totalVisualDiffsBeforeFilter > 0 && (
                <span style={{ opacity: 0.4 }}>|</span>
              )}
              {totalVisualDiffsBeforeFilter > 0 && (
                <span>
                  {totalVisualDiffsBeforeFilter} visual diff{totalVisualDiffsBeforeFilter !== 1 ? 's' : ''}
                  {' \u2192 '}
                  {differences.length} engineering change{differences.length !== 1 ? 's' : ''}
                </span>
              )}
              {totalVisualDiffsBeforeFilter === 0 && differences.length === 0 && !analysisTimeMs && (
                <span>No visual differences detected</span>
              )}
            </div>
          </div>

          {/* ─── RIGHT PANEL: Drawing Analysis + Report ─── */}
          <div className="vmp-right">
              <>
                <div className="vmp-panel-header">
                  <h2 className="vmp-panel-title">Drawing Analysis</h2>
                  {globalRules.units && (
                    <span style={{ fontSize: '0.625rem', color: 'var(--bp-text-outline)', fontWeight: 700 }}>
                      UNITS: {globalRules.units}
                    </span>
                  )}
                </div>
                <div style={{ flex: 1, overflowY: 'auto', padding: '0.5rem' }}>
                  {/* Validation Summary + Controls */}
                  {valSummary.total > 0 && (
                    <div style={{ marginBottom: '0.75rem' }}>
                      <div style={{
                        display: 'flex', gap: '0.4rem', marginBottom: '0.5rem',
                        padding: '0.5rem', borderRadius: '8px',
                        background: 'var(--glass-bg, rgba(255,255,255,0.03))',
                        border: '1px solid var(--glass-border, rgba(255,255,255,0.06))',
                      }}>
                        <div style={{ flex: 1, textAlign: 'center' }}>
                          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#10b981' }}>{valSummary.pass}</div>
                          <div style={{ fontSize: '0.55rem', fontWeight: 700, textTransform: 'uppercase', color: '#10b981', opacity: 0.8 }}>Pass</div>
                        </div>
                        <div style={{ flex: 1, textAlign: 'center' }}>
                          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#f59e0b' }}>{valSummary.warning}</div>
                          <div style={{ fontSize: '0.55rem', fontWeight: 700, textTransform: 'uppercase', color: '#f59e0b', opacity: 0.8 }}>Warn</div>
                        </div>
                        <div style={{ flex: 1, textAlign: 'center' }}>
                          <div style={{ fontSize: '1.25rem', fontWeight: 800, color: '#ef4444' }}>{valSummary.fail}</div>
                          <div style={{ fontSize: '0.55rem', fontWeight: 700, textTransform: 'uppercase', color: '#ef4444', opacity: 0.8 }}>Fail</div>
                        </div>
                      </div>
                      <div style={{ display: 'flex', gap: '0.35rem' }}>
                        <button
                          onClick={() => setShowOnlyIssues(!showOnlyIssues)}
                          style={{
                            flex: 1, padding: '0.35rem', fontSize: '0.6rem', fontWeight: 700,
                            textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
                            background: showOnlyIssues ? 'rgba(239, 68, 68, 0.15)' : 'var(--glass-bg, rgba(255,255,255,0.03))',
                            border: `1px solid ${showOnlyIssues ? '#ef4444' : 'var(--glass-border, rgba(255,255,255,0.06))'}`,
                            color: showOnlyIssues ? '#ef4444' : 'var(--bp-text-outline, #888)',
                          }}
                        >
                          {showOnlyIssues ? 'Showing Issues Only' : 'Show Only Issues'}
                        </button>
                        <button
                          onClick={exportReport}
                          style={{
                            padding: '0.35rem 0.6rem', fontSize: '0.6rem', fontWeight: 700,
                            textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
                            background: 'var(--glass-bg, rgba(255,255,255,0.03))',
                            border: '1px solid var(--glass-border, rgba(255,255,255,0.06))',
                            color: 'var(--bp-text-outline, #888)',
                          }}
                        >
                          Export
                        </button>
                      </div>
                    </div>
                  )}

                  <DimensionPanel
                    dimensions={filteredDimensions}
                    selectedId={selectedDimensionId}
                    onSelect={(dim) => {
                      setSelectedDimensionId(dim?.id ?? null);
                      // Auto-zoom to linked feature on selection
                      const lnk = linkMap.get(dim?.id);
                      if (lnk?.feature_id) zoomToFeature(lnk.feature_id);
                    }}
                    linkMap={linkMap}
                    hoveredDimensionId={hoveredDimensionId}
                    dimValMap={dimValMap}
                  />

                  {globalRules.notes?.length > 0 && (
                    <div style={{ marginTop: '1rem', padding: '0.75rem', background: 'var(--glass-bg, rgba(255,255,255,0.03))', borderRadius: '8px', border: '1px solid var(--glass-border, rgba(255,255,255,0.06))' }}>
                      <h4 style={{ margin: '0 0 0.5rem', fontSize: '0.6875rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--bp-text-outline, #888)' }}>Notes</h4>
                      {globalRules.notes.map((note, i) => (
                        <p key={i} style={{ margin: '0 0 0.25rem', fontSize: '0.75rem', color: 'var(--bp-text-on-surface-variant, #aaa)' }}>{note}</p>
                      ))}
                    </div>
                  )}

                  {globalRules.tolerances?.length > 0 && (
                    <div style={{ marginTop: '0.75rem', padding: '0.75rem', background: 'var(--glass-bg, rgba(255,255,255,0.03))', borderRadius: '8px', border: '1px solid var(--glass-border, rgba(255,255,255,0.06))' }}>
                      <h4 style={{ margin: '0 0 0.5rem', fontSize: '0.6875rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--bp-text-outline, #888)' }}>Tolerances</h4>
                      {globalRules.tolerances.map((tol, i) => (
                        <p key={i} style={{ margin: '0 0 0.25rem', fontSize: '0.75rem', fontFamily: 'monospace', color: 'var(--bp-text-on-surface-variant, #aaa)' }}>{tol}</p>
                      ))}
                    </div>
                  )}

                  {dimensions.length === 0 && !globalRules.notes?.length && !globalRules.tolerances?.length && !compareReport && (
                    <div style={{ textAlign: 'center', opacity: 0.25, padding: '2rem' }}>
                      <div style={{ fontSize: '2rem', marginBottom: '0.75rem' }}>&#x261B;</div>
                      <p style={{ fontSize: '0.6875rem', fontWeight: 800, textTransform: 'uppercase' }}>
                        Select a difference to inspect
                      </p>
                    </div>
                  )}

                  <ComparisonReport
                    report={compareReport}
                    v1Data={result?.feature_v1}
                    v2Data={result?.feature_v2}
                    partId="drawing_comparison"
                    visualDiffCount={differences?.length || 0}
                    totalVisualDiffsBeforeFilter={totalVisualDiffsBeforeFilter}
                    comparisonId={comparisonId}
                    onReviewSubmit={(status, reviewer) => {
                      console.log(`Review ${status} by ${reviewer}`);
                    }}
                  />
                </div>
              </>
          </div>
        </div>
      )}

      {/* ═══ FULLSCREEN OVERLAY ═══ */}
      {isFullscreen && (
        <div className="vmp-fs-overlay">
          {/* Header bar */}
          <div className="vmp-fs-header">
            <div>
              <h2 style={{ margin: 0, fontSize: '0.875rem', fontFamily: 'var(--font-display)', fontWeight: 700, textTransform: 'uppercase' }}>
                {activeView === 'diff' ? 'Visual Diff Analysis' : `${activeView.charAt(0).toUpperCase() + activeView.slice(1)} View`}
              </h2>
              <p style={{ margin: '2px 0 0', fontSize: '0.625rem', color: 'var(--text-tertiary)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
                Precision Viewport
              </p>
            </div>
            <div style={{ display: 'flex', gap: '3px', alignItems: 'center' }}>
              {VIEW_MODES.map(mode => (
                <button
                  key={mode.key}
                  className={`vmp-view-btn ${activeView === mode.key ? 'active' : ''}`}
                  onClick={() => setActiveView(mode.key)}
                >
                  {mode.label}
                </button>
              ))}
              <div style={{ width: '1px', height: '20px', background: 'var(--border)', margin: '0 0.5rem' }} />
              <button className="close-btn" onClick={() => setIsFullscreen(false)}>ESC</button>
            </div>
          </div>

          {/* Viewport */}
          <div className="vmp-fs-viewport" ref={fsContainerRef} onDoubleClick={() => fitToScreen(true)}>
            {/* View state indicator */}
            <div className="vmp-fs-indicator">
              <span className="vmp-fs-indicator-mode">{fsViewMode === 'fit' ? 'FIT VIEW' : 'ZOOMED'}</span>
              <span className="vmp-fs-indicator-sep">&middot;</span>
              <span className="vmp-fs-indicator-pct">{fsZoomPct}%</span>
            </div>

            {/* Center crosshair */}
            <div className="vmp-fs-crosshair" />

            <TransformWrapper
              ref={fsTransformRef}
              initialScale={0.01}
              minScale={fsFitScaleRef.current * 0.95}
              maxScale={10}
              centerOnInit={false}
              limitToBounds={false}
              panning={{ velocityDisabled: true }}
              wheel={{ step: 0.08 }}
              pinch={{ step: 5 }}
              doubleClick={{ disabled: true }}
              onTransformed={handleFsTransformed}
            >
              {({ zoomIn, zoomOut }) => (
                <>
                  <TransformComponent
                    wrapperStyle={{ width: '100%', height: '100%' }}
                  >
                    <div style={{ position: 'relative', lineHeight: 0 }}>
                      <img
                        src={currentImageUrl}
                        alt="Fullscreen view"
                        onLoad={handleFsImageLoad}
                        style={{ display: 'block', maxWidth: 'none' }}
                      />
                      {/* CV bounding boxes removed — clean fullscreen view */}
                    </div>
                  </TransformComponent>

                  {/* Zoom controls — bottom-right */}
                  <div className="vmp-fs-controls">
                    <button className="zoom-btn" onClick={() => zoomIn()} title="Zoom in">+</button>
                    <button className="zoom-btn" onClick={() => zoomOut()} title="Zoom out">&minus;</button>
                    <button className="zoom-btn reset" onClick={() => fitToScreen(true)} title="Fit to screen (F)">Fit</button>
                  </div>

                  {/* CV diff legend removed — clean fullscreen */}
                </>
              )}
            </TransformWrapper>
          </div>
        </div>
      )}
    </div>
  );
}
