/**
 * Side panel listing dimension annotations for a drawing,
 * grouped by engineering dimension type.
 * Safely handles undefined / null / empty dimension arrays.
 */

import { useState } from 'react';

const TYPE_COLORS = {
  linear:   '#3b82f6',
  diameter: '#8b5cf6',
  radius:   '#06b6d4',
  angular:  '#f59e0b',
  thread:   '#10b981',
  chamfer:  '#ef4444',
  limit:    '#ec4899',
  fit:      '#6366f1',
};

const GROUP_ORDER = ['diameter', 'radius', 'linear', 'thread', 'chamfer', 'angular', 'limit', 'fit'];

const GROUP_LABELS = {
  diameter: 'Diameters',
  radius:   'Radius',
  linear:   'Linear',
  thread:   'Threads',
  chamfer:  'Chamfers',
  angular:  'Angular',
  limit:    'Limits',
  fit:      'Fits',
};

function formatValue(dim) {
  if (!dim?.value) return dim?.raw_text ?? '\u2014';
  const v = dim.value;

  let str = '';
  if (v.is_diameter) str += '\u00D8';
  if (v.is_radius) str += 'R';
  str += v.nominal ?? '';

  if (v.tolerance_plus != null && v.tolerance_minus != null) {
    str += ` +${v.tolerance_plus}/${v.tolerance_minus}`;
  } else if (v.fit_class) {
    str += ` ${v.fit_class}`;
  } else if (v.pitch != null) {
    str += `\u00D7${v.pitch}`;
  } else if (v.angle_deg != null) {
    str += `\u00D7${v.angle_deg}\u00B0`;
  }

  return str || dim.raw_text || '\u2014';
}

function groupByType(dimensions) {
  const groups = {};
  for (const dim of dimensions) {
    if (!dim) continue;
    const type = dim.type || 'unknown';
    if (!groups[type]) groups[type] = [];
    groups[type].push(dim);
  }
  return groups;
}

const STATUS_COLORS = {
  PASS: '#10b981',
  WARNING: '#f59e0b',
  FAIL: '#ef4444',
};

