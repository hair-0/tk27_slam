import { useEffect, useState } from 'react';
import { api, errorText } from './api';
import type { Mode, Odom, Pose, SavedMap, SystemInfo, Target } from './api';
import { MapCanvas } from './MapCanvas';

interface Props {
  mode: Mode;
  /** Required for localize. */
  mapName?: string;
  resumeMaps?: SavedMap[];
  /** No control, or another profile is running. */
  disabled: boolean;
}

/** Target/odom picker, the lift-arm confirmation (robot only) and the can0 warning. */
export function StartPanel({ mode, mapName, resumeMaps = [], disabled }: Props) {
  const [target, setTarget] = useState<Target>('robot');
  const [odom, setOdom] = useState<Odom>('kiss');
  const [confirming, setConfirming] = useState(false);
  const [starting, setStarting] = useState(false);
  const [resumeName, setResumeName] = useState('');
  const [startPose, setStartPose] = useState<Pose | null>(null);
  const [sys, setSys] = useState<SystemInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setConfirming(false);
    api.system().then(setSys, () => setSys(null));
  }, [target]);

  const mapping = mode === 'mapping';
  const resumeMap = mapping ? resumeMaps.find((map) => map.name === resumeName) : undefined;
  const ready = mapping ? !resumeName || Boolean(resumeMap && startPose) : Boolean(mapName);
  const fieldsDisabled = disabled || starting || confirming;
  const canStart = ready && !disabled && !starting;

  const start = async () => {
    if (!canStart) return;
    setConfirming(false);
    setStarting(true);
    try {
      await api.startProc({
        mode, target,
        odom: mapping && target === 'robot' ? odom : null,
        map_name: mapping ? resumeMap?.name ?? null : mapName ?? null,
        ...(resumeMap && startPose ? { start_pose: startPose } : {}),
      });
      setError(null);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setStarting(false);
    }
  };

  const label = mapping ? (resumeName ? 'Continue mapping' : 'Start mapping') : 'Localize on this map';
  return (
    <div className="start-panel">
      <div className="row">
        <span>Target</span>
        <label><input type="radio" disabled={fieldsDisabled} checked={target === 'robot'} onChange={() => setTarget('robot')} /> Robot</label>
        <label><input type="radio" disabled={fieldsDisabled} checked={target === 'sim'} onChange={() => setTarget('sim')} /> Sim (tinker-sim + sim base running)</label>
        {mapping && target === 'robot' && (
          <label>
            Odometry{' '}
            <select disabled={fieldsDisabled} value={odom} onChange={(e) => setOdom(e.target.value as Odom)}>
              <option value="kiss">KISS-ICP</option>
              <option value="fast">FAST-LIO2</option>
            </select>
          </label>
        )}
        {mapping && (resumeMaps.length > 0 || resumeName) && (
          <label>
            Map{' '}
            <select disabled={fieldsDisabled} value={resumeName} onChange={(e) => {
              setResumeName(e.target.value);
              setStartPose(null);
              setError(null);
            }}>
              <option value="">New map</option>
              {resumeName && !resumeMap && <option value={resumeName} disabled>{resumeName} (unavailable)</option>}
              {resumeMaps.map((map) => <option key={map.name} value={map.name}>{map.name}</option>)}
            </select>
          </label>
        )}
        <button className="active" disabled={!canStart || confirming}
                onClick={() => (target === 'robot' ? setConfirming(true) : start())}>
          {starting ? 'Starting…' : label}
        </button>
      </div>
      {resumeMap && (
        <>
          <div className="muted" aria-live="polite">
            {startPose
              ? `Initial pose: x ${startPose.x.toFixed(2)} m, y ${startPose.y.toFixed(2)} m, yaw ${(startPose.yaw * 180 / Math.PI).toFixed(1)}°`
              : 'Click where the robot is and drag in the direction it faces.'}
          </div>
          <MapCanvas key={resumeMap.name} meta={resumeMap} imageUrl={api.imageUrl(resumeMap)}
                     pending={startPose} onPoseDrawn={fieldsDisabled ? undefined : setStartPose} />
        </>
      )}
      {target === 'robot' && sys && sys.can0 !== 'up' && (
        <div className="warn">
          CAN bus <code>can0</code> is {sys.can0}: the base won't move. Run{' '}
          <code>sudo ip link set can0 up type can bitrate 500000</code> first.
        </div>
      )}
      {target === 'sim' && (
        <p className="muted">
          Start tinker-sim and <code>ros2 launch map_studio sim_base.launch.py</code> yourself
          first (see the Map Studio README). The sim maps with its wheel odometry.
        </p>
      )}
      {confirming && (
        <div className="confirm">
          Lift the arm to the navigation position before starting.{' '}
          <button className="active" disabled={!canStart} onClick={start}>Arm is up, start</button>{' '}
          <button onClick={() => setConfirming(false)}>Cancel</button>
        </div>
      )}
      {error && <div className="error">{error}</div>}
    </div>
  );
}
