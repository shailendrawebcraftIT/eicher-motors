import { useState, useEffect, useRef, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch';
import Navbar from '../components/Navbar';
import DimensionPanel from '../components/DimensionPanel';
import { drawingApi } from '../api/drawingApi';

export default function DrawingViewerPage() {
  const { id } = useParams();

  const [drawing, setDrawing] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const imageRef = useRef(null);
  const [imageScale, setImageScale] = useState(1);
  const [naturalDimensions, setNaturalDimensions] = useState({ width: 0, height: 0 });
  const [selectedDimensionId, setSelectedDimensionId] = useState(null);

  // Safe accessor — never crashes if dimensions is missing/null/not-array
  const dimensions = Array.isArray(drawing?.dimensions) ? drawing.dimensions : [];

  const fetchDrawing = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await drawingApi.getDrawing(id);
      setDrawing(res.data);
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load drawing');
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    fetchDrawing();
  }, [fetchDrawing]);

  const handleImageLoad = (e) => {
    const { naturalWidth, naturalHeight, offsetWidth } = e.currentTarget;
    setNaturalDimensions({ width: naturalWidth, height: naturalHeight });
    if (naturalWidth > 0) {
      setImageScale(offsetWidth / naturalWidth);
    }
  };

  useEffect(() => {
    const updateScale = () => {
      if (imageRef.current && naturalDimensions.width > 0) {
        setImageScale(imageRef.current.offsetWidth / naturalDimensions.width);
      }
    };
    window.addEventListener('resize', updateScale);
    return () => window.removeEventListener('resize', updateScale);
  }, [naturalDimensions]);

  // --- Loading State ---
  if (loading) {
    return (
      <div className="page">
        <Navbar />
        <main className="container">
          <div style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            minHeight: '60vh',
            gap: '1.5rem',
          }}>
            <div style={{
              width: '48px',
              height: '48px',
              border: '4px solid var(--glass-border)',
              borderTopColor: 'var(--accent-gold)',
              borderRadius: '50%',
              animation: 'spin 0.8s linear infinite',
            }} />
            <p style={{
              fontSize: '1.1rem',
              color: 'var(--text-secondary)',
              fontWeight: 500,
            }}>
              Loading drawing...
            </p>
            <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
          </div>
        </main>
      </div>
    );
  }

  // --- Error State ---
  if (error) {
    return (
      <div className="page">
        <Navbar />
        <main className="container">
          <div style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            minHeight: '60vh',
            gap: '1.5rem',
          }}>
            <div style={{
              width: '64px',
              height: '64px',
              borderRadius: '50%',
              background: 'rgba(239, 68, 68, 0.1)',
              border: '2px solid rgba(239, 68, 68, 0.3)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: '1.75rem',
            }}>
              !
            </div>
            <p style={{
              fontSize: '1.1rem',
              color: '#ef4444',
              fontWeight: 600,
              margin: 0,
            }}>
              Failed to load drawing
            </p>
            <p style={{
              fontSize: '0.9rem',
              color: 'var(--text-secondary)',
              margin: 0,
              maxWidth: '400px',
              textAlign: 'center',
            }}>
              {error}
            </p>
            <button
              onClick={fetchDrawing}
              style={{
                padding: '0.75rem 2rem',
                fontSize: '1rem',
                fontWeight: 600,
                cursor: 'pointer',
              }}
            >
              Retry
            </button>
          </div>
        </main>
      </div>
    );
  }

  // --- Empty State (no geometry) ---
  const hasGeometry = drawing?.geometry?.length > 0 || drawing?.image_url;

  if (!hasGeometry) {
    return (
      <div className="page">
        <Navbar />
        <main className="container">
          <div style={{
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            minHeight: '60vh',
            gap: '1.5rem',
          }}>
            <div style={{
              width: '64px',
              height: '64px',
              borderRadius: '50%',
              background: 'var(--glass-bg)',
              border: '2px solid var(--glass-border)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: '1.75rem',
              color: 'var(--text-secondary)',
            }}>
              ?
            </div>
            <p style={{
              fontSize: '1.1rem',
              color: 'var(--text-secondary)',
              fontWeight: 600,
              margin: 0,
            }}>
              No geometry found
            </p>
            <p style={{
              fontSize: '0.9rem',
              color: 'var(--text-secondary)',
              margin: 0,
            }}>
              This drawing contains no renderable geometry data.
            </p>
          </div>
        </main>
      </div>
    );
  }

  // --- Success State ---
  return (
    <div className="page">
      <Navbar />
      <main className="container">
        <header style={{ marginBottom: '2rem' }}>
          <h1 style={{ margin: '0 0 0.25rem 0' }}>
            {drawing.name || `Drawing #${id}`}
          </h1>
          {drawing.created_at && (
            <p style={{ color: 'var(--text-secondary)', margin: 0, fontSize: '0.9rem' }}>
              Uploaded {new Date(drawing.created_at).toLocaleDateString()}
            </p>
          )}
        </header>

        <div style={{ display: 'flex', gap: '24px', alignItems: 'flex-start' }}>
          <div className="card" style={{ flex: 2, padding: 0, overflow: 'hidden', maxHeight: '80vh' }}>
            <div style={{ position: 'relative', background: '#0a0a0c', height: '100%' }}>
              <TransformWrapper initialScale={1} minScale={0.5} maxScale={5}>
                {({ zoomIn, zoomOut, resetTransform }) => (
                  <>
                    <div style={{
                      position: 'absolute',
                      top: '1rem',
                      right: '1rem',
                      zIndex: 10,
                      display: 'flex',
                      gap: '0.5rem',
                    }}>
                      <button className="zoom-btn" onClick={() => zoomIn()}>+</button>
                      <button className="zoom-btn" onClick={() => zoomOut()}>-</button>
                      <button className="zoom-btn reset" onClick={() => resetTransform()}>Reset</button>
                    </div>
                    <TransformComponent
                      wrapperStyle={{ width: '100%', height: 'calc(80vh - 2rem)', background: '#0a0a0c' }}
                    >
                      <div style={{ position: 'relative', width: '100%' }}>
                        <img
                          ref={imageRef}
                          src={drawing.image_url}
                          onLoad={handleImageLoad}
                          alt={drawing.name || 'Drawing'}
                          style={{ width: '100%', height: 'auto', display: 'block' }}
                        />
                        {drawing.geometry?.map((geo, i) => (
                          <div
                            key={i}
                            style={{
                              position: 'absolute',
                              left: geo.bbox[0] * imageScale,
                              top: geo.bbox[1] * imageScale,
                              width: geo.bbox[2] * imageScale,
                              height: geo.bbox[3] * imageScale,
                              border: '2px solid var(--accent-gold)',
                              pointerEvents: 'none',
                            }}
                          />
                        ))}
                      </div>
                    </TransformComponent>
                  </>
                )}
              </TransformWrapper>
            </div>
          </div>

          <div style={{ flex: 1 }}>
            <DimensionPanel
              dimensions={dimensions}
              selectedId={selectedDimensionId}
              onSelect={(dim) => setSelectedDimensionId(dim?.id ?? null)}
            />
          </div>
        </div>
      </main>
    </div>
  );
}
