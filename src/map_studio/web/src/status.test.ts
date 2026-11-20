import { describe, expect, test } from 'vitest';
import type { NavStatus, ProcStatus } from './api';
import { formatDuration, healthLevel, modeText, navText, odomText } from './status';

describe('healthLevel', () => {
  test('fresh, late, stale while running', () => {
    expect(healthLevel('scan', 0.2, 'mapping')).toBe('ok');
    expect(healthLevel('scan', 2, 'mapping')).toBe('warn');
    expect(healthLevel('scan', 9, 'mapping')).toBe('bad');
    expect(healthLevel('scan', null, 'mapping')).toBe('bad');
  });
  test('idle: never red', () => {
    expect(healthLevel('scan', null, null)).toBe('off');
    expect(healthLevel('scan', 9, null)).toBe('off');
    expect(healthLevel('scan', 0.2, null)).toBe('ok');   // e.g. the sim is publishing
  });
  test('map is slow while mapping and one-shot while localizing', () => {
    expect(healthLevel('map', 4, 'mapping')).toBe('ok');
    expect(healthLevel('map', 10, 'mapping')).toBe('warn');
    expect(healthLevel('map', 600, 'localize')).toBe('ok');
    expect(healthLevel('map', null, 'localize')).toBe('bad');
  });
});

test('formatDuration', () => {
  expect(formatDuration(0)).toBe('0:00');
  expect(formatDuration(65.9)).toBe('1:05');
  expect(formatDuration(3725)).toBe('1:02:05');
  expect(formatDuration(-3)).toBe('0:00');
});

const proc = (p: Partial<ProcStatus>): ProcStatus =>
  ({ state: 'idle', profile: null, started: null, error: null, ...p });

test('modeText', () => {
  expect(modeText(proc({}), 0)).toBe('Idle');
  const mapping = { mode: 'mapping', target: 'sim', odom: 'kiss', map_name: null } as const;
  expect(modeText(proc({ state: 'running', profile: mapping, started: 100 }), 165)).toBe('Mapping · sim · 1:05');
  const loc = { mode: 'localize', target: 'robot', odom: null, map_name: '1104' } as const;
  expect(modeText(proc({ state: 'running', profile: loc, started: 0 }), 5)).toBe('Localize 1104 · robot · 0:05');
  expect(modeText(proc({ state: 'stopping', profile: loc }), 0)).toBe('Stopping localize…');
  expect(modeText(proc({ state: 'failed', profile: mapping, error: 'x' }), 0)).toBe('Mapping failed');
});

test('navText', () => {
  const nav = (n: Partial<NavStatus>): NavStatus => ({ state: 'idle', goal: null, distance_remaining: null, ...n });
  expect(navText(nav({}))).toBe('No goal');
  expect(navText(nav({ state: 'active' }))).toBe('Driving…');
  expect(navText(nav({ state: 'active', distance_remaining: 2.345 }))).toBe('Driving… 2.3 m to go');
  expect(navText(nav({ state: 'succeeded' }))).toBe('Arrived');
  expect(navText(nav({ state: 'aborted' }))).toBe('Navigation failed (aborted by nav2)');
  expect(navText(nav({ state: 'rejected' }))).toBe('Goal rejected by nav2');
});

describe('odomText', () => {
  test('robot odometry choices, and the sim base when there is none', () => {
    expect(odomText('fast')).toBe('FAST-LIO2');
    expect(odomText('kiss')).toBe('KISS-ICP');
    expect(odomText(null)).toBe('wheel odom (sim base)');
  });
});
