import { useEffect, useRef, useState } from 'react';
import type { NamedPose, Pose } from './api';
import {
  MapMeta, Pt, View, carryView, centerOn, dragYaw, fitView, pixelToScreen, pixelToWorld, screenToPixel,
  worldToPixel, zoomAt,
} from './transform';

export type ToolPhase = 'start' | 'move' | 'end' | 'cancel';
/** Which button started a tool drag, and whether Shift was held. */
export interface ToolPointer { button: 'left' | 'right'; shift: boolean; }
/** Shapes in image pixel coords drawn over the map; a path's width is in cells. */
export type Overlay =
  | { kind: 'path'; points: Pt[]; width: number; color: string }
  | { kind: 'rect'; a: Pt; b: Pt; color: string; fill: boolean }
  // An image whose pixels are map cells, drawn unsmoothed with its top-left at cell `at`.
  | { kind: 'cells'; image: CanvasImageSource; at: Pt; w: number; h: number; alpha: number };

interface Props {
  meta: MapMeta;
  imageUrl: string;
  poses?: NamedPose[];
  selected?: string | null;
  /** Unsaved pose to preview in green (e.g. the one being typed into the form). */
  pending?: Pose | null;
  /** When set, left-drag draws a pose (press = position, drag = heading) instead of panning. */
  onPoseDrawn?: (p: Pose) => void;
  onPoseClicked?: (name: string) => void;
  /** Robot pose in the map frame, drawn in purple. */
  robot?: Pose | null;
  /** Laser points, flat [x0, y0, x1, y1, …] in map metres, drawn as red dots. */
  scan?: number[];
  /** Current nav goal, drawn in orange. */
  goal?: Pose | null;
  /** Live map: when the image changes, keep the view on the same world point instead of refitting. */
  keepView?: boolean;
  /** Keep the robot in the middle of the view. */
  follow?: boolean;
  /** Editor tools: left- and right-drags report image pixel points (middle button, or panHold, pans). */
  onToolDrag?: (phase: ToolPhase, p: Pt, ptr: ToolPointer) => void;
  /** While true, every button pans and tools are off (editor: Space held). */
  panHold?: boolean;
  /** Pointer position in image pixel coords, or null when it leaves the canvas. */
  onHover?: (p: Pt | null) => void;
  /** Editor previews drawn over the map. */
  overlay?: Overlay[];
}

type Drag = { kind: 'pan'; last: Pt } | { kind: 'pose'; start: Pt; end: Pt } | { kind: 'tool'; button: 'left' | 'right'; shift: boolean };
/** A loaded image and the map meta it belongs to, so the two never mismatch for a frame. */
interface Shown { el: HTMLImageElement; meta: MapMeta; }

const HIT_PX = 12;

