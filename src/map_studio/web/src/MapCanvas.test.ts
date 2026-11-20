import { describe, expect, test } from 'vitest';
import { toolButtonOf } from './MapCanvas';

describe('toolButtonOf', () => {
  test('left and right buttons draw', () => {
    expect(toolButtonOf({ button: 0, ctrlKey: false })).toBe('left');
    expect(toolButtonOf({ button: 2, ctrlKey: false })).toBe('right');
  });
  test('middle button and Ctrl+right pan', () => {
    expect(toolButtonOf({ button: 1, ctrlKey: false })).toBeNull();
    expect(toolButtonOf({ button: 2, ctrlKey: true })).toBeNull();
  });
  test('Ctrl+left still draws', () => {
    expect(toolButtonOf({ button: 0, ctrlKey: true })).toBe('left');
  });
});
