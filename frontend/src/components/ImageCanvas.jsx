import { useEffect, useRef, useState, useCallback } from 'react';
import { renderLines, hitTestLine } from './renderers/lineRenderer';
import { renderArcs, hitTestArc } from './renderers/arcRenderer';
import { renderDimensions, hitTestDimension } from './renderers/dimensionRenderer';

export default function ImageCanvas({
  imageUrl,
  circles,
  lines,
  arcs,
  dimensions,
  color,
  width,
  height,
  bbox,
  onEntitySelect,
}) {
  const canvasRef = useRef(null);
  const frameRef = useRef(null);

  const [hoveredLine, setHoveredLine] = useState(null);
  const [hoveredArc, setHoveredArc] = useState(null);
  const [hoveredDimension, setHoveredDimension] = useState(null);
  const [selectedLines, setSelectedLines] = useState(new Set());
  const [selectedArcs, setSelectedArcs] = useState(new Set());
  const [selectedDimensions, setSelectedDimensions] = useState(new Set());

  // Build the coordinate transform once per render cycle
  const getTransform = useCallback(
    (canvas) => {
      if (!canvas) return null;

      if (bbox) {
        const { min_x, max_x, min_y, max_y } = bbox;
        const dxfW = max_x - min_x;
        const dxfH = max_y - min_y;
        if (dxfW <= 0 || dxfH <= 0) return null;

        const scaleX = canvas.width / dxfW;
        const scaleY = canvas.height / dxfH;
        const scale = Math.min(scaleX, scaleY);

        const toCanvas = (pt) => ({
          x: (pt.x - min_x) * scale,
          y: canvas.height - (pt.y - min_y) * scale,
        });

        return { toCanvas, scale };
      }

      // Fallback: raw pixel space (PDF)
      const scaleX = canvas.width / width;
      const scaleY = canvas.height / height;
      const scale = Math.min(scaleX, scaleY);

      const toCanvas = (pt) => ({
        x: pt.x * scale,
        y: pt.y * scale,
      });

      return { toCanvas, scale };
    },
    [bbox, width, height],
  );

  // --- Main draw function ---
  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const ctx = canvas.getContext('2d');
    const img = new Image();
    img.crossOrigin = 'Anonymous';
    img.src = imageUrl;

    img.onload = () => {
      const rect = canvas.getBoundingClientRect();
      canvas.width = rect.width;
      canvas.height = rect.height;

      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);

      const transform = getTransform(canvas);
      if (!transform) return;
      const { toCanvas, scale } = transform;

      // Circles (original behaviour)
      if (circles && circles.length > 0) {
        ctx.strokeStyle = color;
        ctx.lineWidth = 3;
        for (const c of circles) {
          const pt = toCanvas({ x: c.x, y: c.y });
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, c.r * scale, 0, 2 * Math.PI);
          ctx.stroke();
        }
      }

      // Lines
      renderLines(ctx, lines, toCanvas, scale, {
        hoveredIndex: hoveredLine,
        selectedIndices: selectedLines,
      });

      // Arcs
      renderArcs(ctx, arcs, toCanvas, scale, {
        hoveredIndex: hoveredArc,
        selectedIndices: selectedArcs,
      });

      // Dimensions (safe – renderDimensions guards against null/undefined)
      renderDimensions(ctx, dimensions, toCanvas, scale, {
        hoveredIndex: hoveredDimension,
        selectedIndices: selectedDimensions,
      });
    };
  }, [imageUrl, circles, lines, arcs, dimensions, color, bbox, width, height, getTransform, hoveredLine, hoveredArc, hoveredDimension, selectedLines, selectedArcs, selectedDimensions]);

  useEffect(() => {
    draw();
  }, [draw]);

  // --- Hover handler (throttled via rAF) ---
  const handleMouseMove = useCallback(
    (e) => {
      if (frameRef.current) return; // skip if a frame is already queued
      frameRef.current = requestAnimationFrame(() => {
        frameRef.current = null;
        const canvas = canvasRef.current;
        if (!canvas) return;

        const transform = getTransform(canvas);
        if (!transform) return;

        const rect = canvas.getBoundingClientRect();
        const cx = e.clientX - rect.left;
        const cy = e.clientY - rect.top;

        const lineIdx = hitTestLine(lines, transform.toCanvas, cx, cy);
        const arcIdx = hitTestArc(arcs, transform.toCanvas, cx, cy);
        const dimIdx = hitTestDimension(dimensions, transform.toCanvas, cx, cy);

        setHoveredLine((prev) => (prev !== lineIdx ? lineIdx : prev));
        setHoveredArc((prev) => (prev !== arcIdx ? arcIdx : prev));
        setHoveredDimension((prev) => (prev !== dimIdx ? dimIdx : prev));

        canvas.style.cursor = lineIdx >= 0 || arcIdx >= 0 || dimIdx >= 0 ? 'pointer' : 'default';
      });
    },
    [lines, arcs, dimensions, getTransform],
  );

  const handleMouseLeave = useCallback(() => {
    setHoveredLine(null);
    setHoveredArc(null);
    setHoveredDimension(null);
    if (canvasRef.current) canvasRef.current.style.cursor = 'default';
  }, []);

  // --- Click handler (toggle selection) ---
  const handleClick = useCallback(
    (e) => {
      const canvas = canvasRef.current;
      if (!canvas) return;

      const transform = getTransform(canvas);
      if (!transform) return;

      const rect = canvas.getBoundingClientRect();
      const cx = e.clientX - rect.left;
      const cy = e.clientY - rect.top;
      const multi = e.ctrlKey || e.metaKey;

      const lineIdx = hitTestLine(lines, transform.toCanvas, cx, cy);
      const arcIdx = hitTestArc(arcs, transform.toCanvas, cx, cy);
      const dimIdx = hitTestDimension(dimensions, transform.toCanvas, cx, cy);

      setSelectedLines((prev) => {
        const next = multi ? new Set(prev) : new Set();
        if (lineIdx >= 0) {
          if (next.has(lineIdx)) next.delete(lineIdx);
          else next.add(lineIdx);
        }
        return next;
      });

      setSelectedArcs((prev) => {
        const next = multi ? new Set(prev) : new Set();
        if (arcIdx >= 0) {
          if (next.has(arcIdx)) next.delete(arcIdx);
          else next.add(arcIdx);
        }
        return next;
      });

      setSelectedDimensions((prev) => {
        const next = multi ? new Set(prev) : new Set();
        if (dimIdx >= 0) {
          if (next.has(dimIdx)) next.delete(dimIdx);
          else next.add(dimIdx);
        }
        return next;
      });

      if (onEntitySelect) {
        onEntitySelect({
          lines: lineIdx >= 0 ? lines[lineIdx] : null,
          arcs: arcIdx >= 0 ? arcs[arcIdx] : null,
          dimensions: dimIdx >= 0 ? dimensions[dimIdx] : null,
        });
      }
    },
    [lines, arcs, dimensions, getTransform, onEntitySelect],
  );

  return (
    <canvas
      ref={canvasRef}
      width={width}
      height={height}
      onMouseMove={handleMouseMove}
      onMouseLeave={handleMouseLeave}
      onClick={handleClick}
      style={{ maxWidth: '100%', height: 'auto', border: '1px solid #ccc' }}
    />
  );
}