export function MapCanvas({
  meta, imageUrl, poses = [], selected = null, pending = null, onPoseDrawn, onPoseClicked,
  robot = null, scan, goal = null, keepView = false, follow = false, onToolDrag, panHold = false, onHover, overlay = [],
}: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const shownRef = useRef<Shown | null>(null);
  const metaRef = useRef(meta);
  const toolLastRef = useRef<Pt>({ x: 0, y: 0 });   // last pixel a tool stroke reached
  metaRef.current = meta;
  const [shown, setShown] = useState<Shown | null>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<View | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [cursor, setCursor] = useState<Pt | null>(null);

  useEffect(() => {
    if (!keepView) {
      shownRef.current = null;
      setShown(null);
      setView(null);
    }
    const m = metaRef.current;
    const el = new Image();
    el.onload = () => {
      const prev = shownRef.current;
      const next = { el, meta: m };
      shownRef.current = next;
      if (keepView && prev) setView((v) => (v ? carryView(prev.meta, m, v) : v));
      setShown(next);
    };
    el.src = imageUrl;
    return () => { el.onload = null; };
  }, [imageUrl, keepView]);

  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    ro.observe(wrapRef.current!);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (shown && size.w > 0 && size.h > 0 && !view) setView(fitView(shown.meta, size.w, size.h));
  }, [shown, size, view]);

  useEffect(() => {
    if (follow && robot && shown && size.w > 0) {
      setView((v) => v && centerOn(shown.meta, v, size.w, size.h, robot));
    }
    // Recentre when the robot moves, not on every new robot object. The deps are
    // the robot's x/y (not the object) so a new object with the same position does not re-run.
  }, [follow, robot?.x, robot?.y, shown, size]);

  // Wheel zoom; attached natively because React's onWheel is passive.
  useEffect(() => {
    const c = canvasRef.current!;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = c.getBoundingClientRect();
      setView((v) => v && zoomAt(v, { x: e.clientX - r.left, y: e.clientY - r.top }, Math.exp(-e.deltaY * 0.0015)));
    };
    c.addEventListener('wheel', onWheel, { passive: false });
    return () => c.removeEventListener('wheel', onWheel);
  }, []);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !shown || !view) return;
    const m = shown.meta;
    const dpr = window.devicePixelRatio || 1;
    c.width = Math.round(size.w * dpr);
    c.height = Math.round(size.h * dpr);
    const ctx = c.getContext('2d')!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = '#808080';
    ctx.fillRect(0, 0, size.w, size.h);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(shown.el, view.tx, view.ty, m.width * view.scale, m.height * view.scale);
    for (const o of overlay) drawOverlay(ctx, view, o);
    if (scan) {
      ctx.fillStyle = '#e03131';
      for (let i = 0; i + 1 < scan.length; i += 2) {
        const s = pixelToScreen(view, worldToPixel(m, { x: scan[i], y: scan[i + 1] }));
        ctx.fillRect(s.x - 1.5, s.y - 1.5, 3, 3);
      }
    }
    for (const p of poses) drawPose(ctx, view, m, p, p.name === selected ? '#d9480f' : '#1971c2');
    if (goal) drawPose(ctx, view, m, { name: 'goal', ...goal }, '#f08c00');
    if (robot) drawPose(ctx, view, m, { name: 'robot', ...robot }, '#9c36b5');
    if (pending) drawPose(ctx, view, m, { name: '', ...pending }, '#2f9e44');
    if (drag?.kind === 'pose') {
      drawPose(ctx, view, m, { name: '', ...drag.start, yaw: dragYaw(drag.start, drag.end) }, '#2f9e44');
    }
  }, [shown, view, size, poses, selected, pending, drag, robot, scan, goal, overlay]);

  const local = (e: React.PointerEvent): Pt => {
    const r = canvasRef.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const toWorld = (s: Pt) => pixelToWorld(shown!.meta, screenToPixel(view!, s));
  const hitPose = (s: Pt) =>
    poses.find((p) => {
      const q = pixelToScreen(view!, worldToPixel(shown!.meta, p));
      return Math.hypot(q.x - s.x, q.y - s.y) <= HIT_PX;
    })?.name ?? null;

  const onPointerDown = (e: React.PointerEvent) => {
    if (!view || !shown) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const s = local(e);
    const toolButton = onToolDrag && !panHold ? toolButtonOf(e) : null;
    if (toolButton && onToolDrag) {
      const ptr: ToolPointer = { button: toolButton, shift: e.shiftKey };
      setDrag({ kind: 'tool', ...ptr });
      toolLastRef.current = screenToPixel(view, s);
      onToolDrag('start', toolLastRef.current, ptr);
      return;
    }
    if (e.button === 0 && onPoseDrawn && !panHold) {
      const w = toWorld(s);
      setDrag({ kind: 'pose', start: w, end: w });
      return;
    }
    const hit = e.button === 0 && onPoseClicked ? hitPose(s) : null;
    if (hit) onPoseClicked!(hit);
    else setDrag({ kind: 'pan', last: s });
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!view || !shown) return;
    const s = local(e);
    setCursor(toWorld(s));
    onHover?.(screenToPixel(view, s));
    if (drag?.kind === 'pan') {
      setView({ ...view, tx: view.tx + s.x - drag.last.x, ty: view.ty + s.y - drag.last.y });
      setDrag({ kind: 'pan', last: s });
    } else if (drag?.kind === 'pose') {
      setDrag({ ...drag, end: toWorld(s) });
    } else if (drag?.kind === 'tool' && e.buttons === 0) {
      // No button held: the pointerup was missed (a context menu, Alt-Tab), so end the
      // stroke where it last was, not where the pointer came back.
      onToolDrag?.('end', toolLastRef.current, { button: drag.button, shift: drag.shift });
      setDrag(null);
    } else if (drag?.kind === 'tool') {
      toolLastRef.current = screenToPixel(view, s);
      onToolDrag?.('move', toolLastRef.current, { button: drag.button, shift: drag.shift });
    }
  };

  const onPointerUp = (e: React.PointerEvent) => {
    // pointerup fires only when the last pressed button is released, so it ends any tool stroke.
    if (drag?.kind === 'tool' && view) {
      onToolDrag?.('end', screenToPixel(view, local(e)), { button: drag.button, shift: drag.shift });
    }
    if (drag?.kind === 'pose' && onPoseDrawn) {
      const moved = Math.hypot(drag.end.x - drag.start.x, drag.end.y - drag.start.y) > 1e-6;
      onPoseDrawn({ x: drag.start.x, y: drag.start.y, yaw: moved ? dragYaw(drag.start, drag.end) : 0 });
    }
    setDrag(null);
  };

  const zoomCentre = (f: number) => view && setView(zoomAt(view, { x: size.w / 2, y: size.h / 2 }, f));

  return (
    <div className="canvas-wrap" ref={wrapRef}>
      <canvas
        ref={canvasRef}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={() => { if (drag?.kind === 'tool') onToolDrag?.('cancel', { x: 0, y: 0 }, { button: drag.button, shift: drag.shift }); setDrag(null); }}
        onPointerLeave={() => { setCursor(null); onHover?.(null); }}
        onContextMenu={(e) => e.preventDefault()}
        style={{ cursor: panHold ? (drag?.kind === 'pan' ? 'grabbing' : 'grab') : onPoseDrawn || onToolDrag ? 'crosshair' : drag?.kind === 'pan' ? 'grabbing' : 'grab' }}
      />
      <div className="canvas-hud">
        <button onClick={() => zoomCentre(1.25)} aria-label="Zoom in">+</button>
        <button onClick={() => zoomCentre(0.8)} aria-label="Zoom out">−</button>
        <button onClick={() => shown && setView(fitView(shown.meta, size.w, size.h))}>Fit</button>
        <span className="mono">{cursor ? `x ${cursor.x.toFixed(2)} m  y ${cursor.y.toFixed(2)} m` : ' '}</span>
      </div>
    </div>
  );
}

