import { describe, expect, test } from 'vitest';
import { BRUSHES, TOOLS, brushRadius, clampSize, keyAction, lineRadius, strokeOp } from './editorTools';
import type { KeyLike, Swatches } from './editorTools';

const k = (key: string, mods: Partial<KeyLike> = {}): KeyLike =>
  ({ key, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods });
const sw: Swatches = { left: 'occupied', right: 'free' };

describe('keyAction', () => {
  test('tool letters, either case', () => {
    expect(keyAction(k('b'), true)).toEqual({ kind: 'tool', tool: 'brush' });
    expect(keyAction(k('E', { shiftKey: true }), true)).toEqual({ kind: 'tool', tool: 'eraser' });
    expect(keyAction(k('o'), true)).toEqual({ kind: 'tool', tool: 'restore' });
    expect(keyAction(k('h'), true)).toEqual({ kind: 'tool', tool: 'pan' });
  });
  test('values, swap, size, help', () => {
    expect(keyAction(k('1'), true)).toEqual({ kind: 'value', value: 'occupied' });
    expect(keyAction(k('3'), true)).toEqual({ kind: 'value', value: 'unknown' });
    expect(keyAction(k('x'), true)).toEqual({ kind: 'swap' });
    expect(keyAction(k('['), true)).toEqual({ kind: 'size', delta: -2 });
    expect(keyAction(k(']'), true)).toEqual({ kind: 'size', delta: 2 });
    expect(keyAction(k('?', { shiftKey: true }), true)).toEqual({ kind: 'help' });
  });
  test('undo and redo chords', () => {
    expect(keyAction(k('z', { ctrlKey: true }), true)).toEqual({ kind: 'undo' });
    expect(keyAction(k('z', { metaKey: true }), true)).toEqual({ kind: 'undo' });
    expect(keyAction(k('Z', { ctrlKey: true, shiftKey: true }), true)).toEqual({ kind: 'redo' });
    expect(keyAction(k('y', { ctrlKey: true }), true)).toEqual({ kind: 'redo' });
  });
  test('hold keys report press and release', () => {
    expect(keyAction(k('\\'), true)).toEqual({ kind: 'original', down: true });
    expect(keyAction(k('\\'), false)).toEqual({ kind: 'original', down: false });
    expect(keyAction(k(' '), true)).toEqual({ kind: 'panHold', down: true });
    expect(keyAction(k(' '), false)).toEqual({ kind: 'panHold', down: false });
  });
  test('not ours', () => {
    expect(keyAction(k('b'), false)).toBeNull();
    expect(keyAction(k('b', { ctrlKey: true }), true)).toBeNull();
    expect(keyAction(k('b', { altKey: true }), true)).toBeNull();
    expect(keyAction(k('q'), true)).toBeNull();
  });
  test('AltGr and Option reach the symbol keys', () => {
    expect(keyAction(k('[', { ctrlKey: true, altKey: true }), true)).toEqual({ kind: 'size', delta: -2 });
    expect(keyAction(k(']', { altKey: true }), true)).toEqual({ kind: 'size', delta: 2 });
    expect(keyAction(k('\\', { ctrlKey: true, altKey: true }), true)).toEqual({ kind: 'original', down: true });
    expect(keyAction(k('?', { altKey: true, shiftKey: true }), true)).toEqual({ kind: 'help' });
  });
  test('OS chords are not ours', () => {
    expect(keyAction(k('\\', { ctrlKey: true }), true)).toBeNull();
    expect(keyAction(k(' ', { ctrlKey: true }), true)).toBeNull();
    expect(keyAction(k(' ', { metaKey: true }), true)).toBeNull();
    expect(keyAction(k(' ', { altKey: true }), true)).toBeNull();
  });
  test('release always ends a hold, whatever the modifiers', () => {
    expect(keyAction(k('\\', { ctrlKey: true }), false)).toEqual({ kind: 'original', down: false });
    expect(keyAction(k(' ', { ctrlKey: true }), false)).toEqual({ kind: 'panHold', down: false });
  });
  test('key repeat only resizes the brush', () => {
    expect(keyAction(k('z', { ctrlKey: true, repeat: true }), true)).toBeNull();
    expect(keyAction(k('?', { shiftKey: true, repeat: true }), true)).toBeNull();
    expect(keyAction(k('b', { repeat: true }), true)).toBeNull();
    expect(keyAction(k(' ', { repeat: true }), true)).toBeNull();
    expect(keyAction(k('\\', { repeat: true }), true)).toBeNull();
    expect(keyAction(k(']', { repeat: true }), true)).toEqual({ kind: 'size', delta: 2 });
  });
  test('not ours', () => {
    expect(keyAction(k('b'), false)).toBeNull();
    expect(keyAction(k('b', { ctrlKey: true }), true)).toBeNull();
    expect(keyAction(k('b', { altKey: true }), true)).toBeNull();
    expect(keyAction(k('q'), true)).toBeNull();
    expect(keyAction(k('toString'), true)).toBeNull();
  });
});

