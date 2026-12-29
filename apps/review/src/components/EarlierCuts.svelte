<script>
  // Earlier cuts of a crop, fetched only when the reader opens the dialog.
  import { tick } from 'svelte'
  import { request } from '../lib/client.js'
  import { earlierVersions, hasCutDate } from '../lib/earlierCuts.js'
  import { formatDate, t } from '../lib/i18n.svelte.js'
  import Glyph from './Glyph.svelte'

  let { id } = $props()
  const titleId = $props.id()

  let trigger = $state(null)
  let dialog = $state(null)
  let loading = $state(false)
  let error = $state('')
  let cuts = $state(null)
  let loadedFor = null
  let activeId = null
  let generation = 0
  let controller = null

  $effect(() => {
    const target = id
    if (target !== activeId) {
      activeId = target
      generation++
      controller?.abort()
      controller = null
      if (dialog?.open) dialog.close()
      cuts = null
      loadedFor = null
      error = ''
      loading = false
    }
    return () => {
      generation++
      controller?.abort()
      controller = null
    }
  })

  async function load(target) {
    const current = ++generation
    controller?.abort()
    const nextController = new AbortController()
    controller = nextController
    loading = true
    error = ''
    try {
      const payload = await request(`/atlas/characters/${encodeURIComponent(target)}/versions`, undefined, { signal: nextController.signal })
      if (current !== generation) return
      cuts = earlierVersions(payload)
      loadedFor = target
    } catch (e) {
      if (current !== generation || e?.name === 'AbortError') return
      error = e?.message || t('client.saveFailed')
    } finally {
      if (current === generation) {
        loading = false
        controller = null
      }
    }
  }

  async function open(event) {
    event.stopPropagation()
    await tick()
    if (dialog && !dialog.open) dialog.showModal()
    if (loadedFor !== id && !loading) await load(id)
  }

  function closed() {
    controller?.abort()
    controller = null
    if (loading) {
      generation++
      loading = false
    }
    trigger?.focus({ preventScroll: true })
  }

  function outside(event) {
    if (event.target === dialog && !getSelection()?.toString()) {
      event.stopPropagation()
      dialog.close()
    }
  }
</script>

<button
  type="button"
  class="earlier-cuts-toggle"
  bind:this={trigger}
  aria-haspopup="dialog"
  onclick={open}
>{t('character.earlierCuts.action')}</button>

<dialog
  class="earlier-cuts-dialog"
  bind:this={dialog}
  aria-labelledby="{titleId}-title"
  oncancel={event => event.stopPropagation()}
  onclose={closed}
  onclick={outside}
>
  <div class="earlier-cuts-body">
    <header class="earlier-cuts-head">
      <h2 id="{titleId}-title">{t('character.earlierCuts.action')}</h2>
      <button type="button" class="icon-button" aria-label={t('common.close')} onclick={() => dialog.close()}>×</button>
    </header>
    {#if loading}
      <p class="earlier-cuts-status" role="status">{t('common.loading')}</p>
    {:else if error}
      <div class="earlier-cuts-error" role="alert">
        <p>{error}</p>
        <button type="button" onclick={() => load(id)}>{t('common.retry')}</button>
      </div>
    {:else if cuts?.length}
      <ul class="earlier-cuts-list">
        {#each cuts as cut, index (`${cut.id}#${index}`)}
          <li class="earlier-cut">
            <span class="earlier-cut-frame">
              {#if cut.image}
                <Glyph item={{ image: cut.image }} alt={t('character.earlierCuts.image')} class="earlier-cut-image" useWindow={false} />
              {:else}
                <span class="missing-glyph earlier-cut-image" aria-label={t('character.image.unavailable')}>—</span>
              {/if}
            </span>
            {#if hasCutDate(cut.at)}
              <time datetime={cut.at}>{formatDate(cut.at)}</time>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  </div>
</dialog>

<style>
  .earlier-cuts-toggle{min-block-size:24px;padding:3px 6px;border:0;border-radius:5px;background:transparent;color:var(--muted);font-size:11px;line-height:1.2;cursor:pointer}
  .earlier-cuts-toggle:hover{color:var(--ink);text-decoration:underline;text-underline-offset:2px}
  .earlier-cuts-toggle:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .earlier-cuts-dialog{width:min(560px,calc(100vw - 32px));max-height:calc(100dvh - 32px);margin:auto;padding:0;border:1px solid var(--line);border-radius:12px;color:var(--ink);background:var(--surface);box-shadow:0 24px 80px var(--shadow);text-align:left;overflow:auto}
  .earlier-cuts-dialog::backdrop{background:var(--backdrop);backdrop-filter:blur(3px)}
  .earlier-cuts-body{padding:18px 20px}
  .earlier-cuts-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:14px}
  .earlier-cuts-head h2{margin:0;font-size:15px;font-weight:600}
  .earlier-cuts-head .icon-button{font-size:24px;color:var(--muted);padding:2px 6px}
  .earlier-cuts-list{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:16px}
  .earlier-cut{display:flex;flex-direction:column;align-items:center;gap:8px}
  .earlier-cut-frame{display:flex;align-items:center;justify-content:center;width:min(100%,200px);aspect-ratio:1/1;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--paper)}
  .earlier-cut :global(.earlier-cut-image){width:100%;height:100%}
  .earlier-cut time{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
  .earlier-cuts-status{margin:12px 0;font-size:13px;color:var(--muted)}
  .earlier-cuts-error{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 12px;border-radius:7px;background:var(--wrong-light);color:light-dark(#9d3540,#ff929f);font-size:13px}
  .earlier-cuts-error p{margin:0}
  .earlier-cuts-error button{white-space:nowrap;background:transparent;color:inherit;border-color:light-dark(#e4b9be,#79464d);font-size:12px}
  @media(max-width:480px){
    .earlier-cuts-list{grid-template-columns:1fr}
    .earlier-cut-frame{width:min(100%,240px)}
  }
</style>
