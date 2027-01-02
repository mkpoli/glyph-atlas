<script>
  // Full ids-input parts palette (Components / Common / Strokes / Compound / by stroke count /
  // Full Han repertoire / 5-stroke order search / Gongche / Tangut / Jurchen / Small Seal /
  // Shuishu / Bopomofo / Marks / Letters & Numbers / Hangul / Recent / Other scripts),
  // themed with Glyph Atlas's design tokens.
  import 'ids-input/fonts.css'
  import { IdsParts as LibraryIdsParts } from 'ids-input/svelte'
  import { cachedIdsMessages, getIdsAdapter, idsLocale, loadIdsMessages } from '../lib/idsAdapter.js'
  import { locale } from '../lib/i18n.svelte.js'

  let { disabled = false, recentKey = 'atlas.ids.recentParts', onpick } = $props()

  const adapter = getIdsAdapter()
  const mappedLocale = $derived(idsLocale(locale()))
  let messages = $state.raw(cachedIdsMessages(locale()))

  $effect(() => {
    const tag = mappedLocale
    messages = cachedIdsMessages(tag)
    let live = true
    loadIdsMessages(tag).then(loaded => { if (live) messages = loaded })
    return () => { live = false }
  })
</script>

<div class="ids-parts-host">
  <LibraryIdsParts {adapter} {disabled} {messages} locale={mappedLocale} {recentKey} {onpick} />
</div>

<style>
  .ids-parts-host {
    min-width: 0;
    --ids-ink: var(--ink);
    --ids-ink-soft: var(--ink-soft, var(--ink));
    --ids-muted: var(--muted);
    --ids-line: var(--line);
    --ids-control-border: var(--line-strong);
    --ids-line-strong: var(--line-strong);
    --ids-surface: var(--surface);
    --ids-surface-subtle: var(--surface-subtle);
    --ids-surface-selected: var(--surface-selected);
    --ids-accent: var(--accent);
    --ids-accent-light: var(--accent-light);
    --ids-focus: var(--focus-ring);
    --ids-fault: var(--fault);
  }
</style>
