import { expect, test } from 'vitest';
import { DriveKey, driveFromKeys, isDriveKeyEvent, isModifierKey, keyOf } from './teleop';

const held = (...k: DriveKey[]) => new Set<DriveKey>(k);

test('keyOf maps WASD and arrows, any case', () => {
  expect(keyOf({ key: 'w' })).toBe('fwd');
  expect(keyOf({ key: 'W' })).toBe('fwd');
  expect(keyOf({ key: 'ArrowDown' })).toBe('back');
  expect(keyOf({ key: 'a' })).toBe('left');
  expect(keyOf({ key: 'ArrowRight' })).toBe('right');
  expect(keyOf({ key: 'x' })).toBeNull();
  expect(keyOf({ key: ' ' })).toBeNull();
});

test('driveFromKeys', () => {
  expect(driveFromKeys(held(), 0.2, 0.5)).toEqual({ vx: 0, wz: 0 });
  expect(driveFromKeys(held('fwd'), 0.2, 0.5)).toEqual({ vx: 0.2, wz: 0 });
  expect(driveFromKeys(held('back', 'left'), 0.2, 0.5)).toEqual({ vx: -0.2, wz: 0.5 });  // left = CCW = +wz
  expect(driveFromKeys(held('right'), 0.2, 0.5)).toEqual({ vx: 0, wz: -0.5 });
  expect(driveFromKeys(held('fwd', 'back', 'left', 'right'), 0.2, 0.5)).toEqual({ vx: 0, wz: 0 });
});

test('isDriveKeyEvent ignores modified keys', () => {
  expect(isDriveKeyEvent({ key: 'w' })).toBe('fwd');
  expect(isDriveKeyEvent({ key: 'w', ctrlKey: true })).toBeNull();
  expect(isDriveKeyEvent({ key: 'a', metaKey: true })).toBeNull();
  expect(isDriveKeyEvent({ key: 'd', altKey: true })).toBeNull();
  expect(isModifierKey({ key: 'Meta' })).toBe(true);
  expect(isModifierKey({ key: 'w' })).toBe(false);
});
