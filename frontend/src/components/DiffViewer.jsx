import { useState, useEffect } from 'react';
import { TransformWrapper, TransformComponent } from 'react-zoom-pan-pinch';
import ImageCanvas from './ImageCanvas';

function FullscreenModal({ isOpen, onClose, title, imageUrl, circles, color, width, height }) {
    useEffect(() => {
        const handleEsc = (e) => {
            if (e.key === 'Escape') onClose();
        };
        if (isOpen) window.addEventListener('keydown', handleEsc);
        return () => window.removeEventListener('keydown', handleEsc);
    }, [isOpen, onClose]);

    if (!isOpen) return null;

    return (
        <div className="modal-overlay">
            <div className="modal-header">
                <div>
                    <h2 style={{ margin: 0, fontSize: '1.25rem', color: 'var(--text-primary)' }}>{title}</h2>
                    <p style={{ margin: '4px 0 0 0', fontSize: '0.85rem', color: 'var(--text-secondary)' }}>
                        Engineering Viewport | Precision Geometry Analysis
                    </p>
                </div>
                <button className="close-btn" onClick={onClose}>CLOSE VIEWER (ESC)</button>
            </div>
            <div className="modal-content" style={{ position: 'relative' }}>
                <TransformWrapper
                    initialScale={1}
                    centerOnInit={true}
                    minScale={0.1}
                    limitToBounds={false}
                >
                    {({ zoomIn, zoomOut, resetTransform }) => (
                        <>
                            <div className="control-bar" style={{ position: 'absolute', bottom: '2rem', left: '50%', transform: 'translateX(-50%)', zIndex: 10 }}>
                                <button className="zoom-btn" onClick={() => zoomIn()}>+</button>
                                <button className="zoom-btn" onClick={() => zoomOut()}>-</button>
                                <button className="zoom-btn reset" onClick={() => resetTransform()}>Reset View</button>
                            </div>
                            <TransformComponent
                                wrapperStyle={{ width: '100%', height: '100%' }}
                                contentStyle={{ display: 'flex', justifyContent: 'center', alignItems: 'center', width: '100%', height: '100%' }}
                            >
                                <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
                                    <ImageCanvas
                                        imageUrl={imageUrl}
                                        circles={circles}
                                        color={color}
                                        width={width}
                                        height={height}
                                    />
                                </div>
                            </TransformComponent>
                        </>
                    )}
                </TransformWrapper>
            </div>
        </div>
    );
}

export default function DiffViewer({ visualData }) {
    const [fullscreenMap, setFullscreenMap] = useState(null);

    if (!visualData) return null;

    const {
        original_image_url,
        candidate_image_url,
        image_width,
        image_height,
        diff
    } = visualData;

    const apiBase = import.meta.env.VITE_API_URL || 'http://localhost:8000/api';
    const baseUrl = apiBase.replace(/\/api\/?$/, '');

    const getFullUrl = (url) => {
        if (!url) return '';
        if (url.startsWith('http')) return url;
        const safeUrl = url.startsWith('/') ? url : `/${url}`;
        return `${baseUrl}${safeUrl}`;
    };

    return (
        <div className="diff-container" style={{ width: '100%' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1.5rem' }}>
                <h2 style={{ margin: 0, fontSize: '1.5rem' }}>Geometric Comparison</h2>
                <div style={{ display: 'flex', gap: '1rem' }}>
                    <span style={{
                        background: 'rgba(239, 68, 68, 0.2)',
                        color: '#ef4444',
                        padding: '4px 12px',
                        borderRadius: '20px',
                        fontSize: '0.8rem',
                        fontWeight: 700,
                        border: '1px solid #ef4444'
                    }}>
                        {diff.missing_circles.length} MISSING
                    </span>
                    <span style={{
                        background: 'rgba(251, 191, 36, 0.2)',
                        color: '#fbbf24',
                        padding: '4px 12px',
                        borderRadius: '20px',
                        fontSize: '0.8rem',
                        fontWeight: 700,
                        border: '1px solid #fbbf24'
                    }}>
                        {diff.extra_circles.length} EXTRA
                    </span>
                </div>
            </div>

            <p style={{ color: 'var(--text-secondary)', fontSize: '0.9rem', marginBottom: '2rem' }}>
                Interactive view: Use mouse wheel to zoom and drag to pan both maps. Red indicates expected geometry not found in candidate. Gold indicates unexpected geometry detected.
            </p>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '2rem' }}>
                <div className="diff-panel">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                        <h3 style={{ fontSize: '1rem', color: 'var(--text-secondary)', margin: 0, textTransform: 'uppercase' }}>
                            Baseline Reference
                        </h3>
                        <button
                            className="fullscreen-btn"
                            onClick={() => setFullscreenMap('baseline')}
                        >
                            ⛶ FULLSCREEN
                        </button>
                    </div>
                    <div style={{ borderRadius: '12px', overflow: 'hidden', border: '1px solid var(--glass-border)', background: '#000' }}>
                        <TransformWrapper>
                            <TransformComponent wrapperStyle={{ width: '100%', height: 'auto' }}>
                                <ImageCanvas
                                    imageUrl={getFullUrl(original_image_url)}
                                    circles={diff.missing_circles}
                                    color="#ef4444"
                                    width={image_width}
                                    height={image_height}
                                />
                            </TransformComponent>
                        </TransformWrapper>
                    </div>
                </div>

                <div className="diff-panel">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem' }}>
                        <h3 style={{ fontSize: '1rem', color: 'var(--text-secondary)', margin: 0, textTransform: 'uppercase' }}>
                            Candidate Drawing
                        </h3>
                        <button
                            className="fullscreen-btn"
                            onClick={() => setFullscreenMap('candidate')}
                        >
                            ⛶ FULLSCREEN
                        </button>
                    </div>
                    <div style={{ borderRadius: '12px', overflow: 'hidden', border: '1px solid var(--glass-border)', background: '#000' }}>
                        <TransformWrapper>
                            <TransformComponent wrapperStyle={{ width: '100%', height: 'auto' }}>
                                <ImageCanvas
                                    imageUrl={getFullUrl(candidate_image_url)}
                                    circles={diff.extra_circles}
                                    color="#fbbf24"
                                    width={image_width}
                                    height={image_height}
                                />
                            </TransformComponent>
                        </TransformWrapper>
                    </div>
                </div>
            </div>

            <FullscreenModal
                isOpen={fullscreenMap === 'baseline'}
                onClose={() => setFullscreenMap(null)}
                title="BASELINE REFERENCE (FULLSCREEN)"
                imageUrl={getFullUrl(original_image_url)}
                circles={diff.missing_circles}
                color="#ef4444"
                width={image_width}
                height={image_height}
            />

            <FullscreenModal
                isOpen={fullscreenMap === 'candidate'}
                onClose={() => setFullscreenMap(null)}
                title="CANDIDATE DRAWING (FULLSCREEN)"
                imageUrl={getFullUrl(candidate_image_url)}
                circles={diff.extra_circles}
                color="#fbbf24"
                width={image_width}
                height={image_height}
            />
        </div>
    );
}
