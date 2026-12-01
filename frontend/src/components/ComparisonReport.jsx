/**
 * ComparisonReport
 * Engineer-friendly, severity-grouped feature comparison panel.
 *
 * Props:
 *   report  – { summary, report: { critical[], major[], minor[] }, text_report? }
 */

import { useState, useMemo } from 'react';

// ─── CONFIG ───────────────────────────────────────────────────────────────────

const SEVERITY_CONFIG = {
  critical: {
    label:       'Critical',
    color:       '#ef4444',
    bgColor:     'rgba(239, 68, 68, 0.08)',
    borderColor: 'rgba(239, 68, 68, 0.30)',
    stripColor:  '#ef4444',
  },
  major: {
    label:       'Major',
    color:       '#f97316',
    bgColor:     'rgba(249, 115, 22, 0.07)',
    borderColor: 'rgba(249, 115, 22, 0.25)',
    stripColor:  '#f97316',
  },
  minor: {
    label:       'Minor',
    color:       '#eab308',
    bgColor:     'rgba(234, 179, 8, 0.06)',
    borderColor: 'rgba(234, 179, 8, 0.22)',
    stripColor:  '#eab308',
  },
};

// Sort priority inside each section: missing/removed first, tolerance second, rest last
const SORT_PRIORITY = (item) => {
  const t = item.change_type;
  const f = item.feature;
  if (t === 'removed' || t === 'added') return 0;
  if (f === 'tolerance')                return 1;
  return 2;
};

// ─── HELPERS ──────────────────────────────────────────────────────────────────

/**
 * Render description with:
 *  – "from X to Y"  →  blue X  ·  →  ·  red Y
 *  – keyword terms  →  accent highlight
 */
function renderDescription(text) {
  if (!text) return null;

  // Pattern: "from <value> to <value>"  (numeric, quoted string, or fit class)
  const fromTo = /\bfrom\s+('[^']*'|[\w./+-]+)\s+to\s+('[^']*'|[\w./+-]+)/gi;

  // Split text on "from X to Y" matches; keep tokens in order
  const parts  = [];
  let lastIdx  = 0;
  let match;

  while ((match = fromTo.exec(text)) !== null) {
    // text before the match
    if (match.index > lastIdx) {
      parts.push({ type: 'text', value: text.slice(lastIdx, match.index) });
    }
    parts.push({ type: 'fromTo', old: match[1], next: match[2] });
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < text.length) {
    parts.push({ type: 'text', value: text.slice(lastIdx) });
  }

  // Keyword pattern for plain text segments
  const KW = /\b(missing|removed|added|changed|tolerance|modified|hole|thread|diameter|bearing|pcd|count|pattern)\b/gi;

  const renderText = (str, keyBase) =>
    str.split(KW).map((seg, i) =>
      KW.test(seg)
        ? <mark key={`${keyBase}-kw-${i}`} style={{
            background: 'rgba(173,199,255,0.10)',
            color: 'var(--bp-primary,#adc7ff)',
            borderRadius: '2px',
            padding: '0 2px',
          }}>{seg}</mark>
        : seg
    );

  return parts.map((p, pi) => {
    if (p.type === 'text') return renderText(p.value, pi);
    return (
      <span key={`ft-${pi}`}>
        {' from '}
        <span style={{
          color: '#60a5fa', background: 'rgba(96,165,250,0.10)',
          borderRadius: '3px', padding: '0 4px',
          fontWeight: 700,
        }}>
          {p.old}
        </span>
        <span style={{ color: 'var(--bp-text-outline,#888)', margin: '0 3px' }}>→</span>
        <span style={{
          color: '#f87171', background: 'rgba(248,113,113,0.10)',
          borderRadius: '3px', padding: '0 4px',
          fontWeight: 700,
        }}>
          {p.next}
        </span>
      </span>
    );
  });
}

// ─── SUB-COMPONENTS ───────────────────────────────────────────────────────────

