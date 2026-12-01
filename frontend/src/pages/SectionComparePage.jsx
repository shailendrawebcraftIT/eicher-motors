import { useState, useRef, useCallback, useEffect, useMemo } from 'react';
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch';
import { useNavigate } from 'react-router-dom';
import Navbar from '../components/Navbar';
import api from '../api/client';

const SEV_COLORS = {
  CRITICAL: { bg: '#ef4444', text: '#fff', light: 'rgba(239,68,68,0.12)', border: 'rgba(239,68,68,0.6)' },
  MAJOR:    { bg: '#f97316', text: '#fff', light: 'rgba(249,115,22,0.12)', border: 'rgba(249,115,22,0.6)' },
  MINOR:    { bg: '#eab308', text: '#1a1a1a', light: 'rgba(234,179,8,0.12)', border: 'rgba(234,179,8,0.6)' },
};

const SEV_ORDER = ['CRITICAL', 'MAJOR', 'MINOR'];

const VIEW_MODES = [
  { key: 'diff',      label: 'Diff View' },
  { key: 'baseline',  label: 'Baseline'  },
  { key: 'candidate', label: 'Candidate' },
];

// Tolerance / GD&T-flavoured tag list — these are the changes we
// paint with the tolerance "T" marker. VALUE_CHANGE / FIT_CHANGE are
// intentionally excluded: they describe a value or iso-fit edit, not a
// tolerance edit, so they fall through to the dimension classifier.
const TOLERANCE_TAGS = new Set([
  'TOLERANCE_CHANGE',
  'UPPER_LIMIT_CHANGE',
  'LOWER_LIMIT_CHANGE',
]);
const GDT_TAGS = new Set([
  'GDT_TOLERANCE_CHANGE',
  'GDT_DATUM_CHANGE',
]);
const FIT_TAGS = new Set([
  'FIT_CHANGE',
]);

/**
 * Classify a change so the marker layer can paint it.
 *  - kind:  'tolerance' | 'dimension' | 'gdt' | 'note' | 'generic'
 *  - color: hex (always red for tolerance/gdt)
 *  - shape: 'square' | 'diamond' | 'triangle' | 'circle'
 *  - icon:  one-char glyph rendered inside the marker
 */
function classifyChange(c) {
  const tags = new Set(c?.changes || []);
  const semType = (c?.semantic_type || '').toLowerCase();
  const deltaLabel = (c?.delta_label || '').toLowerCase();

  // GD&T takes precedence — explicit semantic_type or tag.
  const isGdt =
    semType === 'gdt' ||
    deltaLabel.includes('gd&t') ||
    [...tags].some(t => GDT_TAGS.has(t));
  if (isGdt) {
    return { kind: 'gdt', color: '#ef4444', shape: 'triangle', icon: 'G' };
  }

  // True tolerance edit — tolerance/limit tag, OR a delta_label that
  // explicitly says "tolerance" / "limit". A bare VALUE_CHANGE or
  // FIT_CHANGE does NOT qualify.
  const isTolerance =
    [...tags].some(t => TOLERANCE_TAGS.has(t)) ||
    deltaLabel.includes('tolerance') ||
    deltaLabel.includes('limit') ||
    semType === 'tolerance' ||
    semType === 'tolerance_limit';
  if (isTolerance) {
    return { kind: 'tolerance', color: '#ef4444', shape: 'square', icon: 'T' };
  }

  // ISO fit (e.g. 130H8 → 140H8) — orange "F" badge.
  const isFit =
    semType === 'iso_fit' ||
    [...tags].some(t => FIT_TAGS.has(t));
  if (isFit) {
    return { kind: 'fit', color: '#f97316', shape: 'square', icon: 'F' };
  }

  if (c?.type === 'REVISION_NOTE' || c?.type === 'NEW' || c?.type === 'MISSING') {
    const sev = SEV_COLORS[c?.severity] || SEV_COLORS.MAJOR;
    return { kind: 'note', color: sev.bg, shape: 'circle', icon: 'N' };
  }

  // Dimension / diameter / generic value change — diamond, severity color.
  const sev = SEV_COLORS[c?.severity] || SEV_COLORS.MINOR;
  return { kind: 'dimension', color: sev.bg, shape: 'diamond', icon: 'D' };
}

/**
 * Drop entries that the backend reported as MODIFIED but where neither
 * the raw text nor any fused field actually differs. This squashes the
 * "152 → 152" false-positive cards that the original UI was showing.
 */
function isRealChange(c) {
  if (c?.type !== 'MODIFIED') return true;
  if (c?.delta_label) return true;                          // attached field changed
  const m = (c?.master_text || '').trim();
  const u = (c?.user_text   || '').trim();
  if (m !== u) return true;
  return false;
}

