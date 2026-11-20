import { useState } from 'react';
import type { Draft } from './poseDraft';

interface Props {
  draft: Draft;
  onChange: (d: Draft) => void;
  onSave: () => void;
  onCancel: () => void;
  onDelete?: () => void;
}

const FIELDS: [keyof Omit<Draft, 'original'>, string][] = [
  ['name', 'Name'], ['x', 'x (m)'], ['y', 'y (m)'], ['yawDeg', 'yaw (°)'],
];

export function PoseForm({ draft, onChange, onSave, onCancel, onDelete }: Props) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  return (
    <form className="pose-form" onSubmit={(e) => { e.preventDefault(); onSave(); }}>
      <strong>{draft.original ? `Edit ${draft.original}` : 'New pose'}</strong>
      {FIELDS.map(([k, label]) => (
        <label key={k}>
          {label}
          <input
            value={draft[k]}
            autoFocus={k === 'name' && !draft.original}
            onChange={(e) => onChange({ ...draft, [k]: e.target.value })}
          />
        </label>
      ))}
      <div className="row">
        <button type="submit" className="active">Save</button>
        <button type="button" onClick={onCancel}>Cancel</button>
        {onDelete && (confirmDelete
          ? <button type="button" className="danger" onClick={onDelete}>Really delete</button>
          : <button type="button" onClick={() => setConfirmDelete(true)}>Delete</button>)}
      </div>
    </form>
  );
}