function SummaryCard({ value, label, color }) {
  return (
    <div style={{
      flex: 1, textAlign: 'center',
      padding: '0.65rem 0.25rem',
      background: 'var(--bp-surface-lowest,rgba(0,0,0,0.2))',
      borderRadius: '6px',
      border: `1px solid ${color}33`,
    }}>
      <div style={{ fontSize: '1.4rem', fontWeight: 800, fontFamily: 'Manrope,sans-serif', color }}>
        {value}
      </div>
      <div style={{ fontSize: '0.5rem', textTransform: 'uppercase', letterSpacing: '0.1em', color: 'var(--bp-text-outline,#888)', marginTop: '2px' }}>
        {label}
      </div>
    </div>
  );
}

function ImpactSummary({ summary }) {
  if (!summary.total_changes) return null;

  const { critical, major } = summary;
  const color  = critical > 0 ? '#ef4444' : major > 0 ? '#f97316' : '#eab308';
  const icon   = critical > 0 ? '⚠' : '▲';

  let msg = '';
  let decision = '';
  if (critical > 0 && major > 0) {
    msg = `${critical} critical + ${major} major issue${major > 1 ? 's' : ''} may affect manufacturability`;
    decision = 'Review required before approval';
  } else if (critical > 0) {
    msg = `${critical} critical issue${critical > 1 ? 's' : ''} may affect manufacturability`;
    decision = 'Review required before approval';
  } else if (major > 0) {
    msg = `${major} major change${major > 1 ? 's' : ''} require engineer review`;
    decision = 'Engineering review recommended';
  } else {
    msg = `${summary.total_changes} minor variation${summary.total_changes > 1 ? 's' : ''} detected`;
    decision = 'Minor changes - acceptance at discretion';
  }

  return (
    <div style={{
      padding: '0.5rem 0.7rem', borderRadius: '5px',
      background: `${color}10`, border: `1px solid ${color}30`,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', marginBottom: '0.25rem' }}>
        <span style={{ fontSize: '0.7rem', color, flexShrink: 0 }}>{icon}</span>
        <span style={{ fontSize: '0.625rem', fontWeight: 600, color, lineHeight: 1.4 }}>{msg}</span>
      </div>
      <div style={{
        fontSize: '0.5625rem',
        fontWeight: 700,
        color: `${color}cc`,
        textTransform: 'uppercase',
        letterSpacing: '0.04em',
        paddingLeft: '1.2rem'
      }}>
        → {decision}
      </div>
    </div>
  );
}

function ChangeSection({ severity, items, defaultOpen = false }) {
  const [open, setOpen] = useState(defaultOpen);
  if (!items || items.length === 0) return null;

  const cfg    = SEVERITY_CONFIG[severity];
  const sorted = [...items].sort((a, b) => SORT_PRIORITY(a) - SORT_PRIORITY(b));

  return (
    <div style={{
      borderRadius: '6px',
      border: `1px solid ${cfg.borderColor}`,
      overflow: 'hidden',
      // thick left strip for instant severity scanning
      borderLeft: `3px solid ${cfg.stripColor}`,
    }}>
      {/* ── Header ── */}
      <button
        onClick={() => setOpen(o => !o)}
        style={{
          width: '100%', display: 'flex', justifyContent: 'space-between', alignItems: 'center',
          padding: '0.5rem 0.75rem',
          background: cfg.bgColor, border: 'none', cursor: 'pointer', userSelect: 'none',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: cfg.stripColor, flexShrink: 0 }} />
          <span style={{ fontSize: '0.6rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.12em', color: cfg.color }}>
            {cfg.label} Changes
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
          {/* Count badge */}
          <span style={{
            fontSize: '0.5625rem', fontWeight: 800, minWidth: '18px', textAlign: 'center',
            padding: '1px 6px', borderRadius: '10px',
            background: `${cfg.color}25`, color: cfg.color,
            border: `1px solid ${cfg.color}40`,
          }}>
            {sorted.length}
          </span>
          <span style={{
            fontSize: '0.5rem', color: 'var(--bp-text-outline,#888)',
            transform: open ? 'rotate(0deg)' : 'rotate(-90deg)',
            transition: 'transform 0.18s', display: 'inline-block',
          }}>
            ▼
          </span>
        </div>
      </button>

      {/* ── Items ── */}
      {open && (
        <div style={{ background: 'var(--bp-surface-lowest,#0a0a0c)' }}>
          {sorted.map((item, i) => (
            <div
              key={i}
              style={{
                padding: '0.55rem 0.75rem',
                background: i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.012)',
                borderTop: i === 0 ? 'none' : '1px solid rgba(255,255,255,0.04)',
              }}
            >
              {/* Badges row */}
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.3rem', marginBottom: '0.3rem' }}>
                <span style={{
                  fontSize: '0.48rem', fontWeight: 700, textTransform: 'uppercase',
                  letterSpacing: '0.06em', padding: '1px 5px', borderRadius: '2px',
                  background: 'rgba(255,255,255,0.05)', color: 'var(--bp-text-outline,#888)',
                }}>
                  {item.feature}
                </span>
                <span style={{
                  fontSize: '0.48rem', fontWeight: 600, padding: '1px 4px', borderRadius: '2px',
                  background: item.change_type === 'removed' ? 'rgba(239,68,68,0.12)'
                    : item.change_type === 'added' ? 'rgba(34,197,94,0.10)'
                    : 'rgba(255,255,255,0.04)',
                  color: item.change_type === 'removed' ? '#ef4444'
                    : item.change_type === 'added' ? '#4ade80'
                    : 'var(--bp-text-outline,#888)',
                }}>
                  {item.change_type}
                </span>
              </div>

              {/* Description */}
              <p style={{
                margin: 0, fontSize: '0.685rem', lineHeight: 1.6,
                color: 'var(--bp-text-on-surface-variant,#bbb)',
                fontFamily: "'JetBrains Mono',monospace",
              }}>
                {renderDescription(item.description)}
              </p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── MAIN COMPONENT ───────────────────────────────────────────────────────────

export default function ComparisonReport({ report, v1Data, v2Data, partId, visualDiffCount = 0, totalVisualDiffsBeforeFilter = 0, comparisonId, onReviewSubmit }) {
  const [showText, setShowText] = useState(false);
  const [copied,   setCopied]   = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [showReviewForm, setShowReviewForm] = useState(false);
  const [reviewStatus, setReviewStatus] = useState(null);
  const [comments, setComments] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [showApprovalSim, setShowApprovalSim] = useState(false);

  // Approval simulation decision engine (must be before early return — React hooks rule)
  const summary = report?.summary;
  const approvalDecision = useMemo(() => {
    if (!summary) return null;
    const critical = summary.critical || 0;
    const major = summary.major || 0;
    const minor = summary.minor || 0;
    if (critical > 0) {
      return {
        status: 'BLOCKED',
        color: '#ef4444',
        bgColor: 'rgba(239, 68, 68, 0.08)',
        borderColor: 'rgba(239, 68, 68, 0.3)',
        icon: '\u26D4',
        reason: `${critical} Critical${major > 0 ? ` + ${major} Major` : ''} issue${critical + major > 1 ? 's' : ''} detected`,
        action: 'Manufacturing review required before approval',
      };
    }
    if (major > 0) {
      return {
        status: 'REVIEW REQUIRED',
        color: '#f97316',
        bgColor: 'rgba(249, 115, 22, 0.08)',
        borderColor: 'rgba(249, 115, 22, 0.3)',
        icon: '\u26A0',
        reason: `${major} Major change${major > 1 ? 's' : ''} require engineer sign-off`,
        action: 'Engineering review recommended before proceeding',
      };
    }
    if (minor > 0) {
      return {
        status: 'CONDITIONAL APPROVAL',
        color: '#eab308',
        bgColor: 'rgba(234, 179, 8, 0.06)',
        borderColor: 'rgba(234, 179, 8, 0.25)',
        icon: '\u2714',
        reason: `${minor} minor variation${minor > 1 ? 's' : ''} within acceptable range`,
        action: 'Approval at reviewer discretion',
      };
    }
    return {
      status: 'APPROVED',
      color: '#10b981',
      bgColor: 'rgba(16, 185, 129, 0.08)',
      borderColor: 'rgba(16, 185, 129, 0.3)',
      icon: '\u2705',
      reason: 'No engineering-impact changes detected',
      action: 'Drawing may proceed to production',
    };
  }, [summary]);

  if (!report) return null;

  const { report: grouped, text_report } = report;
  const hasAnyChanges = summary.total_changes > 0;
  const hasVisualDiffs = visualDiffCount > 0;

  const copyToClipboard = () => {
    if (!text_report) return;
    navigator.clipboard.writeText(text_report).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  const downloadPDF = async () => {
    if (!v1Data || !v2Data) return;
    setDownloading(true);
    try {
      const res = await fetch('/api/compare/pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          v1: v1Data,
          v2: v2Data,
          part_id: partId || 'report',
        }),
      });

      if (!res.ok) throw new Error('PDF generation failed');

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `comparison_${partId || 'report'}.pdf`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.URL.revokeObjectURL(url);
    } catch (err) {
      console.error('PDF download failed:', err);
      alert('Failed to generate PDF report');
    } finally {
      setDownloading(false);
    }
  };

  const submitReview = async (status) => {
    if (!comparisonId) {
      alert('No comparison ID available');
      return;
    }

    const reviewer = prompt('Enter your name:');
    if (!reviewer) return;

    setSubmitting(true);
    try {
      const formData = new FormData();
      formData.append('comparison_id', comparisonId);
      formData.append('status', status);
      formData.append('reviewer', reviewer);
      formData.append('comments', comments);

      const res = await fetch('/api/maps/review', {
        method: 'POST',
        body: formData,
      });

      if (!res.ok) throw new Error('Review submission failed');

      setReviewStatus(status);
      setShowReviewForm(false);
      setComments('');

      if (onReviewSubmit) onReviewSubmit(status, reviewer);

      alert(`Comparison ${status} by ${reviewer}`);
    } catch (err) {
      console.error('Review failed:', err);
      alert('Failed to submit review');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div style={{
      display: 'flex', flexDirection: 'column', gap: '0.7rem',
      padding: '0.75rem',
      borderTop: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.08))',
    }}>

      {/* ── Header row ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h3 style={{
          margin: 0, fontSize: '0.6875rem', fontWeight: 800,
          textTransform: 'uppercase', letterSpacing: '0.1em',
          color: 'var(--bp-primary,#adc7ff)',
        }}>
          Feature Comparison
        </h3>
        <div style={{ display: 'flex', gap: '0.35rem', alignItems: 'center' }}>
          {v1Data && v2Data && (
            <button
              onClick={downloadPDF}
              disabled={downloading}
              title="Download PDF Report"
              style={{
                padding: '0.2rem 0.5rem', fontSize: '0.5625rem', fontWeight: 700,
                textTransform: 'uppercase', letterSpacing: '0.05em',
                cursor: downloading ? 'wait' : 'pointer', borderRadius: '3px',
                background: downloading ? 'rgba(173,199,255,0.15)' : 'rgba(239,68,68,0.08)',
                border: '1px solid rgba(239,68,68,0.3)',
                color: downloading ? '#adc7ff' : '#ef4444',
                opacity: downloading ? 0.6 : 1,
                transition: 'all 0.2s',
              }}
            >
              {downloading ? '⏳ Generating...' : '📄 PDF'}
            </button>
          )}
          {text_report && (
            <button
              onClick={() => setShowText(s => !s)}
              style={{
                padding: '0.2rem 0.5rem', fontSize: '0.5625rem', fontWeight: 700,
                textTransform: 'uppercase', letterSpacing: '0.05em',
                cursor: 'pointer', borderRadius: '3px',
                background: showText ? 'rgba(173,199,255,0.1)' : 'transparent',
                border: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.1))',
                color: 'var(--bp-text-outline,#888)',
              }}
            >
              {showText ? 'Hide' : 'Full Report'}
            </button>
          )}
        </div>
      </div>

      {/* ── Summary cards (only if changes exist) ── */}
      {hasAnyChanges && (
        <>
          <div style={{ display: 'flex', gap: '0.4rem' }}>
            <SummaryCard value={summary.total_changes} label="Total"    color="var(--bp-primary,#adc7ff)" />
            <SummaryCard value={summary.critical}      label="Critical" color="#ef4444" />
            <SummaryCard value={summary.major}         label="Major"    color="#f97316" />
            <SummaryCard value={summary.minor}         label="Minor"    color="#eab308" />
          </div>

          {/* ── Impact summary line ── */}
          <ImpactSummary summary={summary} />
        </>
      )}

      {/* ── Approval Simulation ── */}
      {approvalDecision && (
      <div>
        <button
          onClick={() => setShowApprovalSim(s => !s)}
          style={{
            width: '100%',
            padding: '0.55rem 0.75rem',
            fontSize: '0.625rem',
            fontWeight: 800,
            textTransform: 'uppercase',
            letterSpacing: '0.08em',
            cursor: 'pointer',
            borderRadius: '5px',
            background: showApprovalSim
              ? `${approvalDecision?.bgColor}`
              : 'linear-gradient(135deg, rgba(173,199,255,0.08), rgba(173,199,255,0.03))',
            border: showApprovalSim
              ? `1px solid ${approvalDecision?.borderColor}`
              : '1px solid rgba(173,199,255,0.2)',
            color: showApprovalSim ? approvalDecision?.color : 'var(--bp-primary,#adc7ff)',
            transition: 'all 0.2s',
          }}
        >
          {showApprovalSim ? 'Hide Decision' : 'Simulate Approval Decision'}
        </button>

        {showApprovalSim && approvalDecision && (
          <div style={{
            marginTop: '0.4rem',
            padding: '0.75rem',
            borderRadius: '6px',
            background: approvalDecision.bgColor,
            border: `1px solid ${approvalDecision.borderColor}`,
            textAlign: 'center',
          }}>
            <div style={{ fontSize: '1.5rem', marginBottom: '0.35rem' }}>
              {approvalDecision.icon}
            </div>
            <div style={{
              fontSize: '0.875rem',
              fontWeight: 800,
              fontFamily: "'Manrope', sans-serif",
              color: approvalDecision.color,
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              marginBottom: '0.35rem',
            }}>
              {approvalDecision.status}
            </div>
            <div style={{
              fontSize: '0.625rem',
              color: approvalDecision.color,
              opacity: 0.85,
              lineHeight: 1.5,
              marginBottom: '0.25rem',
            }}>
              {approvalDecision.reason}
            </div>
            <div style={{
              fontSize: '0.5625rem',
              fontWeight: 700,
              color: `${approvalDecision.color}aa`,
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
            }}>
              {approvalDecision.action}
            </div>
            <div style={{
              marginTop: '0.5rem',
              paddingTop: '0.4rem',
              borderTop: `1px solid ${approvalDecision.color}20`,
              fontSize: '0.5rem',
              color: 'var(--bp-text-outline,#888)',
              fontStyle: 'italic',
              letterSpacing: '0.02em',
            }}>
              Decision based on engineering-impact changes only. Visual noise excluded.
            </div>
          </div>
        )}
      </div>
      )}

      {/* ── No engineering changes ── */}
      {!hasAnyChanges && (
        <div style={{
          padding: '1.25rem', borderRadius: '6px',
          background: 'rgba(16,185,129,0.06)',
          border: '1px solid rgba(16,185,129,0.25)',
        }}>
          <div style={{ fontSize: '1.5rem', marginBottom: '0.6rem', textAlign: 'center' }}>
            ✅
          </div>
          <p style={{
            margin: '0 0 0.5rem', fontSize: '0.875rem', fontWeight: 700,
            color: '#10b981', textAlign: 'center', textTransform: 'uppercase',
            letterSpacing: '0.05em',
          }}>
            Drawings are Identical
          </p>
          <p style={{
            margin: 0, fontSize: '0.6875rem', lineHeight: 1.6,
            color: 'rgba(16,185,129,0.8)', textAlign: 'center',
          }}>
            No engineering feature differences detected.
          </p>
          {(hasVisualDiffs || totalVisualDiffsBeforeFilter > 0) && (
            <p style={{
              margin: '0.5rem 0 0', fontSize: '0.6875rem', lineHeight: 1.5,
              color: 'rgba(16,185,129,0.6)', textAlign: 'center',
              fontStyle: 'italic',
            }}>
              {totalVisualDiffsBeforeFilter > 0
                ? `${totalVisualDiffsBeforeFilter} visual difference${totalVisualDiffsBeforeFilter !== 1 ? 's' : ''} filtered out (non-engineering).`
                : 'All visual differences (layout/positioning) have been ignored.'
              }
              <br />
              Only engineering changes are reported.
            </p>
          )}
        </div>
      )}

      {/* ── Severity sections ── */}
      {hasAnyChanges && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
          <ChangeSection severity="critical" items={grouped.critical} defaultOpen={true}  />
          <ChangeSection severity="major"    items={grouped.major}    defaultOpen={false} />
          <ChangeSection severity="minor"    items={grouped.minor}    defaultOpen={false} />
        </div>
      )}

      {/* ── Text report viewer ── */}
      {showText && text_report && (
        <div style={{ borderRadius: '6px', overflow: 'hidden', border: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.08))' }}>
          <div style={{
            display: 'flex', justifyContent: 'space-between', alignItems: 'center',
            padding: '0.4rem 0.6rem',
            background: 'var(--bp-surface-high,rgba(255,255,255,0.04))',
            borderBottom: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.08))',
          }}>
            <span style={{ fontSize: '0.5625rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--bp-text-outline,#888)' }}>
              Text Report
            </span>
            <button
              onClick={copyToClipboard}
              style={{
                padding: '0.2rem 0.5rem', fontSize: '0.5625rem', fontWeight: 700,
                textTransform: 'uppercase', cursor: 'pointer', borderRadius: '3px',
                background: copied ? 'rgba(16,185,129,0.15)' : 'transparent',
                border: `1px solid ${copied ? 'rgba(16,185,129,0.4)' : 'var(--bp-text-outline-variant,rgba(255,255,255,0.1))'}`,
                color: copied ? '#10b981' : 'var(--bp-text-outline,#888)',
                transition: 'all 0.2s',
              }}
            >
              {copied ? 'Copied!' : 'Copy'}
            </button>
          </div>
          <pre style={{
            margin: 0, padding: '0.75rem',
            fontSize: '0.6rem', lineHeight: 1.7,
            fontFamily: "'JetBrains Mono',monospace",
            color: 'var(--bp-text-on-surface-variant,#bbb)',
            background: 'var(--bp-surface-lowest,rgba(0,0,0,0.3))',
            maxHeight: '220px', overflowY: 'auto',
            whiteSpace: 'pre-wrap', wordBreak: 'break-word',
          }}>
            {text_report}
          </pre>
        </div>
      )}

      {/* ── Review / Approval Section ── */}
      {comparisonId && !reviewStatus && (
        <div style={{
          marginTop: '1rem', padding: '1rem', borderRadius: '6px',
          background: 'rgba(173, 199, 255, 0.05)',
          border: '1px solid rgba(173, 199, 255, 0.2)',
        }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.75rem' }}>
            <div>
              <div style={{ fontSize: '0.6875rem', fontWeight: 800, textTransform: 'uppercase', color: 'var(--bp-primary)', marginBottom: '0.25rem' }}>
                Review & Approve
              </div>
              <div style={{ fontSize: '0.625rem', color: 'var(--bp-text-outline)' }}>
                Decision creates audit trail
              </div>
            </div>
          </div>

          {!showReviewForm ? (
            <div style={{ display: 'flex', gap: '0.5rem' }}>
              <button
                onClick={() => setShowReviewForm(true)}
                disabled={submitting}
                style={{
                  flex: 1, padding: '0.5rem', fontSize: '0.6875rem', fontWeight: 700,
                  textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
                  background: 'rgba(16, 185, 129, 0.1)', border: '1px solid rgba(16, 185, 129, 0.4)',
                  color: '#10b981', transition: 'all 0.2s',
                }}
              >
                ✓ Approve
              </button>
              <button
                onClick={() => submitReview('rejected')}
                disabled={submitting}
                style={{
                  flex: 1, padding: '0.5rem', fontSize: '0.6875rem', fontWeight: 700,
                  textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
                  background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.4)',
                  color: '#ef4444', transition: 'all 0.2s',
                }}
              >
                ✖ Reject
              </button>
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.5rem' }}>
              <textarea
                placeholder="Comments (optional)"
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                style={{
                  width: '100%', minHeight: '60px', padding: '0.5rem',
                  fontSize: '0.6875rem', lineHeight: 1.6,
                  background: 'var(--bp-surface-low)', border: '1px solid var(--bp-text-outline-variant)',
                  borderRadius: '4px', color: 'var(--bp-text-on-surface)',
                  fontFamily: 'inherit', resize: 'vertical',
                }}
              />
              <div style={{ display: 'flex', gap: '0.5rem' }}>
                <button
                  onClick={() => submitReview('approved')}
                  disabled={submitting}
                  style={{
                    flex: 1, padding: '0.5rem', fontSize: '0.625rem', fontWeight: 700,
                    cursor: submitting ? 'wait' : 'pointer', borderRadius: '4px',
                    background: submitting ? 'rgba(173,199,255,0.1)' : 'rgba(16, 185, 129, 0.15)',
                    border: '1px solid rgba(16, 185, 129, 0.4)',
                    color: '#10b981',
                  }}
                >
                  {submitting ? 'Submitting...' : 'Confirm Approval'}
                </button>
                <button
                  onClick={() => { setShowReviewForm(false); setComments(''); }}
                  disabled={submitting}
                  style={{
                    padding: '0.5rem 1rem', fontSize: '0.625rem', fontWeight: 600,
                    cursor: 'pointer', borderRadius: '4px',
                    background: 'transparent', border: '1px solid var(--bp-text-outline-variant)',
                    color: 'var(--bp-text-outline)',
                  }}
                >
                  Cancel
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {reviewStatus && (
        <div style={{
          marginTop: '1rem', padding: '0.75rem', borderRadius: '6px',
          background: reviewStatus === 'approved' ? 'rgba(16,185,129,0.08)' : 'rgba(239,68,68,0.08)',
          border: `1px solid ${reviewStatus === 'approved' ? 'rgba(16,185,129,0.3)' : 'rgba(239,68,68,0.3)'}`,
        }}>
          <div style={{
            fontSize: '0.6875rem', fontWeight: 700,
            color: reviewStatus === 'approved' ? '#10b981' : '#ef4444',
          }}>
            {reviewStatus === 'approved' ? '✓ Approved' : '✖ Rejected'}
          </div>
        </div>
      )}
    </div>
  );
}
