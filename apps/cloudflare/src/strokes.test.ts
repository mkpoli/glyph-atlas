import { describe, expect, it } from 'bun:test';
import { strokesOf, strokesOfPoint } from './strokes';

describe('stroke counts', () => {
  it('reads Unihan kTotalStrokes, summed over a text and blind to variation selectors', () => {
    expect(strokesOfPoint(0x4e00)).toBe(1);
    expect(strokesOfPoint(0x3400)).toBe(5);
    expect(strokesOf('所')).toBe(8);
    expect(strokesOf('處')).toBe(11);
    expect(strokesOf('葛\u{E0100}')).toBe(strokesOf('葛'));
    expect(strokesOf('一二')).toBe(3);
    expect(strokesOf('𠀀')).toBe(strokesOfPoint(0x20000));
    for (const none of ['は', 'ハ', '한', 'A', '', '一は']) expect(strokesOf(none)).toBeNull();
  });
});
