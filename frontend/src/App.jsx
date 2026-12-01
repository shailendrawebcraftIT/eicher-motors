import { Navigate, Route, Routes } from 'react-router-dom';
import ProtectedRoute from './components/ProtectedRoute';
import AdminRoute from './components/AdminRoute';
import Dashboard from './pages/Dashboard';
import LoginPage from './pages/LoginPage';
import SignupPage from './pages/SignupPage';
import UploadOriginalPage from './pages/UploadOriginalPage';
import SectionComparePage from './pages/SectionComparePage';
import DrawingViewerPage from './pages/DrawingViewerPage';

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <Dashboard />
          </ProtectedRoute>
        }
      />
      <Route
        path="/upload-original"
        element={
          <AdminRoute>
            <UploadOriginalPage />
          </AdminRoute>
        }
      />
      {/* /validate redirects to /section-compare for backwards compat */}
      <Route path="/validate" element={<Navigate to="/section-compare" replace />} />
      <Route
        path="/section-compare"
        element={
          <ProtectedRoute>
            <SectionComparePage />
          </ProtectedRoute>
        }
      />
      <Route
        path="/drawing/:id"
        element={
          <ProtectedRoute>
            <DrawingViewerPage />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
