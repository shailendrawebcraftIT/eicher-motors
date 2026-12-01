/**
 * BatchDashboard
 * Displays cross-part analytics from POST /api/compare/batch
 *
 * Props:
 *   data – full batch response:
 *     { summary, parts, analytics: { critical_parts, feature_distribution, top_issues } }
 */

import { useState } from 'react';

// ─── HELPERS ──────────────────────────────────────────────────────────────────

const SEV_COLOR = { critical: '#ef4444', major: '#f97316', minor: '#eab308' };

const FEATURE_LABELS = {
  hole:      'Holes',
  tolerance: 'Tolerances',
  dimension: 'Dimensions',
  thread:    'Threads',
  pattern:   'Patterns',
};

const FEATURE_COLOR = {
  hole:      '#60a5fa',
  tolerance: '#f97316',
  dimension: '#a78bfa',
  thread:    '#34d399',
  pattern:   '#f472b6',
};

function pct(value, max) {
  if (!max) return 0;
  return Math.round((value / max) * 100);
}

// ─── SUB-COMPONENTS ───────────────────────────────────────────────────────────

/** Four top-level stat cards */
function SummaryBar({ summary }) {
  const cards = [
    { label: 'Parts',    value: summary.total_parts,   color: 'var(--bp-primary,#adc7ff)' },
    { label: 'Changes',  value: summary.total_changes, color: 'var(--bp-primary,#adc7ff)' },
    { label: 'Critical', value: summary.critical,      color: SEV_COLOR.critical },
    { label: 'Major',    value: summary.major,         color: SEV_COLOR.major },
    { label: 'Minor',    value: summary.minor,         color: SEV_COLOR.minor },
  ];

  return (
    <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
      {cards.map(({ label, value, color }) => (
        <div key={label} style={{
          flex: '1 1 80px', textAlign: 'center',
          padding: '0.65rem 0.4rem',
          background: 'var(--bp-surface-lowest,rgba(0,0,0,0.2))',
          borderRadius: '6px', border: `1px solid ${color}33`,
        }}>
          <div style={{ fontSize: '1.4rem', fontWeight: 800, fontFamily: 'Manrope,sans-serif', color }}>
            {value}
          </div>
          <div style={{ fontSize: '0.5rem', textTransform: 'uppercase', letterSpacing: '0.1em', color: 'var(--bp-text-outline,#888)', marginTop: '2px' }}>
            {label}
          </div>
        </div>
      ))}
    </div>
  );
}

/** Red-highlighted list of part IDs with critical issues */
function CriticalPartsPanel({ parts }) {
  if (!parts || parts.length === 0) {
    return (
      <DashCard title="Critical Parts" accent={SEV_COLOR.critical}>
        <div style={{ padding: '0.75rem 0', textAlign: 'center' }}>
          <span style={{ fontSize: '1rem' }}>✔</span>
          <p style={{ margin: '0.25rem 0 0', fontSize: '0.625rem', fontWeight: 700, color: '#10b981', textTransform: 'uppercase' }}>
            No critical parts
          </p>
        </div>
      </DashCard>
    );
  }

  return (
    <DashCard title={`Critical Parts (${parts.length})`} accent={SEV_COLOR.critical}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
        {parts.map((id) => (
          <div key={id} style={{
            display: 'flex', alignItems: 'center', gap: '0.5rem',
            padding: '0.45rem 0.6rem', borderRadius: '5px',
            background: 'rgba(239,68,68,0.07)', border: '1px solid rgba(239,68,68,0.25)',
            borderLeft: '3px solid #ef4444',
          }}>
            <span style={{ fontSize: '0.55rem', color: '#ef4444' }}>●</span>
            <span style={{ fontSize: '0.7rem', fontWeight: 700, fontFamily: "'JetBrains Mono',monospace", color: '#fca5a5' }}>
              {id}
            </span>
            <span style={{
              marginLeft: 'auto', fontSize: '0.48rem', fontWeight: 700, textTransform: 'uppercase',
              padding: '1px 5px', borderRadius: '2px', background: 'rgba(239,68,68,0.18)', color: '#ef4444',
            }}>
              Critical
            </span>
          </div>
        ))}
      </div>
    </DashCard>
  );
}

