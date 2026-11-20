import { useEffect, useMemo, useRef, useState } from 'react';
import { api, errorText } from './api';
import { stamp, stampPath } from './brushMask';
import type { NamedPose } from './api';
import { alignDegrees, appendCell, cell, cellCentre, emptyHistory, push, redo, undo } from './editOps';
import type { CellValue, EditOp, History, IPt } from './editOps';
import {
  BRUSHES, MAX_SIZE, MIN_SIZE, SIZE_STEP, TOOLS, brushRadius, clampSize, keyAction, lineRadius, strokeOp,
} from './editorTools';
import type { Button, Swatches, Tool } from './editorTools';
import { MapCanvas } from './MapCanvas';
import type { Overlay, ToolPhase, ToolPointer } from './MapCanvas';
import { pixelToWorld } from './transform';
import type { MapMeta, Pt } from './transform';

const VALUES: CellValue[] = ['occupied', 'free', 'unknown'];
const VALUE_LABEL: Record<CellValue, string> = { occupied: 'Wall', free: 'Free', unknown: 'Unknown' };
const VALUE_KEY: Record<CellValue, string> = { occupied: '1', free: '2', unknown: '3' };
// Brush, Line and Rectangle drafts are previewed cell by cell in the map's own grey levels
// (254 / 0 / 205): what you see while drawing is what gets saved. Restore shows a green tint.
const CELL_COLORS: Record<CellValue, string> = {
  free: 'rgb(254, 254, 254)', occupied: 'rgb(0, 0, 0)', unknown: 'rgb(205, 205, 205)',
};
const RESTORE_CELLS = { color: 'rgb(47, 158, 68)', alpha: 0.55 };
const HOVER_CELLS = { color: '#1971c2', alpha: 0.45 };
// Tools whose draft is drawn cell by cell (the others draw a guide line or a frame).
const CELL_TOOLS: Tool[] = [...BRUSHES, 'line', 'rect'];
const GROUPS = ['Draw', 'Map', 'View'] as const;
const SHORTCUTS: [string, string][] = [
  ['B / E / O', 'Brush / Eraser / Restore'],
  ['L / R', 'Line / Rectangle'],
  ['C / A', 'Crop / Align wall'],
  ['R again', 'Rectangle: filled / hollow'],
  ['H, hold Space, Ctrl+right-drag', 'Pan (the middle button too)'],
  ['1 / 2 / 3', 'Left value: Wall / Free / Unknown'],
  ['X', 'Swap the left and right values'],
  ['Right-drag', 'Paint the right value (Free: erase)'],
  ['[ / ]', 'Smaller / bigger brush'],
  ['Shift+click', 'Straight stroke from the end of the last one'],
  ['Hold \\', 'Show the original map'],
  ['Ctrl+Z / Ctrl+Y', 'Undo / Redo (also Ctrl+Shift+Z)'],
  ['?', 'This list (Esc closes)'],
];

interface Preview { meta: MapMeta; url: string; poses: NamedPose[]; posesError: string | null; ops: EditOp[]; }

interface Props {
  source: MapMeta;
  onClose: () => void;
  /** Called with the new map after a successful save. */
  onSaved: (map: MapMeta) => void;
  /** Called when the editor gains or loses unsaved edits (and with false on unmount). */
  onDirtyChange?: (dirty: boolean) => void;
}

const lo = (a: IPt, b: IPt): Pt => ({ x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]) });
const hi = (a: IPt, b: IPt): Pt => ({ x: Math.max(a[0], b[0]) + 1, y: Math.max(a[1], b[1]) + 1 });
// Keys go to the field only where they type text; a slider or checkbox keeps the shortcuts.
const TEXT_INPUTS = ['text', 'number', 'search'];
const typing = (t: EventTarget | null) =>
  (t instanceof HTMLInputElement && TEXT_INPUTS.includes(t.type)) || t instanceof HTMLSelectElement
  || t instanceof HTMLTextAreaElement || (t instanceof HTMLElement && t.isContentEditable);

/** Map editor (spec §4.2): every change is an op; the server renders the preview
 *  and writes the result as a new map. */
