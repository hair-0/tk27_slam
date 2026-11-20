import { useState } from 'react';
import { NamedPose, api, errorText } from './api';
import { FailedBanner } from './LogDrawer';
import type { Live } from './live';
import { StartPanel } from './StartPanel';
import { navText } from './status';
import { TeleopPad } from './TeleopPad';
import { POSE_NAME } from './transform';

interface Props {
  live: Live;
  mapName: string;
  /** The pose selected in the list: the "Go here" target. */
  selected: NamedPose | null;
  existingNames: string[];
  /** The canvas is waiting for a click-drag that sets the initial pose. */
  drawingInitial: boolean;
  onDrawInitial: (on: boolean) => void;
  /** A pose was recorded from the robot; reload and select it. */
  onMarked: (name: string) => void;
}

export function LocalizePanel({ live, mapName, selected, existingNames, drawingInitial, onDrawInitial, onMarked }: Props) {
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [driving, setDriving] = useState(false);
  const state = live.state;
  if (!state) return null;
  const { proc, ros, control } = state;
  if (!ros) return <section className="panel"><h4>Localize</h4><p className="muted">This server runs without ROS (--no-ros).</p></section>;

  const active = proc.state === 'running' || proc.state === 'stopping' ? proc.profile : null;
  const here = active?.mode === 'localize' && active.map_name === mapName;
  const run = async (action: () => Promise<unknown>) => {
    try { await action(); setError(null); return true; } catch (e) { setError(errorText(e)); return false; }
  };
  const stop = () => run(() => api.stopProc());

  if (!active) {
    return (
      <section className="panel">
        <h4>Localize</h4>
        {proc.state === 'failed' && proc.profile?.mode === 'localize' && <FailedBanner proc={proc} logs={live.logs} />}
        <StartPanel mode="localize" mapName={mapName} disabled={!control} />
      </section>
    );
  }
  if (!here) {
    return (
      <section className="panel">
        <h4>Localize</h4>
        <p>{active.mode === 'mapping' ? 'Mapping is running.' : `Localize is running on ${active.map_name}.`} Stop it to localize on this map.</p>
        <button disabled={!control} onClick={stop}>Stop</button>
        {error && <div className="error">{error}</div>}
      </section>
    );
  }

  const nav = ros.nav;
  const markHere = async () => {
    const n = name.trim();
    if (!POSE_NAME.test(n)) return setError('Pose names use only letters, digits and _ (max 64).');
    if (existingNames.includes(n)) return setError(`A pose named ${n} already exists.`);
    if (await run(() => api.markRobotHere(mapName, n, true))) {
      setName('');
      onMarked(n);
    }
  };

  return (
    <section className="panel">
      <h4>Localize · {active.target}{proc.state === 'stopping' ? ' (stopping…)' : ''}</h4>
      <div className="row">
        <button className={drawingInitial ? 'active' : ''} disabled={!control}
                onClick={() => onDrawInitial(!drawingInitial)}>
          {drawingInitial ? 'Click where the robot is, drag the way it faces…' : 'Set initial pose'}
        </button>
        <button className="danger" disabled={!control || proc.state === 'stopping'} onClick={stop}>Stop Localize</button>
      </div>
      <div className="row">
        <input placeholder="new pose name" value={name} onChange={(e) => setName(e.target.value)} />
        <button disabled={!ros.robot || !name.trim()} onClick={markHere}
                title={ros.robot ? 'Save the robot’s current pose' : 'No robot pose yet: set the initial pose'}>
          Mark robot here
        </button>
      </div>
      <div className="row">
        <button disabled={!control || !selected || proc.state !== 'running'}
                onClick={() => selected && run(() => api.goTo(selected))}>
          {selected ? `Go to ${selected.name}` : 'Go here (select a pose)'}
        </button>
        {(nav.state === 'sending' || nav.state === 'active') && (
          <button onClick={() => run(() => api.cancelNav())}>Cancel</button>
        )}
      </div>
      <p className="mono">{navText(nav)}</p>
      {error && <div className="error">{error}</div>}
      <button className={driving ? 'active' : ''} onClick={() => setDriving((d) => !d)}>
        {driving ? 'Hide drive pad' : 'Drive'}
      </button>
      {/* Mounted only while open, so its key listeners don't steal WASD from the pose form. */}
      {driving && <TeleopPad enabled={control && proc.state === 'running'} send={live.send} />}
    </section>
  );
}
