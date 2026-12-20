<script>
  // Every occurrence of a run of characters: the crops that follow each other on a line, shown as they
  // sit on the page (`RunImage`), with the book and page they come from. The run's own text is written
  // the way most of its occurrences are: down the page or across it. Pages arrive as the reader nears the
  // end, and while more are to come the grid shows whole rows only. A run of many characters gets a
  // taller cell, so its crops stay legible down a column. A card opens the occurrence (`RunOccurrence`):
  // its page, its characters and its source. The run can be narrowed to one of the written forms its
  // graphemes gather (`FormFilter`), to a group of how its letterforms were made or to a work, and placed
  // by that group or by work, and the sequences near it are one link away. The search box above it
  // goes on to the next search: a run found on a line opens its own page, anything else the collection's search.
  import { tick, untrack } from 'svelte'
  import { beforeNavigate, goto } from '$app/navigation'
  import CharacterSearch from './CharacterSearch.svelte'
  import RunCandidate from './RunCandidate.svelte'
  import RunImage from './RunImage.svelte'
  import RunOccurrence from './RunOccurrence.svelte'
  import ScriptText from './ScriptText.svelte'
  import SiteLinks from './SiteLinks.svelte'
  import HandFilter from './HandFilter.svelte'
  import FormFilter from './FormFilter.svelte'
  import WorkFilter from './WorkFilter.svelte'
  import { RUN_FIRST, runAddress, runOccurrences, runRelated } from '../lib/ngrams.js'
  import { tileDate } from '../lib/dating.js'
  import { characterAddress, collectionAddress } from '../lib/addresses.js'
  import { codesOf } from '../lib/graphemeGroups.js'
  import { SearchGroups } from '../lib/searchGroups.svelte.js'
  import { runText } from '../lib/runs.js'
  import { mergeCropPatch, occurrenceState, occurrenceWritten, resolveInspectedCrop } from '../lib/sequenceReview.js'
  import { character, number } from '../lib/client.js'
  import { sourceTitle } from '../lib/seo.js'
  import { t, localize, delocalize } from '../lib/i18n.svelte.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { rewriteAddress } from '../lib/listAddress.js'

  let { text, work: given = '', form: written = '', hand: handed = '', sort: ordered = '', inspect } = $props()
  let work = $state(untrack(() => given)), form = $state(untrack(() => written)), hand = $state(untrack(() => handed)), sort = $state(untrack(() => ordered))
  let hands = $state(null), works = $state([]), forms = $state(null)
  let items = $state([]), total = $state(null), more = $state(false)
  let offset = $state(0), vertical = $state(true), size = $state(2)
  let loading = $state(true), error = $state(''), ended = $state(false), requestId = 0
  // The runs near this one; a reading that fails leaves their links out.
  let related = $state(null)
  // The occurrence open in its dialog, and the card it was opened from, which takes the focus back.
  let detailIndex = $state(null), opener = null
  const detail = $derived(detailIndex !== null ? items[detailIndex] ?? null : null)
  const previousDetail = $derived(detailIndex !== null && detailIndex > 0 ? () => { detailIndex -= 1 } : null)
  const nextDetail = $derived(detailIndex !== null && detailIndex + 1 < shown.length ? () => { detailIndex += 1 } : null)
  const detailPosition = $derived(detailIndex !== null ? `${number(detailIndex + 1)} / ${number(total ?? items.length)}` : '')
  // The page behind an open modal is inert, so the card takes the focus once the dialog has gone.
  async function closeDetail() {
    const at = detailIndex, card = (at !== null ? grid?.querySelectorAll('.run-open')[at] : null) ?? opener
    detailIndex = null; opener = null
    await tick()
    card?.focus()
  }

  function patchRunCrop(id, delta) {
    items = items.map(occ => occ.crops.some(crop => crop.id === id)
      ? { ...occ, crops: occ.crops.map(crop => crop.id === id ? mergeCropPatch(crop, delta) : crop) }
      : occ)
  }

  async function cropInspected(id, result, how) {
    const existing = items.flatMap(o => o.crops).find(c => c.id === id)
    const updated = await resolveInspectedCrop(existing, id, result, how, character)
    if (updated) patchRunCrop(id, updated)
  }

  async function load(append = false) {
    const id = ++requestId
    loading = true; error = ''
    try {
      const page = await runOccurrences(text, append ? { work, form, hand, sort, offset } : { work, form, hand, sort, limit: RUN_FIRST })
      if (id !== requestId) return
      items = append ? [...items, ...page.items] : page.items
      // Only the first page carries the count.
      if (!append) { total = page.total; more = page.more; vertical = page.vertical; hands = page.hands; works = page.works; forms = page.forms; ended = false }
      // A page that reads no further ends the list, so a run whose rows went since its count stops asking.
      if (append && page.next_offset <= offset) ended = true
      offset = page.next_offset; size = page.size
    } catch (e) { if (id === requestId) error = e.message }
    finally { if (id === requestId) loading = false }
  }
  $effect(() => {
    const leaving = new AbortController()
    untrack(() => load())
    runRelated(untrack(() => text), { signal: leaving.signal }).then(found => { related = found }).catch(() => {})
    return () => leaving.abort()
  })
  // A choice reloads the page from its start and is kept in the address, so a copy of it shows the same.
  function choose(change) {
    work = change.work ?? work; form = change.form ?? form; hand = change.hand ?? hand; sort = change.sort ?? sort; detailIndex = null
    const target = localize(runAddress(text, { work, form, hand, sort }))
    rewriteAddress(target, {})
    rememberLastBrowse(target, p => delocalize(p).path)
    load()
  }
  const searchGroups = new SearchGroups()
  let query = $state(''), searchRound = $state(0)
  const run = $derived(runText(query))
  // A run the site holds no occurrence of goes to the collection's search, which still has its characters.
  // A count that answers after the reader has chosen something else, or left the page, is dropped.
  let searchId = 0
  $effect(() => () => { searchId += 1 })
  beforeNavigate(() => { searchId += 1 })
  async function search(value) {
    const term = value.trim(), id = ++searchId
    if (!term) return
    // The run on show searched again is the run without its filters, under a fresh box with no rows.
    if (term === text) { query = ''; searchRound += 1; choose({ work: '', form: '', hand: '', sort: '' }); return }
    const [found, nearFound] = runText(term)
      ? await Promise.all([runOccurrences(term, { limit: 1 }).catch(() => null), runRelated(term).catch(() => null)])
      : [null, null]
    if (id !== searchId) return
    goto(localize(found?.total || nearFound?.iteration?.length ? runAddress(term) : collectionAddress({ q: term })))
  }
  function openCharacter(item) { goto(localize(characterAddress(item.code_point))) }
  const near = $derived([
    ['iteration', () => t('run.near.iteration'), related?.iteration ?? []],
    ['inside', () => t('run.near.inside'), related?.inside?.map(run => ({ text: run })) ?? []],
    ['longer', () => t('run.near.longer'), related?.longer ?? []],
    ['siblings', () => t('run.near.siblings', { lead: related?.lead }), related?.siblings ?? []],
  ].filter(([, , runs]) => runs.length))

  // An occurrence whose record cannot be read is left off its page, so the pages run on by the rows read.
  const hasMore = $derived(total !== null && offset < total && !ended)

  let grid = $state(), sentinel = $state(), columns = $state(0), nearEnd = $state(false)
  const shown = $derived(hasMore && columns && items.length >= columns ? items.slice(0, Math.floor(items.length / columns) * columns) : items)
  $effect(() => { if (nearEnd && hasMore && !loading && !error) untrack(() => load(true)) })
  $effect(() => {
    if (!grid) return
    const measure = () => { columns = getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(grid)
    return () => observer.disconnect()
  })
  $effect(() => {
    if (!sentinel) return
    const observer = new IntersectionObserver(entries => { nearEnd = entries.at(-1).isIntersecting }, { rootMargin: '0px 0px 1200px 0px' })
    observer.observe(sentinel)
    return () => observer.disconnect()
  })
  // A corpus glyph's record names its book in `source.title`, a crop's in `source`.
  const where = crop => [sourceTitle(crop), crop.page_number ? t('tile.page', { page: crop.page_number }) : null, tileDate(crop) || null].filter(Boolean).join(' · ')
</script>

<section class="explore run-view">
  <div class="page-status">
    <h1 class="visually-hidden">{text}</h1>
    <SiteLinks />
  </div>
  <header class="run-heading">
    <div class="run-top" onfocusin={e => { if (e.target.matches('.character-search input')) searchGroups.read() }}>
      <a class="quiet-link" href={localize(collectionAddress({ work }))}>← {t('nav.explore')}</a>
      {#snippet runLead()}{#key run}<RunCandidate text={run} />{/key}{/snippet}
      {#key searchRound}<CharacterSearch bind:value={query} autofocus={searchRound > 0} onselect={openCharacter} onsubmit={search} runs groupOf={searchGroups.groupOf} countOf={searchGroups.countOf}
        onform={form => openCharacter({ code_point: codesOf(form) })} lead={run ? runLead : null} />{/key}
    </div>
    <p><b class:vertical><ScriptText {text} /></b>{#if total !== null}<span>{more ? t('run.occurrences.more', { count: total }) : t('run.occurrences', { count: total })}</span>{/if}</p>
  </header>
  <div class="run-controls">
    {#if forms && (forms.length > 1 || form)}<FormFilter {forms} value={form} onchange={value => choose({ form: value })} />{/if}
    {#if hands}<HandFilter counts={hands} value={hand} onchange={value => choose({ hand: value })} />{/if}
    <div class="run-order">
      <nav class="orders" aria-label={t('run.order.label')}>
        <button class:active={sort !== 'source'} aria-pressed={sort !== 'source'} onclick={() => choose({ sort: '' })}>{t('run.order.hand')}</button>
        <button class:active={sort === 'source'} aria-pressed={sort === 'source'} onclick={() => choose({ sort: 'source' })}>{t('run.order.source')}</button>
      </nav>
      <WorkFilter {works} value={work} onchange={value => choose({ work: value })} />
    </div>
  </div>
  {#if near.length}
    <nav class="run-near" aria-label={t('run.near.label')}>
      {#each near as [id, label, runs] (id)}
        <div class="near-row"><span class="near-label">{label()}</span>
          <ul>{#each runs as run (run.text)}
            <li><a href={localize(runAddress(run.text, { work, hand, sort }))}><ScriptText text={run.text} />{#if run.n}<small>{number(run.n)}</small>{/if}</a></li>
          {/each}</ul>
        </div>
      {/each}
    </nav>
  {/if}
  {#if error}<div class="error-message" role="alert">{error}<button onclick={() => load(items.length > 0)}>{t('common.tryAgain')}</button></div>{/if}
  <div class="run-grid" bind:this={grid} aria-busy={loading} style:--run-size={size}>
    {#if loading && !items.length}{#each Array(12) as _}<div class="glyph-skeleton"></div>{/each}{/if}
    {#each shown as occurrence, i (occurrence.crops[0].id)}
      {@const occState = occurrenceState(occurrence.crops)}
      {@const occWritten = occurrenceWritten(occurrence.crops, text)}
      <article class="run-occurrence" class:decided-checked={occState === 'checked'} class:decided-flagged={occState === 'flagged'}>
        <button class="run-open" onclick={event => { opener = event.currentTarget; detailIndex = i }} aria-label={[t('run.detail.open', { run: occWritten?.written ?? text }), where(occurrence.crops[0])].filter(Boolean).join(' · ')}>
          <span class="run-page"><RunImage crops={occurrence.crops} page={occurrence.page} vertical={occurrence.vertical} /></span>
          <span class="run-meta">
            {#if occWritten}
              <span class="run-forms">{#each occWritten.forms as form, j (j)}<span class:transcribed={form.transcribed}><ScriptText text={form.text} titled={false} /></span>{/each}{#if occState === 'checked' || occState === 'flagged'}<span class="run-verdict" aria-hidden="true">{occState === 'checked' ? '✓' : '!'}</span>{/if}</span>
            {/if}
            <span class="run-where">{where(occurrence.crops[0])}</span>
          </span>
        </button>
      </article>
    {/each}
  </div>
  {#if !loading && !error && total === 0}<p class="run-empty">{t('run.empty')}</p>{/if}
  <div class="scroll-sentinel" bind:this={sentinel} aria-hidden="true">{#if hasMore && loading && items.length}…{/if}</div>
  {#if detail}<RunOccurrence occurrence={detail} {text} more={work || form || hand ? localize(runAddress(text)) : null} onmore={() => choose({ work: '', form: '', hand: '' })} previous={previousDetail} next={nextDetail} position={detailPosition} close={closeDetail}
    onupdated={patchRunCrop} inspect={id => inspect(id, detail.crops, cropInspected)} />{/if}
</section>

<style>
  .run-heading{display:flex;flex-direction:column;gap:10px;border-top:1px solid var(--line);padding:18px 0}
  .run-top{display:flex;flex-wrap:wrap;align-items:center;gap:12px 28px}
  .run-top :global(.character-search){flex:1 1 200px;min-width:200px;max-width:420px}
  .run-heading p{display:flex;align-items:baseline;gap:14px;margin:0}
  .run-heading b{font-size:40px;font-weight:500;line-height:1.1}
  .run-heading b.vertical{writing-mode:vertical-rl;text-orientation:upright}
  .run-heading p>span{color:var(--muted);font-size:13px}
  .run-controls{display:flex;flex-direction:column;gap:2px;padding-bottom:12px}
  .run-order{position:relative;display:flex;align-items:center;gap:16px;padding-top:10px;min-width:0}
  .run-order :global(.work-control){position:static}
  .run-order :global(.work-menu){top:100%;left:0;right:auto;width:min(360px,100%)}
  .orders{display:flex;flex-shrink:0;border:1px solid var(--line);border-radius:8px;padding:2px}
  .orders button{border:0;border-radius:6px;background:transparent;padding:5px 10px;font-size:12px;white-space:nowrap}
  .orders .active{background:var(--surface-selected);color:var(--ink)}
  .run-near{display:flex;flex-direction:column;gap:8px;border-top:1px solid var(--line);padding:12px 0 14px}
  .near-row{display:flex;align-items:baseline;gap:12px;min-width:0}
  .near-label{flex:0 0 auto;max-width:9em;font-size:12px;color:var(--muted)}
  .near-row ul{display:flex;flex-wrap:wrap;gap:6px;list-style:none;margin:0;padding:0;min-width:0}
  .near-row a{display:flex;align-items:baseline;gap:6px;border:1px solid var(--line);border-radius:8px;padding:5px 10px;font-size:15px;color:inherit;text-decoration:none}
  .near-row a:hover,.near-row a:focus-visible{background:var(--surface-selected)}
  .near-row small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .run-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;background:var(--line);border:1px solid var(--line)}
  .run-occurrence{position:relative;display:flex;flex-direction:column;background:var(--surface-tile);min-width:0}
  .run-occurrence.decided-checked{background:var(--good-light)}
  .run-occurrence.decided-flagged{background:var(--wrong-light)}
  .run-occurrence.decided-checked::after,.run-occurrence.decided-flagged::after{content:'';position:absolute;inset:0;border:2px solid var(--good);pointer-events:none}
  .run-occurrence.decided-flagged::after{border-color:var(--wrong)}
  .run-open{display:flex;flex-direction:column;flex:1;width:100%;border:0;border-radius:0;padding:0;background:transparent;color:inherit;text-align:start;cursor:pointer}
  .run-open:hover,.run-open:focus-visible{background:var(--surface-selected)}
  .run-page{display:block;height:calc(clamp(190px,15vw,270px) + max(0,var(--run-size) - 3) * 36px);padding:12px}
  .run-meta{display:flex;flex-direction:column;gap:2px;padding:0 12px 10px;min-width:0}
  .run-forms{display:flex;align-items:baseline;gap:6px;font-size:15px;line-height:1.2;min-width:0;overflow:hidden;white-space:nowrap}
  .run-forms .transcribed{opacity:.5}
  .run-verdict{margin-left:auto;font:700 12px/1 var(--ga-font-ui);color:var(--good)}
  .decided-flagged .run-verdict{color:var(--wrong)}
  .run-where{display:block;margin:0;font-size:11px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .run-empty{color:var(--muted);padding:30px 0}
  @media(min-width:1700px){.run-grid{grid-template-columns:repeat(5,minmax(0,1fr))}}
  @media(max-width:1100px){.run-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
  @media(max-width:700px){.near-row{flex-direction:column;gap:6px}.near-label{max-width:none}.run-order{flex-wrap:wrap;gap:8px}.run-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.run-page{height:calc(200px + max(0,var(--run-size) - 3) * 30px);padding:10px}}
</style>
