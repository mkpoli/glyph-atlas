import { describe, expect, test } from 'bun:test';
import { compose } from './compose';

describe('compose', () => {
  test('keeps a compatibility ideograph inside a description', () => {
    // 䕃 U+4543 U+E0103 (MJ004167) has the split grass head 艹 U+FA5E; NFC would join it as 艹 U+8279.
    const description = '⿱\uFA5E隂\u{E0100}';
    expect(compose(description)).toBe(description);
    expect(description.normalize('NFC')).not.toBe(description);
  });

  test('composes everything else', () => {
    expect(compose('は\u3099\uFA66')).toBe('ば\uFA66');
    expect(compose('\uF96F')).toBe('\uF96F');
    expect(compose('か\u3099')).toBe('が');
  });
});
