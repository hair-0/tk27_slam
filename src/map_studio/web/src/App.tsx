import { useCallback, useEffect, useState } from 'react';
import { api, errorText } from './api';
import { BuildTab } from './BuildTab';
import { useLive } from './live';
import { MapsTab } from './MapsTab';
import { PosesTab } from './PosesTab';
import { TopBar } from './TopBar';
import type { SavedMap } from './api';

type Tab = 'build' | 'maps' | 'poses';

export function App() {
  const [tab, setTab] = useState<Tab>('maps');
  const [maps, setMaps] = useState<SavedMap[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [poseMap, setPoseMap] = useState<string | null>(null);
  const [editorDirty, setEditorDirty] = useState(false);
  const go = (t: Tab) => {
    if (t !== tab && editorDirty && !window.confirm('Discard your map edits?')) return;
    setTab(t);
  };

  const live = useLive();
  const loadMaps = useCallback(
    () => api.maps().then((m) => { setMaps(m); setError(null); }, (e) => setError(errorText(e))),
    [],
  );

  useEffect(() => { loadMaps(); }, [loadMaps]);

  return (
    <div className="app">
      <header>
        <strong>Map Studio</strong>
        <nav>
          <button className={tab === 'build' ? 'active' : ''} onClick={() => go('build')}>Build map</button>
          <button className={tab === 'maps' ? 'active' : ''} onClick={() => go('maps')}>Maps</button>
          <button className={tab === 'poses' ? 'active' : ''} onClick={() => go('poses')}>Poses</button>
        </nav>
        <TopBar live={live} />
      </header>
      {!live.connected && live.state && <div className="error">Lost connection to the Map Studio server. Retrying…</div>}
      {error && <div className="error">Cannot load maps: {error}</div>}
      <main>
        {tab === 'build' && <BuildTab live={live} maps={maps} onMapsChanged={loadMaps} />}
        {tab === 'maps' && <MapsTab maps={maps} onMapsChanged={loadMaps} onDirtyChange={setEditorDirty}
          onMarkPoses={(n) => { setPoseMap(n); go('poses'); }} />}
        {tab === 'poses' && <PosesTab maps={maps} mapName={poseMap} onMapChange={setPoseMap} live={live} />}
      </main>
    </div>
  );
}
