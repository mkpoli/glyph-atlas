<script>
  // The character a crop is written as, in its script's colour, with its script name tightly beside it;
  // clicking the character leads to its own character page.
  import ReferenceGlyph from './ReferenceGlyph.svelte'
  import CopyValue from './CopyValue.svelte'
  import { scriptInfo } from '../lib/identity.js'
  import { hasCharacterPage, isSingle, pointOf } from '../lib/issues.js'
  import { characterAddress } from '../lib/addresses.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  let { char: written = '', script = '', size = 'lg' } = $props()
  // The script is the character's own, by its code point; the record's statement is used only for a
  // character the code point does not place. A hentaigana is coloured as hiragana and named for itself.
  const point = $derived(isSingle(written) ? [...written][0]?.codePointAt(0) ?? 0 : 0)
  const hentaigana = $derived(point >= 0x1B002 && point <= 0x1B11E)
  const own = $derived(scriptInfo(written).key)
  const KNOWN = ['hiragana', 'katakana', 'kanji', 'hangul', 'gugyeol', 'tangut', 'seal', 'odoriji', 'symbol', 'mixed', 'unknown']
  const key = $derived(own !== 'unknown' ? own : KNOWN.includes(scriptInfo(written, script).key) ? scriptInfo(written, script).key : 'unknown')
  const name = $derived(hentaigana ? t('script.hentaigana') : t(`script.${key}`))
  const charPoint = $derived(pointOf(written))
  const href = $derived(hasCharacterPage(written) && charPoint ? localize(characterAddress(charPoint)) : null)
</script>

<h2 class="crop-title">
  <span class="title-glyph copyable">
    {#if href}<a class="character-link" {href} aria-label={t('chips.showCharacter', { char: written })}><ReferenceGlyph char={written} script={key} {size} /></a>{:else}<ReferenceGlyph char={written} script={key} {size} />{/if}
    <CopyValue value={written} />
  </span>
  <small class="script-name">{name}</small>
</h2>

<style>
  .crop-title{display:inline-flex;align-items:center;gap:6px;margin:0}
  .title-glyph{display:inline-flex;align-items:center;gap:4px}
  .crop-title :global(.reference-glyph){font-size:42px;line-height:1.2}
  .character-link{color:inherit;text-decoration:none;border-radius:6px}
  .character-link:hover,.character-link:focus-visible{background:color-mix(in srgb, var(--accent) 12%, transparent)}
  .character-link:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .script-name{font-size:11px;font-weight:400;color:var(--muted);letter-spacing:.02em}
</style>
