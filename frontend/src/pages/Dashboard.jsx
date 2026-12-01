import { Link } from 'react-router-dom';
import { useState, useEffect } from 'react';
import Navbar from '../components/Navbar';
import SupplierRanking from '../components/SupplierRanking';
import { useAuth } from '../contexts/AuthContext';
import api from '../api/client';

export default function Dashboard() {
  const { user, isAdmin } = useAuth();
  const [stats, setStats] = useState(null);
  const [recent, setRecent] = useState([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState('all');

  useEffect(() => {
    const fetchDashboard = async () => {
      try {
        const res = await api.get('/maps/dashboard');
        setStats(res.data.stats);
        setRecent(res.data.recent);
      } catch (err) {
        console.error('Dashboard fetch failed:', err);
      } finally {
        setLoading(false);
      }
    };
    fetchDashboard();
  }, []);

  const filteredRecent = statusFilter === 'all'
    ? recent
    : recent.filter(item => item.status === statusFilter);

  return (
    <div className="page">
      <Navbar />
      <main className="container">
        {/* Header */}
        <div className="dash-header">
          <div>
            <h1>Dashboard</h1>
            <p className="dash-greeting">Welcome back, {user?.email}</p>
          </div>
          <div className="dash-actions">
            <Link to="/section-compare">
              <button>Run Validation</button>
            </Link>
            {isAdmin && (
              <Link to="/upload-original">
                <button className="btn-ghost">Upload Drawing</button>
              </Link>
            )}
          </div>
        </div>

        {/* Stats */}
        <div className="dash-stats">
          <div className="dash-stat">
            <div className="dash-stat-icon" style={{ background: 'var(--accent-blue-dim)', color: 'var(--accent-blue)' }}>
              &#x2B21;
            </div>
            <div className="dash-stat-value">{loading ? '--' : stats?.total_validations || 0}</div>
            <div className="dash-stat-label">Total Validations</div>
          </div>
          <div className="dash-stat">
            <div className="dash-stat-icon" style={{ background: 'rgba(248, 113, 113, 0.1)', color: 'var(--danger)' }}>
              &#x25B3;
            </div>
            <div className="dash-stat-value">{loading ? '--' : stats?.with_engineering_changes || 0}</div>
            <div className="dash-stat-label">With Engineering Changes</div>
          </div>
          <div className="dash-stat">
            <div className="dash-stat-icon" style={{ background: 'var(--accent-green-dim)', color: 'var(--accent-green)' }}>
              &#x2713;
            </div>
            <div className="dash-stat-value">{loading ? '--' : stats?.without_engineering_changes || 0}</div>
            <div className="dash-stat-label">Clean Drawings</div>
          </div>
        </div>

        {/* Recent Activity */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
          <h3 className="dash-section-title" style={{ margin: 0 }}>Recent Activity</h3>
          <div style={{ display: 'flex', gap: '0.5rem' }}>
            {['all', 'pending', 'approved', 'rejected'].map(f => (
              <button
                key={f}
                onClick={() => setStatusFilter(f)}
                style={{
                  padding: '0.25rem 0.75rem', fontSize: '0.625rem', fontWeight: 600,
                  textTransform: 'uppercase', cursor: 'pointer', borderRadius: '4px',
                  background: statusFilter === f ? 'rgba(173,199,255,0.15)' : 'transparent',
                  border: `1px solid ${statusFilter === f ? 'rgba(173,199,255,0.4)' : 'var(--border)'}`,
                  color: statusFilter === f ? 'var(--accent-blue)' : 'var(--text-tertiary)',
                  transition: 'all 0.2s'
                }}
              >
                {f}
              </button>
            ))}
          </div>
        </div>

        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <table>
            <thead>
              <tr>
                <th>Part</th>
                <th>Supplier</th>
                <th>Date</th>
                <th>Status</th>
                <th>Reviewer</th>
                <th style={{ textAlign: 'right' }}>Score</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6}>
                    <div className="dash-empty">Loading...</div>
                  </td>
                </tr>
              ) : filteredRecent.length === 0 ? (
                <tr>
                  <td colSpan={6}>
                    <div className="dash-empty">
                      {statusFilter === 'all'
                        ? 'No validation history yet. Run your first comparison to see results here.'
                        : `No ${statusFilter} comparisons found.`
                      }
                    </div>
                  </td>
                </tr>
              ) : (
                filteredRecent.slice(0, 10).map((item) => {
                  const statusColor = item.status === 'approved' ? '#10b981' : item.status === 'rejected' ? '#ef4444' : '#eab308';
                  const statusIcon = item.status === 'approved' ? '✓' : item.status === 'rejected' ? '✖' : '⏳';

                  return (
                    <tr key={item.comparison_id}>
                      <td style={{ fontWeight: 600 }}>{item.part_id || 'Unknown'}</td>
                      <td>{item.supplier || 'Unknown'}</td>
                      <td>{new Date(item.created_at).toLocaleDateString()}</td>
                      <td>
                        <span style={{
                          color: statusColor, fontWeight: 600,
                          textTransform: 'capitalize'
                        }}>
                          {statusIcon} {item.status}
                        </span>
                      </td>
                      <td style={{ fontSize: '0.8125rem', color: 'var(--text-tertiary)' }}>
                        {item.reviewer || '—'}
                      </td>
                      <td style={{
                        textAlign: 'right', fontFamily: 'monospace',
                        fontWeight: 700,
                        color: item.quality_score >= 90 ? '#10b981' : item.quality_score >= 75 ? '#f59e0b' : '#ef4444'
                      }}>
                        {item.quality_score || 0}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Supplier Rankings */}
        <h3 className="dash-section-title">Supplier Quality Intelligence</h3>
        <div className="card">
          <SupplierRanking />
        </div>

        {/* Quick Actions */}
        <div style={{ marginTop: '2rem', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1rem' }}>
          <Link to="/section-compare" style={{ textDecoration: 'none' }}>
            <div className="card-flat" style={{ cursor: 'pointer', transition: 'border-color 0.15s' }}
                 onMouseOver={e => e.currentTarget.style.borderColor = 'rgba(109, 158, 255, 0.3)'}
                 onMouseOut={e => e.currentTarget.style.borderColor = 'var(--border)'}>
              <h3 style={{ marginBottom: '0.5rem', color: 'var(--accent-blue)' }}>Visual Diff Analysis</h3>
              <p style={{ fontSize: '0.75rem', color: 'var(--text-tertiary)', margin: 0 }}>
                Compare two PDF drawings and detect visual differences with pixel precision.
              </p>
            </div>
          </Link>
          {isAdmin && (
            <Link to="/upload-original" style={{ textDecoration: 'none' }}>
              <div className="card-flat" style={{ cursor: 'pointer', transition: 'border-color 0.15s' }}
                   onMouseOver={e => e.currentTarget.style.borderColor = 'rgba(74, 225, 131, 0.3)'}
                   onMouseOut={e => e.currentTarget.style.borderColor = 'var(--border)'}>
                <h3 style={{ marginBottom: '0.5rem', color: 'var(--accent-green)' }}>Upload Reference</h3>
                <p style={{ fontSize: '0.75rem', color: 'var(--text-tertiary)', margin: 0 }}>
                  Upload a baseline engineering drawing for future validation comparisons.
                </p>
              </div>
            </Link>
          )}
        </div>
      </main>
    </div>
  );
}
