import { describe, expect, it } from 'vitest';
import {
  MapMeta, POSE_NAME, View, carryView, centerOn, dragYaw, fitView, pixelToScreen, pixelToWorld, screenToPixel,
  worldToPixel, zoomAt,
} from './transform';

const m: MapMeta = { name: 't', width: 4, height: 3, resolution: 0.05, origin: [-1, -2, 0], mtime: 0 };

describe('map transforms', () => {
  it('bottom-left image corner is the nav2 origin', () => {
    expect(pixelToWorld(m, { x: 0, y: 3 })).toEqual({ x: -1, y: -2 });
  });
  it('top-left image corner is origin + height * resolution in y', () => {
    const w = pixelToWorld(m, { x: 0, y: 0 });
    expect(w.x).toBeCloseTo(-1);
    expect(w.y).toBeCloseTo(-1.85);
  });
  it('world and pixel round-trip', () => {
    const w = pixelToWorld(m, worldToPixel(m, { x: -0.93, y: -1.9 }));
    expect(w.x).toBeCloseTo(-0.93);
    expect(w.y).toBeCloseTo(-1.9);
  });
  it('zoomAt keeps the point under the cursor fixed', () => {
    const v = { scale: 2, tx: 10, ty: 20 };
    const s = { x: 50, y: 40 };
    const before = screenToPixel(v, s);
    const after = screenToPixel(zoomAt(v, s, 1.5), s);
    expect(after.x).toBeCloseTo(before.x);
    expect(after.y).toBeCloseTo(before.y);
  });
  it('fitView puts the whole map inside the viewport', () => {
    const v = fitView(m, 400, 300);
    const tl = pixelToScreen(v, { x: 0, y: 0 });
    const br = pixelToScreen(v, { x: m.width, y: m.height });
    expect(tl.x).toBeGreaterThanOrEqual(0);
    expect(tl.y).toBeGreaterThanOrEqual(0);
    expect(br.x).toBeLessThanOrEqual(400);
    expect(br.y).toBeLessThanOrEqual(300);
  });
  it('dragging up on screen means yaw +90 degrees', () => {
    const a = pixelToWorld(m, { x: 2, y: 2 });
    const b = pixelToWorld(m, { x: 2, y: 1 });
    expect(dragYaw(a, b)).toBeCloseTo(Math.PI / 2);
  });
  it('pose name rule matches the server', () => {
    expect(POSE_NAME.test('table_scan_1')).toBe(true);
    expect(POSE_NAME.test('bad-name')).toBe(false);
    expect(POSE_NAME.test('')).toBe(false);
  });
  it('carryView keeps world points on the same screen spot as the map grows', () => {
    const prev: MapMeta = { name: 'live', width: 10, height: 10, resolution: 0.1, origin: [0, 0, 0], mtime: 1 };
    const next: MapMeta = { ...prev, width: 30, height: 25, origin: [-1, -0.5, 0], mtime: 2 };
    const v: View = { scale: 3, tx: 40, ty: 15 };
    const c = carryView(prev, next, v);
    for (const w of [{ x: 0, y: 0 }, { x: 0.7, y: 0.2 }, { x: -0.3, y: 1 }]) {
      const a = pixelToScreen(v, worldToPixel(prev, w));
      const b = pixelToScreen(c, worldToPixel(next, w));
      expect(b.x).toBeCloseTo(a.x);
      expect(b.y).toBeCloseTo(a.y);
    }
  });

  it('carryView survives a resolution change', () => {
    const prev: MapMeta = { name: 'live', width: 10, height: 10, resolution: 0.1, origin: [0, 0, 0], mtime: 1 };
    const next: MapMeta = { ...prev, width: 20, height: 20, resolution: 0.05, mtime: 2 };
    const v: View = { scale: 2, tx: 5, ty: 7 };
    const c = carryView(prev, next, v);
    const w = { x: 0.4, y: 0.6 };
    const a = pixelToScreen(v, worldToPixel(prev, w));
    const b = pixelToScreen(c, worldToPixel(next, w));
    expect(b.x).toBeCloseTo(a.x);
    expect(b.y).toBeCloseTo(a.y);
  });

  it('centerOn puts the point in the middle at the same zoom', () => {
    const m: MapMeta = { name: 'm', width: 100, height: 50, resolution: 0.05, origin: [-1, -2, 0], mtime: 0 };
    const v = centerOn(m, { scale: 2, tx: 0, ty: 0 }, 200, 100, { x: 0.5, y: -0.5 });
    const s = pixelToScreen(v, worldToPixel(m, { x: 0.5, y: -0.5 }));
    expect(v.scale).toBe(2);
    expect(s.x).toBeCloseTo(100);
    expect(s.y).toBeCloseTo(50);
  });
});
