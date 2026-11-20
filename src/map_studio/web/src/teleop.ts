export type DriveKey = 'fwd' | 'back' | 'left' | 'right';

const KEYS: Record<string, DriveKey> = {
  w: 'fwd', ArrowUp: 'fwd', s: 'back', ArrowDown: 'back',
  a: 'left', ArrowLeft: 'left', d: 'right', ArrowRight: 'right',
};

/** Speed limits (m/s, rad/s). The backend clamps to the same maxima (safety.py). */
export const LIMITS = { linMax: 0.5, angMax: 1.0, linDefault: 0.2, angDefault: 0.5 };

export function keyOf(e: { key: string }): DriveKey | null {
  return KEYS[e.key.length === 1 ? e.key.toLowerCase() : e.key] ?? null;
}

/** Velocity for the held keys; left turns counter-clockwise (+wz), opposite keys cancel. */
export function driveFromKeys(held: ReadonlySet<DriveKey>, lin: number, ang: number): { vx: number; wz: number } {
  const f = (held.has('fwd') ? 1 : 0) - (held.has('back') ? 1 : 0);
  const t = (held.has('left') ? 1 : 0) - (held.has('right') ? 1 : 0);
  return { vx: f * lin + 0, wz: t * ang + 0 };   // + 0 turns -0 into 0
}

interface KeyEv { key: string; ctrlKey?: boolean; metaKey?: boolean; altKey?: boolean }

/** keyOf, but null when Ctrl/Cmd/Alt is held (browser shortcuts must not drive the robot). */
export function isDriveKeyEvent(e: KeyEv): DriveKey | null {
  return e.ctrlKey || e.metaKey || e.altKey ? null : keyOf(e);
}

/** Pressing a modifier releases everything (keyup is unreliable while one is held). */
export const isModifierKey = (e: { key: string }) => ['Control', 'Meta', 'Alt'].includes(e.key);
