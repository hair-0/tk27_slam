import { useEffect, useRef, useState } from 'react';
import type { ProcStatus } from './api';
import { failureLines, isErrorLine } from './logs';

const SHOW = 300;

export function LogDrawer({ logs }: { logs: string[] }) {
  const [open, setOpen] = useState(false);
  const pre = useRef<HTMLPreElement>(null);
  const first = Math.max(0, logs.length - SHOW);
  const tail = logs.slice(first);
  useEffect(() => {
    if (open && pre.current) pre.current.scrollTop = pre.current.scrollHeight;
  }, [open, logs]);
  return (
    <div className="log-drawer">
      <button onClick={() => setOpen((o) => !o)}>{open ? 'Hide log' : `Show log (${logs.length} lines)`}</button>
      {open && (
        <pre ref={pre} className="log mono">
          {tail.map((l, i) => <div key={first + i} className={isErrorLine(l) ? 'log-err' : undefined}>{l}</div>)}
        </pre>
      )}
    </div>
  );
}

/** Red banner for a launch that died: the error and the last lines of its log. */
export function FailedBanner({ proc, logs }: { proc: ProcStatus; logs: string[] }) {
  return (
    <div className="error">
      <strong>{proc.error ?? 'The launch stopped unexpectedly.'}</strong>
      <pre className="mono">{failureLines(proc.error, logs).join('\n')}</pre>
      Fix the cause, then start again.
    </div>
  );
}
