import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

export default function SignupPage() {
  const { signup } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState({
    email: '',
    password: '',
    role: 'user',
    admin_signup_key: '',
  });
  const [error, setError] = useState('');

  const submit = async (e) => {
    e.preventDefault();
    setError('');
    try {
      await signup(form);
      navigate('/login');
    } catch (err) {
      setError(err?.response?.data?.detail || 'Signup failed');
    }
  };

  return (
    <main className="auth-wrap">
      <form className="auth-card" onSubmit={submit}>
        <div className="auth-header">
          <div className="auth-logo">Eicher CAD</div>
          <h1 className="auth-title">Create Account</h1>
          <p className="auth-subtitle">Join the Map Validation Suite</p>
        </div>

        <div className="auth-field">
          <label>Email</label>
          <input
            type="email"
            placeholder="you@company.com"
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
            required
          />
        </div>

        <div className="auth-field">
          <label>Password</label>
          <input
            type="password"
            placeholder="8+ characters"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            required
          />
        </div>

        <div className="auth-field">
          <label>Role</label>
          <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
            <option value="user">User</option>
            <option value="admin">Admin</option>
          </select>
        </div>

        {form.role === 'admin' && (
          <div className="auth-field">
            <label>Admin Key</label>
            <input
              type="text"
              placeholder="Admin signup key"
              value={form.admin_signup_key}
              onChange={(e) => setForm({ ...form, admin_signup_key: e.target.value })}
            />
          </div>
        )}

        {error && <p className="error">{error}</p>}

        <button type="submit" className="auth-submit">Create Account</button>

        <p className="auth-footer">
          Already have an account? <Link to="/login">Sign in</Link>
        </p>
      </form>
    </main>
  );
}
