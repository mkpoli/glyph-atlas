<script>
  import ScriptText from './ScriptText.svelte'
  import ScriptLegend from './ScriptLegend.svelte'
  import ZiLink from './ZiLink.svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import { isSingle, NONE_KEY, offersSuggestions } from '../lib/issues.js'
  import { similar } from '../lib/client.js'
  import { lookAlikeLabels } from '../lib/lookAlikes.js'
  import { arrange } from '../lib/suggestionOrder.js'
  import { t, localize } from '../lib/i18n.svelte.js'
  // What a wrong or joined crop holds: the characters the recognisers suggest, for a wrong one the
  // characters its look-alikes are filed under, any character detected on demand via han2ids, and
  // any other picked from the character search. A joined crop's characters are picked one after another, or typed as a
  // run and taken with Enter.
  let { result = null, loading = false, contextResult = undefined, contextLoading = false,
    targetId = '', imageUrl = '', cropWindow = null, outgrown = false, issue, label, value = null, noneSelected = false, choose, disabled = false,
    element = $bindable(null) } = $props()
  let candidates = $state([]), scripts = $state({}), query = $state('')
  let han2ids = $state({ id: '', busy: false, progress: null, reading: null, error: '' })
  const joined = $derived(issue === 'merged')
  // A box drawn onto something else that no picture shows has nothing to read.
  const canDetect = $derived(!joined && Boolean(imageUrl) && !(outgrown && !cropWindow))
  // A reading is of the pixels it was made on: another crop, or another box drawn, starts over.
  const pixels = $derived(targetId + (cropWindow ? '@' + Object.values(cropWindow.cut).join() : ''))
  $effect(() => { if (han2ids.id !== pixels) han2ids = { id: pixels, busy: false, progress: null, reading: null, error: '' } })
  async function runHan2ids() {
    if (!canDetect || disabled || han2ids.busy) return
    const id = pixels, seen = cropWindow
    han2ids = { id, busy: true, progress: 0, reading: null, error: '' }
    try {
      const { detectCropCharacter } = await import('../lib/han2ids.js')
      const reading = await detectCropCharacter(imageUrl, {
        binarize: true, cropWindow: seen,
        onProgress: fraction => {
          if (pixels === id && han2ids.busy) han2ids = { ...han2ids, progress: Math.round(fraction * 100) }
        },
      })
      if (pixels !== id) return
      han2ids = { id, busy: false, progress: null, reading, error: '' }
    } catch {
      if (pixels !== id) return
      han2ids = { id, busy: false, progress: null, reading: null, error: t('suggestions.han2ids.failed') }
    }
  }
  // A choice that is none of the suggestions was picked from the search.
  const picked = $derived(value && !candidates.includes(value) ? value : '')
  // A joined crop's run so far, a suggestion or typed, which what is typed next joins.
  const run = $derived(joined && !noneSelected ? value ?? '' : '')
  function pickOther(item) {
    query = ''
    choose(joined ? run + item.char : item.char, false)
  }
  function takeRun(text) {
    const typed = text.replace(/\s+/g, '').normalize('NFC')
    if (!typed) return
    query = ''
    choose(run + typed, false)
  }
  /** Backspace in the empty box takes back the last character of a joined crop's run. */
  function eraseLast() {
    const marks = [...new Intl.Segmenter('ja', { granularity: 'grapheme' }).segment(run)].map(part => part.segment)
    choose(marks.length > 1 ? marks.slice(0, -1).join('') : null, false)
  }
  // Look-alikes are read only once the crop is called a wrong character. They were found by the published
  // image, so a box that has outgrown it (`outgrown`) has none.
  let alike = $state({ id: null, result: null })
  $effect(() => {
    if (issue !== 'character' || outgrown || !targetId || alike.id === targetId) return
    const id = targetId
    similar(id).then(result => { if (targetId === id) alike = { id, result } }, () => {})
  })
  const lookAlikes = $derived(issue === 'character' && !outgrown && alike.id === targetId ? lookAlikeLabels(alike.result, label) : [])
  const editionCandidates = $derived((result?.edition?.candidates || []).filter(c => c?.text))
  let order = [], previousKey = null
  $effect(() => {
    const key = pixels + (outgrown ? '!' : '') + ':' + (joined ? 'multiple' : 'single')
    const detected = han2ids.id === pixels ? (han2ids.reading?.candidates || []) : []
    const incoming = [...editionCandidates, ...detected, ...(result?.candidates || []), ...(contextResult?.candidates || [])]
      .filter(c => c.text && c.text !== label && (joined ? !isSingle(c.text) : isSingle(c.text)))
    const texts = new Set(incoming.map(c => c.text))
    scripts = Object.fromEntries(incoming.filter(c => c.script).map(c => [c.text, c.script]))
    if (key !== previousKey) order = []
    previousKey = key
    const symbols = incoming.filter(c => c.basis === 'symbol-parts').map(c => c.text)
    const arranged = arrange(order, [...texts], symbols, lookAlikes)
    order = arranged.order
    candidates = arranged.shown
  })
