import { useCallback, useEffect, useRef, useState } from 'react';
import { LiveState, setClientId } from './api';
import { appendLogs } from './logs';

export interface Live {
  connected: boolean;
  state: LiveState | null;
  logs: string[];
  send: (msg: object) => void;
}

/** The slice of WebSocket that connectLive uses (lets tests inject a fake). */
export interface SocketLike {
  readyState: number;
  onopen: ((ev?: unknown) => void) | null;
  onmessage: ((ev: { data: string }) => void) | null;
  onclose: ((ev?: unknown) => void) | null;
  send(data: string): void;
  close(): void;
}

export interface LiveSink {
  setConnected(c: boolean): void;
  setClientId(id: string | null): void;
  onHello(): void;
  onState(s: LiveState): void;
  onLog(lines: string[]): void;
}

const WS_OPEN = 1;

/**
 * Keeps one socket open, reconnecting after 1 s. Every handler ignores sockets that are no longer
 * current, so a stale socket's late onclose (React StrictMode double-mount) cannot clobber the live one.
 */
export function connectLive(create: () => SocketLike, sink: LiveSink) {
  let closed = false;
  let current: SocketLike | null = null;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const open = () => {
    const ws = create();
    current = ws;
    ws.onopen = () => { if (current === ws) sink.setConnected(true); };
    ws.onmessage = (ev) => {
      if (current !== ws) return;
      const msg = JSON.parse(ev.data);
      if (msg.type === 'hello') {
        sink.setClientId(msg.client_id);
        sink.onHello();                    // the server resends the whole tail
      } else if (msg.type === 'state') {
        sink.onState(msg as LiveState);
      } else if (msg.type === 'log') {
        sink.onLog(msg.lines);
      }
    };
    ws.onclose = () => {
      if (current !== ws) return;
      current = null;
      sink.setConnected(false);
      sink.setClientId(null);
      if (!closed) retry = setTimeout(open, 1000);
    };
  };
  open();
  return {
    send(msg: object) {
      if (current && current.readyState === WS_OPEN) current.send(JSON.stringify(msg));
    },
    close() {
      closed = true;
      clearTimeout(retry);
      const ws = current;
      current = null;
      if (ws) {
        ws.onopen = ws.onmessage = ws.onclose = null;
        ws.close();
      }
    },
  };
}

/** One WebSocket to /api/ws: live state at 5 Hz, launch logs, and teleop/control messages. Reconnects. */
export function useLive(): Live {
  const [connected, setConnected] = useState(false);
  const [state, setState] = useState<LiveState | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const conn = useRef<ReturnType<typeof connectLive> | null>(null);

  useEffect(() => {
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const c = connectLive(
      () => new WebSocket(`${proto}://${location.host}/api/ws`) as SocketLike,
      {
        setConnected,
        setClientId,
        onHello: () => setLogs([]),
        onState: setState,
        onLog: (lines) => setLogs((l) => appendLogs(l, lines)),
      },
    );
    conn.current = c;
    return () => { c.close(); if (conn.current === c) conn.current = null; };
  }, []);

  const send = useCallback((msg: object) => conn.current?.send(msg), []);

  return { connected, state, logs, send };
}
