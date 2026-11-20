import type { CellValue, EditOp, IPt } from './editOps';

/** The editor's tools, keys and stroke rules (spec §4.2 "Editor interaction"). Pure: no React. */
export type Tool = 'brush' | 'eraser' | 'restore' | 'line' | 'rect' | 'crop' | 'align' | 'pan';
export type Group = 'Draw' | 'Map' | 'View';
export interface ToolInfo { id: Tool; label: string; key: string; icon: string; group: Group; hint: string; }

export const TOOLS: ToolInfo[] = [
  { id: 'brush', label: 'Brush', key: 'B', icon: '✎', group: 'Draw',
    hint: 'Left-drag paints the left value, right-drag the right one. Shift+click: straight stroke from the last one.' },
  { id: 'eraser', label: 'Eraser', key: 'E', icon: '⌫', group: 'Draw', hint: 'Drag to make cells free.' },
  { id: 'restore', label: 'Restore', key: 'O', icon: '↺', group: 'Draw',
    hint: 'Drag to bring back the original map under the brush.' },
  { id: 'line', label: 'Line', key: 'L', icon: '╱', group: 'Draw', hint: 'Drag from one end to the other.' },
  { id: 'rect', label: 'Rectangle', key: 'R', icon: '▭', group: 'Draw', hint: 'Drag from one corner to the other. R again: filled / hollow (frame as thick as the size).' },
  { id: 'crop', label: 'Crop', key: 'C', icon: '✂', group: 'Map', hint: 'Drag the box to keep.' },
  { id: 'align', label: 'Align wall', key: 'A', icon: '∠', group: 'Map',
    hint: 'Drag along a wall: the map turns so that wall lies on the nearest axis.' },
  { id: 'pan', label: 'Pan', key: 'H', icon: '✋', group: 'View',
    hint: 'Drag to move the map; wheel to zoom. With any tool: hold Space, Ctrl+right-drag or middle-drag.' },
];

/** Tools that paint along the dragged path with a round brush. */
export const BRUSHES: Tool[] = ['brush', 'eraser', 'restore'];

export const VALUE_KEYS: Record<string, CellValue> = { 1: 'occupied', 2: 'free', 3: 'unknown' };

/** Left- and right-button paint values. */
export interface Swatches { left: CellValue; right: CellValue; }
export type Button = 'left' | 'right';

export const MIN_SIZE = 1;
export const MAX_SIZE = 41;
export const SIZE_STEP = 2;        // brush diameters stay odd, so the brush has a centre cell
export const clampSize = (n: number): number => Math.min(MAX_SIZE, Math.max(MIN_SIZE, Math.round(n) || MIN_SIZE));
/** Brush radius in cells for a brush size (diameter) in cells. */
export const brushRadius = (size: number): number => Math.floor(clampSize(size) / 2);
/** Brush radius of a Line of this width: the server draws (width - 1) // 2 (map_edit.py). */
export const lineRadius = (size: number): number => Math.floor((clampSize(size) - 1) / 2);

/** The op a finished drag makes with a drawing tool; crop/align/pan make none here. */
/** The op a finished drag makes; a hollow Rectangle is a frame as thick as the size. */
export function strokeOp(
  tool: Tool, button: Button, sw: Swatches, size: number, cells: IPt[], hollow = false,
): EditOp | null {
  if (cells.length === 0) return null;
  const value = button === 'left' ? sw.left : sw.right;
  const a = cells[0];
  const b = cells[cells.length - 1];
  switch (tool) {
    case 'brush': return { op: 'paint', value, radius: brushRadius(size), points: cells };
    case 'eraser': return { op: 'paint', value: 'free', radius: brushRadius(size), points: cells };
    case 'restore': return { op: 'restore', radius: brushRadius(size), points: cells };
    case 'line': return { op: 'line', value, width: clampSize(size), from: a, to: b };
    case 'rect': return hollow ? { op: 'rect', value, from: a, to: b, width: clampSize(size) } : { op: 'rect', value, from: a, to: b };
    default: return null;
  }
}

export type KeyAction =
  | { kind: 'tool'; tool: Tool }
  | { kind: 'value'; value: CellValue }
  | { kind: 'swap' }
  | { kind: 'size'; delta: number }
  | { kind: 'undo' }
  | { kind: 'redo' }
  | { kind: 'help' }
  | { kind: 'original'; down: boolean }
  | { kind: 'panHold'; down: boolean };

export interface KeyLike {
  key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean;
  repeat?: boolean;   // KeyboardEvent.repeat: the key is auto-repeating while held
}

/** What a key press (down) or release (!down) does in the editor; null = not an editor key.
 *  AltGr (Ctrl+Alt on Windows) and Option (Alt on Mac) produce symbols, so the symbol keys
 *  accept Alt; Ctrl or Meta without Alt is a real chord and is refused. */
export function keyAction(e: KeyLike, down: boolean): KeyAction | null {
  if (!down) {
    // A hold always ends, whatever modifiers are held now.
    if (e.key === '\\') return { kind: 'original', down: false };
    if (e.key === ' ') return { kind: 'panHold', down: false };
    return null;
  }
  const symbolsOk = !(e.ctrlKey || e.metaKey) || e.altKey;
  if (e.key === '\\') return e.repeat || !symbolsOk ? null : { kind: 'original', down: true };
  if (e.key === '[' || e.key === ']' || e.key === '?') {
    if (!symbolsOk) return null;
    if (e.key === '?') return e.repeat ? null : { kind: 'help' };
    return { kind: 'size', delta: e.key === '[' ? -SIZE_STEP : SIZE_STEP };   // repeat resizes
  }
  if (e.repeat) return null;
  if (e.key === ' ') return e.ctrlKey || e.metaKey || e.altKey ? null : { kind: 'panHold', down: true };
  const key = e.key.toLowerCase();
  if (e.ctrlKey || e.metaKey) {
    if (key === 'z') return e.shiftKey ? { kind: 'redo' } : { kind: 'undo' };
    if (key === 'y') return { kind: 'redo' };
    return null;
  }
  if (e.altKey) return null;
  if (Object.prototype.hasOwnProperty.call(VALUE_KEYS, e.key)) return { kind: 'value', value: VALUE_KEYS[e.key] };
  if (key === 'x') return { kind: 'swap' };
  const tool = TOOLS.find((t) => t.key.toLowerCase() === key);
  return tool ? { kind: 'tool', tool: tool.id } : null;
}
