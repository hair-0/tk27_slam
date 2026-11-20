import type { IPt } from './editOps';

// The brush footprint and the path between points, exactly as the server paints them
// (map_edit.py _disk / _line_cells / _brush_mask), so the stroke preview shows the real cells.

/** Half-width of the brush row dy cells from the centre, for dy = -r..r:
 *  the cells with dx² + dy² <= r² + r. */
export function diskHalfWidths(r: number): number[] {
  const out: number[] = [];
  for (let dy = -r; dy <= r; dy++) {
    let dx = 0;
    while ((dx + 1) * (dx + 1) + dy * dy <= r * r + r) dx++;
    out.push(dx);
  }
  return out;
}

/** Bresenham cells from a to b, both ends included. */
export function lineCells(a: IPt, b: IPt): IPt[] {
  let [x0, y0] = a;
  const [x1, y1] = b;
  const dx = Math.abs(x1 - x0);
  const dy = -Math.abs(y1 - y0);
  const sx = x0 < x1 ? 1 : -1;
  const sy = y0 < y1 ? 1 : -1;
  let err = dx + dy;
  const cells: IPt[] = [[x0, y0]];
  while (x0 !== x1 || y0 !== y1) {
    const e2 = 2 * err;
    if (e2 >= dy) { err += dy; x0 += sx; }
    if (e2 <= dx) { err += dx; y0 += sy; }
    cells.push([x0, y0]);
  }
  return cells;
}

/** Paints brush stamps of radius r into a canvas whose pixels are map cells. */
export function stamp(ctx: CanvasRenderingContext2D, cells: IPt[], r: number) {
  const half = diskHalfWidths(r);
  for (const [x, y] of cells) {
    half.forEach((dx, i) => ctx.fillRect(x - dx, y - r + i, 2 * dx + 1, 1));
  }
}

/** Stamps the stroke from points[from] to the end: each gap is walked cell by cell. */
export function stampPath(ctx: CanvasRenderingContext2D, points: IPt[], r: number, from = 0) {
  if (from === 0 && points.length) stamp(ctx, [points[0]], r);
  for (let i = Math.max(from, 1); i < points.length; i++) {
    stamp(ctx, lineCells(points[i - 1], points[i]).slice(1), r);
  }
}