/** Horizontal bar chart for feature type distribution */
function FeatureDistribution({ distribution }) {
  const maxVal = Math.max(...Object.values(distribution), 1);
  const entries = Object.entries(distribution)
    .filter(([, v]) => v > 0)
    .sort(([, a], [, b]) => b - a);

  if (entries.length === 0) {
    return (
      <DashCard title="Feature Distribution">
        <p style={{ fontSize: '0.625rem', color: 'var(--bp-text-outline,#888)', textAlign: 'center', padding: '0.75rem 0' }}>
          No changes recorded
        </p>
      </DashCard>
    );
  }

  return (
    <DashCard title="Feature Distribution">
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
        {entries.map(([feat, count]) => {
          const color = FEATURE_COLOR[feat] || '#94a3b8';
          const width = pct(count, maxVal);
          return (
            <div key={feat}>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '0.2rem' }}>
                <span style={{ fontSize: '0.6rem', fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--bp-text-on-surface-variant,#ccc)' }}>
                  {FEATURE_LABELS[feat] || feat}
                </span>
                <span style={{ fontSize: '0.6rem', fontWeight: 800, color }}>
                  {count}
                </span>
              </div>
              {/* Bar track */}
              <div style={{ height: '6px', borderRadius: '3px', background: 'rgba(255,255,255,0.06)', overflow: 'hidden' }}>
                <div style={{
                  height: '100%', width: `${width}%`, borderRadius: '3px',
                  background: color,
                  transition: 'width 0.4s ease',
                  boxShadow: `0 0 6px ${color}66`,
                }} />
              </div>
            </div>
          );
        })}
      </div>
    </DashCard>
  );
}

/** Top repeated issues across all parts */
function TopIssues({ issues }) {
  if (!issues || issues.length === 0) return null;
  const maxCount = issues[0][1];

  return (
    <DashCard title="Top Issues">
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
        {issues.map(([desc, count], i) => (
          <div key={i} style={{
            padding: '0.45rem 0.6rem', borderRadius: '5px',
            background: 'rgba(255,255,255,0.025)',
            border: '1px solid rgba(255,255,255,0.06)',
            borderLeft: `3px solid ${i === 0 ? '#f97316' : 'rgba(255,255,255,0.12)'}`,
          }}>
            <div style={{ display: 'flex', alignItems: 'flex-start', gap: '0.5rem' }}>
              <span style={{
                flexShrink: 0, fontSize: '0.55rem', fontWeight: 800,
                padding: '2px 6px', borderRadius: '10px',
                background: count >= maxCount ? 'rgba(249,115,22,0.15)' : 'rgba(255,255,255,0.06)',
                color: count >= maxCount ? '#f97316' : 'var(--bp-text-outline,#888)',
                border: `1px solid ${count >= maxCount ? 'rgba(249,115,22,0.3)' : 'rgba(255,255,255,0.08)'}`,
              }}>
                {count}×
              </span>
              <span style={{
                fontSize: '0.655rem', lineHeight: 1.5,
                color: 'var(--bp-text-on-surface-variant,#bbb)',
                fontFamily: "'JetBrains Mono',monospace",
              }}>
                {desc}
              </span>
            </div>
          </div>
        ))}
      </div>
    </DashCard>
  );
}

