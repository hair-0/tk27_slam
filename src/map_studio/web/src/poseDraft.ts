import type { NamedPose } from './api';
import { POSE_NAME } from './transform';

/** Form state for one pose; `original` is the name being edited (null = new). */
export interface Draft { name: string; x: string; y: string; yawDeg: string; original: string | null; }

export function draftFromPose(p: NamedPose, isNew: boolean): Draft {
  return {
    name: p.name,
    x: p.x.toFixed(3),
    y: p.y.toFixed(3),
    yawDeg: ((p.yaw * 180) / Math.PI).toFixed(1),
    original: isNew ? null : p.name,
  };
}

export function parseDraft(d: Draft, existing: string[]): { pose: NamedPose } | { error: string } {
  const name = d.name.trim();
  if (!POSE_NAME.test(name)) return { error: 'Name: letters, digits and _ only (e.g. kitchen_table)' };
  if (name !== d.original && existing.includes(name)) return { error: `A pose named “${name}” already exists` };
  const [x, y, yawDeg] = [d.x, d.y, d.yawDeg].map((s) => (s.trim() === '' ? NaN : Number(s)));
  if (![x, y, yawDeg].every(Number.isFinite)) return { error: 'x, y and yaw must be numbers' };
  return { pose: { name, x, y, yaw: (yawDeg * Math.PI) / 180 } };
}

/** Where to preview the draft on the map: null unless x, y and yaw all parse as finite numbers. */
export function draftPreview(d: Draft): { x: number; y: number; yaw: number } | null {
  const [x, y, yawDeg] = [d.x, d.y, d.yawDeg].map((s) => (s.trim() === '' ? NaN : Number(s)));
  if (![x, y, yawDeg].every(Number.isFinite)) return null;
  return { x, y, yaw: (yawDeg * Math.PI) / 180 };
}
