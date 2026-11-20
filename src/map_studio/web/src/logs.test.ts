import { expect, test } from 'vitest';
import { appendLogs, failureLines, isErrorLine } from './logs';

test('appendLogs keeps the newest lines', () => {
  expect(appendLogs(['a', 'b'], ['c'], 5)).toEqual(['a', 'b', 'c']);
  expect(appendLogs(['a', 'b', 'c'], ['d', 'e'], 3)).toEqual(['c', 'd', 'e']);
  expect(appendLogs([], ['x', 'y', 'z'], 2)).toEqual(['y', 'z']);
});

test('isErrorLine', () => {
  expect(isErrorLine('[slam_launch] [ERROR] [1700000000.1] [slam_toolbox]: bad')).toBe(true);
  expect(isErrorLine('[map_studio] ERROR: driver exited with code 1')).toBe(true);
  expect(isErrorLine('[odometry_for_slam] Traceback (most recent call last):')).toBe(true);
  expect(isErrorLine('[driver] [INFO] [livox]: ready')).toBe(false);
  expect(isErrorLine('[fast_lio] Failed to find match for field intensity')).toBe(false);
});

test('failureLines shows the failing launch, not the others shutting down', () => {
  const logs = [
    '[driver] [INFO] up',
    '[odometry_for_slam] RuntimeError: ROBOT_NAME not set',
    '[odometry_for_slam] [ERROR] process has died',
    '[map_studio] ERROR: odometry_for_slam exited with code 1',
    '[driver] [INFO] user interrupted with ctrl-c (SIGINT)',
    '[driver] [INFO] process has finished cleanly',
    '[slam_launch] [INFO] process has finished cleanly',
    '[map_studio] stopped',
  ];
  expect(failureLines('odometry_for_slam exited with code 1', logs, 6)).toEqual([
    '[odometry_for_slam] RuntimeError: ROBOT_NAME not set',
    '[odometry_for_slam] [ERROR] process has died',
  ]);
});

test('failureLines falls back to the lines before the error, then the tail', () => {
  const logs = ['a', 'b', '[map_studio] ERROR: cannot run ros2: No such file', 'c'];
  expect(failureLines('cannot run ros2: No such file', logs, 2)).toEqual(['a', 'b']);
  expect(failureLines(null, ['x', 'y', 'z'], 2)).toEqual(['y', 'z']);
});
