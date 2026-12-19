import { describe, it, expect } from 'bun:test';
import { categoryOf, isExtJ, isHan, refiled } from './category';

describe('categoryOf', () => {
  it('files Tangut as its own script and leaves Khitan, which Unicode places between its blocks, out', () => {
    expect(['𗀀', '𘴀', '\u{18B00}'].map(categoryOf)).toEqual(['tangut', 'tangut', 'other']);
  });
  it('files every iteration mark under its script, kana or kanji', () => {
    expect(['ゝ', 'ヾ', '々', '〻', '〃', '〱', '〲', '〳〵', '〴', '\u{16FE0}', '\u{16FE1}', 'あ', '人'].map(categoryOf))
      .toEqual(['kana', 'kana', 'kanji', 'kanji', 'kanji', 'kana', 'kana', 'kana', 'kana', 'tangut', 'other', 'kana', 'kanji']);
  });
  it('files small seal as its own script, apart from the Han characters', () => {
    expect(['\u{3D000}', '\u{3FC3F}', '\u{3FC40}', '\u{33480}', '說'].map(categoryOf)).toEqual(['seal', 'seal', 'other', 'other', 'kanji']);
  });
  it('files CJK Unified Ideographs Extension J (U+323B0–U+3347F) as kanji', () => {
    expect(['\u{323B0}', '𲴳', '\u{3347F}', '\u{33480}'].map(categoryOf)).toEqual(['kanji', 'kanji', 'kanji', 'other']);
    expect(['\u{323AF}', '\u{323B0}', '𲴳', '\u{3347F}', '\u{33480}'].map(isExtJ)).toEqual([false, true, true, true, false]);
    expect(['\u{323AF}', '\u{323B0}', '𲴳', '\u{3347F}', '\u{33480}'].map(isHan)).toEqual([true, true, true, true, false]);
  });
});

describe('refiled', () => {
  it('refiles copies a decision moved to another script and keeps the rest', () => {
    expect(refiled([
      { id: 'a', category: 'kana', character: '仮' },
      { id: 'b', category: 'kanji', character: '仮' },
      { id: 'c', category: 'kana', character: '그' },
    ])).toEqual([
      { sql: 'UPDATE corpus_gallery SET category=? WHERE id=?', values: ['kanji', 'a'] },
      { sql: 'UPDATE corpus_gallery SET category=? WHERE id=?', values: ['hangul', 'c'] },
    ]);
  });
  it('keeps a copy only its old script was copied whole for, so an undo files it back', () => {
    expect(refiled([{ id: 'd', category: 'hangul', character: 'あ' }]))
      .toEqual([{ sql: 'UPDATE corpus_gallery SET category=? WHERE id=?', values: ['kana', 'd'] }]);
  });
});
