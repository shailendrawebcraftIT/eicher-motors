import { useState, useRef, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import Navbar from '../components/Navbar';
import { drawingApi } from '../api/drawingApi';

const ACCEPT = 'application/pdf';

// idle → uploading → processing → done / error
const PHASE = { IDLE: 'idle', UPLOADING: 'uploading', PROCESSING: 'processing', DONE: 'done', ERROR: 'error' };

export default function UploadOriginalPage() {
  const navigate = useNavigate();
  const fileInputRef = useRef(null);

  const [file, setFile] = useState(null);
  const [phase, setPhase] = useState(PHASE.IDLE);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  const [dragOver, setDragOver] = useState(false);

  const busy = phase === PHASE.UPLOADING || phase === PHASE.PROCESSING;

  const selectFile = (f) => {
    if (!f) return;
    if (f.type !== ACCEPT) {
      setError('Only PDF files are accepted.');
      return;
    }
    setFile(f);
    setError('');
    setPhase(PHASE.IDLE);
    setProgress(0);
  };

  // --- Drag & Drop handlers ---
  const onDragOver = useCallback((e) => {
    e.preventDefault();
    setDragOver(true);
  }, []);

  const onDragLeave = useCallback((e) => {
    e.preventDefault();
    setDragOver(false);
  }, []);

  const onDrop = useCallback((e) => {
    e.preventDefault();
    setDragOver(false);
    const dropped = e.dataTransfer.files?.[0];
    selectFile(dropped);
  }, []);

  // --- Upload flow ---
  const submit = async () => {
    if (!file) {
      setError('Select a PDF file first.');
      return;
    }

    setError('');
    setProgress(0);
    setPhase(PHASE.UPLOADING);

    try {
      const res = await drawingApi.uploadDrawing(file, {
        onUploadProgress: (e) => {
          if (e.total) {
            setProgress(Math.round((e.loaded / e.total) * 100));
          }
        },
      });

      // Upload bytes finished → server is now processing
      setPhase(PHASE.PROCESSING);

      const drawingId = res.data?.id;
      if (drawingId) {
        setPhase(PHASE.DONE);
        navigate(`/drawing/${drawingId}`);
      } else {
        // If backend doesn't return an id, stay on page with success
        setPhase(PHASE.DONE);
      }
    } catch (err) {
      setError(err?.response?.data?.detail || 'Upload failed. Please try again.');
      setPhase(PHASE.ERROR);
    }
  };

  const reset = () => {
    setFile(null);
    setPhase(PHASE.IDLE);
    setProgress(0);
    setError('');
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  return (
    <div className="page">
      <Navbar />
      <main className="container">
        <header style={{ textAlign: 'center', marginBottom: '3rem' }}>
          <h1>Upload Drawing</h1>
          <p style={{ color: 'var(--text-secondary)' }}>
            Upload a CAD drawing in PDF format for geometry extraction and analysis.
          </p>
        </header>

        <div className="card" style={{ maxWidth: '640px', margin: '0 auto' }}>
          {/* Drop Zone */}
          <div
            onDragOver={onDragOver}
            onDragLeave={onDragLeave}
            onDrop={onDrop}
            onClick={() => !busy && fileInputRef.current?.click()}
            style={{
              border: `2px dashed ${dragOver ? 'var(--accent-gold)' : 'var(--glass-border)'}`,
              borderRadius: '12px',
              padding: '3rem 2rem',
              textAlign: 'center',
              cursor: busy ? 'not-allowed' : 'pointer',
              background: dragOver ? 'rgba(234, 179, 8, 0.05)' : 'transparent',
              transition: 'all 0.2s ease',
              opacity: busy ? 0.5 : 1,
              pointerEvents: busy ? 'none' : 'auto',
            }}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPT}
              onChange={(e) => selectFile(e.target.files?.[0])}
              style={{ display: 'none' }}
            />

            {file ? (
              <div>
                <p style={{ fontSize: '1.1rem', fontWeight: 600, margin: '0 0 0.25rem 0', color: 'var(--text-primary)' }}>
                  {file.name}
                </p>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', margin: 0 }}>
                  {(file.size / 1024 / 1024).toFixed(2)} MB
                </p>
              </div>
            ) : (
              <div>
                <p style={{ fontSize: '1.1rem', fontWeight: 600, margin: '0 0 0.5rem 0', color: dragOver ? 'var(--accent-gold)' : 'var(--text-primary)' }}>
                  {dragOver ? 'Drop PDF here' : 'Drag & drop a PDF here'}
                </p>
                <p style={{ fontSize: '0.85rem', color: 'var(--text-secondary)', margin: 0 }}>
                  or click to browse
                </p>
              </div>
            )}
          </div>

          {/* Progress Bar */}
          {(phase === PHASE.UPLOADING || phase === PHASE.PROCESSING) && (
            <div style={{ marginTop: '1.5rem' }}>
              <div style={{
                display: 'flex',
                justifyContent: 'space-between',
                marginBottom: '0.5rem',
                fontSize: '0.85rem',
                fontWeight: 500,
              }}>
                <span style={{ color: 'var(--text-secondary)' }}>
                  {phase === PHASE.UPLOADING ? 'Uploading...' : 'Processing drawing...'}
                </span>
                <span style={{ color: 'var(--accent-gold)' }}>
                  {phase === PHASE.UPLOADING ? `${progress}%` : ''}
                </span>
              </div>
              <div style={{
                height: '6px',
                borderRadius: '3px',
                background: 'var(--glass-bg)',
                overflow: 'hidden',
              }}>
                <div style={{
                  height: '100%',
                  borderRadius: '3px',
                  background: 'var(--accent-gold)',
                  width: phase === PHASE.PROCESSING ? '100%' : `${progress}%`,
                  transition: 'width 0.3s ease',
                  animation: phase === PHASE.PROCESSING ? 'pulse-bar 1.5s ease-in-out infinite' : 'none',
                }} />
              </div>
              <style>{`
                @keyframes pulse-bar {
                  0%, 100% { opacity: 1; }
                  50% { opacity: 0.5; }
                }
              `}</style>
            </div>
          )}

          {/* Error */}
          {error && (
            <div style={{
              marginTop: '1.5rem',
              padding: '1rem',
              borderRadius: '8px',
              background: 'rgba(239, 68, 68, 0.08)',
              border: '1px solid rgba(239, 68, 68, 0.25)',
              color: '#ef4444',
              fontSize: '0.9rem',
              fontWeight: 500,
            }}>
              {error}
            </div>
          )}

          {/* Actions */}
          <div style={{ display: 'flex', gap: '1rem', marginTop: '1.5rem' }}>
            <button
              onClick={submit}
              disabled={busy || !file}
              style={{
                flex: 1,
                padding: '0.85rem',
                fontSize: '1rem',
                fontWeight: 600,
              }}
            >
              {phase === PHASE.UPLOADING ? 'Uploading...'
                : phase === PHASE.PROCESSING ? 'Processing...'
                : phase === PHASE.ERROR ? 'Retry Upload'
                : 'Upload Drawing'}
            </button>

            {(file || error) && !busy && (
              <button
                onClick={reset}
                style={{
                  padding: '0.85rem 1.5rem',
                  fontSize: '1rem',
                  background: 'var(--glass-bg)',
                  border: '1px solid var(--glass-border)',
                  color: 'var(--text-secondary)',
                  cursor: 'pointer',
                }}
              >
                Clear
              </button>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
