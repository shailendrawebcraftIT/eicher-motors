import { Link, useLocation } from 'react-router-dom';
import { useAuth } from '../contexts/AuthContext';

export default function Navbar() {
  const { user, isAdmin, logout } = useAuth();
  const { pathname } = useLocation();

  const links = [
    { to: '/', label: 'Dashboard' },
    { to: '/section-compare', label: 'Validate' },
    ...(isAdmin ? [{ to: '/upload-original', label: 'Upload' }] : []),
  ];

  const initials = user?.email ? user.email.slice(0, 2) : '??';

  return (
    <header className="navbar">
      <div className="nav-brand">
        <span className="nav-brand-name">Eicher CAD</span>
        <span className="nav-brand-sep" />
        <span className="nav-brand-sub">Map Validator</span>
      </div>

      <nav className="nav-links">
        {links.map(({ to, label }) => (
          <Link
            key={to}
            to={to}
            className={pathname === to ? 'active' : ''}
          >
            {label}
          </Link>
        ))}
      </nav>

      <div className="nav-right">
        <span className="nav-user-email">{user?.email}</span>
        <div className="nav-avatar">{initials}</div>
        <button className="nav-logout" onClick={logout}>Logout</button>
      </div>
    </header>
  );
}
