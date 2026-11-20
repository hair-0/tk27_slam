import { expect, test, vi } from 'vitest';
import { connectLive } from './live';
import type { SocketLike } from './live';

class Fake implements SocketLike {
  readyState = 0;
  onopen: SocketLike['onopen'] = null;
  onmessage: SocketLike['onmessage'] = null;
  onclose: SocketLike['onclose'] = null;
  sent: string[] = [];
  send(d: string) { this.sent.push(d); }
  close() { this.readyState = 3; }
}

test('a stale socket closing late does not clobber the current one (StrictMode)', () => {
  const socks: Fake[] = [];
  const sink = { setConnected: vi.fn(), setClientId: vi.fn(), onHello: vi.fn(), onState: vi.fn(), onLog: vi.fn() };
  const create = () => { const s = new Fake(); socks.push(s); return s; };

  const c1 = connectLive(create, sink);          // mount 1
  const stale = socks[0];
  const staleClose = stale.onclose!;
  c1.close();                                    // simulated unmount
  const c2 = connectLive(create, sink);          // mount 2
  const live = socks[1];
  live.readyState = 1;
  live.onopen!();
  live.onmessage!({ data: JSON.stringify({ type: 'hello', client_id: 'abc' }) });
  sink.setConnected.mockClear(); sink.setClientId.mockClear();

  staleClose();                                  // late close of ws1
  expect(sink.setConnected).not.toHaveBeenCalled();
  expect(sink.setClientId).not.toHaveBeenCalled();
  c2.send({ type: 'stop' });
  expect(live.sent).toEqual([JSON.stringify({ type: 'stop' })]);
  expect(stale.onclose).toBeNull();
});

test('the current socket reconnects after close', () => {
  vi.useFakeTimers();
  const socks: Fake[] = [];
  const sink = { setConnected: vi.fn(), setClientId: vi.fn(), onHello: vi.fn(), onState: vi.fn(), onLog: vi.fn() };
  connectLive(() => { const s = new Fake(); socks.push(s); return s; }, sink);
  socks[0].onclose!();
  expect(sink.setConnected).toHaveBeenLastCalledWith(false);
  vi.advanceTimersByTime(1000);
  expect(socks).toHaveLength(2);
  vi.useRealTimers();
});
