/**
 * FeatureComparisonPanel — v2
 *
 * Decision engine UI surface with:
 *   - Verdict banner + confidence breakdown
 *   - Validation warnings strip (first-class, not buried)
 *   - Dense feature rows (score + stability + severity inline)
 *   - "Why this match" rejected-alternatives panel
 *   - Stability bar visualization (not just badge)
 *   - UI-to-backend feedback capture
 *   - Keyboard navigation (arrows + Enter + A + F)
 *
 * Props:
 *   report        – { matched, changed, master_only, user_only, explanations, total_score }
 *   stability     – [{ master_idx, user_idx, score, stability, second_best_score, label }]
 *   confidence    – { confidence, label, verdict, breakdown }
 *   crossView     – { conflicts, gdt_warnings, summary }
 *   validation    – [{ type, severity, detail, fid }]
 *   rejectedPairs – [{ master_raw, user_raw, score, penalty, action }] (from audit.rejected_matches)
 *   onFeatureSelect  – callback(feature)
 *   onFeedback       – callback({ feature, match, score, decision, reason })
 */

import { useState, useMemo, useEffect, useRef, useCallback } from 'react';

// ─── CONFIG ──────────────────────────────────────────────────────────────────

const STATUS_CONFIG = {
  match:   { label: 'Match',   color: '#10b981', bg: 'rgba(16,185,129,0.08)',  border: 'rgba(16,185,129,0.25)' },
  changed: { label: 'Changed', color: '#f97316', bg: 'rgba(249,115,22,0.07)',  border: 'rgba(249,115,22,0.25)' },
  missing: { label: 'Missing', color: '#ef4444', bg: 'rgba(239,68,68,0.08)',   border: 'rgba(239,68,68,0.30)' },
  extra:   { label: 'Extra',   color: '#8b5cf6', bg: 'rgba(139,92,246,0.08)',  border: 'rgba(139,92,246,0.25)' },
};

const CONFIDENCE_COLORS = {
  very_high: '#10b981', high: '#10b981', medium: '#eab308', low: '#f97316', very_low: '#ef4444',
};

const VERDICT_CONFIG = {
  PASS:   { color: '#10b981', bg: 'rgba(16,185,129,0.08)', border: 'rgba(16,185,129,0.3)', label: 'PASS' },
  REVIEW: { color: '#f97316', bg: 'rgba(249,115,22,0.07)', border: 'rgba(249,115,22,0.3)', label: 'REVIEW' },
  FAIL:   { color: '#ef4444', bg: 'rgba(239,68,68,0.08)',  border: 'rgba(239,68,68,0.3)',  label: 'FAIL' },
};

const FILTER_OPTIONS = [
  { key: 'all',      label: 'All' },
  { key: 'issues',   label: 'Issues Only' },
  { key: 'critical', label: 'Critical' },
  { key: 'low_conf', label: 'Low Confidence' },
  { key: 'unstable', label: 'Ambiguous' },
];

const SORT_OPTIONS = [
  { key: 'default', label: 'Default' },
  { key: 'risk',    label: 'Risk' },
  { key: 'score',   label: 'Score' },
];

// Severity weights for risk computation: risk = weight * (1-score) * (1-stability)
const SEVERITY_WEIGHTS = {
  exact_match: 0.0,
  changed:     0.6,
  unmatched:   1.0,
  extra:       0.8,
};

// Feedback reason presets — structured labels for better auto-tuning signal
const FEEDBACK_REASONS = [
  { code: 'correct',           label: 'Correct', forAccept: true },
  { code: 'geometry_mismatch', label: 'Geometry mismatch', forReject: true },
  { code: 'wrong_datum',       label: 'Wrong datum', forReject: true },
  { code: 'threshold_issue',   label: 'Threshold too low/high', forReject: true },
  { code: 'parser_error',      label: 'Parser error', forReject: true },
  { code: 'other',             label: 'Other', forReject: true },
];

const mono = "'JetBrains Mono',monospace";

/** Compute risk score for an explanation entry. 0 = safe, 1 = max risk. */
function computeRisk(explanation, stabilityInfo) {
  const weight = SEVERITY_WEIGHTS[explanation?.decision] ?? 0.5;
  const score = explanation?.score ?? 0;
  const stab = stabilityInfo?.stability ?? 1.0;
  return Math.min(1.0, weight * (1 - score) * (1 - stab * 0.5));
}

function decisionToCfg(decision) {
  if (decision === 'exact_match') return STATUS_CONFIG.match;
  if (decision === 'changed')     return STATUS_CONFIG.changed;
  if (decision === 'unmatched')   return STATUS_CONFIG.missing;
  if (decision === 'extra')       return STATUS_CONFIG.extra;
  return STATUS_CONFIG.changed;
}

// ─── VERDICT BANNER ──────────────────────────────────────────────────────────

