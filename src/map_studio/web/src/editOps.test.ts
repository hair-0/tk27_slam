import { describe, expect, test } from 'vitest';
import {
  EditOp, alignDegrees, appendCell, cell, cellCentre, emptyHistory, push, redo, undo,
} from './editOps';

const a: EditOp = { op: 'rotate', degrees: 10 };
const b: EditOp = { op: 'crop', from: [0, 0], to: [3, 3] };
const c: EditOp = { op: 'rect', value: 'free', from: [1, 1], to: [2, 2] };

describe('history', () => {
  test('push, undo, redo', () => {
    let h = push(push(emptyHistory, a), b);
    expect(h.ops).toEqual([a, b]);
    h = undo(h);
    expect(h).toEqual({ ops: [a], redo: [b] });
    h = undo(h);
    expect(h).toEqual({ ops: [], redo: [a, b] });
    h = redo(h);
    expect(h).toEqual({ ops: [a], redo: [b] });
  });
  test('a new op clears redo', () => {
    const h = push(undo(push(push(emptyHistory, a), b)), c);
    expect(h).toEqual({ ops: [a, c], redo: [] });
  });
  test('undo/redo at the ends do nothing', () => {
    expect(undo(emptyHistory)).toBe(emptyHistory);
    expect(redo(emptyHistory)).toBe(emptyHistory);
  });
});

describe('cells', () => {
  test('continuous pixel point to cell and back', () => {
    expect(cell({ x: 3.99, y: 0.01 })).toEqual([3, 0]);
    expect(cell({ x: -0.2, y: 2 })).toEqual([-1, 2]);
    expect(cellCentre([3, 0])).toEqual({ x: 3.5, y: 0.5 });
  });
  test('appendCell skips repeats of the last cell only', () => {
    let s = appendCell([], [1, 1]);
    s = appendCell(s, [1, 1]);
    s = appendCell(s, [2, 1]);
    s = appendCell(s, [1, 1]);
    expect(s).toEqual([[1, 1], [2, 1], [1, 1]]);
  });
});

describe('alignDegrees', () => {
  test('rotates the wall onto the nearest axis', () => {
    expect(alignDegrees({ x: 0, y: 0 }, { x: 1, y: Math.tan((10 * Math.PI) / 180) })).toBeCloseTo(-10, 6);
    expect(alignDegrees({ x: 0, y: 0 }, { x: 1, y: Math.tan((50 * Math.PI) / 180) })).toBeCloseTo(40, 6);
    expect(alignDegrees({ x: 0, y: 0 }, { x: -1, y: -0.1 })).toBeCloseTo(-5.71, 2);
  });
  test('an axis-aligned wall needs no rotation', () => {
    expect(alignDegrees({ x: 2, y: 1 }, { x: 2, y: 5 })).toBe(0);
    expect(Object.is(alignDegrees({ x: 0, y: 0 }, { x: 3, y: 0 }), -0)).toBe(false);
  });
});
