import type { MapMeta } from './transform';
import type { EditOp } from './editOps';

export interface SavedMap extends MapMeta { can_resume: boolean; }

export interface NamedPose { name: string; x: number; y: number; yaw: number; }

/** Import lines and pose definitions, kept apart so each can be copied on its own. */
export interface CodeSnippet { imports: string; code: string; }

let clientId: string | null = null;
/** Set by useLive from the WebSocket hello; sent with every request for the control lock. */
export const setClientId = (id: string | null) => { clientId = id; };

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (clientId) headers['X-Client-Id'] = clientId;
  const res = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail: unknown = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not JSON */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export interface Pose { x: number; y: number; yaw: number; }
export type Mode = 'mapping' | 'localize';
export type Target = 'robot' | 'sim';
export type Odom = 'fast' | 'kiss';
export interface Profile {
  mode: Mode;
  target: Target;
  odom: Odom | null;
  map_name: string | null;
  start_pose?: Pose;
}
export type ProcState = 'idle' | 'running' | 'stopping' | 'failed';
export interface ProcStatus { state: ProcState; profile: Profile | null; started: number | null; error: string | null; }
export type NavState = 'idle' | 'sending' | 'active' | 'succeeded' | 'aborted' | 'canceled' | 'rejected';
export interface NavStatus { state: NavState; goal: Pose | null; distance_remaining: number | null; }
export type HealthKey = 'scan' | 'odom' | 'tf' | 'map';
export interface RosSnapshot {
  robot: Pose | null;
  /** Laser points, flat [x0, y0, x1, y1, …] in map metres. */
  scan: number[];
  /** Seconds since each signal was last seen; null = never. */
  health: Record<HealthKey, number | null>;
  live_map: MapMeta | null;
  nav: NavStatus;
}
export interface LiveState {
  time: number;                 // server clock, seconds
  control: boolean;             // this tab holds control
  controlled: boolean;          // some tab holds control
  proc: ProcStatus;
  ros: RosSnapshot | null;      // null: server runs with --no-ros
}
export interface SystemInfo { ros: boolean; can0: 'up' | 'down' | 'missing' | 'unknown'; }
export interface SaveResult { map: MapMeta; posegraph: boolean; warning: string | null; }
export interface EditPreview { meta: MapMeta; png: string; poses: NamedPose[]; poses_error?: string | null; }
export interface EditSaved { map: MapMeta; poses: number; }

const enc = encodeURIComponent;
const base = (map: string) => `/api/maps/${enc(map)}`;

export const api = {
  maps: () => call<SavedMap[]>('GET', '/api/maps'),
  imageUrl: (m: MapMeta) => `${base(m.name)}/image.png?v=${m.mtime}`,
  thumbUrl: (m: MapMeta) => `${base(m.name)}/thumb.png?v=${m.mtime}`,
  poses: (map: string) =>
    call<{ frame_id: string; poses: NamedPose[] }>('GET', `${base(map)}/poses`).then((r) => r.poses),
  putPose: (map: string, p: NamedPose, create = false) =>
    call<NamedPose>('PUT', `${base(map)}/poses/${enc(p.name)}${create ? '?create=true' : ''}`, { x: p.x, y: p.y, yaw: p.yaw }),
  deletePose: (map: string, name: string) => call<void>('DELETE', `${base(map)}/poses/${enc(name)}`),
  renamePose: (map: string, name: string, newName: string) =>
    call<NamedPose>('POST', `${base(map)}/poses/${enc(name)}/rename`, { new_name: newName }),
  code: (map: string, pose?: string) =>
    call<CodeSnippet>('GET', `${base(map)}/code${pose ? `?pose=${enc(pose)}` : ''}`),
  editPreview: (map: string, ops: EditOp[]) =>
    call<EditPreview>('POST', `${base(map)}/edit/preview`, { ops }),
  editSave: (map: string, body: { ops: EditOp[]; new_name: string; carry_poses: boolean }) =>
    call<EditSaved>('POST', `${base(map)}/edit/save`, body),
  system: () => call<SystemInfo>('GET', '/api/system'),
  startProc: (p: Profile) => call<ProcStatus>('POST', '/api/procs/start', p),
  stopProc: () => call<ProcStatus>('POST', '/api/procs/stop'),
  stopAll: () => call<ProcStatus>('POST', '/api/stop_all'),
  liveMapUrl: (version: number) => `/api/live/map.png?v=${version}`,
  saveLiveMap: (name: string) => call<SaveResult>('POST', '/api/live/save', { name }),
  initialPose: (p: Pose) => call<Pose>('POST', '/api/nav/initial_pose', { x: p.x, y: p.y, yaw: p.yaw }),
  goTo: (p: Pose) => call<NavStatus>('POST', '/api/nav/goal', { x: p.x, y: p.y, yaw: p.yaw }),
  cancelNav: () => call<{ ok: boolean }>('POST', '/api/nav/cancel'),
  markRobotHere: (map: string, name: string, create: boolean) =>
    call<NamedPose>('POST', `${base(map)}/poses/${enc(name)}/from_robot${create ? '?create=true' : ''}`),
};

export const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));
