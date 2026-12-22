<script>
  // The crop's grapheme (字種) row, aligned on the same left-label rail as 讀音, 字樣 and 書體:
  // the grapheme its character is filed under, any other grapheme it writes (后 writes 後 too),
  // any already claimed, inline suggested alternative graphemes beside them, and a `+⌕` button
  // matching CropForm's picker to search for another grapheme. A click saves at once and files the
  // crop under it; clicking one's own choice again takes it back.
  import { tick } from 'svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import ScriptText from './ScriptText.svelte'
  import { graphemeLabel, knownGraphemeHead, labelParts } from '$worker/graphemeLabel.ts'
  import { graphemeChoices, graphemeOf, setGrapheme } from '../lib/cropGraphemes.js'
  import { dedupeGraphemeSuggestions, isPlaceholderChar, isUnassigned, UNRESOLVED } from '../lib/identity.js'
  import { graphemeAddress } from '../lib/addresses.js'
  import { hasCharacterPage } from '../lib/issues.js'
  import { keyText } from '../lib/codePoints.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { signedInUser } from '../lib/session.svelte.js'

  let { item, naming = null, disabled = false, working = null, saved = null, suggestions = [] } = $props()
  let offered = $state({ char: null, own: null, writes: [] }), found = $state([]), resolvedSuggestions = $state({})
  let searching = $state(false), query = $state(''), error = $state(''), pending = $state(false)
  let addButton = $state(null)
  const rawWritten = $derived(naming ?? (isUnassigned(item) ? '' : item?.written_character ?? item?.label ?? ''))
  const written = $derived(isPlaceholderChar(rawWritten) ? '' : rawWritten)
  const shownId = $derived(item?.id ?? null)
  $effect(() => { void shownId; searching = false; query = ''; error = ''; found = [] })
  $effect(() => {
    const asked = written
    if (!asked) return
    graphemeChoices(asked).then(choices => { if (asked === written) offered = { char: asked, ...choices } })
      .catch(e => { if (asked === written) error = e.message })
  })
  // Resolve each suggested character to its grapheme head so non-standard variants (e.g. 緫 and 總)
  // collapse into one grapheme chip and never duplicate an existing chip.
  $effect(() => {
    const missing = [...new Set((suggestions ?? []).map(cand => cand?.text).filter(text => text && !Object.hasOwn(resolvedSuggestions, text)))]
    if (!missing.length) return
    let stale = false
    Promise.all(missing.map(text => graphemeOf({ char: text }).then(head => [text, head], () => null))).then(entries => {
      if (stale) return
      const next = { ...resolvedSuggestions }
      let changed = false
      for (const entry of entries) {
        if (entry && !Object.hasOwn(next, entry[0])) { next[entry[0]] = entry[1]; changed = true }
      }
      if (changed) resolvedSuggestions = next
    })
    return () => { stale = true }
  })
  const claim = $derived(item?.grapheme_claim ?? null)
  const disputed = $derived(claim?.status === 'disputed')
  const ready = $derived(offered.char === written)
  // Immediate fallback before `graphemeChoices` resolves so the row never renders empty.
  const fallbackOwn = $derived.by(() => {
    if (naming) return null
    const filed = item?.grapheme
    if (filed && typeof filed === 'object' && filed.char) return isPlaceholderChar(filed.char) ? null : { code_point: filed.code_point, char: filed.char }
    if (typeof filed === 'string' && keyText(filed)) {
      const char = keyText(filed)
      return isPlaceholderChar(char) ? null : { code_point: filed, char }
    }
    return null
  })
  const own = $derived(ready ? offered.own : fallbackOwn)
  // The grapheme the crop is filed under: the claimed one, or its character's while nobody has claimed
  // one or the claims disagree; null while the grapheme is marked unknown.
  const unknown = $derived(Boolean(claim?.values?.some(v => v.state === UNRESOLVED)))
  const unknownCurrent = $derived(!disputed && claim?.values?.length === 1 && claim.values[0].state === UNRESOLVED)
  const current = $derived(unknownCurrent ? null : claim?.values?.length && !disputed ? claim.values[0].grapheme : own?.code_point ?? null)
  const me = $derived(signedInUser()?.id ?? null)
  const chips = $derived.by(() => {
    const list = ready ? [offered.own, ...offered.writes].filter(Boolean) : [fallbackOwn].filter(Boolean)
    for (const value of [...(claim?.values ?? []).filter(v => v.grapheme).map(v => ({ char: v.char, code_point: v.grapheme })), ...found])
      if (!list.some(chip => chip.code_point === value.code_point)) list.push(value)
    return list
  })
  const currentChip = $derived(unknownCurrent ? null : chips.find(chip => chip.code_point === current) ?? chips[0] ?? null)
  const graphemeHref = $derived(currentChip && hasCharacterPage(currentChip.char)
    ? localize(graphemeAddress(currentChip.code_point, currentChip.char)) : null)
  // Collapse suggestions by grapheme (so 総 and 總 never appear together) and exclude graphemes already in `chips`.
  const suggested = $derived(dedupeGraphemeSuggestions(suggestions, {
    chips,
    written,
    resolved: resolvedSuggestions,
    knownHead: knownGraphemeHead,
  }))
  const claimed = key => Boolean(claim?.values?.some(v => v.grapheme === key))
  const mine = key => Boolean(me && claim?.values?.some(v => v.grapheme === key && v.by?.includes(me)))
  const mineUnknown = $derived(Boolean(me && claim?.values?.some(v => v.state === UNRESOLVED && v.by?.includes(me))))

  // A pick from search or suggestions resolves its grapheme first; nothing else saves until it has.
  async function save(key, picked = null, chosenChar = null) {
    if (disabled || pending) return
    const crop = item, setWorking = working, onSaved = saved
    pending = true; setWorking?.(true); error = ''
    let done = false
    try {
      if (picked) {
        // A form row is filed where the search found it: a Compendium record goes under the character it is
        // a written form of (𭗐 under 嵌), whatever grapheme its code point has elsewhere.
        const head = picked.form_row && picked.grapheme ? { char: picked.grapheme.char, code_point: picked.grapheme.code_point }
          : await graphemeOf(picked)
        if (!chips.some(chip => chip.code_point === head.code_point)) found = [...found, head]
        chosenChar = picked.char ?? head.char
        if (mine(head.code_point)) {
          onSaved?.(crop, crop, chosenChar)
          done = true
          return
        }
        key = head.code_point
      }
      const cropOwn = naming ? null : (ready ? offered.own?.code_point : fallbackOwn?.code_point ?? null)
      onSaved?.(await setGrapheme(crop, key, cropOwn), crop, key == null ? null : chosenChar)
      done = true
    } catch (e) { error = e.message }
    finally { pending = false; setWorking?.(false); if (done && searching) closeSearch() }
  }
  const choose = chip => save(mine(chip.code_point) ? null : chip.code_point, null, chip.char)
  function pick(result) { query = ''; save(null, result) }
  function closeSearch(refocus = true) {
    searching = false
    if (refocus) tick().then(() => addButton?.focus({ preventScroll: true }))
  }
  function keydown(event) {
    if (!searching || event.key !== 'Escape' || event.defaultPrevented) return
    event.preventDefault(); if (!pending) closeSearch()
  }
