import { useState } from 'react';
import { api } from './api';
import { MapCanvas } from './MapCanvas';
import { MapEditor } from './MapEditor';
import type { MapMeta } from './transform';

const metres = (m: MapMeta) => `${(m.width * m.resolution).toFixed(1)} × ${(m.height * m.resolution).toFixed(1)} m`;

export function MapsTab({ maps, onMarkPoses, onMapsChanged, onDirtyChange }: {
  maps: MapMeta[];
  onMarkPoses?: (name: string) => void;
  onMapsChanged?: () => Promise<unknown> | void;
  onDirtyChange?: (dirty: boolean) => void;
}) {
  const [open, setOpen] = useState<MapMeta | null>(null);
  const [editing, setEditing] = useState(false);

  if (open && editing) {
    return (
      <MapEditor
        source={open}
        onDirtyChange={onDirtyChange}
        onClose={() => setEditing(false)}
        onSaved={async (m) => { await onMapsChanged?.(); setEditing(false); setOpen(m); }}
      />
    );
  }

  if (open) {
    return (
      <div className="fill">
        <div className="toolbar">
          <button onClick={() => { setOpen(null); setEditing(false); }}>← All maps</button>
          <strong>{open.name}</strong>
          <span className="muted">{metres(open)} · {open.resolution} m/px</span>
          <button onClick={() => setEditing(true)}>Edit</button>
          {onMarkPoses && <button onClick={() => onMarkPoses(open.name)}>Mark poses on this map</button>}
        </div>
        <MapCanvas meta={open} imageUrl={api.imageUrl(open)} />
      </div>
    );
  }
  if (maps.length === 0) return <p className="muted">No maps found in the maps folder.</p>;
  return (
    <div className="grid">
      {maps.map((m) => (
        <button key={m.name} className="card" onClick={() => setOpen(m)}>
          <img src={api.thumbUrl(m)} alt="" loading="lazy" />
          <span className="card-name">{m.name}</span>
          <span className="muted">{new Date(m.mtime * 1000).toLocaleDateString()} · {metres(m)}</span>
        </button>
      ))}
    </div>
  );
}
