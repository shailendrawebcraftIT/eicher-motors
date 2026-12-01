/**
 * Dimension annotation renderer — safe for undefined/empty data.
 *
 * Data shape per dimension (from backend dimension_classifier):
 *   { id, type, raw_text, value: { nominal, ... }, position: {x, y}, bbox, font_size }
 *
 * Renders a small label at the dimension's position.
 * Highlighted when hovered/selected (same palette as line/arc renderers).
 */

const HIGHLIGHT = {
  selected: { bg: 'rgba(59, 130, 246, 0.25)', border: '#3b82f6', text: '#ffffff' },
  hovered:  { bg: 'rgba(251, 191, 36, 0.20)', border: '#fbbf24', text: '#ffffff' },
};

const BASE_STYLE = {
  bg: 'rgba(0, 0, 0, 0.55)',
  border: 'rgba(255, 255, 255, 0.3)',
  text: '#e2e8f0',
};

/**
 * Render dimension labels on a canvas context.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {Array|null|undefined}     dimensions
 * @param {Function}                 toCanvas   – (point) => {x, y}
 * @param {number}                   scale
 * @param {object}                   [interaction]
 */
export function renderDimensions(ctx, dimensions, toCanvas, scale, interaction = {}) {
  if (!dimensions || !Array.isArray(dimensions) || dimensions.length === 0) return;

  const { hoveredIndex = null, selectedIndices = new Set() } = interaction;

  ctx.save();
  ctx.textBaseline = 'middle';
  ctx.textAlign = 'center';

  for (let i = 0; i < dimensions.length; i++) {
    const dim = dimensions[i];
    if (!dim) continue;

    // Safely extract position
    const pos = dim.position;
    if (!pos || typeof pos.x !== 'number' || typeof pos.y !== 'number') continue;

    const pt = toCanvas(pos);
    const label = dim.raw_text || String(dim.value?.nominal ?? '');
    if (!label) continue;

    const isSelected = selectedIndices.has(i);
    const isHovered = i === hoveredIndex;

    const style = isSelected ? HIGHLIGHT.selected
      : isHovered ? HIGHLIGHT.hovered
      : BASE_STYLE;

    const fontSize = Math.max(10, Math.min(14, 12 * scale));
    ctx.font = `600 ${fontSize}px monospace`;

    const metrics = ctx.measureText(label);
    const padX = 4;
    const padY = 3;
    const boxW = metrics.width + padX * 2;
    const boxH = fontSize + padY * 2;

    // Background pill
    ctx.fillStyle = style.bg;
    ctx.strokeStyle = style.border;
    ctx.lineWidth = isSelected ? 2 : 1;
    ctx.beginPath();
    roundRect(ctx, pt.x - boxW / 2, pt.y - boxH / 2, boxW, boxH, 3);
    ctx.fill();
    ctx.stroke();

    // Text
    ctx.fillStyle = style.text;
    ctx.fillText(label, pt.x, pt.y);
  }

  ctx.restore();
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

/**
 * Hit-test a canvas point against dimension labels.
 * Returns the index of the hit dimension, or -1.
 */
export function hitTestDimension(dimensions, toCanvas, canvasX, canvasY, threshold = 16) {
  if (!dimensions || !Array.isArray(dimensions)) return -1;

  for (let i = 0; i < dimensions.length; i++) {
    const dim = dimensions[i];
    if (!dim?.position || typeof dim.position.x !== 'number' || typeof dim.position.y !== 'number') continue;

    const pt = toCanvas(dim.position);
    if (Math.abs(canvasX - pt.x) < threshold && Math.abs(canvasY - pt.y) < threshold) {
      return i;
    }
  }

  return -1;
}