</script>

<svelte:window onkeydown={keydown} />

<div class="grapheme-field">
  <div class="grapheme-row">
    <span class="grapheme-label" aria-hidden="true">{t('chips.grapheme')}</span>
    <div class="grapheme-chips" role="group" aria-label={t('chips.grapheme')}>
      {#each chips as chip (chip.code_point)}
        <button type="button" class="grapheme-chip" class:current={chip.code_point === current} class:claimed={claimed(chip.code_point)}
          aria-pressed={chip.code_point === current} disabled={disabled || pending}
          title={chip.code_point === current && own && chip.code_point !== own.code_point ? t('grapheme.readAs', { char: written, grapheme: graphemeLabel(chip.char) }) : chip.code_point}
          onclick={() => choose(chip)}>
          <ScriptText {...labelParts(chip.char)} titled={false} />
        </button>
      {/each}
      <button type="button" class="grapheme-chip grapheme-unknown" class:current={unknownCurrent} class:claimed={unknown}
        aria-pressed={unknownCurrent} disabled={disabled || pending} title={t('grapheme.unknown.title')} aria-label={t('grapheme.unknown.title')}
        onclick={() => save(mineUnknown ? null : UNRESOLVED)}>？</button>
      {#if disputed}<span class="grapheme-note">{t('grapheme.disputed')}</span>{/if}
      {#if suggested.length}
        <span class="grapheme-sep" aria-hidden="true"></span>
        {#each suggested as cand (cand.code_point)}
          <button type="button" class="grapheme-chip suggested" disabled={disabled || pending}
            title={t('suggestions.heading')} onclick={() => pick({ char: cand.headChar, code_point: cand.code_point })}>
            <ScriptText {...labelParts(cand.headChar)} titled={false} />
          </button>
        {/each}
      {/if}
    </div>
    <button type="button" class="grapheme-add" bind:this={addButton} disabled={disabled || pending}
      aria-expanded={searching} aria-label={t('grapheme.change')} title={t('grapheme.change')}
      onclick={() => searching = !searching}><span>+⌕</span></button>
  </div>
  {#if searching}
    <div class="grapheme-picker" role="dialog" aria-label={t('grapheme.find')}>
      <div class="grapheme-picker-head">
        <CharacterSearch compact codePoints autofocus graphemes bind:value={query} label={t('grapheme.find')} placeholder={t('grapheme.find')} onselect={pick}
          oncreate={text => pick({ char: text, code_point: [...text].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ') })} />
        {#if graphemeHref && currentChip}
          <a class="grapheme-link" href={graphemeHref} title={currentChip.code_point}>
            <ScriptText {...labelParts(currentChip.char)} titled={false} />
            <span aria-hidden="true">↗</span>
          </a>
        {/if}
      </div>
    </div>
  {/if}
  {#if error}<span class="grapheme-error" role="alert">{error}</span>{/if}
</div>

<style>
  .grapheme-field{display:flex;flex-direction:column;gap:8px;margin:10px 0 8px}
  .grapheme-row{display:flex;align-items:center;gap:12px}
  .grapheme-label{flex:none;font-size:12px;color:var(--muted)}
  .grapheme-chips{display:flex;flex-wrap:wrap;align-items:center;gap:6px;flex:1 1 0;min-width:0;min-height:36px}
  .grapheme-chip{display:inline-flex;align-items:center;padding:4px 10px;font-size:21px;line-height:1.2;
    font-family:var(--char-font);transition:border-color 150ms ease-out,background 150ms ease-out,scale 150ms ease-out}
  .grapheme-chip:not(:disabled):hover{border-color:var(--accent)}
  .grapheme-chip:not(:disabled):active{scale:.97}
  .grapheme-chip:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .grapheme-chip.current{border:2px solid var(--accent);padding:3px 9px;background:var(--accent-light)}
  .grapheme-chip.claimed:not(.current){border-style:dashed;border-color:var(--accent)}
  .grapheme-chip.grapheme-unknown:not(.current){border-style:dashed;color:var(--muted)}
  .grapheme-chip.suggested{border-style:dashed;background:var(--surface-subtle);color:var(--muted)}
  .grapheme-chip.suggested:not(:disabled):hover{color:var(--ink);background:var(--surface)}
  .grapheme-sep{width:1px;height:20px;background:var(--line);margin:0 2px;flex:none}
  .grapheme-note{font-size:12px;color:var(--muted)}
  .grapheme-add{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:40px;min-height:36px;padding:4px 10px;
    font-size:20px;line-height:1.2;color:var(--muted);border-style:dashed;
    transition:border-color 150ms ease-out,color 150ms ease-out,scale 150ms ease-out}
  .grapheme-add:not(:disabled):hover,.grapheme-add[aria-expanded="true"]{color:var(--accent);border-color:var(--accent)}
  .grapheme-add:not(:disabled):active{scale:.97}
  .grapheme-add:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .grapheme-picker{display:flex;flex-direction:column;gap:8px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
  .grapheme-picker-head{display:flex;align-items:center;gap:10px}
  .grapheme-picker :global(.character-search){flex:1 1 0;min-width:0}
  .grapheme-link{flex:none;display:inline-flex;align-items:center;gap:3px;font-size:14px;font-family:var(--char-font);
    color:var(--accent);text-decoration:none;border-radius:4px;padding:2px 4px;white-space:nowrap}
  .grapheme-link:hover{text-decoration:underline;text-underline-offset:3px}
  .grapheme-link:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .grapheme-error{font-size:12px;color:var(--wrong)}
</style>