function drawPose(ctx: CanvasRenderingContext2D, view: View, meta: MapMeta, p: NamedPose, color: string) {
  const s = pixelToScreen(view, worldToPixel(meta, p));
  const len = 22;
  // World yaw is CCW with y up; screen y points down, hence the minus.
  const ex = s.x + Math.cos(p.yaw) * len;
  const ey = s.y - Math.sin(p.yaw) * len;
  const a = Math.atan2(ey - s.y, ex - s.x);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(s.x, s.y, 5, 0, 2 * Math.PI);
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(s.x, s.y);
  ctx.lineTo(ex, ey);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(ex, ey);
  ctx.lineTo(ex - 8 * Math.cos(a - 0.5), ey - 8 * Math.sin(a - 0.5));
  ctx.lineTo(ex - 8 * Math.cos(a + 0.5), ey - 8 * Math.sin(a + 0.5));
  ctx.closePath();
  ctx.fill();
  if (p.name) {
    ctx.font = '12px system-ui, sans-serif';
    ctx.lineWidth = 3;
    ctx.strokeStyle = '#fff';
    ctx.strokeText(p.name, s.x + 8, s.y - 8);
    ctx.fillText(p.name, s.x + 8, s.y - 8);
  }
}

/** Which tool button a press is: left, right, or null (pan) — the middle button and
 *  Ctrl+right-drag move the map with any tool. */
export function toolButtonOf(e: { button: number; ctrlKey: boolean }): 'left' | 'right' | null {
  if (e.button === 0) return 'left';
  if (e.button === 2 && !e.ctrlKey) return 'right';
  return null;
}

function drawOverlay(ctx: CanvasRenderingContext2D, view: View, o: Overlay) {
  ctx.save();
  if (o.kind === 'cells') {
    const s = pixelToScreen(view, o.at);
    ctx.imageSmoothingEnabled = false;
    ctx.globalAlpha = o.alpha;
    ctx.drawImage(o.image, s.x, s.y, o.w * view.scale, o.h * view.scale);
  } else if (o.kind === 'path') {
    ctx.strokeStyle = o.color;
    ctx.lineWidth = Math.max(2, o.width * view.scale);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.beginPath();
    o.points.forEach((p, i) => {
      const s = pixelToScreen(view, p);
      if (i === 0) ctx.moveTo(s.x, s.y);
      else ctx.lineTo(s.x, s.y);
    });
    if (o.points.length === 1) {      // a click: draw a dot
      const s = pixelToScreen(view, o.points[0]);
      ctx.lineTo(s.x + 0.01, s.y);
    }
    ctx.stroke();
  } else {
    const a = pixelToScreen(view, o.a);
    const b = pixelToScreen(view, o.b);
    const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y), w = Math.abs(b.x - a.x), h = Math.abs(b.y - a.y);
    if (o.fill) {
      ctx.fillStyle = o.color;
      ctx.fillRect(x, y, w, h);
    } else {
      ctx.strokeStyle = o.color;
      ctx.lineWidth = 2;
      ctx.setLineDash([6, 4]);
      ctx.strokeRect(x, y, w, h);
    }
  }
  ctx.restore();
}
