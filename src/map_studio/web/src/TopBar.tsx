import { useState } from 'react';
import { api, errorText } from './api';
import type { Live } from './live';
import { HEALTH_KEYS, HEALTH_LABEL, healthLevel, modeText } from './status';

export function TopBar({ live }: { live: Live }) {
  const { state, connected, send } = live;
  const [error, setError] = useState<string | null>(null);
  const proc = state?.proc;
  const mode = proc && (proc.state === 'running' || proc.state === 'stopping') ? proc.profile?.mode ?? null : null;
  const stopAll = () => api.stopAll().then(() => setError(null), (e) => setError(errorText(e)));

  return (
    <div className="topbar">
      {state?.ros && (
        <span className="health">
          {HEALTH_KEYS.map((k) => {
            const age = state.ros!.health[k];
            return (
              <span key={k} className={`dot ${healthLevel(k, age, mode)}`}
                    title={age === null ? `${HEALTH_LABEL[k]}: never seen` : `${HEALTH_LABEL[k]}: ${age.toFixed(1)} s ago`}>
                {HEALTH_LABEL[k]}
              </span>
            );
          })}
        </span>
      )}
      {state && !state.ros && <span className="muted">no ROS</span>}
      {state && proc && <span className={`mode ${proc.state}`}>{modeText(proc, state.time)}</span>}
      {connected && state && (state.control
        ? <span className="badge">You have control</span>
        : <button onClick={() => send({ type: 'take_control' })} title="Another tab is in control; take over">
            View only · Take control
          </button>)}
      <button className="danger stop-all" onClick={stopAll}
              title="Zero cmd_vel, cancel the nav goal and stop the running launch">STOP ALL</button>
      {error && <span className="error-text">{error}</span>}
    </div>
  );
}
