export interface MapMeta {
  name: string;
  width: number;
  height: number;
  resolution: number;
  origin: [number, number, number];
  mtime: number;
}
export interface Pt { x: number; y: number; }
/** Pan/zoom state: screen = imagePixel * scale + (tx, ty). */
export interface View { scale: number; tx: number; ty: number; }

// Image pixel coords are continuous: (0, 0) is the top-left corner of the
// top-left pixel. nav2's origin is the bottom-left corner of the image.
export function pixelToWorld(m: MapMeta, p: Pt): Pt {
  return { x: m.origin[0] + p.x * m.resolution, y: m.origin[1] + (m.height - p.y) * m.resolution };
}

export function worldToPixel(m: MapMeta, w: Pt): Pt {
  return { x: (w.x - m.origin[0]) / m.resolution, y: m.height - (w.y - m.origin[1]) / m.resolution };
}

export function screenToPixel(v: View, s: Pt): Pt {
  return { x: (s.x - v.tx) / v.scale, y: (s.y - v.ty) / v.scale };
}

export function pixelToScreen(v: View, p: Pt): Pt {
  return { x: p.x * v.scale + v.tx, y: p.y * v.scale + v.ty };
}

/** Zoom by `factor`, keeping screen point `s` over the same map point. */
export function zoomAt(v: View, s: Pt, factor: number): View {
  const scale = Math.min(64, Math.max(0.05, v.scale * factor));
  const k = scale / v.scale;
  return { scale, tx: s.x - (s.x - v.tx) * k, ty: s.y - (s.y - v.ty) * k };
}

/** Fit the whole map into a w x h viewport, centred. */
export function fitView(m: MapMeta, w: number, h: number): View {
  const scale = Math.min(w / m.width, h / m.height) * 0.95;
  return { scale, tx: (w - m.width * scale) / 2, ty: (h - m.height * scale) / 2 };
}

/** View after the map image changes from prev to next (live /map growing): every
 *  world point stays on the same screen point. */
export function carryView(prev: MapMeta, next: MapMeta, v: View): View {
  const corner = worldToPixel(next, pixelToWorld(prev, { x: 0, y: 0 }));
  const scale = (v.scale * next.resolution) / prev.resolution;
  return { scale, tx: v.tx - corner.x * scale, ty: v.ty - corner.y * scale };
}

/** Same zoom, with world point w in the middle of a width x height viewport. */
export function centerOn(m: MapMeta, v: View, width: number, height: number, w: Pt): View {
  const p = worldToPixel(m, w);
  return { scale: v.scale, tx: width / 2 - p.x * v.scale, ty: height / 2 - p.y * v.scale };
}

/** Heading of a drag from a to b, both in world coords (radians, CCW from +x). */
export function dragYaw(a: Pt, b: Pt): number {
  return Math.atan2(b.y - a.y, b.x - a.x);
}

/** Same rule as map_studio/names.py check_pose_name. */
export const POSE_NAME = /^[A-Za-z0-9_]{1,64}$/;