export default function SectionComparePage() {
  const navigate = useNavigate();
  const [masterFile, setMasterFile] = useState(null);
  const [candidateFile, setCandidateFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [data, setData] = useState(null);
  const [selectedSection, setSelectedSection] = useState(null);
  const [activeTab, setActiveTab] = useState('sections');
  const [masterImageUrl, setMasterImageUrl] = useState(null);
  const [imgNatural, setImgNatural] = useState({ width: 0, height: 0 });
  const [focusedIdx, setFocusedIdx] = useState(-1);
  const [hoveredIdx, setHoveredIdx] = useState(-1);
  const [filters, setFilters] = useState({ CRITICAL: true, MAJOR: true, MINOR: false });
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [activeView, setActiveView] = useState('diff');     // 'diff' | 'baseline' | 'candidate'
  const [reviewStatus, setReviewStatus] = useState(null);   // null | 'approved' | 'rejected'
  const [submittingReview, setSubmittingReview] = useState(false);
  const transformRef = useRef(null);
  const imgRef = useRef(null);
  const changeListRef = useRef(null);
  const fsTransformRef = useRef(null);
  const fsContainerRef = useRef(null);
  const fsFitScaleRef = useRef(0.05);

  const submit = useCallback(async () => {
    if (!masterFile || !candidateFile) {
      setError('Please select both master and candidate PDFs.');
      return;
    }
    setLoading(true);
    setError('');
    setData(null);

    try {
      const form = new FormData();
      form.append('master', masterFile);
      form.append('candidate', candidateFile);

      const res = await api.post('/maps/section-compare', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setData(res.data);

      // ── Confirmation logs ──
      console.log('[SectionCompare] API response received', {
        status: res.data.status,
        timing_ms: res.data.timing_ms,
        warnings: res.data.warnings,
        verdict: res.data.summary?.verdict,
      });
      console.log('[SectionCompare] Sections:', Object.keys(res.data.sections || {}));
      console.log('[SectionCompare] Summary:', res.data.summary);
      console.log('[SectionCompare] Regions:', (res.data.regions || []).length);

      // Log per-section change counts
      for (const [sec, sdata] of Object.entries(res.data.sections || {})) {
        const changes = sdata.changes || [];
        if (changes.length > 0) {
          console.log(`[SectionCompare] ${sec}: ${changes.length} changes`, {
            critical: sdata.critical,
            major: sdata.major,
            minor: sdata.minor,
          });
          // Check for 803 leak
          for (const c of changes) {
            const txt = c.text || c.master_text || '';
            if (txt.includes('803')) {
              console.error(`[SectionCompare] 803 LEAK in ${sec}:`, c);
            }
          }
        }
      }

      // Select first section with changes, or first section
      const sections = res.data.sections || {};
      const withChanges = Object.entries(sections).find(
        ([, v]) => v.critical > 0 || v.major > 0 || v.minor > 0
      );
      setSelectedSection(withChanges ? withChanges[0] : Object.keys(sections)[0] || null);

      // Use the rendered image from the API response
      if (res.data.master_image_url) {
        setMasterImageUrl(res.data.master_image_url);
        console.log('[SectionCompare] Master image URL:', res.data.master_image_url);
      }
    } catch (err) {
      setError(err.response?.data?.detail || err.message || 'Comparison failed');
    } finally {
      setLoading(false);
    }
  }, [masterFile, candidateFile]);

  const sections = data?.sections || {};
  const sortedSections = Object.entries(sections).sort(([a], [b]) => {
    const order = ['MAIN_VIEW', 'SECTION_BB', 'SECTION_AA', 'DETAIL_A', 'DETAIL_B', 'DETAIL_C'];
    return (order.indexOf(a) === -1 ? 99 : order.indexOf(a)) -
           (order.indexOf(b) === -1 ? 99 : order.indexOf(b));
  });

  // All changes for selected section (unfiltered for markers).
  // Drop "152 → 152"-style false positives where neither raw text nor
  // any fused field actually differs.
  const allCurrentChanges = useMemo(() => {
    const raw = selectedSection ? (sections[selectedSection]?.changes || []) : [];
    const changes = raw.filter(isRealChange);
    console.log(`[SectionCompare] Section "${selectedSection}" → ${raw.length} raw, ${changes.length} after false-positive filter`);

    // Verify section isolation
    for (const c of changes) {
      if (c.section && c.section !== selectedSection) {
        console.error(`[SectionCompare] ISOLATION BREACH: change belongs to ${c.section} but showing in ${selectedSection}`, c);
      }
    }
    return changes;
  }, [sections, selectedSection]);

  // Filtered changes for display in right panel and markers
  const currentChanges = useMemo(() => {
    const filtered = allCurrentChanges.filter(c => filters[c.severity]);
    console.log(`[SectionCompare] After filter: ${filtered.length}/${allCurrentChanges.length} changes visible`, {
      filters,
      byType: filtered.reduce((acc, c) => { acc[c.severity] = (acc[c.severity] || 0) + 1; return acc; }, {}),
    });
    return filtered;
  }, [allCurrentChanges, filters]);

  const summary = data?.summary || {};

  // Zoom helper: animate viewer to a normalized point
  const zoomToNorm = useCallback((nx, ny, targetScale) => {
    if (!transformRef.current || !imgNatural.width) return;
    console.log(`[SectionCompare] Zoom to norm=(${nx.toFixed(3)}, ${ny.toFixed(3)}) scale=${targetScale}`);
    const viewerEl = transformRef.current?.instance?.wrapperComponent;
    if (!viewerEl) return;
    const vw = viewerEl.clientWidth;
    const vh = viewerEl.clientHeight;
    const px = nx * imgNatural.width;
    const py = ny * imgNatural.height;
    transformRef.current.setTransform(
      vw / 2 - px * targetScale,
      vh / 2 - py * targetScale,
      targetScale,
      300,
      'easeOut'
    );
  }, [imgNatural]);

  // Reset focus when section changes + zoom to section (or highest-severity change)
  useEffect(() => {
    setFocusedIdx(-1);
    setHoveredIdx(-1);

    if (!selectedSection || !data?.regions || !imgNatural.width || !transformRef.current) return;

    // Severity-priority zoom: focus on highest-severity change if present
    const sevOrder = ['CRITICAL', 'MAJOR', 'MINOR'];
    const priorityChange = sevOrder.reduce(
      (found, sev) => found || currentChanges.find(c => c.severity === sev && c.centroid_norm),
      null
    );

    if (priorityChange) {
      const [nx, ny] = priorityChange.centroid_norm;
      zoomToNorm(nx, ny, 2.5);
      return;
    }

    // Fallback: zoom to section region
    const reg = data.regions.find(r => r.label === selectedSection);
    if (!reg) return;
    const [nx1, ny1, nx2, ny2] = reg.bbox_norm;
    const regionW = (nx2 - nx1) * imgNatural.width;
    const regionH = (ny2 - ny1) * imgNatural.height;
    const viewerEl = transformRef.current?.instance?.wrapperComponent;
    if (viewerEl) {
      const vw = viewerEl.clientWidth;
      const vh = viewerEl.clientHeight;
      const scale = Math.min(vw / (regionW * 1.2), vh / (regionH * 1.2), 3);
      zoomToNorm((nx1 + nx2) / 2, (ny1 + ny2) / 2, scale);
    }
  }, [selectedSection, data, imgNatural, currentChanges, zoomToNorm]);

  // Keyboard navigation
  useEffect(() => {
    if (!data) return;
    const handler = (e) => {
      const sectionNames = sortedSections.map(([name]) => name);
      const curIdx = sectionNames.indexOf(selectedSection);

      if (e.key === 'ArrowUp' && curIdx > 0) {
        e.preventDefault();
        setSelectedSection(sectionNames[curIdx - 1]);
      } else if (e.key === 'ArrowDown' && curIdx < sectionNames.length - 1) {
        e.preventDefault();
        setSelectedSection(sectionNames[curIdx + 1]);
      } else if (e.key === 'ArrowRight' && currentChanges.length > 0) {
        e.preventDefault();
        const next = focusedIdx < currentChanges.length - 1 ? focusedIdx + 1 : 0;
        setFocusedIdx(next);
        const c = currentChanges[next];
        if (c?.centroid_norm) zoomToNorm(c.centroid_norm[0], c.centroid_norm[1], 2.5);
      } else if (e.key === 'ArrowLeft' && currentChanges.length > 0) {
        e.preventDefault();
        const prev = focusedIdx > 0 ? focusedIdx - 1 : currentChanges.length - 1;
        setFocusedIdx(prev);
        const c = currentChanges[prev];
        if (c?.centroid_norm) zoomToNorm(c.centroid_norm[0], c.centroid_norm[1], 2.5);
      } else if (e.key === 'Escape') {
        setFocusedIdx(-1);
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [data, sortedSections, selectedSection, currentChanges, focusedIdx, zoomToNorm]);

  // Auto-scroll focused change card into view
  useEffect(() => {
    if (focusedIdx >= 0) {
      const c = currentChanges[focusedIdx];
      console.log(`[SectionCompare] Focus change #${focusedIdx}:`, c ? {
        severity: c.severity,
        type: c.type,
        text: c.text || c.master_text,
        section: c.section,
        centroid_norm: c.centroid_norm,
      } : 'none');
    }
    if (focusedIdx < 0 || !changeListRef.current) return;
    const card = changeListRef.current.querySelector(`[data-change-idx="${focusedIdx}"]`);
    if (card) card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [focusedIdx, currentChanges]);

  const notes = data?.notes || {};
  const revisions = data?.revisions || [];
  const revSeverity = data?.revision_severity || [];

  // ── Fullscreen viewer helpers ──
  const baselineUrl  = data?.baseline_image_url || data?.master_image_url || null;
  const candidateUrl = data?.candidate_image_url || null;
  const diffUrl      = data?.diff_image_url || null;
  const currentImageUrl = activeView === 'baseline' ? baselineUrl
    : activeView === 'candidate' ? candidateUrl
    : (diffUrl || baselineUrl);

  const fitToScreen = useCallback((animate = true) => {
    const container = fsContainerRef.current;
    const wrapper = fsTransformRef.current;
    if (!container || !wrapper) return;
    const img = container.querySelector('img');
    if (!img || !img.naturalWidth || !img.naturalHeight) return;
    const cw = container.clientWidth;
    const ch = container.clientHeight;
    const pad = 40;
    const scale = Math.min(
      (cw - pad * 2) / img.naturalWidth,
      (ch - pad * 2) / img.naturalHeight,
      1,
    );
    const tx = (cw - img.naturalWidth * scale) / 2;
    const ty = (ch - img.naturalHeight * scale) / 2;
    fsFitScaleRef.current = scale;
    wrapper.setTransform(tx, ty, scale, animate ? 300 : 0, 'easeOut');
  }, []);

  // Re-fit when entering fullscreen / switching view
  useEffect(() => {
    if (!isFullscreen) return;
    const t = setTimeout(() => fitToScreen(true), 60);
    return () => clearTimeout(t);
  }, [isFullscreen, activeView, fitToScreen]);

  // ESC to close fullscreen
  useEffect(() => {
    if (!isFullscreen) return;
    const h = (e) => {
      if (e.key === 'Escape') setIsFullscreen(false);
      if (e.key === 'f' || e.key === 'F') fitToScreen(true);
    };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [isFullscreen, fitToScreen]);

  // ── Approval workflow ──
  const submitReview = useCallback(async (status) => {
    if (!data?.comparison_id) {
      alert('No comparison id available — cannot record review.');
      return;
    }
    const reviewer = window.prompt('Enter your name:');
    if (!reviewer) return;
    setSubmittingReview(true);
    try {
      const fd = new FormData();
      fd.append('comparison_id', data.comparison_id);
      fd.append('status', status);
      fd.append('reviewer', reviewer);
      await api.post('/maps/review', fd, { headers: { 'Content-Type': 'multipart/form-data' } });
      setReviewStatus(status);
      // Bounce to dashboard so the user sees the new row.
      setTimeout(() => navigate('/dashboard'), 600);
    } catch (err) {
      console.error('Review submission failed:', err);
      alert(err.response?.data?.detail || 'Failed to submit review');
    } finally {
      setSubmittingReview(false);
    }
  }, [data, navigate]);

  return (
    <>
      <Navbar />
      <style>{sectionCompareStyles}</style>

      {!data ? (
        /* ── Upload form ── */
        <UploadHero
          masterFile={masterFile}
          candidateFile={candidateFile}
          setMasterFile={setMasterFile}
          setCandidateFile={setCandidateFile}
          submit={submit}
          loading={loading}
          error={error}
        />
      ) : (
        /* ── Results layout ── */
        <div className="sc-layout">

          {/* LEFT PANEL — Sections + Notes + Revisions */}
          <div className="sc-left">
            {/* Verdict banner */}
            <div className={`sc-verdict sc-verdict-${summary.verdict?.toLowerCase()}`}>
              <span className="sc-verdict-label">VERDICT</span>
              <span className="sc-verdict-value">{summary.verdict}</span>
            </div>

            {/* Summary counts */}
            <div className="sc-summary-row">
              {SEV_ORDER.map(sev => (
                <div key={sev} className="sc-summary-badge" style={{
                  background: SEV_COLORS[sev].light,
                  borderColor: SEV_COLORS[sev].border,
                }}>
                  <span className="sc-badge-count" style={{ color: SEV_COLORS[sev].bg }}>
                    {summary[sev.toLowerCase()] || 0}
                  </span>
                  <span className="sc-badge-label">{sev}</span>
                </div>
              ))}
            </div>

            {/* Filter bar */}
            <div className="sc-filter-bar">
              {SEV_ORDER.map(sev => (
                <label key={sev} className="sc-filter-item">
                  <input
                    type="checkbox"
                    checked={filters[sev]}
                    onChange={() => setFilters(f => ({ ...f, [sev]: !f[sev] }))}
                    className="sc-filter-checkbox"
                  />
                  <span className="sc-filter-dot" style={{ background: SEV_COLORS[sev].bg }} />
                  <span className="sc-filter-label">{sev}</span>
                </label>
              ))}
            </div>

            {/* Tabs */}
            <div className="sc-tabs">
              {['sections', 'notes', 'revisions'].map(tab => (
                <button
                  key={tab}
                  className={`sc-tab ${activeTab === tab ? 'sc-tab-active' : ''}`}
                  onClick={() => setActiveTab(tab)}
                >
                  {tab.charAt(0).toUpperCase() + tab.slice(1)}
                </button>
              ))}
            </div>

            {/* Tab content */}
            <div className="sc-tab-content">
              {activeTab === 'sections' && (
                <div className="sc-section-list">
                  {sortedSections.map(([name, sec]) => {
                    const hasChanges = sec.critical > 0 || sec.major > 0 || sec.minor > 0;
                    const isSelected = selectedSection === name;

                    return (
                      <div
                        key={name}
                        className={`sc-section-item ${isSelected ? 'sc-section-selected' : ''}`}
                        onClick={() => setSelectedSection(name)}
                      >
                        <div className="sc-section-name">{name.replace(/_/g, ' ')}</div>
                        <div className="sc-section-meta">
                          <span className="sc-section-counts">
                            {sec.master_count}M / {sec.user_count}U / {sec.matched} matched
                          </span>
                        </div>
                        <div className="sc-section-badges">
                          {hasChanges ? (
                            <>
                              {sec.critical > 0 && (
                                <span className="sc-sev-pill" style={{ background: SEV_COLORS.CRITICAL.bg, color: SEV_COLORS.CRITICAL.text }}>
                                  {sec.critical} Critical
                                </span>
                              )}
                              {sec.major > 0 && (
                                <span className="sc-sev-pill" style={{ background: SEV_COLORS.MAJOR.bg, color: SEV_COLORS.MAJOR.text }}>
                                  {sec.major} Major
                                </span>
                              )}
                              {sec.minor > 0 && (
                                <span className="sc-sev-pill" style={{ background: SEV_COLORS.MINOR.bg, color: SEV_COLORS.MINOR.text }}>
                                  {sec.minor} Minor
                                </span>
                              )}
                            </>
                          ) : (
                            <span className="sc-sev-pill sc-pill-pass">No changes</span>
                          )}
                        </div>
                        {/* Severity heatmap bar */}
                        {hasChanges && (() => {
                          const intensity = sec.critical * 3 + sec.major * 2 + sec.minor;
                          const maxIntensity = 15;
                          const pct = Math.min(intensity / maxIntensity, 1) * 100;
                          const color = sec.critical > 0 ? SEV_COLORS.CRITICAL.bg
                            : sec.major > 0 ? SEV_COLORS.MAJOR.bg
                            : SEV_COLORS.MINOR.bg;
                          return (
                            <div className="sc-heat-track">
                              <div className="sc-heat-fill" style={{ width: `${pct}%`, background: color }} />
                            </div>
                          );
                        })()}
                      </div>
                    );
                  })}
                </div>
              )}

              {activeTab === 'notes' && (
                <div className="sc-notes-panel">
                  <div className="sc-notes-header">
                    {notes.match_count}/{notes.master_count} notes matched
                  </div>
                  {notes.missing?.length === 0 && notes.new?.length === 0 ? (
                    <div className="sc-notes-pass">No note changes detected</div>
                  ) : (
                    <>
                      {notes.missing?.map((n, i) => (
                        <div key={`m-${i}`} className="sc-note-change sc-note-missing">
                          <span className="sc-note-tag">MISSING</span> {n}
                        </div>
                      ))}
                      {notes.new?.map((n, i) => (
                        <div key={`n-${i}`} className="sc-note-change sc-note-new">
                          <span className="sc-note-tag">NEW</span> {n}
                        </div>
                      ))}
                    </>
                  )}
                </div>
              )}

              {activeTab === 'revisions' && (
                <div className="sc-rev-panel">
                  {revisions.map((rev, ri) => (
                    <div key={ri} className="sc-rev-entry">
                      <div className="sc-rev-header">
                        <span className="sc-rev-letter">Rev {rev.revision}</span>
                        <span className="sc-rev-eco">{rev.eco}</span>
                        <span className="sc-rev-date">{rev.date}</span>
                      </div>
                      {rev.changes?.map((c, ci) => {
                        const sevObj = revSeverity.find(rs => rs.text === c);
                        const sev = sevObj?.severity || 'MAJOR';
                        return (
                          <div key={ci} className="sc-rev-change">
                            <span className="sc-sev-dot" style={{ background: SEV_COLORS[sev]?.bg }} />
                            <span className="sc-rev-text">{c}</span>
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </div>
              )}
            </div>

            {/* New comparison button */}
            <button className="sc-new-btn" onClick={() => {
              setData(null);
              setMasterFile(null);
              setCandidateFile(null);
              setSelectedSection(null);
              setMasterImageUrl(null);
            }}>
              New Comparison
            </button>
          </div>

          {/* CENTER — Drawing viewer */}
          <div className="sc-center">
            <div className="sc-center-header">
              <span>{selectedSection ? selectedSection.replace(/_/g, ' ') : 'Select a section'}</span>
              <div className="sc-center-actions">
                {(baselineUrl || candidateUrl || diffUrl) && (
                  <button
                    className="sc-fs-btn"
                    onClick={() => { setActiveView('diff'); setIsFullscreen(true); }}
                    title="Open full-screen Baseline / Candidate / Diff viewer"
                  >
                    Diff Viewer
                  </button>
                )}
                {data?.comparison_id && (
                  reviewStatus ? (
                    <span className={`sc-review-pill sc-review-${reviewStatus}`}>
                      {reviewStatus === 'approved' ? '\u2713 Approved' : '\u2716 Rejected'}
                    </span>
                  ) : (
                    <>
                      <button
                        className="sc-approve-btn"
                        disabled={submittingReview}
                        onClick={() => submitReview('approved')}
                      >
                        {submittingReview ? '...' : 'Approve'}
                      </button>
                      <button
                        className="sc-reject-btn"
                        disabled={submittingReview}
                        onClick={() => submitReview('rejected')}
                      >
                        Reject
                      </button>
                    </>
                  )
                )}
              </div>
            </div>
            <div className="sc-viewer">
              {masterImageUrl ? (
                <TransformWrapper
                  ref={transformRef}
                  initialScale={0.5}
                  minScale={0.1}
                  maxScale={5}
                  centerOnInit
                >
                  <TransformComponent wrapperStyle={{ width: '100%', height: '100%' }}>
                    <div style={{ position: 'relative', display: 'inline-block' }}>
                      <img
                        ref={imgRef}
                        src={masterImageUrl}
                        alt="Master drawing"
                        style={{ maxWidth: 'none', display: 'block' }}
                        onLoad={e => {
                          const dims = { width: e.target.naturalWidth, height: e.target.naturalHeight };
                          setImgNatural(dims);
                          console.log('[SectionCompare] Image loaded, natural dimensions:', dims);
                        }}
                      />

                      {/* Section region overlays */}
                      {imgNatural.width > 0 && (data?.regions || []).map(reg => {
                        const isActive = reg.label === selectedSection;
                        const [nx1, ny1, nx2, ny2] = reg.bbox_norm;
                        return (
                          <div
                            key={reg.label}
                            className={`sc-region-overlay ${isActive ? 'sc-region-active' : ''}`}
                            style={{
                              left: nx1 * imgNatural.width,
                              top: ny1 * imgNatural.height,
                              width: (nx2 - nx1) * imgNatural.width,
                              height: (ny2 - ny1) * imgNatural.height,
                            }}
                            onClick={() => setSelectedSection(reg.label)}
                          >
                            <span className="sc-region-label">{reg.label.replace(/_/g, ' ')}</span>
                          </div>
                        );
                      })}

                      {/* Feature change markers (type-aware) */}
                      {imgNatural.width > 0 && currentChanges.map((c, i) => {
                        if (!c.centroid_norm) return null;
                        const [nx, ny] = c.centroid_norm;
                        const meta = classifyChange(c);
                        const isFocused = focusedIdx === i;
                        const isHovered = hoveredIdx === i;
                        const size = isFocused ? 30 : isHovered ? 26 : 22;
                        const calloutText =
                          c.delta_label
                            ? `${c.delta_label}: ${c.delta_master} → ${c.delta_user}`
                            : c.type === 'MODIFIED'
                              ? `${c.master_text || ''} → ${c.user_text || ''}`
                              : (c.text || c.master_text || c.type);

                        return (
                          <div
                            key={i}
                            className={`sc-change-marker sc-marker-${meta.shape} ${isFocused ? 'sc-marker-focused' : ''} ${isHovered ? 'sc-marker-hovered' : ''}`}
                            style={{
                              left: nx * imgNatural.width - size / 2,
                              top:  ny * imgNatural.height - size / 2,
                              width: size,
                              height: size,
                              '--marker-color': meta.color,
                            }}
                            onClick={() => {
                              setFocusedIdx(i === focusedIdx ? -1 : i);
                              if (c.centroid_norm) zoomToNorm(c.centroid_norm[0], c.centroid_norm[1], 2.5);
                            }}
                            onMouseEnter={() => setHoveredIdx(i)}
                            onMouseLeave={() => setHoveredIdx(-1)}
                          >
                            <span className="sc-marker-glyph">{meta.icon}</span>
                            {(isFocused || isHovered) && (
                              <span
                                className="sc-marker-callout"
                                style={{ background: meta.color, color: '#fff' }}
                              >
                                {calloutText}
                              </span>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </TransformComponent>
                </TransformWrapper>
              ) : (
                <div className="sc-viewer-placeholder">Drawing will appear here</div>
              )}
            </div>
          </div>

          {/* RIGHT PANEL — Change details */}
          <div className="sc-right">
            <div className="sc-right-header">
              {selectedSection ? (
                <>
                  <span>{selectedSection.replace(/_/g, ' ')}</span>
                  <span className="sc-right-subtitle">
                    {currentChanges.length} change{currentChanges.length !== 1 ? 's' : ''}
                  </span>
                </>
              ) : (
                <span>Select a section</span>
              )}
            </div>

            <div className="sc-change-list" ref={changeListRef}>
              {currentChanges.length === 0 && selectedSection && (
                <div className="sc-no-changes">No changes in this section</div>
              )}

              {currentChanges.map((c, i) => {
                const sev = SEV_COLORS[c.severity] || SEV_COLORS.MINOR;
                const meta = classifyChange(c);
                // Tolerance/GD&T always render in red regardless of bucket;
                // other kinds use their classified color (fit=orange,
                // dimension=severity color).
                const accent = (meta.kind === 'tolerance' || meta.kind === 'gdt')
                  ? '#ef4444'
                  : (meta.color || sev.bg);
                const isFocused = focusedIdx === i;
                const isHovered = hoveredIdx === i;
                return (
                  <div
                    key={i}
                    data-change-idx={i}
                    className={`sc-change-card ${isFocused ? 'sc-change-focused' : ''} ${isHovered ? 'sc-change-hovered' : ''}`}
                    style={{ borderLeftColor: accent, cursor: c.centroid_norm ? 'pointer' : 'default' }}
                    onClick={() => {
                      if (!c.centroid_norm) return;
                      setFocusedIdx(i === focusedIdx ? -1 : i);
                      zoomToNorm(c.centroid_norm[0], c.centroid_norm[1], 2.5);
                    }}
                    onMouseEnter={() => setHoveredIdx(i)}
                    onMouseLeave={() => setHoveredIdx(-1)}
                  >
                    <div className="sc-change-header-row">
                      <span className="sc-change-sev" style={{ background: sev.bg, color: sev.text }}>
                        {c.severity}
                      </span>
                      <span className="sc-change-type">{c.type}</span>
                      {c.symbol_mark && (
                        <span className={`sc-symbol-mark sc-symbol-${c.symbol_mark.toLowerCase()}`}
                              title={`Symbol annotation: ${c.symbol_mark}`}>
                          {c.symbol_mark === 'CRITICAL' ? '\u2295' : c.symbol_mark === 'MAJOR' ? '\u25CF' : '\u25D0'}
                        </span>
                      )}
                      {c.critical_mark && !c.symbol_mark && (
                        <span className="sc-critical-mark" title="Revision-declared critical dimension">CRIT MARK</span>
                      )}
                      {c.semantic_type && (
                        <span className="sc-change-semtype">{c.semantic_type}</span>
                      )}
                    </div>

                    {c.type === 'MODIFIED' ? (
                      <div className="sc-change-body">
                        {c.delta_label ? (
                          <>
                            {/* The base dimension (e.g. "152") is unchanged.
                                Render it as muted context so the reader
                                doesn't think the dimension itself was edited. */}
                            {c.master_text && (
                              <div className="sc-change-context-dim">
                                <span className="sc-context-tag">UNCHANGED</span>
                                On <span className="sc-context-val">{c.master_text}</span>
                              </div>
                            )}
                            <div className="sc-change-delta-label" style={{ color: accent }}>
                              {c.delta_label} change
                            </div>
                            <div className="sc-change-diff">
                              <span className="sc-diff-old">{c.delta_master}</span>
                              <span className="sc-diff-arrow">&rarr;</span>
                              <span className="sc-diff-new" style={{ color: accent }}>
                                {c.delta_user}
                              </span>
                            </div>
                          </>
                        ) : (
                          <div className="sc-change-diff">
                            <span className="sc-diff-old">{c.master_text}</span>
                            <span className="sc-diff-arrow">&rarr;</span>
                            <span className="sc-diff-new">{c.user_text}</span>
                          </div>
                        )}
                        {c.changes?.length > 0 && (
                          <div className="sc-change-tags">
                            {c.changes.map((tag, ti) => (
                              <span key={ti} className="sc-change-tag">{tag}</span>
                            ))}
                          </div>
                        )}
                      </div>
                    ) : (
                      <div className="sc-change-body">
                        <span className="sc-change-text">{c.text}</span>
                      </div>
                    )}
                    {c.reason && (
                      <div
                        className={`sc-change-reason ${c.reason_code === 'no_symbol' ? 'sc-change-reason-info' : ''}`}
                        title={c.reason_code || c.reason}
                      >
                        {c.reason_code === 'no_symbol' ? '\u2139 ' : ''}{c.reason}
                      </div>
                    )}
                    {c.context?.length > 0 && (
                      <div className="sc-change-context" title="Nearby annotations">
                        {c.context.join(' \u2022 ')}
                      </div>
                    )}
                    {c.group_size > 1 && (
                      <div className="sc-change-group" title="Bundled engineering callout">
                        +{c.group_size - 1} related: {c.group_siblings?.join(', ')}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Keyboard hints */}
            <div className="sc-kb-hints">
              <span className="sc-kb-key">&uarr;&darr;</span> section
              <span className="sc-kb-key">&larr;&rarr;</span> change
              <span className="sc-kb-key">Esc</span> clear
            </div>
          </div>
        </div>
      )}

      {/* ═══ FULLSCREEN BASELINE / CANDIDATE / DIFF VIEWER ═══ */}
      {isFullscreen && currentImageUrl && (
        <div className="sc-fs-overlay">
          <div className="sc-fs-header">
            <div>
              <h2 className="sc-fs-title">
                {activeView === 'diff' ? 'Visual Diff Analysis'
                  : activeView === 'baseline' ? 'Baseline View'
                  : 'Candidate View'}
              </h2>
              <p className="sc-fs-sub">Press F to fit · ESC to close</p>
            </div>
            <div className="sc-fs-controls-row">
              {VIEW_MODES.map(m => {
                const disabled =
                  (m.key === 'candidate' && !candidateUrl) ||
                  (m.key === 'diff' && !diffUrl) ||
                  (m.key === 'baseline' && !baselineUrl);
                return (
                  <button
                    key={m.key}
                    className={`sc-fs-tab ${activeView === m.key ? 'sc-fs-tab-active' : ''}`}
                    disabled={disabled}
                    onClick={() => setActiveView(m.key)}
                  >
                    {m.label}
                  </button>
                );
              })}
              <span className="sc-fs-divider" />
              {data?.comparison_id && !reviewStatus && (
                <>
                  <button
                    className="sc-approve-btn"
                    disabled={submittingReview}
                    onClick={() => submitReview('approved')}
                  >
                    Approve
                  </button>
                  <button
                    className="sc-reject-btn"
                    disabled={submittingReview}
                    onClick={() => submitReview('rejected')}
                  >
                    Reject
                  </button>
                  <span className="sc-fs-divider" />
                </>
              )}
              <button className="sc-fs-close" onClick={() => setIsFullscreen(false)}>ESC</button>
            </div>
          </div>

          <div className="sc-fs-viewport" ref={fsContainerRef} onDoubleClick={() => fitToScreen(true)}>
            <TransformWrapper
              ref={fsTransformRef}
              initialScale={0.05}
              minScale={0.02}
              maxScale={10}
              centerOnInit={false}
              limitToBounds={false}
              wheel={{ step: 0.08 }}
              pinch={{ step: 5 }}
              doubleClick={{ disabled: true }}
            >
              {({ zoomIn, zoomOut }) => (
                <>
                  <TransformComponent wrapperStyle={{ width: '100%', height: '100%' }}>
                    <div style={{ position: 'relative', lineHeight: 0 }}>
                      <img
                        src={currentImageUrl}
                        alt="Fullscreen view"
                        onLoad={() => fitToScreen(false)}
                        style={{ display: 'block', maxWidth: 'none' }}
                      />
                    </div>
                  </TransformComponent>
                  <div className="sc-fs-zoom-controls">
                    <button onClick={() => zoomIn()}>+</button>
                    <button onClick={() => zoomOut()}>&minus;</button>
                    <button onClick={() => fitToScreen(true)}>Fit</button>
                  </div>
                </>
              )}
            </TransformWrapper>
          </div>
        </div>
      )}
    </>
  );
}

/* ── Upload hero (drag-and-drop) ── */

function formatBytes(n) {
  if (!n && n !== 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
}

function DropZone({ label, accent, file, onFile, disabled }) {
  const [drag, setDrag] = useState(false);
  const inputRef = useRef(null);

  const handleDrop = (e) => {
    e.preventDefault();
    setDrag(false);
    if (disabled) return;
    const f = e.dataTransfer.files?.[0];
    if (f && f.name.toLowerCase().endsWith('.pdf')) onFile(f);
  };

  return (
    <div
      className={`sc-drop ${drag ? 'sc-drop-dragging' : ''} ${file ? 'sc-drop-filled' : ''}`}
      style={{ '--drop-accent': accent }}
      onDragOver={e => { e.preventDefault(); setDrag(true); }}
      onDragLeave={() => setDrag(false)}
      onDrop={handleDrop}
      onClick={() => inputRef.current?.click()}
      role="button"
      tabIndex={0}
      onKeyDown={e => (e.key === 'Enter' || e.key === ' ') && inputRef.current?.click()}
    >
      <input
        ref={inputRef}
        type="file"
        accept=".pdf,application/pdf"
        onChange={e => onFile(e.target.files?.[0] || null)}
        className="sc-drop-input"
      />

      <div className="sc-drop-tag" style={{ color: accent, borderColor: `${accent}55` }}>
        {label}
      </div>

      {!file ? (
        <>
          <div className="sc-drop-icon" aria-hidden>
            <svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" />
              <path d="M14 3v6h6" />
              <path d="M12 12v6" />
              <path d="M9 15l3-3 3 3" />
            </svg>
          </div>
          <div className="sc-drop-title">Drop PDF here</div>
          <div className="sc-drop-sub">or click to browse</div>
          <div className="sc-drop-hint">PDF · max 50 MB</div>
        </>
      ) : (
        <>
          <div className="sc-drop-icon sc-drop-icon-ok" aria-hidden>
            <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
              <circle cx="12" cy="12" r="10" />
              <path d="M9 12l2 2 4-4" />
            </svg>
          </div>
          <div className="sc-drop-filename" title={file.name}>{file.name}</div>
          <div className="sc-drop-meta">{formatBytes(file.size)}</div>
          <button
            type="button"
            className="sc-drop-replace"
            onClick={(e) => { e.stopPropagation(); onFile(null); }}
          >
            Remove
          </button>
        </>
      )}
    </div>
  );
}

function UploadHero({
  masterFile, candidateFile, setMasterFile, setCandidateFile,
  submit, loading, error,
}) {
  const ready = !!masterFile && !!candidateFile && !loading;
  return (
    <div className="sc-upload-shell">
      <div className="sc-upload-bg" aria-hidden />

      <div className="sc-upload-inner">
        <div className="sc-upload-head">
          <span className="sc-upload-eyebrow">Engineering Change Analysis</span>
          <h1 className="sc-upload-h1">
            Section-Aware <span className="sc-upload-h1-accent">Drawing Compare</span>
          </h1>
          <p className="sc-upload-lede">
            Upload the approved master and a candidate revision. The pipeline segments
            both drawings into views, aligns orientation, and highlights every
            dimension, tolerance and GD&amp;T edit between them.
          </p>
        </div>

        <div className="sc-upload-grid">
          <DropZone
            label="MASTER PDF"
            accent="#6d9eff"
            file={masterFile}
            onFile={setMasterFile}
            disabled={loading}
          />
          <div className="sc-upload-vs" aria-hidden>
            <span>VS</span>
          </div>
          <DropZone
            label="CANDIDATE PDF"
            accent="#f97316"
            file={candidateFile}
            onFile={setCandidateFile}
            disabled={loading}
          />
        </div>

        <div className="sc-upload-cta">
          <button
            onClick={submit}
            disabled={!ready}
            className="sc-upload-submit"
          >
            {loading ? (
              <>
                <span className="sc-spinner" /> Analyzing drawings…
              </>
            ) : (
              <>Run Comparison <span className="sc-upload-arrow">→</span></>
            )}
          </button>
          <div className="sc-upload-hints">
            <span><kbd>PDF</kbd> only</span>
            <span>·</span>
            <span>Auto-rotation</span>
            <span>·</span>
            <span>Section-aware diff</span>
          </div>
        </div>

        {error && <div className="sc-upload-error">{error}</div>}

        <div className="sc-upload-features">
          <div className="sc-feat">
            <div className="sc-feat-num">01</div>
            <div className="sc-feat-text">
              <strong>Segment</strong> — splits each drawing into views, sections and details.
            </div>
          </div>
          <div className="sc-feat">
            <div className="sc-feat-num">02</div>
            <div className="sc-feat-text">
              <strong>Align</strong> — auto-rotates the candidate so flipped/rotated sheets compare cleanly.
            </div>
          </div>
          <div className="sc-feat">
            <div className="sc-feat-num">03</div>
            <div className="sc-feat-text">
              <strong>Classify</strong> — flags every change as critical, major, or minor with revision evidence.
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ── Styles ── */
const sectionCompareStyles = `
  /* ── Upload hero (drag-and-drop) ── */
  .sc-upload-shell {
    position: relative;
    min-height: calc(100vh - 48px);
    background: #0a0a0c;
    overflow: hidden;
    display: flex; align-items: flex-start; justify-content: center;
    padding: 48px 24px 64px;
  }
  .sc-upload-bg {
    position: absolute; inset: 0; pointer-events: none;
    background:
      radial-gradient(900px 480px at 20% 0%,  rgba(109,158,255,0.10), transparent 60%),
      radial-gradient(800px 480px at 80% 10%, rgba(249,115,22,0.08),  transparent 60%),
      linear-gradient(180deg, #0a0a0c 0%, #0a0a0c 100%);
  }
  .sc-upload-bg::before {
    content: ''; position: absolute; inset: 0;
    background-image:
      linear-gradient(rgba(255,255,255,0.025) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px);
    background-size: 48px 48px;
    mask-image: radial-gradient(ellipse at center, #000 30%, transparent 80%);
  }
  .sc-upload-inner {
    position: relative; z-index: 1;
    width: 100%; max-width: 1080px;
    display: flex; flex-direction: column; gap: 36px;
  }

  .sc-upload-head { text-align: center; }
  .sc-upload-eyebrow {
    display: inline-block;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px; font-weight: 700;
    letter-spacing: 0.18em; text-transform: uppercase;
    color: #6d9eff;
    padding: 5px 12px; border-radius: 999px;
    background: rgba(109,158,255,0.1);
    border: 1px solid rgba(109,158,255,0.3);
    margin-bottom: 18px;
  }
  .sc-upload-h1 {
    font-family: 'Manrope', sans-serif;
    font-size: 38px; font-weight: 800; line-height: 1.1;
    color: #f4f4f5; margin: 0 0 12px;
    letter-spacing: -0.02em;
  }
  .sc-upload-h1-accent {
    background: linear-gradient(90deg, #6d9eff 0%, #a78bfa 50%, #f97316 100%);
    -webkit-background-clip: text;
    background-clip: text;
    -webkit-text-fill-color: transparent;
    color: transparent;
  }
  .sc-upload-lede {
    max-width: 620px; margin: 0 auto;
    font-size: 14px; line-height: 1.6;
    color: #a1a1aa;
  }

  /* Drop-zone grid */
  .sc-upload-grid {
    display: grid;
    grid-template-columns: 1fr auto 1fr;
    gap: 20px;
    align-items: stretch;
  }
  .sc-upload-vs {
    display: flex; align-items: center; justify-content: center;
    width: 44px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px; font-weight: 800;
    color: #52525b;
    letter-spacing: 0.1em;
    position: relative;
  }
  .sc-upload-vs::before, .sc-upload-vs::after {
    content: ''; position: absolute; left: 50%; width: 1px;
    background: linear-gradient(180deg, transparent, #27272a, transparent);
    transform: translateX(-50%);
  }
  .sc-upload-vs::before { top: 0; bottom: 60%; }
  .sc-upload-vs::after  { top: 60%; bottom: 0; }
  .sc-upload-vs span {
    background: #0a0a0c;
    padding: 6px 0;
    z-index: 1;
  }

  .sc-drop {
    position: relative;
    min-height: 280px;
    background: linear-gradient(180deg, #131318 0%, #0f0f13 100%);
    border: 1.5px dashed #27272a;
    border-radius: 14px;
    padding: 32px 24px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 8px; cursor: pointer;
    transition: all 0.2s ease;
    text-align: center;
    overflow: hidden;
  }
  .sc-drop::before {
    content: ''; position: absolute; inset: 0; pointer-events: none;
    background: radial-gradient(400px 200px at 50% 0%, var(--drop-accent, #6d9eff)0a, transparent 70%);
    opacity: 0; transition: opacity 0.25s;
  }
  .sc-drop:hover {
    border-color: var(--drop-accent, #6d9eff);
    transform: translateY(-2px);
    box-shadow: 0 12px 40px -16px rgba(0,0,0,0.6);
  }
  .sc-drop:hover::before { opacity: 1; }
  .sc-drop-dragging {
    border-color: var(--drop-accent, #6d9eff) !important;
    border-style: solid !important;
    background: linear-gradient(180deg, #16161d 0%, #11111a 100%) !important;
    transform: scale(1.01);
  }
  .sc-drop-dragging::before { opacity: 1 !important; }
  .sc-drop-filled {
    border-style: solid;
    border-color: var(--drop-accent, #6d9eff);
    background: linear-gradient(180deg,
      color-mix(in srgb, var(--drop-accent, #6d9eff) 8%, #0f0f13) 0%,
      #0f0f13 100%);
  }
  .sc-drop-input { display: none; }

  .sc-drop-tag {
    position: absolute; top: 14px; left: 14px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 9px; font-weight: 800; letter-spacing: 0.1em;
    padding: 3px 8px; border-radius: 3px;
    border: 1px solid;
    background: rgba(0,0,0,0.4);
  }

  .sc-drop-icon {
    color: #52525b;
    transition: color 0.2s, transform 0.2s;
  }
  .sc-drop:hover .sc-drop-icon { color: var(--drop-accent, #6d9eff); transform: scale(1.05); }
  .sc-drop-icon-ok { color: var(--drop-accent, #6d9eff); }

  .sc-drop-title {
    font-family: 'Manrope', sans-serif;
    font-size: 15px; font-weight: 700; color: #e4e4e7;
    margin-top: 6px;
  }
  .sc-drop-sub  { font-size: 12px; color: #71717a; }
  .sc-drop-hint {
    font-family: 'JetBrains Mono', monospace;
    font-size: 9px; color: #3f3f46;
    text-transform: uppercase; letter-spacing: 0.08em;
    margin-top: 8px;
    padding: 3px 8px; border-radius: 3px;
    background: rgba(255,255,255,0.03);
    border: 1px solid #1a1a1f;
  }
  .sc-drop-filename {
    font-family: 'JetBrains Mono', monospace;
    font-size: 13px; font-weight: 600; color: #e4e4e7;
    margin-top: 8px;
    max-width: 100%;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .sc-drop-meta {
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px; color: #71717a;
    text-transform: uppercase; letter-spacing: 0.05em;
  }
  .sc-drop-replace {
    margin-top: 14px;
    padding: 5px 14px; border-radius: 4px;
    background: rgba(255,255,255,0.04);
    border: 1px solid #27272a;
    color: #a1a1aa;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px; font-weight: 700;
    text-transform: uppercase; letter-spacing: 0.06em;
    cursor: pointer; transition: all 0.15s;
  }
  .sc-drop-replace:hover {
    background: rgba(239,68,68,0.12);
    border-color: rgba(239,68,68,0.4);
    color: #f87171;
  }

  /* CTA row */
  .sc-upload-cta {
    display: flex; flex-direction: column; align-items: center; gap: 14px;
  }
  .sc-upload-submit {
    display: inline-flex; align-items: center; gap: 10px;
    padding: 14px 36px;
    border: none; border-radius: 8px;
    background: linear-gradient(135deg, #6d9eff 0%, #5b8be6 100%);
    color: #0a0a0c;
    font-family: 'Manrope', sans-serif;
    font-size: 14px; font-weight: 800;
    letter-spacing: 0.04em; text-transform: uppercase;
    cursor: pointer; transition: all 0.2s;
    box-shadow: 0 8px 24px -8px rgba(109,158,255,0.5);
  }
  .sc-upload-submit:hover:not(:disabled) {
    transform: translateY(-1px);
    box-shadow: 0 12px 32px -8px rgba(109,158,255,0.7);
  }
  .sc-upload-submit:disabled { opacity: 0.35; cursor: not-allowed; box-shadow: none; }
  .sc-upload-arrow { font-size: 18px; line-height: 1; }
  .sc-spinner {
    width: 14px; height: 14px;
    border: 2px solid rgba(0,0,0,0.25);
    border-top-color: #0a0a0c;
    border-radius: 50%;
    animation: sc-spin 0.7s linear infinite;
  }
  @keyframes sc-spin { to { transform: rotate(360deg); } }

  .sc-upload-hints {
    display: flex; align-items: center; gap: 8px;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px; color: #52525b;
    text-transform: uppercase; letter-spacing: 0.06em;
  }
  .sc-upload-hints kbd {
    padding: 2px 6px; border-radius: 3px;
    background: #18181b; border: 1px solid #27272a;
    color: #a1a1aa; font-family: inherit; font-size: 9px;
  }

  .sc-upload-error {
    align-self: center;
    padding: 10px 16px; border-radius: 6px;
    background: rgba(239,68,68,0.1);
    border: 1px solid rgba(239,68,68,0.3);
    color: #f87171; font-size: 13px;
    max-width: 520px; text-align: center;
  }

  /* Feature row */
  .sc-upload-features {
    display: grid; grid-template-columns: repeat(3, 1fr);
    gap: 14px; margin-top: 20px;
    padding-top: 28px;
    border-top: 1px solid #18181b;
  }
  .sc-feat {
    display: flex; gap: 14px; align-items: flex-start;
    padding: 14px 16px;
    background: rgba(255,255,255,0.015);
    border: 1px solid #18181b;
    border-radius: 8px;
    transition: border-color 0.2s, background 0.2s;
  }
  .sc-feat:hover {
    border-color: #27272a;
    background: rgba(255,255,255,0.03);
  }
  .sc-feat-num {
    font-family: 'JetBrains Mono', monospace;
    font-size: 11px; font-weight: 800;
    color: #6d9eff;
    padding: 4px 8px; border-radius: 3px;
    background: rgba(109,158,255,0.1);
    border: 1px solid rgba(109,158,255,0.25);
    flex-shrink: 0;
  }
  .sc-feat-text {
    font-size: 12px; color: #a1a1aa; line-height: 1.5;
  }
  .sc-feat-text strong { color: #e4e4e7; font-weight: 700; }

  /* Responsive */
  @media (max-width: 820px) {
    .sc-upload-h1 { font-size: 28px; }
    .sc-upload-grid {
      grid-template-columns: 1fr;
      gap: 14px;
    }
    .sc-upload-vs {
      width: 100%; height: 28px;
    }
    .sc-upload-vs::before, .sc-upload-vs::after {
      top: 50%; width: 40%; height: 1px;
      background: linear-gradient(90deg, transparent, #27272a, transparent);
      transform: translateY(-50%);
    }
    .sc-upload-vs::before { left: 0;  right: 60%; }
    .sc-upload-vs::after  { left: 60%; right: 0;  }
    .sc-upload-features { grid-template-columns: 1fr; }
  }

  /* Main layout */
  .sc-layout {
    display: flex; height: calc(100vh - 48px); overflow: hidden;
    background: var(--bp-bg, #0a0a0c);
  }

  /* Left panel */
  .sc-left {
    width: 280px; min-width: 280px; border-right: 1px solid #23232a;
    display: flex; flex-direction: column; overflow: hidden;
  }
  .sc-verdict {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 14px; font-family: 'JetBrains Mono', monospace;
  }
  .sc-verdict-label { font-size: 10px; letter-spacing: 0.1em; color: #71717a; }
  .sc-verdict-value { font-size: 14px; font-weight: 800; }
  .sc-verdict-fail { background: rgba(239,68,68,0.1); }
  .sc-verdict-fail .sc-verdict-value { color: #ef4444; }
  .sc-verdict-review { background: rgba(249,115,22,0.1); }
  .sc-verdict-review .sc-verdict-value { color: #f97316; }
  .sc-verdict-pass { background: rgba(74,225,131,0.1); }
  .sc-verdict-pass .sc-verdict-value { color: #4ae183; }

  .sc-summary-row {
    display: flex; gap: 6px; padding: 8px 14px;
    border-bottom: 1px solid #1a1a1f;
  }
  .sc-summary-badge {
    flex: 1; display: flex; flex-direction: column; align-items: center;
    padding: 6px 4px; border-radius: 4px; border: 1px solid;
  }
  .sc-badge-count { font-family: 'JetBrains Mono', monospace; font-size: 16px; font-weight: 800; }
  .sc-badge-label { font-size: 9px; text-transform: uppercase; letter-spacing: 0.06em; color: #71717a; }

  /* Filter bar */
  .sc-filter-bar {
    display: flex; gap: 8px; padding: 6px 14px;
    border-bottom: 1px solid #1a1a1f;
  }
  .sc-filter-item {
    display: flex; align-items: center; gap: 4px; cursor: pointer;
    font-size: 11px; color: #71717a; user-select: none;
  }
  .sc-filter-item:hover { color: #a1a1aa; }
  .sc-filter-checkbox {
    width: 12px; height: 12px; accent-color: #6d9eff; cursor: pointer;
  }
  .sc-filter-dot {
    width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0;
  }
  .sc-filter-label {
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    letter-spacing: 0.04em;
  }

  /* Tabs */
  .sc-tabs {
    display: flex; border-bottom: 1px solid #1a1a1f;
  }
  .sc-tab {
    flex: 1; padding: 8px 0; border: none; background: none;
    color: #71717a; font-size: 12px; font-weight: 600; cursor: pointer;
    text-transform: uppercase; letter-spacing: 0.04em;
    border-bottom: 2px solid transparent; transition: all 0.2s;
  }
  .sc-tab:hover { color: #a1a1aa; }
  .sc-tab-active { color: #e4e4e7; border-bottom-color: #6d9eff; }

  .sc-tab-content { flex: 1; overflow-y: auto; }

  /* Section list */
  .sc-section-list { padding: 6px; }
  .sc-section-item {
    padding: 10px; margin-bottom: 4px; border-radius: 4px;
    cursor: pointer; transition: background 0.15s;
    border: 1px solid transparent;
  }
  .sc-section-item:hover { background: #18181b; }
  .sc-section-selected {
    background: #1a1a2e !important;
    border-color: rgba(109,158,255,0.3);
  }
  .sc-section-name {
    font-family: 'JetBrains Mono', monospace; font-size: 12px;
    font-weight: 700; color: #e4e4e7; margin-bottom: 3px;
  }
  .sc-section-meta { margin-bottom: 4px; }
  .sc-section-counts { font-size: 11px; color: #52525b; }
  .sc-section-badges { display: flex; gap: 4px; flex-wrap: wrap; }
  .sc-sev-pill {
    font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 3px;
    font-family: 'JetBrains Mono', monospace;
  }
  .sc-pill-pass { background: rgba(74,225,131,0.15); color: #4ae183; }

  /* Heatmap bar */
  .sc-heat-track {
    margin-top: 4px; height: 3px; background: #1a1a1f;
    border-radius: 2px; overflow: hidden;
  }
  .sc-heat-fill {
    height: 100%; border-radius: 2px; transition: width 0.3s ease;
  }

  /* Notes panel */
  .sc-notes-panel { padding: 12px; }
  .sc-notes-header { font-size: 12px; color: #a1a1aa; margin-bottom: 10px; font-weight: 600; }
  .sc-notes-pass { font-size: 13px; color: #4ae183; }
  .sc-note-change { font-size: 12px; color: #d4d4d8; margin-bottom: 8px; padding: 6px; border-radius: 4px; }
  .sc-note-missing { background: rgba(239,68,68,0.08); }
  .sc-note-new { background: rgba(249,115,22,0.08); }
  .sc-note-tag {
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 700; margin-right: 6px; padding: 1px 4px; border-radius: 2px;
  }
  .sc-note-missing .sc-note-tag { background: #ef4444; color: #fff; }
  .sc-note-new .sc-note-tag { background: #f97316; color: #fff; }

  /* Revision panel */
  .sc-rev-panel { padding: 12px; }
  .sc-rev-entry { margin-bottom: 14px; }
  .sc-rev-header {
    display: flex; align-items: center; gap: 8px;
    margin-bottom: 6px; padding-bottom: 4px; border-bottom: 1px solid #1a1a1f;
  }
  .sc-rev-letter {
    font-family: 'JetBrains Mono', monospace; font-size: 12px;
    font-weight: 800; color: #6d9eff;
  }
  .sc-rev-eco { font-size: 11px; color: #71717a; }
  .sc-rev-date { font-size: 11px; color: #52525b; margin-left: auto; }
  .sc-rev-change { display: flex; align-items: flex-start; gap: 6px; margin-bottom: 4px; padding: 4px 0; }
  .sc-sev-dot { width: 7px; height: 7px; border-radius: 50%; margin-top: 4px; flex-shrink: 0; }
  .sc-rev-text { font-size: 12px; color: #d4d4d8; line-height: 1.4; }

  .sc-new-btn {
    margin: 12px; padding: 8px; border: 1px solid #27272a; border-radius: 4px;
    background: none; color: #a1a1aa; font-size: 12px; cursor: pointer;
    transition: all 0.2s;
  }
  .sc-new-btn:hover { background: #18181b; color: #e4e4e7; }

  /* Center viewer */
  .sc-center { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
  .sc-center-header {
    padding: 8px 16px; border-bottom: 1px solid #1a1a1f;
    font-family: 'JetBrains Mono', monospace; font-size: 13px;
    font-weight: 700; color: #a1a1aa;
  }
  .sc-viewer { flex: 1; overflow: hidden; background: #0d0d10; }
  .sc-viewer-placeholder {
    height: 100%; display: flex; align-items: center; justify-content: center;
    color: #3f3f46; font-size: 14px;
  }

  /* Region overlays */
  .sc-region-overlay {
    position: absolute; pointer-events: auto; cursor: pointer;
    border: 1.5px dashed rgba(109,158,255,0.25);
    transition: all 0.2s ease;
  }
  .sc-region-overlay:hover {
    border-color: rgba(109,158,255,0.5);
    background: rgba(109,158,255,0.04);
  }
  .sc-region-active {
    border-color: rgba(109,158,255,0.6) !important;
    border-style: solid !important;
    background: rgba(109,158,255,0.06) !important;
  }
  .sc-region-label {
    position: absolute; top: 2px; left: 4px;
    font-family: 'JetBrains Mono', monospace; font-size: 9px;
    font-weight: 700; color: rgba(109,158,255,0.7);
    letter-spacing: 0.04em; pointer-events: none;
    text-shadow: 0 1px 3px rgba(0,0,0,0.8);
  }

  /* Change markers — type-aware shapes */
  .sc-change-marker {
    position: absolute; pointer-events: auto; cursor: pointer;
    transition: transform 0.15s ease, filter 0.15s ease;
    z-index: 15;
    display: flex; align-items: center; justify-content: center;
    background: var(--marker-color, #ef4444);
    border: 2px solid #fff;
    box-shadow: 0 0 0 1.5px var(--marker-color, #ef4444),
                0 4px 10px rgba(0,0,0,0.55);
  }
  .sc-change-marker:hover { transform: scale(1.18); }
  .sc-marker-focused {
    z-index: 20;
    transform: scale(1.25);
    filter: drop-shadow(0 0 6px var(--marker-color, #ef4444));
  }
  .sc-marker-hovered { z-index: 18; }
  .sc-marker-glyph {
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px; font-weight: 800; color: #fff;
    line-height: 1; pointer-events: none;
    text-shadow: 0 1px 2px rgba(0,0,0,0.6);
  }
  /* Shape variants */
  .sc-marker-square   { border-radius: 3px; }
  .sc-marker-circle   { border-radius: 50%; }
  .sc-marker-diamond  { border-radius: 3px; transform: rotate(45deg); }
  .sc-marker-diamond .sc-marker-glyph { transform: rotate(-45deg); }
  .sc-marker-diamond.sc-marker-focused { transform: rotate(45deg) scale(1.25); }
  .sc-marker-diamond:hover            { transform: rotate(45deg) scale(1.18); }
  /* Triangle marker — clip-path so the glyph stays centered and visible. */
  .sc-marker-triangle {
    background: var(--marker-color, #ef4444) !important;
    clip-path: polygon(50% 0%, 100% 100%, 0% 100%);
    border: none !important;
    box-shadow: none !important;
    filter:
      drop-shadow(0 0 0.5px #fff)
      drop-shadow(0 0 1.5px #fff)
      drop-shadow(0 2px 4px rgba(0,0,0,0.55));
  }
  .sc-marker-triangle .sc-marker-glyph {
    position: absolute;
    bottom: 12%;
    left: 50%;
    transform: translateX(-50%);
    font-size: 10px;
    font-weight: 900;
    color: #fff;
    text-shadow:
      -1px -1px 0 #000, 1px -1px 0 #000,
      -1px  1px 0 #000, 1px  1px 0 #000,
      0 1px 2px rgba(0,0,0,0.8);
  }

  .sc-marker-callout {
    position: absolute; left: 130%; top: 50%; transform: translateY(-50%);
    padding: 3px 8px; border-radius: 3px; white-space: nowrap;
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 700; letter-spacing: 0.03em; pointer-events: none;
    box-shadow: 0 2px 8px rgba(0,0,0,0.5);
    max-width: 320px; overflow: hidden; text-overflow: ellipsis;
  }
  .sc-marker-diamond .sc-marker-callout {
    transform: rotate(-45deg) translateY(-50%);
    transform-origin: left center;
  }

  /* Center header buttons */
  .sc-center-header {
    display: flex; align-items: center; justify-content: space-between;
  }
  .sc-center-actions { display: flex; gap: 6px; align-items: center; }
  .sc-fs-btn {
    padding: 4px 10px; border-radius: 3px;
    background: rgba(109,158,255,0.15); color: #6d9eff;
    border: 1px solid rgba(109,158,255,0.4);
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 700; letter-spacing: 0.04em; cursor: pointer;
    transition: all 0.2s;
  }
  .sc-fs-btn:hover { background: rgba(109,158,255,0.25); }
  .sc-approve-btn, .sc-reject-btn {
    padding: 4px 10px; border-radius: 3px;
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 800; letter-spacing: 0.04em; cursor: pointer;
    border: 1px solid; transition: all 0.2s;
  }
  .sc-approve-btn {
    background: rgba(16,185,129,0.15); color: #10b981;
    border-color: rgba(16,185,129,0.45);
  }
  .sc-approve-btn:hover { background: rgba(16,185,129,0.28); }
  .sc-reject-btn {
    background: rgba(239,68,68,0.15); color: #ef4444;
    border-color: rgba(239,68,68,0.45);
  }
  .sc-reject-btn:hover { background: rgba(239,68,68,0.28); }
  .sc-approve-btn:disabled, .sc-reject-btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .sc-review-pill {
    padding: 4px 10px; border-radius: 3px;
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 800; letter-spacing: 0.04em;
  }
  .sc-review-approved { background: rgba(16,185,129,0.18); color: #10b981; }
  .sc-review-rejected { background: rgba(239,68,68,0.18); color: #ef4444; }

  /* Context dimension (the unchanged "152" line) */
  .sc-change-context-dim {
    font-size: 11px; color: #71717a; margin-bottom: 4px;
    font-family: 'JetBrains Mono', monospace;
    display: flex; align-items: center; gap: 6px;
  }
  .sc-context-tag {
    font-size: 8px; font-weight: 800; letter-spacing: 0.06em;
    padding: 1px 4px; border-radius: 2px;
    background: rgba(113,113,122,0.18); color: #a1a1aa;
  }
  .sc-context-val { color: #d4d4d8; font-weight: 600; }

  /* Fullscreen overlay */
  .sc-fs-overlay {
    position: fixed; inset: 0; z-index: 9999;
    background: #0a0a0c;
    display: flex; flex-direction: column; overflow: hidden;
  }
  .sc-fs-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 18px; background: #111113;
    border-bottom: 1px solid rgba(255,255,255,0.06);
    flex-shrink: 0;
  }
  .sc-fs-title {
    margin: 0; font-size: 14px; font-weight: 800;
    text-transform: uppercase; letter-spacing: 0.06em; color: #e4e4e7;
    font-family: 'Manrope', sans-serif;
  }
  .sc-fs-sub {
    margin: 2px 0 0; font-size: 10px; color: #52525b;
    text-transform: uppercase; letter-spacing: 0.08em;
  }
  .sc-fs-controls-row {
    display: flex; align-items: center; gap: 4px;
  }
  .sc-fs-tab {
    padding: 6px 12px; border-radius: 3px;
    background: transparent; color: #71717a;
    border: 1px solid transparent;
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 700; letter-spacing: 0.04em;
    cursor: pointer; transition: all 0.15s;
  }
  .sc-fs-tab:hover:not(:disabled) { color: #e4e4e7; background: #1a1a1f; }
  .sc-fs-tab:disabled { opacity: 0.35; cursor: not-allowed; }
  .sc-fs-tab-active {
    color: #6d9eff !important;
    background: rgba(109,158,255,0.12) !important;
    border-color: rgba(109,158,255,0.4) !important;
  }
  .sc-fs-divider {
    width: 1px; height: 22px; background: #27272a; margin: 0 6px;
  }
  .sc-fs-close {
    padding: 6px 12px; border-radius: 3px;
    background: #1a1a1f; color: #a1a1aa;
    border: 1px solid #27272a;
    font-family: 'JetBrains Mono', monospace; font-size: 10px;
    font-weight: 800; letter-spacing: 0.04em; cursor: pointer;
  }
  .sc-fs-close:hover { background: #27272a; color: #e4e4e7; }
  .sc-fs-viewport {
    flex: 1; position: relative; overflow: hidden;
    background: #060608; cursor: grab;
  }
  .sc-fs-viewport:active { cursor: grabbing; }
  .sc-fs-viewport .react-transform-wrapper,
  .sc-fs-viewport .react-transform-component {
    width: 100% !important; height: 100% !important;
  }
  .sc-fs-zoom-controls {
    position: absolute; bottom: 18px; right: 18px; z-index: 10;
    display: flex; gap: 4px;
    background: rgba(10,10,12,0.9); backdrop-filter: blur(8px);
    padding: 4px; border-radius: 6px;
    border: 1px solid rgba(255,255,255,0.06);
  }
  .sc-fs-zoom-controls button {
    width: 32px; height: 32px; border-radius: 4px;
    background: #1a1a1f; color: #d4d4d8;
    border: 1px solid #27272a; cursor: pointer;
    font-family: 'JetBrains Mono', monospace; font-size: 14px;
    font-weight: 700;
  }
  .sc-fs-zoom-controls button:hover { background: #27272a; }

  /* Right panel */
  .sc-change-focused {
    background: #1a1a2e !important;
    border-left-width: 4px !important;
    box-shadow: inset 0 0 0 1px rgba(109,158,255,0.15);
  }
  .sc-change-hovered {
    background: #16161e !important;
  }

  .sc-right {
    width: 320px; min-width: 320px; border-left: 1px solid #23232a;
    display: flex; flex-direction: column; overflow: hidden;
  }
  .sc-right-header {
    padding: 10px 14px; border-bottom: 1px solid #1a1a1f;
    display: flex; align-items: baseline; gap: 8px;
    font-family: 'JetBrains Mono', monospace; font-size: 13px;
    font-weight: 700; color: #e4e4e7;
  }
  .sc-right-subtitle { font-size: 11px; color: #52525b; font-weight: 400; }

  .sc-change-list { flex: 1; overflow-y: auto; padding: 8px; }
  .sc-no-changes {
    padding: 20px; text-align: center; color: #4ae183; font-size: 13px;
  }
  .sc-change-card {
    margin-bottom: 8px; padding: 10px; background: #141418;
    border-radius: 4px; border-left: 3px solid;
  }
  .sc-change-header-row { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; }
  .sc-change-sev {
    font-family: 'JetBrains Mono', monospace; font-size: 9px;
    font-weight: 800; padding: 2px 5px; border-radius: 2px;
    letter-spacing: 0.04em;
  }
  .sc-change-type { font-size: 11px; color: #a1a1aa; font-weight: 600; }
  .sc-symbol-mark {
    font-size: 11px; padding: 0 3px; border-radius: 2px;
    font-weight: 800; line-height: 1;
  }
  .sc-symbol-critical { color: #ef4444; background: rgba(239,68,68,0.15); }
  .sc-symbol-major { color: #f97316; background: rgba(249,115,22,0.15); }
  .sc-symbol-minor { color: #eab308; background: rgba(234,179,8,0.15); }
  .sc-critical-mark {
    font-family: 'JetBrains Mono', monospace; font-size: 8px;
    font-weight: 800; padding: 1px 4px; border-radius: 2px;
    background: rgba(239,68,68,0.2); color: #ef4444;
    border: 1px solid rgba(239,68,68,0.3);
    letter-spacing: 0.06em;
  }
  .sc-change-semtype {
    font-size: 10px; color: #52525b; margin-left: auto;
    font-family: 'JetBrains Mono', monospace;
  }
  .sc-change-body { font-size: 13px; }
  .sc-change-diff { display: flex; align-items: center; gap: 6px; }
  .sc-diff-old {
    font-family: 'JetBrains Mono', monospace; color: #f87171;
    text-decoration: line-through; opacity: 0.8;
  }
  .sc-diff-arrow { color: #52525b; }
  .sc-diff-new {
    font-family: 'JetBrains Mono', monospace; color: #4ae183;
    font-weight: 600;
  }
  .sc-change-tags { display: flex; gap: 4px; margin-top: 4px; flex-wrap: wrap; }
  .sc-change-tag {
    font-size: 9px; padding: 1px 5px; border-radius: 2px;
    background: #1a1a2e; color: #6d9eff;
    font-family: 'JetBrains Mono', monospace;
  }
  .sc-change-text {
    font-family: 'JetBrains Mono', monospace; color: #d4d4d8;
  }
  .sc-change-reason {
    margin-top: 6px; font-size: 11px; line-height: 1.35;
    color: #71717a;
  }
  .sc-change-reason-info {
    color: #a1a1aa;
  }
  .sc-change-context {
    margin-top: 4px; font-size: 10px; line-height: 1.35;
    color: #6b7280; font-family: 'JetBrains Mono', monospace;
  }
  .sc-change-base {
    font-family: 'JetBrains Mono', monospace; color: #d4d4d8;
    font-size: 13px; font-weight: 600;
  }
  .sc-change-delta-label {
    margin-top: 2px; font-size: 10px; color: #71717a;
    text-transform: uppercase; letter-spacing: 0.05em;
  }
  .sc-change-group {
    margin-top: 4px; font-size: 10px; line-height: 1.35;
    color: #9ca3af;
  }

  /* Keyboard hints */
  .sc-kb-hints {
    padding: 6px 14px; border-top: 1px solid #1a1a1f;
    font-size: 10px; color: #3f3f46;
    display: flex; align-items: center; gap: 6px;
    flex-shrink: 0;
  }
  .sc-kb-key {
    display: inline-block; padding: 1px 4px; border-radius: 2px;
    background: #1a1a1f; color: #52525b;
    font-family: 'JetBrains Mono', monospace; font-size: 9px;
    border: 1px solid #27272a;
  }
`;