</script>

{#if offersSuggestions(issue)}
  <div class="character-suggestions" bind:this={element} tabindex="-1" aria-label={t('suggestions.label')}>
    <div class="suggestions-head">
      <div class="suggestions-heading">{t('suggestions.heading')}</div>
      {#if canDetect}
        <button type="button" class="han2ids-detect" disabled={disabled || han2ids.busy} onclick={runHan2ids}>
          {han2ids.busy
            ? (han2ids.progress != null && han2ids.progress < 100
              ? t('suggestions.han2ids.loading', { percent: han2ids.progress })
              : t('suggestions.han2ids.reading'))
            : t('suggestions.han2ids.detect')}
        </button>
      {/if}
    </div>
    {#if han2ids.reading}
      <p class="han2ids-reading" role="status">
        <span class="han2ids-tag">han2ids</span>
        {#each (han2ids.reading.readings?.length ? han2ids.reading.readings : [han2ids.reading]) as item, i (item.ids)}
          <span class="han2ids-item" class:primary={i === 0}>
            <span class="han2ids-ids" lang="zh-Hani">{item.ids}</span>
            <span class="han2ids-conf">{Math.round(item.confidence * 100)}%</span>
          </span>
        {/each}
      </p>
    {:else if han2ids.error}
      <p class="han2ids-error" role="alert">{han2ids.error}</p>
    {/if}
    {#if editionCandidates.length}
      <div class="edition-hints" role="group" aria-label={t('suggestions.edition.tag')}>
        <span class="edition-tag">{t('suggestions.edition.tag')}</span>
        {#each editionCandidates as item, i ((item.source_crop_id ?? '') + ':' + item.text + ':' + i)}
          <span class="edition-hint">
            {#if item.text !== label && (joined ? !isSingle(item.text) : isSingle(item.text))}
              <button type="button" class="edition-char" class:chosen={value === item.text} {disabled} aria-pressed={value === item.text}
                onclick={() => choose(value === item.text ? null : item.text, false)}><ScriptText text={item.text} script={scripts[item.text]} /></button>
            {:else}
              <span class="edition-char static"><ScriptText text={item.text} script={scripts[item.text]} /></span>
            {/if}
            {#if item.source_edition}<span class="edition-source">{item.source_edition}</span>{/if}
            {#if item.source_crop_id}
              <a class="edition-link" href={localize('/crop/' + encodeURIComponent(item.source_crop_id))} target="_blank" rel="noopener"
                aria-label={`${t('suggestions.edition.view')} ${item.text}${item.source_edition ? ' (' + item.source_edition + ')' : ''}`}>{t('suggestions.edition.view')}</a>
            {/if}
          </span>
        {/each}
      </div>
    {/if}
    {#if candidates.length || picked}
      <div class="suggestion-options">
        {#each candidates as text (text)}
          <span class="suggestion-choice"><button type="button" class:chosen={value === text} {disabled} aria-pressed={value === text}
            onclick={() => choose(value === text ? null : text, false)}><ScriptText {text} script={scripts[text]} /></button><ZiLink character={text} compact /></span>
        {/each}
        {#if picked}
          <span class="suggestion-choice picked"><button type="button" class="chosen" {disabled} aria-pressed="true" title={t('common.clear')}
            onclick={() => choose(null, false)}><ScriptText text={picked} /><span class="picked-clear" aria-hidden="true">×</span></button><ZiLink character={picked} compact /></span>
        {/if}
      </div>
      <ScriptLegend />
    {/if}
    {#if loading || contextLoading}<p class="suggestions-loading" role="status">{t('suggestions.finding')}</p>
    {:else if !candidates.length && !picked}<p class="suggestions-empty">{t('suggestions.none')}</p>{/if}
    <div class="suggestion-end">
      <div class="suggestion-pick"><CharacterSearch compact codePoints bind:value={query} label={run ? t('suggestions.pick.next') : t('corpus.chooseAnother')}
        placeholder={run ? t('suggestions.pick.next') : t('search.placeholder')} onselect={pickOther} runs={joined} onsubmit={joined ? takeRun : null} onerase={run ? eraseLast : null} /></div>
      <button type="button" class="no-suggestion" class:chosen={noneSelected} aria-pressed={noneSelected} aria-keyshortcuts={NONE_KEY} {disabled} onclick={() => choose(null, true)}>{#if noneSelected}<span aria-hidden="true">✓ </span>{/if}{t('suggestions.noneOfThese')}<kbd aria-hidden="true">{NONE_KEY.toUpperCase()}</kbd></button>
    </div>
  </div>
{/if}

<style>
  .suggestions-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
  .suggestions-head .suggestions-heading{margin:0}
  .han2ids-detect{font-size:12px;padding:5px 10px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:var(--ink);cursor:pointer}
  .han2ids-detect:hover:not(:disabled){border-color:var(--accent);color:var(--accent)}
  .han2ids-detect:disabled{opacity:.6;cursor:default}
  .han2ids-reading,.han2ids-error{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 10px;font-size:12px;color:var(--muted)}
  .han2ids-error{color:var(--danger,#b42318)}
  .han2ids-tag{padding:1px 6px;border-radius:999px;background:var(--accent-light);color:var(--accent);font-size:11px;font-weight:600}
  .han2ids-item{display:inline-flex;align-items:baseline;gap:4px;padding:1px 6px;border-radius:6px;background:var(--surface);border:1px solid var(--line)}
  .han2ids-item.primary{border-color:var(--accent)}
  .han2ids-ids{font-size:14px;color:var(--ink)}
  .han2ids-conf{font-size:11px;font-variant-numeric:tabular-nums}
  .edition-hints{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:0 0 10px;font-size:12px;color:var(--muted)}
  .edition-tag{padding:1px 7px;border-radius:999px;background:var(--accent-light);color:var(--accent);font-size:11px;font-weight:600}
  .edition-hint{display:inline-flex;align-items:center;gap:5px;padding:2px 7px;border:1px solid var(--line);border-radius:7px;background:var(--surface)}
  .edition-char{display:inline-flex;align-items:center;justify-content:center;min-width:24px;min-height:24px;font-size:16px;line-height:1.1;color:var(--ink);background:none;border:0;padding:1px 4px;border-radius:4px;cursor:pointer}
  .edition-char:hover:not(:disabled){color:var(--accent)}
  .edition-char.chosen{color:var(--accent);background:var(--accent-light)}
  .edition-char.static{cursor:default}
  .edition-source{font-size:11px;color:var(--muted)}
  .edition-link{display:inline-flex;align-items:center;min-height:24px;padding:0 4px;font-size:11px;color:var(--accent);text-decoration:none}
  .edition-link:hover{text-decoration:underline}
  .suggestion-choice{display:flex;flex-direction:column;align-items:center;gap:4px}
  .suggestion-options{display:flex;flex-wrap:wrap;gap:8px}
  .character-suggestions :global(.script-legend){margin-top:12px}
  .suggestion-options button{font-size:24px;padding:10px 14px;min-width:48px;max-width:100%;overflow-wrap:anywhere}
  .picked button{display:inline-flex;align-items:center;gap:8px}
  .picked-clear{font-size:14px;color:var(--muted)}
  .suggestions-loading,.suggestions-empty{margin-top:10px}
  .suggestion-end{display:flex;flex-wrap:wrap;align-items:center;gap:10px;margin-top:16px}
  .suggestion-pick{flex:1 1 14em;min-width:0}
  .suggestion-pick :global(.character-search){width:100%;min-width:0}
  .no-suggestion{display:inline-flex;align-items:center;gap:8px;font-size:12px;padding:11px 14px;color:var(--ink);border:1px solid var(--line);background:var(--surface);border-radius:7px;cursor:pointer}
  .no-suggestion kbd{font-family:"GenZui Sans",ui-monospace,monospace;font-size:9px;color:var(--muted)}
  .no-suggestion.chosen{background:var(--accent-light);border-color:var(--accent);color:var(--accent)}
  @media(hover:none) and (pointer:coarse){.no-suggestion kbd{display:none}}
</style>