function VerdictBanner({ confidence, showBreakdown }) {
  const [expanded, setExpanded] = useState(false);
  if (!confidence) return null;
  const v = VERDICT_CONFIG[confidence.verdict] || VERDICT_CONFIG.REVIEW;
  const pct = Math.round(confidence.confidence * 100);

  return (
    <div style={{
      padding: '0.65rem 0.75rem', borderRadius: '6px',
      background: v.bg, border: `1px solid ${v.border}`,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span style={{
            fontSize: '0.7rem', fontWeight: 800, color: v.color,
            textTransform: 'uppercase', letterSpacing: '0.1em',
          }}>
            {v.label}
          </span>
          <span style={{ fontSize: '0.55rem', fontWeight: 700, color: v.color, fontFamily: mono }}>
            {pct}%
          </span>
        </div>
        {showBreakdown && confidence.breakdown && (
          <button
            onClick={(e) => { e.stopPropagation(); setExpanded(x => !x); }}
            style={{
              padding: '1px 6px', fontSize: '0.42rem', fontWeight: 700,
              textTransform: 'uppercase', cursor: 'pointer', borderRadius: '2px',
              background: 'transparent', border: `1px solid ${v.color}30`, color: v.color,
            }}
          >
            {expanded ? 'Hide' : 'Why?'}
          </button>
        )}
      </div>

      {/* Confidence bar */}
      <div style={{
        marginTop: '0.3rem', height: '3px', borderRadius: '1.5px',
        background: 'rgba(255,255,255,0.06)', overflow: 'hidden',
      }}>
        <div style={{ width: `${pct}%`, height: '100%', borderRadius: '1.5px', background: v.color, transition: 'width 0.4s' }} />
      </div>

      {/* Confidence breakdown */}
      {expanded && confidence.breakdown && (
        <div style={{
          marginTop: '0.4rem', padding: '0.35rem 0.5rem', borderRadius: '4px',
          background: 'rgba(0,0,0,0.15)',
          display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.1rem 0.75rem',
          fontSize: '0.48rem', fontFamily: mono, color: '#888',
        }}>
          {Object.entries(confidence.breakdown).map(([k, val]) => (
            <div key={k} style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span>{k.replace(/_/g, ' ')}:</span>
              <span style={{ color: '#bbb' }}>{typeof val === 'number' ? val.toFixed(3) : val}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── VALIDATION STRIP (FIRST-CLASS) ─────────────────────────────────────────

function ValidationStrip({ validation, crossView, onFeatureSelect }) {
  const allIssues = useMemo(() => {
    const items = [];
    for (const v of (validation || [])) {
      items.push({ severity: v.severity || 'warning', detail: v.detail, fid: v.fid, source: 'validation' });
    }
    for (const c of (crossView?.conflicts || [])) {
      items.push({ severity: c.severity, detail: c.detail, fid: c.fid, source: 'cross_view' });
    }
    for (const w of (crossView?.gdt_warnings || [])) {
      items.push({ severity: 'warning', detail: w.detail, fid: w.fid, source: 'gdt_coverage' });
    }
    return items;
  }, [validation, crossView]);

  if (allIssues.length === 0) return null;

  const critCount = allIssues.filter(i => i.severity === 'critical').length;
  const warnCount = allIssues.length - critCount;
  const color = critCount > 0 ? '#ef4444' : '#f97316';

  return (
    <div style={{
      padding: '0.4rem 0.65rem', borderRadius: '5px',
      background: `${color}08`, border: `1px solid ${color}25`,
      borderLeft: `3px solid ${color}`,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', marginBottom: '0.2rem' }}>
        <span style={{ fontSize: '0.55rem', fontWeight: 800, textTransform: 'uppercase', color, letterSpacing: '0.08em' }}>
          {allIssues.length} Issue{allIssues.length !== 1 ? 's' : ''}
        </span>
        {critCount > 0 && (
          <span style={{
            fontSize: '0.42rem', fontWeight: 700, padding: '1px 5px', borderRadius: '2px',
            background: 'rgba(239,68,68,0.12)', color: '#ef4444',
          }}>
            {critCount} critical
          </span>
        )}
        {warnCount > 0 && (
          <span style={{
            fontSize: '0.42rem', fontWeight: 700, padding: '1px 5px', borderRadius: '2px',
            background: 'rgba(249,115,22,0.08)', color: '#f97316',
          }}>
            {warnCount} warning
          </span>
        )}
      </div>
      {allIssues.map((issue, i) => (
        <div
          key={i}
          onClick={() => issue.fid && onFeatureSelect?.({ fid: issue.fid })}
          style={{
            fontSize: '0.55rem', lineHeight: 1.6, color: '#bbb', fontFamily: mono,
            cursor: issue.fid ? 'pointer' : 'default',
            paddingLeft: '0.25rem',
          }}
        >
          <span style={{ color: issue.severity === 'critical' ? '#ef4444' : '#f97316', marginRight: '0.25rem' }}>
            {issue.severity === 'critical' ? '\u25CF' : '\u25CB'}
          </span>
          {issue.detail}
        </div>
      ))}
    </div>
  );
}

// ─── SUMMARY CARDS ───────────────────────────────────────────────────────────

function SummaryCards({ report }) {
  const matched = report?.matched?.length || 0;
  const changed = report?.changed?.length || 0;
  const missing = report?.master_only?.length || 0;
  const extra   = report?.user_only?.length || 0;
  const total   = matched + changed + missing + extra;

  const cards = [
    { value: total,   label: 'Total',   color: 'var(--bp-primary,#adc7ff)' },
    { value: matched, label: 'Match',   color: '#10b981' },
    { value: changed, label: 'Changed', color: '#f97316' },
    { value: missing, label: 'Missing', color: '#ef4444' },
    { value: extra,   label: 'Extra',   color: '#8b5cf6' },
  ];

  return (
    <div style={{ display: 'flex', gap: '0.25rem' }}>
      {cards.map(c => (
        <div key={c.label} style={{
          flex: 1, textAlign: 'center', padding: '0.45rem 0.1rem',
          background: 'var(--bp-surface-lowest,rgba(0,0,0,0.2))',
          borderRadius: '5px', border: `1px solid ${c.color}22`,
        }}>
          <div style={{ fontSize: '1rem', fontWeight: 800, fontFamily: 'Manrope,sans-serif', color: c.color }}>
            {c.value}
          </div>
          <div style={{ fontSize: '0.4rem', textTransform: 'uppercase', letterSpacing: '0.1em', color: '#888' }}>
            {c.label}
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── STABILITY BAR ───────────────────────────────────────────────────────────

function StabilityBar({ value, label }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
  const color = label === 'stable' ? '#10b981' : label === 'moderate' ? '#eab308' : '#ef4444';
  // 5-dot visualization
  const dots = 5;
  const filled = Math.round(value * dots);

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '1.5px' }} title={`Stability: ${pct}% (${label})`}>
      {Array.from({ length: dots }, (_, i) => (
        <span key={i} style={{
          width: '4px', height: '4px', borderRadius: '50%',
          background: i < filled ? color : 'rgba(255,255,255,0.1)',
          transition: 'background 0.2s',
        }} />
      ))}
    </div>
  );
}

// ─── FACTOR SCORES BAR ───────────────────────────────────────────────────────

function FactorBar({ factor, score }) {
  const pct = Math.round(score * 100);
  const color = score >= 0.9 ? '#10b981' : score >= 0.5 ? '#eab308' : '#ef4444';

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
      <span style={{ width: '55px', fontSize: '0.43rem', fontWeight: 600, color: '#999', textTransform: 'capitalize', textAlign: 'right', fontFamily: mono }}>
        {factor}
      </span>
      <div style={{ flex: 1, height: '3px', borderRadius: '1.5px', background: 'rgba(255,255,255,0.06)' }}>
        <div style={{ width: `${pct}%`, height: '100%', borderRadius: '1.5px', background: color, transition: 'width 0.3s' }} />
      </div>
      <span style={{ width: '26px', fontSize: '0.43rem', fontWeight: 700, color, textAlign: 'right', fontFamily: mono }}>
        {score.toFixed(2)}
      </span>
    </div>
  );
}

// ─── REJECTED ALTERNATIVES ("WHY THIS MATCH") ───────────────────────────────

function RejectedAlternatives({ featureRaw, rejectedPairs }) {
  const alternatives = useMemo(() => {
    if (!rejectedPairs || !featureRaw) return [];
    return rejectedPairs
      .filter(r => r.master_raw === featureRaw)
      .sort((a, b) => b.score - a.score)
      .slice(0, 3);
  }, [featureRaw, rejectedPairs]);

  if (alternatives.length === 0) return null;

  return (
    <div style={{
      marginTop: '0.3rem', padding: '0.3rem 0.4rem', borderRadius: '4px',
      background: 'rgba(139,92,246,0.05)', border: '1px solid rgba(139,92,246,0.12)',
    }}>
      <div style={{ fontSize: '0.42rem', fontWeight: 700, textTransform: 'uppercase', color: '#8b5cf6', marginBottom: '0.2rem', letterSpacing: '0.08em' }}>
        Why not these?
      </div>
      {alternatives.map((alt, i) => (
        <div key={i} style={{
          display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          padding: '0.15rem 0', fontSize: '0.5rem', fontFamily: mono,
          borderTop: i === 0 ? 'none' : '1px solid rgba(255,255,255,0.03)',
        }}>
          <span style={{ color: '#999' }}>
            {alt.user_raw}
          </span>
          <div style={{ display: 'flex', gap: '0.4rem', color: '#666' }}>
            <span>score: {alt.score}</span>
            {alt.penalty > 0 && <span style={{ color: '#ef4444' }}>+{alt.penalty} penalty</span>}
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── FEEDBACK BUTTONS (STRUCTURED) ───────────────────────────────────────────

function FeedbackButtons({ explanation, onFeedback }) {
  const [submitted, setSubmitted] = useState(null);
  const [showReasons, setShowReasons] = useState(false);

  if (!onFeedback) return null;
  if (submitted) {
    return (
      <span style={{
        fontSize: '0.42rem', fontWeight: 700,
        color: submitted === 'accept' ? '#10b981' : '#ef4444',
        fontFamily: mono,
      }}>
        {submitted === 'accept' ? 'OK' : 'Rej'}
      </span>
    );
  }

  const submit = (decision, reasonCode, note, e) => {
    e?.stopPropagation();
    onFeedback({
      feature: explanation.feature,
      match: explanation.match,
      score: explanation.score,
      decision,
      reason_code: reasonCode || '',
      reason: note || '',
    });
    setSubmitted(decision);
    setShowReasons(false);
  };

  return (
    <div style={{ display: 'flex', gap: '0.15rem', alignItems: 'center', position: 'relative' }}>
      <button
        onClick={(e) => { e.stopPropagation(); submit('accept', 'correct', '', e); }}
        title="Correct match"
        style={{
          padding: '1px 5px', fontSize: '0.4rem', fontWeight: 700,
          cursor: 'pointer', borderRadius: '2px',
          background: 'rgba(16,185,129,0.08)', border: '1px solid rgba(16,185,129,0.25)',
          color: '#10b981',
        }}
      >
        OK
      </button>
      <button
        onClick={(e) => { e.stopPropagation(); setShowReasons(r => !r); }}
        title="Wrong match — select reason"
        style={{
          padding: '1px 5px', fontSize: '0.4rem', fontWeight: 700,
          cursor: 'pointer', borderRadius: '2px',
          background: showReasons ? 'rgba(239,68,68,0.15)' : 'rgba(239,68,68,0.08)',
          border: '1px solid rgba(239,68,68,0.25)', color: '#ef4444',
        }}
      >
        No
      </button>

      {/* Reason chips dropdown */}
      {showReasons && (
        <div
          onClick={(e) => e.stopPropagation()}
          style={{
            position: 'absolute', top: '100%', right: 0, zIndex: 20,
            marginTop: '2px', padding: '0.3rem',
            background: 'var(--bp-surface-high,#1a1a1e)', borderRadius: '4px',
            border: '1px solid rgba(239,68,68,0.2)',
            boxShadow: '0 4px 12px rgba(0,0,0,0.4)',
            display: 'flex', flexDirection: 'column', gap: '0.15rem',
            minWidth: '120px',
          }}
        >
          <div style={{ fontSize: '0.4rem', fontWeight: 700, color: '#888', textTransform: 'uppercase', marginBottom: '0.1rem' }}>
            Why wrong?
          </div>
          {FEEDBACK_REASONS.filter(r => r.forReject).map(reason => (
            <button
              key={reason.code}
              onClick={(e) => submit('reject', reason.code, '', e)}
              style={{
                padding: '0.2rem 0.35rem', fontSize: '0.45rem', fontWeight: 600,
                cursor: 'pointer', borderRadius: '3px', textAlign: 'left',
                background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)',
                color: '#ccc', transition: 'background 0.1s',
              }}
              onMouseEnter={(e) => e.currentTarget.style.background = 'rgba(239,68,68,0.08)'}
              onMouseLeave={(e) => e.currentTarget.style.background = 'rgba(255,255,255,0.03)'}
            >
              {reason.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── CALIBRATION DRIFT BADGE ─────────────────────────────────────────────────

function CalibrationBadge({ tuningData }) {
  const [expanded, setExpanded] = useState(false);
  if (!tuningData?.adjustments || Object.keys(tuningData.adjustments).length === 0) return null;

  const count = Object.keys(tuningData.adjustments).length;

  return (
    <div style={{
      padding: '0.35rem 0.55rem', borderRadius: '5px',
      background: 'rgba(139,92,246,0.06)', border: '1px solid rgba(139,92,246,0.2)',
    }}>
      <div
        onClick={() => setExpanded(e => !e)}
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
          <span style={{ fontSize: '0.55rem', color: '#8b5cf6' }}>&#x2699;</span>
          <span style={{ fontSize: '0.5rem', fontWeight: 700, color: '#8b5cf6', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
            {count} tuning suggestion{count !== 1 ? 's' : ''} available
          </span>
        </div>
        <span style={{ fontSize: '0.4rem', color: '#888' }}>
          ({tuningData.confidence} confidence, {tuningData.samples} samples)
        </span>
      </div>

      {expanded && (
        <div style={{ marginTop: '0.3rem', display: 'flex', flexDirection: 'column', gap: '0.1rem' }}>
          {Object.entries(tuningData.adjustments).map(([key, delta]) => (
            <div key={key} style={{
              display: 'flex', justifyContent: 'space-between',
              fontSize: '0.48rem', fontFamily: mono, color: '#bbb',
              padding: '0.1rem 0.2rem',
            }}>
              <span>{key}:</span>
              <span>
                <span style={{ color: '#888' }}>{tuningData.current?.[key]?.toFixed(2)}</span>
                <span style={{ color: '#555', margin: '0 0.2rem' }}>{'\u2192'}</span>
                <span style={{ color: delta > 0 ? '#ef4444' : '#10b981', fontWeight: 700 }}>
                  {tuningData.suggested?.[key]?.toFixed(2)}
                </span>
                <span style={{ color: '#666', marginLeft: '0.2rem' }}>
                  ({delta > 0 ? '+' : ''}{delta.toFixed(3)})
                </span>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── BULK ACTIONS ────────────────────────────────────────────────────────────

function BulkActions({ explanations, stability, onFeedback }) {
  const [acted, setActed] = useState(null);

  if (!onFeedback || !explanations?.length) return null;

  const stableMatches = explanations.filter(e => {
    if (e.decision !== 'exact_match' && e.decision !== 'changed') return false;
    const s = stability?.find(st => st.score === e.score);
    return s && s.label === 'stable';
  });

  const ambiguous = explanations.filter(e => {
    const s = stability?.find(st => st.score === e.score);
    return s && s.label === 'ambiguous';
  });

  if (stableMatches.length === 0) return null;

  const acceptAllStable = () => {
    for (const exp of stableMatches) {
      onFeedback({
        feature: exp.feature, match: exp.match, score: exp.score,
        decision: 'accept', reason_code: 'bulk_stable', reason: '',
      });
    }
    setActed('stable');
  };

  return (
    <div style={{
      display: 'flex', gap: '0.3rem', flexWrap: 'wrap', alignItems: 'center',
    }}>
      <span style={{ fontSize: '0.42rem', fontWeight: 700, color: '#666', textTransform: 'uppercase' }}>
        Bulk:
      </span>
      {!acted && (
        <button
          onClick={acceptAllStable}
          style={{
            padding: '0.18rem 0.45rem', fontSize: '0.44rem', fontWeight: 700,
            cursor: 'pointer', borderRadius: '3px',
            background: 'rgba(16,185,129,0.08)', border: '1px solid rgba(16,185,129,0.2)',
            color: '#10b981',
          }}
        >
          Accept {stableMatches.length} stable
        </button>
      )}
      {acted === 'stable' && (
        <span style={{ fontSize: '0.44rem', fontWeight: 700, color: '#10b981', fontFamily: mono }}>
          {stableMatches.length} accepted
        </span>
      )}
      {ambiguous.length > 0 && (
        <span style={{
          fontSize: '0.42rem', fontWeight: 600, color: '#ef4444',
          padding: '1px 5px', borderRadius: '2px',
          background: 'rgba(239,68,68,0.06)', border: '1px solid rgba(239,68,68,0.15)',
        }}>
          {ambiguous.length} need review
        </span>
      )}
    </div>
  );
}

// ─── SECTION SUMMARY ──────────────────────────────────────────────��──────────

function SectionSummary({ sections, fallbackUsed, fallbackCount, activeSection, onSectionSelect }) {
  if (!sections || Object.keys(sections).length <= 1) return null;

  const verdictColor = (v) =>
    v === 'PASS' ? '#10b981' : v === 'FAIL' ? '#ef4444' : '#f97316';

  return (
    <div style={{
      display: 'flex', gap: '0.25rem', flexWrap: 'wrap', alignItems: 'center',
    }}>
      {/* "All" section button */}
      <button
        onClick={() => onSectionSelect(null)}
        style={{
          padding: '0.18rem 0.4rem', fontSize: '0.44rem', fontWeight: 700,
          textTransform: 'uppercase', cursor: 'pointer', borderRadius: '3px',
          background: !activeSection ? 'rgba(173,199,255,0.12)' : 'transparent',
          border: `1px solid ${!activeSection ? 'rgba(173,199,255,0.3)' : 'rgba(255,255,255,0.06)'}`,
          color: !activeSection ? 'var(--bp-primary,#adc7ff)' : '#888',
        }}
      >
        All
      </button>

      {Object.entries(sections).map(([sec, info]) => {
        const vc = verdictColor(info.verdict);
        const isActive = activeSection === sec;
        const total = info.matched + info.changed + info.missing + info.extra;

        return (
          <button
            key={sec}
            onClick={() => onSectionSelect(sec)}
            title={`${sec}: ${info.verdict} (${info.matched}M ${info.changed}C ${info.missing}X ${info.extra}+)`}
            style={{
              padding: '0.18rem 0.4rem', fontSize: '0.44rem', fontWeight: 700,
              cursor: 'pointer', borderRadius: '3px',
              background: isActive ? `${vc}12` : 'transparent',
              border: `1px solid ${isActive ? `${vc}40` : 'rgba(255,255,255,0.06)'}`,
              color: isActive ? vc : '#888',
              transition: 'all 0.15s',
            }}
          >
            {sec}
            <span style={{ marginLeft: '0.2rem', fontSize: '0.38rem', opacity: 0.7 }}>
              {info.verdict === 'PASS' ? 'P' : info.verdict === 'FAIL' ? 'F' : 'R'}
              {total}
            </span>
          </button>
        );
      })}

      {fallbackUsed && (
        <span style={{
          fontSize: '0.42rem', fontWeight: 600, color: '#8b5cf6',
          padding: '1px 5px', borderRadius: '2px',
          background: 'rgba(139,92,246,0.06)', border: '1px solid rgba(139,92,246,0.15)',
        }}
          title={`${fallbackCount} features matched via cross-section fallback`}
        >
          {fallbackCount} fallback
        </span>
      )}
    </div>
  );
}

// ─── FEATURE ROW (DENSE + INTERACTIVE) ──────────────────────────────────────

function FeatureRow({ explanation, stabilityInfo, rejectedPairs, isSelected, onClick, onFeedback, risk }) {
  const [expanded, setExpanded] = useState(false);

  const decision = explanation?.decision || 'unknown';
  const cfg = decisionToCfg(decision);
  const confColor = CONFIDENCE_COLORS[explanation?.confidence] || '#888';
  const score = explanation?.score ?? 0;
  const riskColor = risk > 0.6 ? '#ef4444' : risk > 0.3 ? '#f97316' : risk > 0.1 ? '#eab308' : '#10b981';

  return (
    <div
      onClick={() => { setExpanded(e => !e); onClick?.(explanation); }}
      style={{
        padding: '0.45rem 0.6rem', cursor: 'pointer',
        borderLeft: `3px solid ${cfg.color}`,
        background: isSelected ? `${cfg.color}12` : expanded ? cfg.bg : 'transparent',
        transition: 'background 0.15s',
      }}
    >
      {/* Dense top row: [STATUS] feature -> match  score  stability  feedback */}
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
        {/* Section tag (if available) */}
        {explanation?.section && explanation.section !== 'GLOBAL' && (
          <span style={{
            fontSize: '0.35rem', fontWeight: 700, textTransform: 'uppercase',
            padding: '1px 3px', borderRadius: '2px', flexShrink: 0,
            background: explanation.fallback ? 'rgba(139,92,246,0.08)' : 'rgba(255,255,255,0.04)',
            color: explanation.fallback ? '#8b5cf6' : '#555',
            border: `1px solid ${explanation.fallback ? 'rgba(139,92,246,0.2)' : 'rgba(255,255,255,0.06)'}`,
          }}>
            {explanation.section}
          </span>
        )}

        {/* Status badge */}
        <span style={{
          fontSize: '0.4rem', fontWeight: 800, textTransform: 'uppercase',
          padding: '1px 4px', borderRadius: '2px', flexShrink: 0,
          background: `${cfg.color}15`, color: cfg.color, border: `1px solid ${cfg.color}25`,
          minWidth: '32px', textAlign: 'center',
        }}>
          {cfg.label}
        </span>

        {/* Feature text */}
        <span style={{
          fontSize: '0.65rem', fontWeight: 600, color: 'var(--bp-text-on-surface,#eee)',
          fontFamily: mono, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          flex: 1, minWidth: 0,
        }}>
          {explanation?.feature || '?'}
          {explanation?.match && decision === 'changed' && (
            <>
              <span style={{ color: '#555', margin: '0 0.2rem' }}>{'\u2192'}</span>
              <span style={{ color: '#f87171' }}>{explanation.match}</span>
            </>
          )}
        </span>

        {/* Score */}
        <span style={{
          fontSize: '0.48rem', fontWeight: 700, color: confColor, fontFamily: mono,
          flexShrink: 0, minWidth: '24px', textAlign: 'right',
        }}>
          {score > 0 ? score.toFixed(2) : '-'}
        </span>

        {/* Stability dots */}
        {stabilityInfo && (
          <StabilityBar value={stabilityInfo.stability} label={stabilityInfo.label} />
        )}

        {/* Risk indicator */}
        {risk > 0.05 && (
          <span
            title={`Risk: ${(risk * 100).toFixed(0)}%`}
            style={{
              fontSize: '0.4rem', fontWeight: 800, fontFamily: mono,
              padding: '1px 3px', borderRadius: '2px', flexShrink: 0,
              background: `${riskColor}12`, color: riskColor, border: `1px solid ${riskColor}25`,
            }}
          >
            {(risk * 100).toFixed(0)}
          </span>
        )}

        {/* Feedback */}
        {(decision === 'changed' || decision === 'exact_match') && (
          <FeedbackButtons explanation={explanation} onFeedback={onFeedback} />
        )}
      </div>

      {/* Expanded detail */}
      {expanded && (
        <div style={{ marginTop: '0.4rem', paddingLeft: '0.2rem' }}>
          {/* Factor scores */}
          {explanation?.factor_scores && Object.keys(explanation.factor_scores).length > 0 && (
            <div style={{ marginBottom: '0.35rem' }}>
              <div style={{ fontSize: '0.4rem', fontWeight: 700, textTransform: 'uppercase', color: '#666', marginBottom: '0.2rem', letterSpacing: '0.08em' }}>
                Factor Scores
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.12rem' }}>
                {Object.entries(explanation.factor_scores)
                  .filter(([k]) => k !== 'type')
                  .map(([factor, s]) => <FactorBar key={factor} factor={factor} score={s} />)
                }
              </div>
            </div>
          )}

          {/* Reasoning */}
          {explanation?.reasons?.length > 0 && (
            <div style={{ marginBottom: '0.35rem' }}>
              <div style={{ fontSize: '0.4rem', fontWeight: 700, textTransform: 'uppercase', color: '#666', marginBottom: '0.15rem', letterSpacing: '0.08em' }}>
                Reasoning
              </div>
              {explanation.reasons.map((r, i) => (
                <div key={i} style={{
                  fontSize: '0.55rem', lineHeight: 1.6, color: '#bbb', fontFamily: mono, paddingLeft: '0.5rem',
                  position: 'relative',
                }}>
                  <span style={{ position: 'absolute', left: 0, color: '#444' }}>-</span>
                  {r}
                </div>
              ))}
            </div>
          )}

          {/* Rejected alternatives */}
          <RejectedAlternatives featureRaw={explanation?.feature} rejectedPairs={rejectedPairs} />

          {/* Raw metrics */}
          <div style={{
            marginTop: '0.25rem', display: 'flex', gap: '0.6rem', flexWrap: 'wrap',
            fontSize: '0.43rem', color: '#555', fontFamily: mono,
          }}>
            <span>score: {explanation?.score ?? '-'}</span>
            <span>confidence: {explanation?.confidence} ({(explanation?.confidence_pct ?? 0).toFixed(0)}%)</span>
            {stabilityInfo && <span>stability: {stabilityInfo.stability} [{stabilityInfo.label}]</span>}
            {stabilityInfo && <span>2nd_best: {stabilityInfo.second_best_score}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

// ─── MAIN COMPONENT ──────────────────────────────────────────────────────────

export default function FeatureComparisonPanel({
  report,
  stability = [],
  confidence,
  crossView,
  validation = [],
  rejectedPairs = [],
  tuningData,
  sections,
  fallbackUsed = false,
  fallbackCount = 0,
  onFeatureSelect,
  onFeedback,
}) {
  const [filter, setFilter] = useState('all');
  const [sortBy, setSortBy] = useState('default');
  const [activeSection, setActiveSection] = useState(null);
  const [showAudit, setShowAudit] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState(-1);
  const listRef = useRef(null);

  // Stability lookup helper
  const findStability = useCallback((exp) => {
    return stability.find(s =>
      s.score === exp.score
      && (exp.decision === 'exact_match' || exp.decision === 'changed')
    ) || null;
  }, [stability]);

  // Filtered + sorted list with risk scores
  const filteredExplanations = useMemo(() => {
    if (!report?.explanations) return [];
    let items = report.explanations.map(exp => {
      const stabInfo = findStability(exp);
      return { ...exp, _risk: computeRisk(exp, stabInfo), _stab: stabInfo };
    });

    // Section filter
    if (activeSection) {
      items = items.filter(e => e.section === activeSection);
    }

    // Status filter
    if (filter === 'issues') {
      items = items.filter(e => e.decision !== 'exact_match');
    } else if (filter === 'critical') {
      items = items.filter(e => e.decision === 'unmatched' || e.decision === 'extra');
    } else if (filter === 'low_conf') {
      items = items.filter(e => (e.confidence_pct || 0) < 50);
    } else if (filter === 'unstable') {
      items = items.filter(e => e._stab?.label === 'ambiguous');
    }

    // Sort
    if (sortBy === 'risk') {
      items.sort((a, b) => b._risk - a._risk);
    } else if (sortBy === 'score') {
      items.sort((a, b) => (a.score ?? 1) - (b.score ?? 1));
    }

    return items;
  }, [report, filter, sortBy, activeSection, findStability]);

  // Keyboard navigation
  const handleKeyDown = useCallback((e) => {
    if (e.key === 'ArrowDown' || e.key === 'j') {
      e.preventDefault();
      setSelectedIdx(i => Math.min(i + 1, filteredExplanations.length - 1));
    } else if (e.key === 'ArrowUp' || e.key === 'k') {
      e.preventDefault();
      setSelectedIdx(i => Math.max(i - 1, 0));
    } else if (e.key === 'a' || e.key === 'A') {
      setShowAudit(a => !a);
    } else if (e.key === 'f' || e.key === 'F') {
      e.preventDefault();
      const keys = FILTER_OPTIONS.map(f => f.key);
      setFilter(cur => keys[(keys.indexOf(cur) + 1) % keys.length]);
    } else if (e.key === 's' || e.key === 'S') {
      e.preventDefault();
      const keys = SORT_OPTIONS.map(s => s.key);
      setSortBy(cur => keys[(keys.indexOf(cur) + 1) % keys.length]);
    }
  }, [filteredExplanations.length]);

  useEffect(() => {
    const el = listRef.current;
    if (!el) return;
    el.addEventListener('keydown', handleKeyDown);
    return () => el.removeEventListener('keydown', handleKeyDown);
  }, [handleKeyDown]);

  if (!report) return null;

  const issueCount = (validation?.length || 0)
    + (crossView?.conflicts?.length || 0)
    + (crossView?.gdt_warnings?.length || 0);

  return (
    <div
      ref={listRef}
      tabIndex={0}
      style={{
        display: 'flex', flexDirection: 'column', gap: '0.5rem',
        padding: '0.75rem', outline: 'none',
        borderTop: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.08))',
      }}
    >
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 style={{
          margin: 0, fontSize: '0.6875rem', fontWeight: 800,
          textTransform: 'uppercase', letterSpacing: '0.1em',
          color: 'var(--bp-primary,#adc7ff)',
        }}>
          Feature Comparison
        </h3>
        <div style={{ display: 'flex', gap: '0.25rem' }}>
          <button
            onClick={() => setShowAudit(a => !a)}
            style={{
              padding: '0.2rem 0.45rem', fontSize: '0.45rem', fontWeight: 700,
              textTransform: 'uppercase', cursor: 'pointer', borderRadius: '3px',
              background: showAudit ? 'rgba(173,199,255,0.1)' : 'transparent',
              border: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.1))',
              color: showAudit ? 'var(--bp-primary,#adc7ff)' : '#888',
            }}
          >
            {showAudit ? 'Audit On' : 'Audit'}
          </button>
          <span style={{ fontSize: '0.4rem', color: '#555', alignSelf: 'center', fontFamily: mono }}>
            {'\u2191\u2193'} nav {'\u00B7'} A audit {'\u00B7'} F filter {'\u00B7'} S sort
          </span>
        </div>
      </div>

      {/* Verdict */}
      <VerdictBanner confidence={confidence} showBreakdown={showAudit} />

      {/* Validation strip — ALWAYS visible when issues exist */}
      {issueCount > 0 && (
        <ValidationStrip
          validation={validation}
          crossView={crossView}
          onFeatureSelect={onFeatureSelect}
        />
      )}

      {/* Summary cards */}
      <SummaryCards report={report} />

      {/* Section summary + filter */}
      <SectionSummary
        sections={sections}
        fallbackUsed={fallbackUsed}
        fallbackCount={fallbackCount}
        activeSection={activeSection}
        onSectionSelect={setActiveSection}
      />

      {/* Calibration drift badge */}
      {showAudit && tuningData && (
        <CalibrationBadge tuningData={tuningData} />
      )}

      {/* Bulk actions */}
      {showAudit && (
        <BulkActions
          explanations={report?.explanations}
          stability={stability}
          onFeedback={onFeedback}
        />
      )}

      {/* Filter + Sort bar */}
      <div style={{ display: 'flex', gap: '0.2rem', flexWrap: 'wrap', alignItems: 'center' }}>
        {FILTER_OPTIONS.map(f => (
          <button
            key={f.key}
            onClick={() => setFilter(f.key)}
            style={{
              padding: '0.18rem 0.4rem', fontSize: '0.44rem', fontWeight: 700,
              textTransform: 'uppercase', letterSpacing: '0.04em',
              cursor: 'pointer', borderRadius: '3px',
              background: filter === f.key ? 'rgba(173,199,255,0.12)' : 'transparent',
              border: `1px solid ${filter === f.key ? 'rgba(173,199,255,0.3)' : 'rgba(255,255,255,0.06)'}`,
              color: filter === f.key ? 'var(--bp-primary,#adc7ff)' : '#888',
              transition: 'all 0.15s',
            }}
          >
            {f.label}
            {f.key === 'issues' && (
              <span style={{ marginLeft: '0.2rem', opacity: 0.7 }}>
                ({(report?.changed?.length || 0) + (report?.master_only?.length || 0) + (report?.user_only?.length || 0)})
              </span>
            )}
          </button>
        ))}

        {/* Sort control */}
        <span style={{ marginLeft: '0.3rem', fontSize: '0.4rem', color: '#555' }}>|</span>
        {SORT_OPTIONS.map(s => (
          <button
            key={s.key}
            onClick={() => setSortBy(s.key)}
            style={{
              padding: '0.18rem 0.35rem', fontSize: '0.42rem', fontWeight: 700,
              textTransform: 'uppercase', cursor: 'pointer', borderRadius: '3px',
              background: sortBy === s.key ? 'rgba(139,92,246,0.12)' : 'transparent',
              border: `1px solid ${sortBy === s.key ? 'rgba(139,92,246,0.3)' : 'rgba(255,255,255,0.04)'}`,
              color: sortBy === s.key ? '#8b5cf6' : '#666',
              transition: 'all 0.15s',
            }}
          >
            {s.label}
          </button>
        ))}
      </div>

      {/* Feature list */}
      <div style={{
        borderRadius: '6px', overflow: 'hidden',
        border: '1px solid rgba(255,255,255,0.06)',
        maxHeight: '400px', overflowY: 'auto',
      }}>
        {filteredExplanations.length === 0 ? (
          <div style={{ padding: '0.75rem', textAlign: 'center', fontSize: '0.55rem', color: '#555' }}>
            No features match current filter.
          </div>
        ) : (
          filteredExplanations.map((exp, i) => (
            <div key={i} style={{ borderTop: i === 0 ? 'none' : '1px solid rgba(255,255,255,0.04)' }}>
              <FeatureRow
                explanation={exp}
                stabilityInfo={exp._stab}
                risk={exp._risk}
                rejectedPairs={showAudit ? rejectedPairs : null}
                isSelected={i === selectedIdx}
                onClick={onFeatureSelect}
                onFeedback={onFeedback}
              />
            </div>
          ))
        )}
      </div>

      {/* Footer */}
      {showAudit && (
        <div style={{
          display: 'flex', justifyContent: 'space-between',
          fontSize: '0.43rem', color: '#555', fontFamily: mono,
        }}>
          <span>total_score: {report.total_score ?? '-'}</span>
          <span>showing: {filteredExplanations.length}/{report.explanations?.length || 0}</span>
          <span>rejected_pairs: {rejectedPairs.length}</span>
        </div>
      )}
    </div>
  );
}
