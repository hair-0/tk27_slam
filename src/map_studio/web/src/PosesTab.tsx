import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, CodeSnippet, errorText, NamedPose } from './api';
import { CodeDialog } from './CodeDialog';
import type { Live } from './live';
import { LocalizePanel } from './LocalizePanel';
import { MapCanvas } from './MapCanvas';
import { PoseForm } from './PoseForm';
import { Draft, draftFromPose, draftPreview, parseDraft } from './poseDraft';
import type { MapMeta } from './transform';

interface Props {
  maps: MapMeta[];
  mapName: string | null;
  onMapChange: (name: string) => void;
  live: Live;
}

const deg = (rad: number) => ((rad * 180) / Math.PI).toFixed(0);

export function PosesTab({ maps, mapName, onMapChange, live }: Props) {
  const meta = maps.find((m) => m.name === mapName) ?? null;
  const [poses, setPoses] = useState<NamedPose[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [drawingInitial, setDrawingInitial] = useState(false);
  const [code, setCode] = useState<CodeSnippet | null>(null);
  // Fresh identity per draft, so the form (and its delete confirmation, autofocus) resets.
  const [draftId, setDraftId] = useState(0);
  const pending = useMemo(() => (draft ? draftPreview(draft) : null), [draft]);
  const ls = live.state;
  const active = ls && (ls.proc.state === 'running' || ls.proc.state === 'stopping') ? ls.proc.profile : null;
  const localizedHere = !!ls?.ros && active?.mode === 'localize' && active.map_name === mapName;
  const canDrawInitial = drawingInitial && localizedHere && !!ls?.control;
  const selectedPose = poses.find((p) => p.name === selected) ?? null;
  const navGoal = ls?.ros && (ls.ros.nav.state === 'sending' || ls.ros.nav.state === 'active') ? ls.ros.nav.goal : null;

  // Latest map, so a slow response for a map the user left can be dropped.
  const currentMap = useRef(mapName);
  currentMap.current = mapName;

  const reload = useCallback(async () => {
    if (!mapName) return;
    try {
      const fetched = await api.poses(mapName);
      if (currentMap.current === mapName) setPoses(fetched);
    } catch (e) {
      if (currentMap.current !== mapName) return;
      setPoses([]);
      setError(errorText(e));
    }
  }, [mapName]);

  useEffect(() => {
    if (!localizedHere || !ls?.control) setDrawingInitial(false);
  }, [localizedHere, ls?.control]);

  useEffect(() => {
    setSelected(null);
    setDraft(null);
    setAdding(false);
    setDrawingInitial(false);
    setError(null);
    reload();
  }, [reload]);

  const run = async (action: () => Promise<unknown>) => {
    try {
      await action();
      setError(null);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    }
  };

  const edit = (name: string) => {
    const p = poses.find((q) => q.name === name);
    if (!p) return;
    setAdding(false);
    setSelected(name);
    setDraft(draftFromPose(p, false));
    setDraftId((n) => n + 1);
  };

  const save = async () => {
    if (!draft || !mapName) return;
    const parsed = parseDraft(draft, poses.map((p) => p.name));
    if ('error' in parsed) return setError(parsed.error);
    const { pose } = parsed;
    // Once the rename has landed the server holds the new name, so a retry must
    // be a plain put: move the draft onto the new name before the put.
    if (draft.original && draft.original !== pose.name) {
      const renamed = await run(() => api.renamePose(mapName, draft.original!, pose.name));
      if (!renamed) return;
      setDraft({ ...draft, original: pose.name });
      setSelected(pose.name);
    }
    const ok = await run(() => api.putPose(mapName, pose, draft.original === null));
    await reload();
    if (ok) {
      setDraft(null);
      setSelected(pose.name);
    }
  };

  const remove = async () => {
    if (!draft?.original || !mapName) return;
    if (await run(() => api.deletePose(mapName, draft.original!))) {
      setDraft(null);
      setSelected(null);
    }
    await reload();
  };

  const showCode = (pose?: string) => mapName && run(async () => setCode(await api.code(mapName, pose)));

  return (
    <div className="fill">
      <div className="toolbar">
        <label>
          Map{' '}
          <select value={mapName ?? ''} onChange={(e) => onMapChange(e.target.value)}>
            <option value="" disabled>choose…</option>
            {maps.map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
          </select>
        </label>
        {meta && (
          <button className={adding ? 'active' : ''} onClick={() => { setAdding((a) => !a); setDraft(null); setDrawingInitial(false); }}>
            {adding ? 'Click where the robot stands, drag the way it faces…' : '+ Add pose'}
          </button>
        )}
        {meta && poses.length > 0 && <button onClick={() => showCode()}>Copy all as code</button>}
      </div>
      {error && <div className="error">{error}</div>}
      {!meta && <p className="muted">Choose a map to mark poses on.</p>}
      {meta && (
        <div className="split">
          <MapCanvas
            meta={meta}
            imageUrl={api.imageUrl(meta)}
            poses={poses}
            selected={selected}
            pending={pending}
            robot={localizedHere ? ls!.ros!.robot : null}
            scan={localizedHere ? ls!.ros!.scan : undefined}
            goal={localizedHere ? navGoal : null}
            onPoseDrawn={canDrawInitial ? (p) => {
              setDrawingInitial(false);
              run(() => api.initialPose(p));
            } : adding ? (p) => {
              setAdding(false);
              setSelected(null);
              setDraft(draftFromPose({ name: '', ...p }, true));
              setDraftId((n) => n + 1);
            } : undefined}
            onPoseClicked={edit}
          />
          <aside>
            <LocalizePanel
              key={mapName}
              live={live}
              mapName={mapName!}
              selected={selectedPose}
              existingNames={poses.map((p) => p.name)}
              drawingInitial={drawingInitial}
              onDrawInitial={(on) => { setDrawingInitial(on); if (on) { setAdding(false); setDraft(null); } }}
              onMarked={async (n) => { await reload(); setSelected(n); }}
            />
            {draft && (
              <PoseForm
                key={draftId}
                draft={draft}
                onChange={setDraft}
                onSave={save}
                onCancel={() => setDraft(null)}
                onDelete={draft.original ? remove : undefined}
              />
            )}
            <ul className="pose-list">
              {poses.map((p) => (
                <li key={p.name} className={p.name === selected ? 'sel' : ''}>
                  <button className="pose-name" onClick={() => edit(p.name)}>{p.name}</button>
                  <span className="muted mono">{p.x.toFixed(2)}, {p.y.toFixed(2)}, {deg(p.yaw)}°</span>
                  <button onClick={() => showCode(p.name)}>Code</button>
                </li>
              ))}
            </ul>
            {poses.length === 0 && !error && (
              <p className="muted">No poses yet. Press “+ Add pose”, click where the robot should stand and drag the way it should face.</p>
            )}
          </aside>
        </div>
      )}
      {code !== null && <CodeDialog snippet={code} onClose={() => setCode(null)} />}
    </div>
  );
}
