import { describe, expect, it } from 'vitest';
import { draftFromPose, draftPreview, parseDraft } from './poseDraft';

const d = (over: Partial<ReturnType<typeof draftFromPose>> = {}) => ({
  name: 'kitchen', x: '1.5', y: '-2', yawDeg: '90', original: null, ...over,
});

describe('parseDraft', () => {
  it('accepts a valid new pose and converts degrees to radians', () => {
    const r = parseDraft(d(), []);
    expect('pose' in r && r.pose.name).toBe('kitchen');
    expect('pose' in r && r.pose.yaw).toBeCloseTo(Math.PI / 2);
  });
  it('trims the name', () => {
    const r = parseDraft(d({ name: '  kitchen ' }), []);
    expect('pose' in r && r.pose.name).toBe('kitchen');
  });
  it('rejects names the server would reject', () => {
    expect(parseDraft(d({ name: 'kitchen table' }), [])).toHaveProperty('error');
    expect(parseDraft(d({ name: '' }), [])).toHaveProperty('error');
  });
  it('rejects a new pose whose name is taken', () => {
    expect(parseDraft(d(), ['kitchen'])).toHaveProperty('error');
  });
  it('allows saving an edited pose under its own name', () => {
    expect(parseDraft(d({ original: 'kitchen' }), ['kitchen'])).toHaveProperty('pose');
  });
  it('rejects renaming onto another existing pose', () => {
    expect(parseDraft(d({ name: 'door', original: 'kitchen' }), ['kitchen', 'door'])).toHaveProperty('error');
  });
  it('rejects empty and non-numeric coordinates', () => {
    expect(parseDraft(d({ x: '' }), [])).toHaveProperty('error');
    expect(parseDraft(d({ y: 'abc' }), [])).toHaveProperty('error');
    expect(parseDraft(d({ yawDeg: 'Infinity' }), [])).toHaveProperty('error');
  });
  it('draftFromPose round-trips through parseDraft', () => {
    const draft = draftFromPose({ name: 'door', x: 1.23456, y: -0.5, yaw: -Math.PI / 4 }, false);
    expect(draft.yawDeg).toBe('-45.0');
    const r = parseDraft(draft, ['door']);
    expect('pose' in r && r.pose.x).toBeCloseTo(1.235, 3);
  });
});

describe('draftPreview', () => {
  it('gives the position and yaw in radians while the fields parse', () => {
    const r = draftPreview(d({ name: '' }));
    expect(r).toMatchObject({ x: 1.5, y: -2 });
    expect(r!.yaw).toBeCloseTo(Math.PI / 2);
  });
  it('is null while any field is empty, non-numeric or infinite', () => {
    expect(draftPreview(d({ x: '' }))).toBeNull();
    expect(draftPreview(d({ y: '1.' + 'x' }))).toBeNull();
    expect(draftPreview(d({ yawDeg: 'Infinity' }))).toBeNull();
  });
});