export function MapEditor({ source, onClose, onSaved, onDirtyChange }: Props) {
  const [history, setHistory] = useState<History>(emptyHistory);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>('brush');
  const toolRef = useRef<Tool>('brush');
  toolRef.current = tool;
  const [hollow, setHollow] = useState(false);   // Rectangle draws a frame as thick as the size
  const [swatches, setSwatches] = useState<Swatches>({ left: 'occupied', right: 'free' });
  const [size, setSize] = useState(3);
  const [degrees, setDegrees] = useState('90');
  const [name, setName] = useState(`${source.name}_edit`);
  const [carry, setCarry] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [hover, setHover] = useState<IPt | null>(null);
  const [panHold, setPanHold] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const [help, setHelp] = useState(false);
  const helpRef = useRef(false);
  const holdCodes = useRef({ original: '', panHold: '' });   // e.code of the key holding each
  helpRef.current = help;
  // The shape being dragged. Refs, so fast pointer events never read a stale copy;
  // the state copy only triggers redraws.
  const draftRef = useRef<IPt[] | null>(null);
  const straightRef = useRef(false);     // Shift+click stroke: keep the first cell, move the end
  const buttonRef = useRef<Button>('left');
  const [draft, setDraft] = useState<IPt[] | null>(null);
  // The last brush stroke and where it ended, for Shift+click. Valid only while it is the last op.
  const lastStrokeRef = useRef<{ op: EditOp; end: IPt } | null>(null);
  // The brush stroke being dragged, one canvas pixel per map cell, and how many draft
  // points it already holds (a free-hand stroke only stamps what is new).
  const strokeCanvas = useMemo(() => document.createElement('canvas'), []);
  const stampedRef = useRef(0);

  useEffect(() => {
    let stale = false;
    const ops = history.ops;
    api.editPreview(source.name, ops).then(
      (p) => {
        if (stale) return;
        setPreview({ meta: p.meta, url: `data:image/png;base64,${p.png}`, poses: p.poses, posesError: p.poses_error ?? null, ops });
        setPreviewError(null);
      },
      (e) => { if (!stale) setPreviewError(errorText(e)); },
    );
    return () => { stale = true; };
  }, [source.name, history.ops]);

  const dirty = history.ops.length > 0;
  useEffect(() => {
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  useEffect(() => {
    const onKey = (down: boolean) => (e: KeyboardEvent) => {
      // Releases always count, so a held \ or Space cannot get stuck behind a focused field.
      if (down && typing(e.target)) return;
      if (down && e.key === 'Escape') { setHelp(false); return; }
      // A clicked panel button keeps focus; Space there would press it again. Drop the
      // focus so Space pans as everywhere else (Enter still presses buttons).
      if (down && e.key === ' ' && e.target instanceof HTMLButtonElement) e.target.blur();
      // AltGr/Option layouts can report another key on release: a hold also ends when
      // the physical key that started it comes up.
      if (!down && e.code) {
        if (e.code === holdCodes.current.original) { holdCodes.current.original = ''; setShowOriginal(false); }
        if (e.code === holdCodes.current.panHold) { holdCodes.current.panHold = ''; setPanHold(false); }
      }
      const a = keyAction(e, down);
      if (!a) return;
      if (down && helpRef.current && a.kind !== 'help') return;
      e.preventDefault();
      switch (a.kind) {
        case 'tool':
          // R while on Rectangle flips filled / hollow.
          if (a.tool === 'rect' && toolRef.current === 'rect') setHollow((h) => !h);
          else setTool(a.tool);
          break;
        case 'value': setSwatches((s) => ({ ...s, left: a.value })); break;
        case 'swap': setSwatches((s) => ({ left: s.right, right: s.left })); break;
        case 'size': setSize((s) => clampSize(s + a.delta)); break;
        case 'undo': setHistory(undo); break;
        case 'redo': setHistory(redo); break;
        case 'help': setHelp((h) => !h); break;
        case 'original': holdCodes.current.original = a.down ? e.code : ''; setShowOriginal(a.down); break;
        case 'panHold': holdCodes.current.panHold = a.down ? e.code : ''; setPanHold(a.down); break;
      }
    };
    const keydown = onKey(true);
    const keyup = onKey(false);
    const reset = () => { setPanHold(false); setShowOriginal(false); };
    window.addEventListener('keydown', keydown);
    window.addEventListener('keyup', keyup);
    window.addEventListener('blur', reset);
    return () => {
      window.removeEventListener('keydown', keydown);
      window.removeEventListener('keyup', keyup);
      window.removeEventListener('blur', reset);
    };
  }, []);

  // Tools and Save only act on a preview built from the current ops: cells come from that image.
  const ready = !!preview && preview.ops === history.ops && !previewError;
  const posesError = preview?.posesError ?? null;
  const meta = preview?.meta;
  const radius = brushRadius(size);
  const info = TOOLS.find((t) => t.id === tool)!;
  // The footprint under the cursor (brush, or the width of a Line), one pixel per cell.
  const footprint = tool === 'line' ? lineRadius(size) : radius;
  const hoverStamp = useMemo(() => {
    const c = document.createElement('canvas');
    c.width = c.height = 2 * footprint + 1;
    const ctx = c.getContext('2d');
    if (ctx) {
      ctx.fillStyle = HOVER_CELLS.color;
      stamp(ctx, [[footprint, footprint]], footprint);
    }
    return c;
  }, [footprint]);

  const cellColor = (button: Button) =>
    tool === 'eraser' ? CELL_COLORS.free : tool === 'restore' ? RESTORE_CELLS.color
      : CELL_COLORS[button === 'left' ? swatches.left : swatches.right];

  /** Brings strokeCanvas up to date with the draft: exactly the cells the op will change. */
  const drawDraft = (pts: IPt[], fresh: boolean) => {
    const ctx = strokeCanvas.getContext('2d');
    if (!ctx || !meta) return;
    if (fresh) {
      if (strokeCanvas.width !== meta.width || strokeCanvas.height !== meta.height) {
        strokeCanvas.width = meta.width;     // resizing also clears it
        strokeCanvas.height = meta.height;
      } else {
        ctx.clearRect(0, 0, meta.width, meta.height);
      }
      stampedRef.current = 0;
    }
    ctx.fillStyle = cellColor(buttonRef.current);
    if (tool === 'rect') {
      const a = lo(pts[0], pts[pts.length - 1]);
      const b = hi(pts[0], pts[pts.length - 1]);
      ctx.fillRect(a.x, a.y, b.x - a.x, b.y - a.y);
      const t = clampSize(size);       // a hollow frame: clear the inside (map_edit.py _rect_mask)
      if (hollow && b.x - a.x > 2 * t && b.y - a.y > 2 * t) ctx.clearRect(a.x + t, a.y + t, b.x - a.x - 2 * t, b.y - a.y - 2 * t);
      return;
    }
    stampPath(ctx, pts, tool === 'line' ? lineRadius(size) : radius, stampedRef.current);
    stampedRef.current = pts.length;
  };

  const finish = (cells: IPt[], button: Button): EditOp | null => {
    const a = cells[0];
    const b = cells[cells.length - 1];
    if (tool === 'crop') return { op: 'crop', from: a, to: b };
    if (tool === 'align') {
      if (!meta || (a[0] === b[0] && a[1] === b[1])) return null;
      const d = alignDegrees(pixelToWorld(meta, cellCentre(a)), pixelToWorld(meta, cellCentre(b)));
      return d === 0 ? null : { op: 'rotate', degrees: d };
    }
    return strokeOp(tool, button, swatches, size, cells, hollow);
  };

  const onToolDrag = (phase: ToolPhase, p: Pt, ptr: ToolPointer) => {
    if (phase === 'cancel') {
      draftRef.current = null;
      setDraft(null);
      return;
    }
    const c = cell(p);
    if (phase === 'start') {
      buttonRef.current = ptr.button;
      const last = lastStrokeRef.current;
      const joinable = ptr.shift && BRUSHES.includes(tool) && last !== null
        && history.ops[history.ops.length - 1] === last.op;
      straightRef.current = joinable;
      draftRef.current = joinable ? [last!.end, c] : [c];
    } else if (draftRef.current) {
      const d = draftRef.current;
      draftRef.current = BRUSHES.includes(tool) && !straightRef.current ? appendCell(d, c) : [d[0], c];
    }
    if (phase !== 'end' && CELL_TOOLS.includes(tool) && draftRef.current) {
      // Line and Rectangle move their end: redraw them whole.
      drawDraft(draftRef.current, phase === 'start' || straightRef.current || !BRUSHES.includes(tool));
    }
    if (phase === 'end') {
      const cells = draftRef.current;
      draftRef.current = null;
      setDraft(null);
      const op = cells && finish(cells, buttonRef.current);
      if (!op) return;
      lastStrokeRef.current = BRUSHES.includes(tool) ? { op, end: cells![cells!.length - 1] } : null;
      setHistory((h) => push(h, op));
    } else {
      setDraft(draftRef.current);
    }
  };

  const onHover = (p: Pt | null) => {
    const c = p ? cell(p) : null;
    setHover((h) => (h && c && h[0] === c[0] && h[1] === c[1]) || (!h && !c) ? h : c);
  };

  const overlay: Overlay[] = [];
  if (draft) {
    const a = draft[0];
    const b = draft[draft.length - 1];
    if (CELL_TOOLS.includes(tool) && meta) {
      overlay.push({ kind: 'cells', image: strokeCanvas, at: { x: 0, y: 0 }, w: meta.width, h: meta.height,
        alpha: tool === 'restore' ? RESTORE_CELLS.alpha : 1 });
    }
    if (tool === 'align') overlay.push({ kind: 'path', points: [cellCentre(a), cellCentre(b)], width: 0, color: '#d9480f' });
    if (tool === 'crop') overlay.push({ kind: 'rect', a: lo(a, b), b: hi(a, b), color: '#1971c2', fill: false });
  }
  if (hover && !draft && ready && !panHold && !showOriginal && (BRUSHES.includes(tool) || tool === 'line')) {
    overlay.push({ kind: 'cells', image: hoverStamp, at: { x: hover[0] - footprint, y: hover[1] - footprint },
      w: 2 * footprint + 1, h: 2 * footprint + 1, alpha: HOVER_CELLS.alpha });
  }

  const rotate = () => {
    const d = Number(degrees);
    if (Number.isFinite(d) && Math.abs(d) <= 360 && d % 360 !== 0) setHistory((h) => push(h, { op: 'rotate', degrees: d }));
  };

  const close = () => {
    if (history.ops.length === 0 || window.confirm('Discard your edits?')) onClose();
  };

  // Same rule as map_studio/names.py check_map_name; the server's 400 stays the authority.
  const trimmed = name.trim();
  const nameOk = /^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$/.test(trimmed) && !trimmed.includes('..')
    && !trimmed.endsWith('.poses') && trimmed !== source.name;
  const save = async () => {
    setSaving(true);
    setSaveError(null);
    try {
      const r = await api.editSave(source.name, { ops: history.ops, new_name: trimmed, carry_poses: carry && !posesError });
      onSaved(r.map);
    } catch (e) {
      setSaveError(errorText(e));
    } finally {
      setSaving(false);
    }
  };

  const nPoses = preview?.poses.length ?? 0;
  const toolsOn = ready && !showOriginal && tool !== 'pan';
  // The hover cell belongs to the image shown; the original and the preview differ after a crop.
  useEffect(() => setHover(null), [showOriginal]);
  // A drag cut short (tool switch, \ held) never gets its end event: drop its draft.
  useEffect(() => {
    draftRef.current = null;
    setDraft(null);
  }, [toolsOn, tool]);
  return (
    <div className="fill">
      <div className="toolbar">
        <button onClick={close}>← Back</button>
        <strong>Editing {source.name}</strong>
        <span className="muted">
          {history.ops.length} change{history.ops.length === 1 ? '' : 's'}{dirty ? ' · not saved yet' : ''} · saved as a new map
        </span>
        <button className="help-btn" onClick={() => setHelp(true)} title="Keyboard shortcuts (?)" aria-label="Keyboard shortcuts">?</button>
      </div>
      {previewError && (
        <div className="error">That change can't be applied: {previewError}. Press Undo to drop it.</div>
      )}
      {posesError && (
        <div className="warn">The poses of this map can't be read, so they can't be carried over: {posesError}</div>
      )}
      <div className="editor">
        <aside className="tool-panel" aria-label="Editor tools">
          {GROUPS.map((g) => (
            <section key={g}>
              <h4>{g}</h4>
              {TOOLS.filter((t) => t.group === g).map((t) => (
                <button key={t.id} className={tool === t.id ? 'tool active' : 'tool'} aria-pressed={tool === t.id}
                  title={`${t.label} (${t.key})`} onClick={() => setTool(t.id)}>
                  <span className="icon" aria-hidden>{t.icon}</span>{t.label}<kbd>{t.key}</kbd>
                </button>
              ))}
              {g === 'Draw' && (
                <>
                  <div className="swatches" role="group" aria-label="Paint values">
                    {VALUES.map((v) => (
                      <button key={v}
                        className={`swatch swatch-${v}${swatches.left === v ? ' left' : ''}${swatches.right === v ? ' right' : ''}`}
                        title={`${VALUE_LABEL[v]} (${VALUE_KEY[v]}). Click: left value; right-click: right value`}
                        onClick={() => setSwatches((s) => ({ ...s, left: v }))}
                        onContextMenu={(e) => { e.preventDefault(); setSwatches((s) => ({ ...s, right: v })); }}>
                        <span className="chip" aria-hidden />{VALUE_LABEL[v]}<kbd>{VALUE_KEY[v]}</kbd>
                      </button>
                    ))}
                  </div>
                  <div className="row small">
                    <span>Left <b>{VALUE_LABEL[swatches.left]}</b> · Right <b>{VALUE_LABEL[swatches.right]}</b></span>
                    <button onClick={() => setSwatches((s) => ({ left: s.right, right: s.left }))} title="Swap (X)" aria-label="Swap values">⇄</button>
                  </div>
                  {tool === 'rect' && (
                    <div className="row small" role="group" aria-label="Rectangle fill">
                      <button className={hollow ? '' : 'active'} aria-pressed={!hollow} onClick={() => setHollow(false)}
                        title="Filled rectangle (R toggles)">◼ Filled</button>
                      <button className={hollow ? 'active' : ''} aria-pressed={hollow} onClick={() => setHollow(true)}
                        title="Hollow rectangle: a frame as thick as the size (R toggles)">◻ Hollow</button>
                    </div>
                  )}
                  <label className="size">
                    <span>Size {size} cell{size === 1 ? '' : 's'} <kbd>[</kbd> <kbd>]</kbd></span>
                    <input type="range" min={MIN_SIZE} max={MAX_SIZE} step={SIZE_STEP} value={size}
                      onChange={(e) => setSize(clampSize(Number(e.target.value)))} />
                  </label>
                </>
              )}
              {g === 'Map' && (
                <div className="row">
                  <input type="number" step="0.1" value={degrees} onChange={(e) => setDegrees(e.target.value)} aria-label="Rotate degrees" />°
                  <button disabled={!ready} onClick={rotate}>↻ Rotate</button>
                </div>
              )}
              {g === 'View' && (
                <>
                  <button className="tool" title="Hold to see the original map (\)"
                    onPointerDown={(e) => { if (e.button === 0) setShowOriginal(true); }}
                    onPointerUp={() => setShowOriginal(false)} onPointerLeave={() => setShowOriginal(false)}
                    onPointerCancel={() => setShowOriginal(false)} onContextMenu={(e) => e.preventDefault()}>
                    <span className="icon" aria-hidden>◐</span>Hold: original<kbd>\</kbd>
                  </button>
                  <div className="row">
                    <button disabled={history.ops.length === 0} onClick={() => setHistory(undo)} title="Undo (Ctrl+Z)">↶ Undo</button>
                    <button disabled={history.redo.length === 0} onClick={() => setHistory(redo)} title="Redo (Ctrl+Y)">↷ Redo</button>
                  </div>
                </>
              )}
            </section>
          ))}
        </aside>
        <div className="editor-canvas">
          <p className="muted hint">
            {showOriginal ? 'Showing the original map. Release to see your edits.' : info.hint}
            {!ready && !previewError && ' Updating preview…'}
          </p>
          {preview && (
            <MapCanvas
              meta={showOriginal ? source : preview.meta}
              imageUrl={showOriginal ? api.imageUrl(source) : preview.url}
              poses={showOriginal ? [] : preview.poses}
              keepView
              panHold={panHold}
              onToolDrag={toolsOn ? onToolDrag : undefined}
              onHover={onHover}
              overlay={showOriginal ? [] : overlay}
            />
          )}
        </div>
      </div>
      <div className="toolbar editor-save">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="new map name" aria-label="New map name" />
        {nPoses > 0 && !posesError && (
          <label><input type="checkbox" checked={carry} onChange={(e) => setCarry(e.target.checked)} /> Carry over {nPoses} pose{nPoses === 1 ? '' : 's'}</label>
        )}
        <button className="active" disabled={saving || !nameOk || !ready} onClick={save}>
          {saving ? 'Saving…' : 'Save as new map'}
        </button>
        {!nameOk && trimmed === source.name && <span className="muted">Choose a new name: the original is never overwritten.</span>}
      </div>
      {saveError && <div className="error">{saveError}</div>}
      {help && (
        <div className="backdrop" onClick={() => setHelp(false)}>
          <div className="dialog" role="dialog" aria-label="Editor shortcuts" onClick={(e) => e.stopPropagation()}>
            <strong>Editor shortcuts</strong>
            <table className="shortcuts">
              <tbody>
                {SHORTCUTS.map(([k, d]) => <tr key={k}><td><kbd>{k}</kbd></td><td>{d}</td></tr>)}
              </tbody>
            </table>
            <button onClick={() => setHelp(false)}>Close</button>
          </div>
        </div>
      )}
    </div>
  );
}