export default function DimensionPanel({
  dimensions,
  selectedId,
  onSelect,
  linkMap,
  hoveredDimensionId,
  dimValMap,
}) {
  const hasDimensions = Array.isArray(dimensions) && dimensions.length > 0;
  const [collapsed, setCollapsed] = useState({});

  const toggleGroup = (type) => {
    setCollapsed((prev) => ({ ...prev, [type]: !prev[type] }));
  };

  const grouped = hasDimensions ? groupByType(dimensions) : {};

  return (
    <div className="card" style={{ padding: '1.5rem', maxHeight: '75vh', overflowY: 'auto' }}>
      <h3 style={{
        margin: '0 0 1.25rem 0',
        color: 'var(--text-primary)',
        fontSize: '1.1rem',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
      }}>
        <span>Dimensions</span>
        <span style={{
          background: 'var(--glass-bg)',
          padding: '0.2rem 0.5rem',
          borderRadius: '4px',
          fontSize: '0.75rem',
        }}>
          {hasDimensions ? dimensions.length : 0}
        </span>
      </h3>

      {!hasDimensions ? (
        <div style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '2rem 1rem',
          gap: '0.75rem',
        }}>
          <div style={{
            width: '48px',
            height: '48px',
            borderRadius: '50%',
            background: 'var(--glass-bg)',
            border: '2px solid var(--glass-border)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '1.25rem',
            color: 'var(--text-secondary)',
          }}>
            \u2014
          </div>
          <p style={{
            fontSize: '0.9rem',
            color: 'var(--text-secondary)',
            margin: 0,
            textAlign: 'center',
            lineHeight: 1.5,
          }}>
            No dimensions available
          </p>
          <p style={{
            fontSize: '0.75rem',
            color: 'var(--text-secondary)',
            margin: 0,
            opacity: 0.7,
            textAlign: 'center',
          }}>
            Dimension data will appear here once parsing is complete.
          </p>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
          {GROUP_ORDER
            .filter((type) => grouped[type]?.length > 0)
            .map((type) => {
              const items = grouped[type];
              const label = GROUP_LABELS[type] || type;
              const color = TYPE_COLORS[type] || '#94a3b8';
              const isCollapsed = !!collapsed[type];

              return (
                <div key={type}>
                  {/* Group header */}
                  <div
                    onClick={() => toggleGroup(type)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      cursor: 'pointer',
                      padding: '0.4rem 0.5rem',
                      borderRadius: '6px',
                      background: 'var(--glass-bg)',
                      border: '1px solid var(--glass-border)',
                      marginBottom: isCollapsed ? 0 : '0.4rem',
                      userSelect: 'none',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
                      <span style={{
                        fontSize: '0.65rem',
                        color: 'var(--text-secondary)',
                        transition: 'transform 0.2s ease',
                        transform: isCollapsed ? 'rotate(-90deg)' : 'rotate(0deg)',
                        display: 'inline-block',
                      }}>
                        &#x25BC;
                      </span>
                      <span style={{
                        width: '8px',
                        height: '8px',
                        borderRadius: '50%',
                        background: color,
                        flexShrink: 0,
                      }} />
                      <span style={{
                        fontSize: '0.75rem',
                        fontWeight: 700,
                        textTransform: 'uppercase',
                        letterSpacing: '0.05em',
                        color: 'var(--text-primary)',
                      }}>
                        {label}
                      </span>
                    </div>
                    <span style={{
                      fontSize: '0.65rem',
                      fontWeight: 600,
                      padding: '0.1rem 0.35rem',
                      borderRadius: '4px',
                      background: color,
                      color: '#fff',
                    }}>
                      {items.length}
                    </span>
                  </div>

                  {/* Group items */}
                  {!isCollapsed && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem' }}>
                      {items.map((dim, i) => {
                        const isActive = selectedId === (dim.id ?? i);
                        const isHoveredFromCanvas = hoveredDimensionId === dim.id;
                        const link = linkMap?.get?.(dim.id);
                        const isUnlinkedDiameter = dim.type === 'diameter' && !link;
                        const qualityColors = { high: '#10b981', medium: '#f59e0b', low: '#ef4444' };
                        const vr = dimValMap?.get?.(dim.id);
                        const vrColor = vr ? STATUS_COLORS[vr.status] : null;
                        const tolRange = dim.tolerance_range;
                        const vrTitle = vr ? `${vr.status}: measured ${vr.measured}, expected ${vr.expected?.min}\u2013${vr.expected?.max}${vr.deviation ? `, dev ${vr.deviation} ${vr.direction}` : ''}` : '';

                        return (
                          <div
                            key={dim.id ?? `${type}-${i}`}
                            onClick={() => onSelect?.(dim, i)}
                            style={{
                              padding: '0.6rem 0.75rem',
                              background: isActive
                                ? 'var(--accent-gold-dim)'
                                : isHoveredFromCanvas ? 'rgba(139, 92, 246, 0.08)' : 'var(--glass-bg)',
                              border: `2px solid ${
                                isActive ? 'var(--accent-gold)'
                                : isHoveredFromCanvas ? '#8b5cf6'
                                : 'var(--glass-border)'}`,
                              borderRadius: '8px',
                              cursor: 'pointer',
                              transition: 'all 0.2s ease',
                            }}
                          >
                            <div style={{
                              display: 'flex',
                              justifyContent: 'space-between',
                              alignItems: 'center',
                              marginBottom: '0.25rem',
                            }}>
                              <span style={{
                                fontFamily: 'monospace',
                                fontWeight: 700,
                                fontSize: '0.95rem',
                                color: 'var(--text-primary)',
                                display: 'flex',
                                alignItems: 'center',
                                gap: '0.35rem',
                              }}>
                                {formatValue(dim)}
                                {link && (
                                  <span title={`Linked to ${link.feature_id} (${link.quality})`} style={{
                                    width: '7px',
                                    height: '7px',
                                    borderRadius: '50%',
                                    background: qualityColors[link.quality] || '#94a3b8',
                                    flexShrink: 0,
                                  }} />
                                )}
                                {isUnlinkedDiameter && (
                                  <span title="No geometry linked" style={{
                                    fontSize: '0.6rem',
                                    color: '#f59e0b',
                                    flexShrink: 0,
                                  }}>&#x26A0;</span>
                                )}
                              </span>
                              <div style={{ display: 'flex', gap: '0.25rem', alignItems: 'center' }}>
                                {vr && (
                                  <span title={vrTitle} style={{
                                    padding: '0.1rem 0.3rem',
                                    borderRadius: '3px',
                                    fontSize: '0.5rem',
                                    fontWeight: 800,
                                    background: vrColor,
                                    color: '#fff',
                                    textTransform: 'uppercase',
                                  }}>
                                    {vr.status}
                                  </span>
                                )}
                                <span style={{
                                  padding: '0.15rem 0.4rem',
                                  borderRadius: '4px',
                                  fontSize: '0.6rem',
                                  fontWeight: 600,
                                  background: color,
                                  color: '#fff',
                                  textTransform: 'uppercase',
                                  letterSpacing: '0.05em',
                                }}>
                                  {dim.type || 'unknown'}
                                </span>
                              </div>
                            </div>
                            {dim.raw_text && dim.raw_text !== formatValue(dim) && (
                              <div style={{
                                fontSize: '0.7rem',
                                color: 'var(--text-secondary)',
                                fontFamily: 'monospace',
                              }}>
                                {dim.raw_text}
                              </div>
                            )}
                            {(tolRange || vr) && (
                              <div style={{
                                fontSize: '0.6rem',
                                color: 'var(--text-secondary)',
                                fontFamily: 'monospace',
                                marginTop: '0.2rem',
                                display: 'flex',
                                gap: '0.5rem',
                                opacity: 0.8,
                              }}>
                                {tolRange && tolRange.min !== tolRange.max && (
                                  <span>tol: {tolRange.min}\u2013{tolRange.max}</span>
                                )}
                                {vr && (
                                  <span style={{ color: vrColor }}>
                                    meas: {vr.measured}{vr.deviation > 0 ? ` (${vr.direction} ${vr.deviation})` : ''}
                                  </span>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
        </div>
      )}
    </div>
  );
}
