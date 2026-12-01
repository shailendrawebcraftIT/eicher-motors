/**
 * Line renderer with selection/hover highlight support.
 *
 * Data shape per line:
 *   { p1: {x,y}, p2: {x,y}, color: [r,g,b], width, style, dashes }
 *
 * Highlight colours:
 *   selected  → #3b82f6  (blue),  stroke 2×
 *   hovered   → #fbbf24  (yellow)
 */

const HIGHLIGHT = {
  selected: { color: '#3b82f6', widthMultiplier: 2 },
  hovered:  { color: '#fbbf24', widthMultiplier: 1 },
};

const STYLE_DASHES = {
  hidden: [6, 4],
  center: [12, 3, 3, 3],
};

function parseDashes(dashStr) {
  if (!dashStr || dashStr === '[] 0') return [];
  const match = dashStr.match(/\[([\d.,\s]*)\]/);
  if (!match) return [];
  const nums = match[1].split(',').map(Number).filter((n) => !isNaN(n) && n > 0);
  return nums;
}

function resolveStyle(line, scale) {
  // Base colour from data
  const [r, g, b] = line.color || [0, 0, 0];
  const baseColor = `rgb(${Math.round(r * 255)}, ${Math.round(g * 255)}, ${Math.round(b * 255)})`;
  const baseWidth = Math.max((line.width || 1) * scale, 0.5);

  // Dash pattern – explicit dashes field takes priority, then style keyword
  let dashes = parseDashes(line.dashes);
  if (dashes.length === 0 && STYLE_DASHES[line.style]) {
    dashes = STYLE_DASHES[line.style];
  }

  return { baseColor, baseWidth, dashes };
}

/**
 * Render a batch of lines onto a canvas 2d context.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {Array}  lines          – geometry array
 * @param {Function} toCanvas     – (point) => {x, y} in canvas coords
 * @param {number}   scale        – current world→canvas scale factor
 * @param {object}   [interaction] – { hoveredIndex: number|null, selectedIndices: Set<number> }
 */
export function renderLines(ctx, lines, toCanvas, scale, interaction = {}) {
  if (!lines || lines.length === 0) return;

  const { hoveredIndex = null, selectedIndices = new Set() } = interaction;

  // --- Pass 1: base lines (skip highlighted – they go on top) ---
  ctx.save();
  for (let i = 0; i < lines.length; i++) {
    if (selectedIndices.has(i) || i === hoveredIndex) continue;
    drawLine(ctx, lines[i], toCanvas, scale, null);
  }
  ctx.restore();

  // --- Pass 2: hovered (below selection, above base) ---
  if (hoveredIndex != null && !selectedIndices.has(hoveredIndex) && lines[hoveredIndex]) {
    ctx.save();
    drawLine(ctx, lines[hoveredIndex], toCanvas, scale, HIGHLIGHT.hovered);
    ctx.restore();
  }

  // --- Pass 3: selected (topmost) ---
  if (selectedIndices.size > 0) {
    ctx.save();
    for (const idx of selectedIndices) {
      if (idx >= 0 && idx < lines.length) {
        drawLine(ctx, lines[idx], toCanvas, scale, HIGHLIGHT.selected);
      }
    }
    ctx.restore();
  }
}

function drawLine(ctx, line, toCanvas, scale, highlight) {
  const a = toCanvas(line.p1);
  const b = toCanvas(line.p2);
  const { baseColor, baseWidth, dashes } = resolveStyle(line, scale);

  const color = highlight ? highlight.color : baseColor;
  const width = highlight ? baseWidth * highlight.widthMultiplier : baseWidth;

  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dashes.map((d) => d * scale));
  ctx.moveTo(a.x, a.y);
  ctx.lineTo(b.x, b.y);
  ctx.stroke();
  ctx.setLineDash([]);
}

/**
 * Hit-test a canvas point against lines.
 * Returns the index of the closest line within `threshold` pixels, or -1.
 */
export function hitTestLine(lines, toCanvas, canvasX, canvasY, threshold = 6) {
  if (!lines) return -1;

  let closest = -1;
  let closestDist = threshold;

  for (let i = 0; i < lines.length; i++) {
    const a = toCanvas(lines[i].p1);
    const b = toCanvas(lines[i].p2);
    const dist = pointToSegmentDist(canvasX, canvasY, a.x, a.y, b.x, b.y);
    if (dist < closestDist) {
      closestDist = dist;
      closest = i;
    }
  }

  return closest;
}

function pointToSegmentDist(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const lenSq = dx * dx + dy * dy;
  if (lenSq === 0) return Math.hypot(px - ax, py - ay);
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}
