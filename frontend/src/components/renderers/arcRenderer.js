/**
 * Arc (cubic Bézier) renderer with selection/hover highlight support.
 *
 * Data shape per arc:
 *   { p1: {x,y}, c1: {x,y}, c2: {x,y}, p2: {x,y}, color: [r,g,b], width, style, dashes }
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

function resolveStyle(arc, scale) {
  const [r, g, b] = arc.color || [0, 0, 0];
  const baseColor = `rgb(${Math.round(r * 255)}, ${Math.round(g * 255)}, ${Math.round(b * 255)})`;
  const baseWidth = Math.max((arc.width || 1) * scale, 0.5);

  let dashes = parseDashes(arc.dashes);
  if (dashes.length === 0 && STYLE_DASHES[arc.style]) {
    dashes = STYLE_DASHES[arc.style];
  }

  return { baseColor, baseWidth, dashes };
}

/**
 * Render a batch of arcs onto a canvas 2d context.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {Array}  arcs           – geometry array
 * @param {Function} toCanvas     – (point) => {x, y} in canvas coords
 * @param {number}   scale        – current world→canvas scale factor
 * @param {object}   [interaction] – { hoveredIndex: number|null, selectedIndices: Set<number> }
 */
export function renderArcs(ctx, arcs, toCanvas, scale, interaction = {}) {
  if (!arcs || arcs.length === 0) return;

  const { hoveredIndex = null, selectedIndices = new Set() } = interaction;

  // --- Pass 1: base arcs ---
  ctx.save();
  for (let i = 0; i < arcs.length; i++) {
    if (selectedIndices.has(i) || i === hoveredIndex) continue;
    drawArc(ctx, arcs[i], toCanvas, scale, null);
  }
  ctx.restore();

  // --- Pass 2: hovered ---
  if (hoveredIndex != null && !selectedIndices.has(hoveredIndex) && arcs[hoveredIndex]) {
    ctx.save();
    drawArc(ctx, arcs[hoveredIndex], toCanvas, scale, HIGHLIGHT.hovered);
    ctx.restore();
  }

  // --- Pass 3: selected ---
  if (selectedIndices.size > 0) {
    ctx.save();
    for (const idx of selectedIndices) {
      if (idx >= 0 && idx < arcs.length) {
        drawArc(ctx, arcs[idx], toCanvas, scale, HIGHLIGHT.selected);
      }
    }
    ctx.restore();
  }
}

function drawArc(ctx, arc, toCanvas, scale, highlight) {
  const p1 = toCanvas(arc.p1);
  const c1 = toCanvas(arc.c1);
  const c2 = toCanvas(arc.c2);
  const p2 = toCanvas(arc.p2);
  const { baseColor, baseWidth, dashes } = resolveStyle(arc, scale);

  const color = highlight ? highlight.color : baseColor;
  const width = highlight ? baseWidth * highlight.widthMultiplier : baseWidth;

  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dashes.map((d) => d * scale));
  ctx.moveTo(p1.x, p1.y);
  ctx.bezierCurveTo(c1.x, c1.y, c2.x, c2.y, p2.x, p2.y);
  ctx.stroke();
  ctx.setLineDash([]);
}

/**
 * Hit-test a canvas point against arcs.
 * Approximates each cubic Bézier as a polyline for distance checks.
 * Returns the index of the closest arc within `threshold` pixels, or -1.
 */
export function hitTestArc(arcs, toCanvas, canvasX, canvasY, threshold = 6) {
  if (!arcs) return -1;

  let closest = -1;
  let closestDist = threshold;

  for (let i = 0; i < arcs.length; i++) {
    const dist = distToBezier(arcs[i], toCanvas, canvasX, canvasY);
    if (dist < closestDist) {
      closestDist = dist;
      closest = i;
    }
  }

  return closest;
}

// Sample the cubic Bézier at N points and find min distance to (px, py)
const SAMPLE_COUNT = 20;

function distToBezier(arc, toCanvas, px, py) {
  const p1 = toCanvas(arc.p1);
  const c1 = toCanvas(arc.c1);
  const c2 = toCanvas(arc.c2);
  const p2 = toCanvas(arc.p2);

  let minDist = Infinity;

  for (let s = 0; s <= SAMPLE_COUNT; s++) {
    const t = s / SAMPLE_COUNT;
    const it = 1 - t;
    const x = it * it * it * p1.x + 3 * it * it * t * c1.x + 3 * it * t * t * c2.x + t * t * t * p2.x;
    const y = it * it * it * p1.y + 3 * it * it * t * c1.y + 3 * it * t * t * c2.y + t * t * t * p2.y;
    const d = Math.hypot(px - x, py - y);
    if (d < minDist) minDist = d;
  }

  return minDist;
}