/** Per-part result rows */
function PartsTable({ parts }) {
  const [expanded, setExpanded] = useState(null);

  return (
    <DashCard title={`All Parts (${parts.length})`}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
        {parts.map((p) => {
          const isOpen   = expanded === p.id;
          const worst    = p.summary.critical > 0 ? 'critical' : p.summary.major > 0 ? 'major' : p.summary.minor > 0 ? 'minor' : null;
          const dotColor = worst ? SEV_COLOR[worst] : '#10b981';

          return (
            <div key={p.id} style={{ borderRadius: '5px', overflow: 'hidden', border: '1px solid rgba(255,255,255,0.07)' }}>
              {/* Row header */}
              <button
                onClick={() => setExpanded(isOpen ? null : p.id)}
                style={{
                  width: '100%', display: 'flex', alignItems: 'center', gap: '0.5rem',
                  padding: '0.45rem 0.6rem',
                  background: isOpen ? 'rgba(255,255,255,0.04)' : 'transparent',
                  border: 'none', cursor: 'pointer', userSelect: 'none',
                }}
              >
                <span style={{ width: '7px', height: '7px', borderRadius: '50%', background: dotColor, flexShrink: 0 }} />
                <span style={{ fontSize: '0.7rem', fontWeight: 700, fontFamily: "'JetBrains Mono',monospace", color: 'var(--bp-text-on-surface,#eee)', flex: 1, textAlign: 'left' }}>
                  {p.id}
                </span>
                {/* Mini severity pills */}
                {['critical','major','minor'].map(sev => p.summary[sev] > 0 && (
                  <span key={sev} style={{
                    fontSize: '0.48rem', fontWeight: 800, padding: '1px 5px', borderRadius: '2px',
                    background: `${SEV_COLOR[sev]}20`, color: SEV_COLOR[sev],
                  }}>
                    {p.summary[sev]} {sev}
                  </span>
                ))}
                {p.summary.total_changes === 0 && (
                  <span style={{ fontSize: '0.5rem', color: '#10b981', fontWeight: 700 }}>✔ clean</span>
                )}
                <span style={{ fontSize: '0.5rem', color: 'var(--bp-text-outline,#888)', transform: isOpen ? 'rotate(0deg)' : 'rotate(-90deg)', transition: 'transform 0.18s', display: 'inline-block' }}>▼</span>
              </button>

              {/* Expanded change list */}
              {isOpen && p.changes.length > 0 && (
                <div style={{ borderTop: '1px solid rgba(255,255,255,0.06)', background: 'rgba(0,0,0,0.15)' }}>
                  {p.changes.map((c, i) => (
                    <div key={i} style={{
                      padding: '0.35rem 0.75rem',
                      borderLeft: `2px solid ${SEV_COLOR[c.severity] || '#888'}`,
                      borderTop: i > 0 ? '1px solid rgba(255,255,255,0.04)' : 'none',
                    }}>
                      <span style={{ fontSize: '0.615rem', fontFamily: "'JetBrains Mono',monospace", color: 'var(--bp-text-on-surface-variant,#bbb)', lineHeight: 1.5 }}>
                        {c.description}
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {isOpen && p.changes.length === 0 && (
                <div style={{ padding: '0.5rem 0.75rem', borderTop: '1px solid rgba(255,255,255,0.06)', background: 'rgba(0,0,0,0.15)', fontSize: '0.6rem', color: '#10b981' }}>
                  No changes detected
                </div>
              )}
            </div>
          );
        })}
      </div>
    </DashCard>
  );
}

/** Shared card wrapper */
function DashCard({ title, accent, children }) {
  return (
    <div style={{
      borderRadius: '7px',
      background: 'var(--bp-surface-low,rgba(255,255,255,0.025))',
      border: `1px solid ${accent ? accent + '30' : 'rgba(255,255,255,0.07)'}`,
      overflow: 'hidden',
    }}>
      <div style={{
        padding: '0.5rem 0.75rem',
        borderBottom: '1px solid rgba(255,255,255,0.06)',
        background: 'rgba(255,255,255,0.02)',
        display: 'flex', alignItems: 'center', gap: '0.4rem',
      }}>
        {accent && <span style={{ width: '6px', height: '6px', borderRadius: '50%', background: accent, flexShrink: 0 }} />}
        <h3 style={{
          margin: 0, fontSize: '0.6rem', fontWeight: 800,
          textTransform: 'uppercase', letterSpacing: '0.12em',
          color: accent || 'var(--bp-primary,#adc7ff)',
        }}>
          {title}
        </h3>
      </div>
      <div style={{ padding: '0.65rem 0.75rem' }}>
        {children}
      </div>
    </div>
  );
}

// ─── MAIN COMPONENT ───────────────────────────────────────────────────────────

export default function BatchDashboard({ data, onClose }) {
  if (!data) return null;

  const { summary, parts, analytics } = data;

  return (
    <div style={{
      display: 'flex', flexDirection: 'column', gap: '0.75rem',
      padding: '1rem',
      background: 'var(--bp-bg,#0f0f11)',
      minHeight: '100%',
      overflowY: 'auto',
    }}>

      {/* ── Header ── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: '0.8125rem', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.1em', color: 'var(--bp-text-on-surface,#eee)' }}>
            Batch Analysis
          </h2>
          <p style={{ margin: '2px 0 0', fontSize: '0.5625rem', textTransform: 'uppercase', letterSpacing: '0.08em', color: 'var(--bp-text-outline,#888)' }}>
            {summary.total_parts} part{summary.total_parts !== 1 ? 's' : ''} compared
          </p>
        </div>
        {onClose && (
          <button
            onClick={onClose}
            style={{
              padding: '0.3rem 0.6rem', fontSize: '0.5625rem', fontWeight: 700,
              textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
              background: 'transparent',
              border: '1px solid var(--bp-text-outline-variant,rgba(255,255,255,0.1))',
              color: 'var(--bp-text-outline,#888)',
            }}
          >
            ✕ Close
          </button>
        )}
      </div>

      {/* ── Summary bar ── */}
      <SummaryBar summary={summary} />

      {/* ── Analytics row ── */}
      <CriticalPartsPanel parts={analytics.critical_parts} />
      <FeatureDistribution distribution={analytics.feature_distribution} />
      <TopIssues issues={analytics.top_issues} />

      {/* ── All parts ── */}
      <PartsTable parts={parts} />
    </div>
  );
}
