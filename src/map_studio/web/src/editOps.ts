import type { Pt } from './transform';

/** Edit ops as the server applies them (map_studio/map_edit.py). Points are
 *  [col, row] cell indices into the image as it is at that op; row 0 is the top. */
export type CellValue = 'free' | 'occupied' | 'unknown';
export type IPt = [number, number];
export type EditOp =
  | { op: 'paint'; value: CellValue; radius: number; points: IPt[] }
  | { op: 'restore'; radius: number; points: IPt[] }
  | { op: 'line'; value: CellValue; width: number; from: IPt; to: IPt }
  | { op: 'rect'; value: CellValue; from: IPt; to: IPt; width?: number }   // width: hollow frame
  | { op: 'crop'; from: IPt; to: IPt }
  | { op: 'rotate'; degrees: number };

/** The applied ops, and the undone ones in redo order (next to redo first). */
export interface History { ops: EditOp[]; redo: EditOp[]; }
export const emptyHistory: History = { ops: [], redo: [] };

export const push = (h: History, op: EditOp): History => ({ ops: [...h.ops, op], redo: [] });

export const undo = (h: History): History =>
  h.ops.length === 0 ? h : { ops: h.ops.slice(0, -1), redo: [h.ops[h.ops.length - 1], ...h.redo] };

export const redo = (h: History): History =>
  h.redo.length === 0 ? h : { ops: [...h.ops, h.redo[0]], redo: h.redo.slice(1) };

/** Cell under a continuous image point (MapCanvas pixel coords). */
export const cell = (p: Pt): IPt => [Math.floor(p.x), Math.floor(p.y)];

export const cellCentre = (c: IPt): Pt => ({ x: c[0] + 0.5, y: c[1] + 0.5 });

/** Add a cell to a brush stroke unless the pointer is still on the last one. */
export function appendCell(cells: IPt[], c: IPt): IPt[] {
  const last = cells[cells.length - 1];
  return last && last[0] === c[0] && last[1] === c[1] ? cells : [...cells, c];
}

/** Rotation (degrees, CCW) that turns the wall from a to b (world coords, y up)
 *  onto the nearest map axis. */
export function alignDegrees(a: Pt, b: Pt): number {
  const phi = (Math.atan2(b.y - a.y, b.x - a.x) * 180) / Math.PI;
  const d = Math.round(phi / 90) * 90 - phi;
  return Math.round(d * 100) / 100 || 0;   // || 0 turns -0 into 0
}
