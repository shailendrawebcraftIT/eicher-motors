/**
 * SupplierRanking
 * Displays supplier quality scores, rankings, and top issues.
 * Simple, transparent, business-focused metrics.
 */

import { useEffect, useState } from 'react';
import api from '../api/client';

export default function SupplierRanking() {
  const [suppliers, setSuppliers] = useState([]);
  const [topIssues, setTopIssues] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const fetchStats = async () => {
      try {
        const res = await api.get('/maps/supplier-stats');
        setSuppliers(res.data.suppliers || []);
        setTopIssues(res.data.top_issues || []);
      } catch (err) {
        console.error('Supplier stats fetch failed:', err);
      } finally {
        setLoading(false);
      }
    };
    fetchStats();
  }, []);

  const getScoreColor = (score) => {
    if (score >= 90) return '#10b981'; // Green
    if (score >= 75) return '#f59e0b'; // Orange
    return '#ef4444'; // Red
  };

  const getScoreLabel = (score) => {
    if (score >= 90) return 'Excellent';
    if (score >= 75) return 'Good';
    if (score >= 60) return 'Fair';
    return 'Poor';
  };

  if (loading) {
    return (
      <div style={{ padding: '2rem', textAlign: 'center', color: 'var(--bp-text-outline)' }}>
        Loading supplier analytics...
      </div>
    );
  }

  if (suppliers.length === 0) {
    return (
      <div style={{ padding: '2rem', textAlign: 'center' }}>
        <div style={{ fontSize: '2rem', marginBottom: '1rem', opacity: 0.3 }}>📊</div>
        <p style={{ fontSize: '0.75rem', color: 'var(--bp-text-outline)', margin: 0 }}>
          No supplier data yet. Run comparisons to see rankings.
        </p>
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1.5rem' }}>
      {/* Supplier Rankings */}
      <div>
        <h3 style={{
          margin: '0 0 1rem', fontSize: '0.875rem', fontWeight: 800,
          textTransform: 'uppercase', letterSpacing: '0.08em',
          color: 'var(--bp-primary)'
        }}>
          🏆 Supplier Quality Rankings
        </h3>

        <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
          {suppliers.map((sup, idx) => {
            const score = Math.round(sup.avg_score || 0);
            const color = getScoreColor(score);
            const label = getScoreLabel(score);
            const rank = idx + 1;
            const medal = rank === 1 ? '🥇' : rank === 2 ? '🥈' : rank === 3 ? '🥉' : `${rank}.`;

            return (
              <div
                key={sup._id}
                style={{
                  display: 'flex', alignItems: 'center', gap: '0.75rem',
                  padding: '0.875rem 1rem', borderRadius: '8px',
                  background: 'var(--bp-surface-low)',
                  border: `1px solid ${rank <= 3 ? color + '40' : 'var(--bp-text-outline-variant)'}`,
                }}
              >
                {/* Rank */}
                <div style={{
                  fontSize: '1.25rem', fontWeight: 800, minWidth: '2.5rem',
                  textAlign: 'center', color: rank <= 3 ? color : 'var(--bp-text-outline)'
                }}>
                  {medal}
                </div>

                {/* Supplier Name */}
                <div style={{ flex: 1 }}>
                  <div style={{
                    fontSize: '0.8125rem', fontWeight: 700,
                    color: 'var(--bp-text-on-surface)', marginBottom: '0.25rem'
                  }}>
                    {sup._id}
                  </div>
                  <div style={{ fontSize: '0.625rem', color: 'var(--bp-text-outline)' }}>
                    {sup.total_parts} parts • {sup.with_changes} with changes
                  </div>
                </div>

                {/* Score Bar */}
                <div style={{ width: '120px' }}>
                  <div style={{
                    height: '8px', borderRadius: '4px',
                    background: 'var(--bp-surface-highest)', overflow: 'hidden'
                  }}>
                    <div style={{
                      width: `${score}%`, height: '100%',
                      background: color, transition: 'width 0.3s'
                    }} />
                  </div>
                </div>

                {/* Score Value */}
                <div style={{
                  minWidth: '60px', textAlign: 'right'
                }}>
                  <div style={{
                    fontSize: '1.25rem', fontWeight: 800,
                    fontFamily: 'Manrope, sans-serif', color
                  }}>
                    {score}
                  </div>
                  <div style={{
                    fontSize: '0.5rem', textTransform: 'uppercase',
                    letterSpacing: '0.05em', color, opacity: 0.7
                  }}>
                    {label}
                  </div>
                </div>

                {/* Issue Breakdown */}
                <div style={{
                  display: 'flex', gap: '0.5rem', fontSize: '0.625rem',
                  fontFamily: 'monospace', color: 'var(--bp-text-outline)'
                }}>
                  {sup.critical_count > 0 && (
                    <span style={{ color: '#ef4444' }}>
                      C:{sup.critical_count}
                    </span>
                  )}
                  {sup.major_count > 0 && (
                    <span style={{ color: '#f59e0b' }}>
                      M:{sup.major_count}
                    </span>
                  )}
                  {sup.minor_count > 0 && (
                    <span style={{ color: '#eab308' }}>
                      m:{sup.minor_count}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Top Issues */}
      {topIssues.length > 0 && (
        <div>
          <h3 style={{
            margin: '0 0 0.75rem', fontSize: '0.875rem', fontWeight: 800,
            textTransform: 'uppercase', letterSpacing: '0.08em',
            color: 'var(--bp-primary)'
          }}>
            🔥 Most Common Issues
          </h3>

          <div style={{
            padding: '1rem', borderRadius: '8px',
            background: 'var(--bp-surface-low)',
            border: '1px solid var(--bp-text-outline-variant)'
          }}>
            {topIssues.map(([desc, count], idx) => (
              <div
                key={idx}
                style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center',
                  padding: '0.5rem 0',
                  borderBottom: idx < topIssues.length - 1 ? '1px solid var(--bp-text-outline-variant)' : 'none'
                }}
              >
                <div style={{
                  flex: 1, fontSize: '0.75rem', lineHeight: 1.5,
                  color: 'var(--bp-text-on-surface-variant)'
                }}>
                  {desc}
                </div>
                <div style={{
                  fontSize: '0.875rem', fontWeight: 800, fontFamily: 'monospace',
                  color: '#ef4444', minWidth: '3rem', textAlign: 'right'
                }}>
                  ×{count}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Scoring Formula */}
      <div style={{
        padding: '0.75rem', borderRadius: '6px',
        background: 'rgba(173, 199, 255, 0.05)',
        border: '1px solid rgba(173, 199, 255, 0.15)'
      }}>
        <div style={{ fontSize: '0.625rem', fontWeight: 700, textTransform: 'uppercase', color: 'var(--bp-primary)', marginBottom: '0.5rem' }}>
          📐 Scoring Formula
        </div>
        <div style={{ fontSize: '0.6875rem', lineHeight: 1.6, color: 'var(--bp-text-outline)', fontFamily: 'monospace' }}>
          Score = 100 − (Critical × 15 + Major × 5 + Minor × 1)
        </div>
      </div>
    </div>
  );
}
