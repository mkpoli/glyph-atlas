// A character's sequence written with the grass heads its glyph draws. Atlas Sans splits the head of
// some characters in two (菄), where a sequence writes the joined 艹 (⿱艹東); those characters are
// written with 艹󠄂 (⿱艹󠄂東), which Atlas Sans draws split, so a sequence shown beside the character
// draws it as it stands. The table is made by `tools/build-grass-heads.mjs`.
import table from './grassHeads.json'

const SPLIT = /艹\u{E0102}/gu

/**
 * `sequence`, the sequence of `char`, as its glyph in the face `face` draws it: the table's spelling
 * where the table holds `char` and spells `sequence` with split heads, else `sequence` as it is. Only
 * Atlas Sans is described.
 */
export function drawnHeads(char, sequence, face = 'sans') {
  const drawn = face === 'sans' ? table[char] : undefined
  return drawn && drawn.replace(SPLIT, '艹') === sequence ? drawn : sequence
}
