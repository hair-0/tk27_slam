import { useState } from 'react';
import { api, errorText } from './api';
import type { SavedMap } from './api';
import { FailedBanner, LogDrawer } from './LogDrawer';
import type { Live } from './live';
import { MapCanvas } from './MapCanvas';
import { StartPanel } from './StartPanel';
import { odomText } from './status';
import { TeleopPad } from './TeleopPad';

interface Props {
  live: Live;
  maps: SavedMap[];
  /** Reload the map list (after a save). */
  onMapsChanged: () => void;
}

export function BuildTab({ live, maps, onMapsChanged }: Props) {
  const { state, logs, send } = live;
  const [follow, setFollow] = useState(true);
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  if (!state) return <p className="muted">Connecting…</p>;
  const { proc, ros, control } = state;
  if (!ros) return <p className="muted">This server runs without ROS (<code>--no-ros</code>), so it cannot build maps.</p>;

  const active = proc.state === 'running' || proc.state === 'stopping' ? proc.profile : null;
  const mapping = active?.mode === 'mapping';
  const liveMap = ros.live_map;

  const stop = () => api.stopProc().catch((e) => setMsg({ ok: false, text: errorText(e) }));
  const save = async () => {
    setSaving(true);
    try {
      const r = await api.saveLiveMap(name.trim());
      setMsg({
        ok: r.warning === null,
        text: r.warning ?? `Saved ${r.map.name} with its pose graph.`,
      });
      setName('');
      onMapsChanged();
    } catch (e) {
      setMsg({ ok: false, text: errorText(e) });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fill">
      {!control && <p className="muted">View only. Press “Take control” in the top bar to start, drive or save.</p>}
      {!active && <StartPanel mode="mapping" resumeMaps={maps.filter((m) => m.can_resume)} disabled={!control} />}
      {proc.state === 'failed' && proc.profile?.mode === 'mapping' && <FailedBanner proc={proc} logs={logs} />}
      {active && !mapping && (
        <div className="warn">
          Localize is running on {active.map_name}. Stop it before mapping.{' '}
          <button disabled={!control} onClick={stop}>Stop Localize</button>
        </div>
      )}
      {mapping && (
        <>
          <div className="toolbar">
            <span>{active!.map_name ? `Continuing ${active!.map_name}` : 'Mapping'} · {active!.target} · {odomText(active!.odom)}</span>
            <label><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow robot</label>
            <input placeholder="map name, e.g. 1009_lab" value={name} onChange={(e) => setName(e.target.value)} />
            <button disabled={!control || saving || !name.trim() || !liveMap || proc.state !== 'running'} onClick={save}>
              {saving ? 'Saving…' : 'Save map'}
            </button>
            <button className="danger" disabled={!control || proc.state === 'stopping'} onClick={stop}>
              {proc.state === 'stopping' ? 'Stopping…' : 'Stop mapping'}
            </button>
          </div>
          {msg && <div className={msg.ok ? 'ok' : 'error'}>{msg.text}</div>}
          <div className="split">
            {liveMap
              ? <MapCanvas meta={liveMap} imageUrl={api.liveMapUrl(liveMap.mtime)} robot={ros.robot} scan={ros.scan}
                           keepView follow={follow} />
              : <div className="canvas-wrap placeholder"><p className="muted">Waiting for /map… slam_toolbox publishes it after the first scans.</p></div>}
            <aside><TeleopPad enabled={control && proc.state === 'running'} send={send} /></aside>
          </div>
        </>
      )}
      <LogDrawer logs={logs} />
    </div>
  );
}
