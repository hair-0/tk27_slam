import { describe, expect, test } from 'vitest';
import { diskHalfWidths, lineCells } from './brushMask';

// Same expected values as test_map_edit.py (test_brush_disk_shape, test_line_cells_bresenham):
// the preview and the saved map must agree cell for cell.
describe('brush footprint', () => {
  test('disk rows match the server', () => {
    expect(diskHalfWidths(0)).toEqual([0]);
    expect(diskHalfWidths(1)).toEqual([1, 1, 1]);
    expect(diskHalfWidths(2)).toEqual([1, 2, 2, 2, 1]);
    expect(diskHalfWidths(7)).toEqual([2, 4, 5, 6, 6, 7, 7, 7, 7, 7, 6, 6, 5, 4, 2]);
  });

  test('disk is symmetric and as wide as the brush', () => {
    for (const r of [3, 7, 20]) {
      const h = diskHalfWidths(r);
      expect(h).toEqual([...h].reverse());
      expect(h[r]).toBe(r);
    }
  });

  test('line cells match the server', () => {
    expect(lineCells([0, 0], [5, 2])).toEqual([[0, 0], [1, 0], [2, 1], [3, 1], [4, 2], [5, 2]]);
    expect(lineCells([3, 3], [3, 3])).toEqual([[3, 3]]);
    expect(lineCells([2, 5], [0, 0])).toEqual([[2, 5], [2, 4], [1, 3], [1, 2], [0, 1], [0, 0]]);
  });
});
