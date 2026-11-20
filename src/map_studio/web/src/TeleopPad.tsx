import { useEffect, useRef, useState } from 'react';
import { DriveKey, LIMITS, driveFromKeys, isDriveKeyEvent, isModifierKey, keyOf } from './teleop';

interface Props {
  /** Driving allowed (this tab has control and a profile is running). */
  enabled: boolean;
  send: (msg: object) => void;
}

/** Text-entry targets where WASD must type, not drive. Range sliders still drive. */
const isTyping = (t: EventTarget | null) =>
  t instanceof HTMLTextAreaElement || t instanceof HTMLSelectElement ||
  (t instanceof HTMLInputElement && !['range', 'radio', 'checkbox', 'button'].includes(t.type));

const BUTTONS: { key: DriveKey; label: string; area: string }[] = [
  { key: 'fwd', label: '▲', area: 'up' },
  { key: 'left', label: '◀', area: 'left' },
  { key: 'right', label: '▶', area: 'right' },
  { key: 'back', label: '▼', area: 'down' },
];

export function TeleopPad({ enabled, send }: Props) {
  const [held, setHeld] = useState<Set<DriveKey>>(new Set());
  const [lin, setLin] = useState(LIMITS.linDefault);
  const [ang, setAng] = useState(LIMITS.angDefault);
  const cmd = driveFromKeys(held, lin, ang);
  const moving = enabled && (cmd.vx !== 0 || cmd.wz !== 0);
  const cmdRef = useRef(cmd);
  cmdRef.current = cmd;

  const press = (k: DriveKey, on: boolean) =>
    setHeld((h) => {
      if (h.has(k) === on) return h;
      const n = new Set(h);
      if (on) n.add(k); else n.delete(k);
      return n;
    });

  // Keyboard, and release everything when the tab loses focus or is hidden.
  useEffect(() => {
    if (!enabled) {
      setHeld(new Set());
      return;
    }
    const down = (e: KeyboardEvent) => {
      if (isModifierKey(e)) { setHeld(new Set()); return; }
      const k = isDriveKeyEvent(e);
      if (!k || isTyping(e.target)) return;
      e.preventDefault();
      press(k, true);
    };
    const up = (e: KeyboardEvent) => {
      const k = keyOf(e);
      if (k) press(k, false);
    };
    const releaseAll = () => setHeld(new Set());
    const onVisibility = () => { if (document.hidden) releaseAll(); };
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    window.addEventListener('blur', releaseAll);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.removeEventListener('keydown', down);
      window.removeEventListener('keyup', up);
      window.removeEventListener('blur', releaseAll);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [enabled]);

  // While moving, send the current command at 10 Hz (the backend zeroes after 0.3 s
  // without one). On release, send one explicit stop.
  useEffect(() => {
    if (!moving) return;
    const tick = () => send({ type: 'drive', ...cmdRef.current });
    tick();
    const id = window.setInterval(tick, 100);
    return () => {
      window.clearInterval(id);
      send({ type: 'stop' });
    };
  }, [moving, send]);

  return (
    <div className={`teleop ${enabled ? '' : 'disabled'}`}>
      <div className="pad">
        {BUTTONS.map((b) => (
          <button
            key={b.key}
            style={{ gridArea: b.area }}
            className={held.has(b.key) ? 'active' : ''}
            disabled={!enabled}
            onPointerDown={(e) => { if (e.button !== 0) return; e.currentTarget.setPointerCapture(e.pointerId); press(b.key, true); }}
            onPointerUp={() => press(b.key, false)}
            onPointerCancel={() => press(b.key, false)}
            onLostPointerCapture={() => press(b.key, false)}
          >{b.label}</button>
        ))}
      </div>
      <p className="muted">Hold W A S D or the arrow keys (or press a button above). Release to stop.</p>
      <label>
        Linear {lin.toFixed(2)} m/s
        <input type="range" min={0.05} max={LIMITS.linMax} step={0.05} value={lin}
               onChange={(e) => setLin(Number(e.target.value))} />
      </label>
      <label>
        Turn {ang.toFixed(1)} rad/s
        <input type="range" min={0.1} max={LIMITS.angMax} step={0.1} value={ang}
               onChange={(e) => setAng(Number(e.target.value))} />
      </label>
      <p className="mono">{moving ? `vx ${cmd.vx.toFixed(2)}  wz ${cmd.wz.toFixed(2)}` : 'stopped'}</p>
    </div>
  );
}
