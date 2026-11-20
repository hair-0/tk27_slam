import type { HealthKey, Mode, NavStatus, Odom, ProcStatus } from './api';

export type Level = 'ok' | 'warn' | 'bad' | 'off';
export const HEALTH_KEYS: HealthKey[] = ['scan', 'odom', 'tf', 'map'];
export const HEALTH_LABEL: Record<HealthKey, string> = { scan: 'scan', odom: 'odom', tf: 'TF', map: 'map' };

/** Dot colour for one signal. `mode` is the running profile's mode, null when idle (never red). */
export function healthLevel(key: HealthKey, age: number | null, mode: Mode | null): Level {
  if (key === 'map' && mode === 'localize' && age !== null) return 'ok'; // map_server publishes once
  const [okBelow, warnBelow] = key === 'map' ? [5, 15] : [1, 3];
  if (age !== null && age < okBelow) return 'ok';
  if (!mode) return 'off';
  if (age !== null && age < warnBelow) return 'warn';
  return 'bad';
}

const pad = (n: number) => String(n).padStart(2, '0');

export function formatDuration(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`;
}

const MODE_LABEL: Record<Mode, string> = { mapping: 'Mapping', localize: 'Localize' };

/** Top-bar text for the process state; `now` is the server's clock (LiveState.time). */
export function modeText(proc: ProcStatus, now: number): string {
  const p = proc.profile;
  if (proc.state === 'idle' || !p) return 'Idle';
  if (proc.state === 'failed') return `${MODE_LABEL[p.mode]} failed`;
  if (proc.state === 'stopping') return `Stopping ${p.mode}…`;
  const what = p.mode === 'localize' ? `Localize ${p.map_name}` : 'Mapping';
  return `${what} · ${p.target} · ${formatDuration(now - (proc.started ?? now))}`;
}

export function navText(nav: NavStatus): string {
  switch (nav.state) {
    case 'idle': return 'No goal';
    case 'sending': return 'Sending goal…';
    case 'active':
      return nav.distance_remaining === null ? 'Driving…' : `Driving… ${nav.distance_remaining.toFixed(1)} m to go`;
    case 'succeeded': return 'Arrived';
    case 'aborted': return 'Navigation failed (aborted by nav2)';
    case 'canceled': return 'Canceled';
    case 'rejected': return 'Goal rejected by nav2';
  }
}

/** What provides odometry for a running mapping profile. The sim has no
 *  odom choice: its sim base's EKF fuses the wheel odometry (spec §3.2). */
export function odomText(odom: Odom | null): string {
  if (odom === 'fast') return 'FAST-LIO2';
  if (odom === 'kiss') return 'KISS-ICP';
  return 'wheel odom (sim base)';
}