describe('strokeOp', () => {
  const cells: [number, number][] = [[1, 1], [4, 1]];
  test('brush paints the value of the button used', () => {
    expect(strokeOp('brush', 'left', sw, 3, cells)).toEqual({ op: 'paint', value: 'occupied', radius: 1, points: cells });
    expect(strokeOp('brush', 'right', sw, 3, cells)).toEqual({ op: 'paint', value: 'free', radius: 1, points: cells });
  });
  test('eraser always paints free; restore restores', () => {
    const wallRight: Swatches = { left: 'unknown', right: 'occupied' };
    expect(strokeOp('eraser', 'left', wallRight, 5, cells)).toEqual({ op: 'paint', value: 'free', radius: 2, points: cells });
    expect(strokeOp('eraser', 'right', wallRight, 5, cells)).toEqual({ op: 'paint', value: 'free', radius: 2, points: cells });
    expect(strokeOp('restore', 'right', wallRight, 1, cells)).toEqual({ op: 'restore', radius: 0, points: cells });
  });
  test('a line is as wide as the brush of the same size', () => {
    for (const size of [1, 3, 7, 41]) expect(2 * lineRadius(size) + 1).toBe(size);
    expect(lineRadius(3)).toBe(brushRadius(3));
  });

  test('line and rect use the ends', () => {
    expect(strokeOp('line', 'right', sw, 3, cells)).toEqual({ op: 'line', value: 'free', width: 3, from: [1, 1], to: [4, 1] });
    expect(strokeOp('rect', 'left', sw, 3, cells)).toEqual({ op: 'rect', value: 'occupied', from: [1, 1], to: [4, 1] });
    expect(strokeOp('rect', 'left', sw, 5, cells, true))
      .toEqual({ op: 'rect', value: 'occupied', from: [1, 1], to: [4, 1], width: 5 });
    expect(strokeOp('line', 'left', sw, 3, cells, true))   // hollow only shapes a Rectangle
      .toEqual({ op: 'line', value: 'occupied', width: 3, from: [1, 1], to: [4, 1] });
  });
  test('non-drawing tools and empty strokes make no op', () => {
    expect(strokeOp('crop', 'left', sw, 3, cells)).toBeNull();
    expect(strokeOp('brush', 'left', sw, 3, [])).toBeNull();
  });
});

describe('sizes and tool table', () => {
  test('clamp and radius', () => {
    expect(clampSize(0)).toBe(1);
    expect(clampSize(99)).toBe(41);
    expect(clampSize(Number.NaN)).toBe(1);
    expect(brushRadius(5)).toBe(2);
    expect(brushRadius(1)).toBe(0);
  });
  test('keys are unique and brushes are tools', () => {
    const keys = TOOLS.map((t) => t.key);
    expect(new Set(keys).size).toBe(keys.length);
    for (const b of BRUSHES) expect(TOOLS.some((t) => t.id === b)).toBe(true);
  });
});
