<script>
  // Adds a form to a component's list for every reader: a + that opens a field taking a character or a
  // description. Where the part holds other components, the field is headed by a choice of which of
  // them the form is for. A form typed there is shown with the closest forms the component has already.
  // Where a crop is on show, it is kept with the form as its evidence unless the reader leaves it out.
  import { getContext } from 'svelte'
  import { t } from '../lib/i18n.svelte.js'
  import { isSequence, isComponent, leaves, parse, unalias, write } from '../lib/ids.js'
  import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
  import { addedFormsOf, setAddedForm } from '../lib/addedForms.svelte.js'
  import { SHOWN_CROP } from '../lib/addedForms.js'
  import { useSession } from '../lib/session.svelte.js'
  import Glyph from './Glyph.svelte'
  import ScriptText from './ScriptText.svelte'
  import Switch from './Switch.svelte'
  // `near(base, form)` finds the listed forms of a component built most like a form.
  let { bases, near = async () => [], disabled = false } = $props()
  const uid = $props.id(), session = useSession()
  let chosen = $state(null)
  const base = $derived(bases.includes(chosen) ? chosen : bases[0])
  let open = $state(false), value = $state(''), busy = $state(false), failed = $state(false), field = $state(null), toggle = $state(null)
  const account = $derived(Boolean(session?.state.user && !session.state.user.anonymous))
  const parsed = $derived(parse(normaliseParts(unalias(value.trim())), { open: true }))
  const form = $derived(value.trim() && !parsed.problem && parsed.tree != null && leaves(parsed.tree).every(leaf => isComponent(leaf.char)) ? write(parsed.tree) : '')
  const listed = $derived(form === base || addedFormsOf(base).some(had => had.char === form))
  const pictured = item => Boolean(item?.image) && (item.origin !== 'corpus' || Boolean(item.proxyable))
  const shownCrop = getContext(SHOWN_CROP)
  const crop = $derived(shownCrop?.() ?? null)
  let keep = $state(true)
  // The closest forms are of the form as typed: an answer that comes after another keystroke is dropped.
  let closest = $state.raw([])
  $effect(() => {
    const of = base, typed = form
    closest = []
    if (!open || !typed) return
    let live = true
    const timer = setTimeout(() => near(of, typed).then(found => { if (live) closest = found }, () => {}), 250)
    return () => { live = false; clearTimeout(timer) }
  })
  function start() {
    if (!account) { session?.signIn(); return }
    open = !open; value = ''; failed = false
  }
  $effect(() => { if (open) field?.focus() })
  function close() { open = false; toggle?.focus() }
  async function save(target) {
    if (busy) return
    busy = true; failed = false
    try { await setAddedForm(base, target, true, keep ? crop?.id ?? null : null); value = '' }
    catch (error) { if (error.status === 401) session?.signIn(); failed = true }
    finally { busy = false }
  }
  function pick(part) { chosen = part; failed = false; field?.focus() }
  function key(event) {
    event.stopPropagation()
    if (event.key === 'Escape') { event.preventDefault(); close() }
    if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); if (form && !listed) save(form) }
  }
</script>

<div class="add-form">
  <button type="button" class="add-toggle" bind:this={toggle} {disabled} aria-expanded={open} aria-label={t('form.ids.added.add', { part: base })}
    title={account ? t('form.ids.added.add', { part: base }) : t('form.ids.added.signIn')} onclick={start}>
    <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M6 2v8M2 6h8" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" /></svg>
  </button>
  {#if open}
    {#if bases.length > 1}
      <div class="add-bases" role="group" aria-label={t('form.ids.slot')}>
        {#each bases as part (part)}
          <button type="button" class="add-base" disabled={disabled || busy} aria-pressed={part === base} aria-label={t('form.ids.added.add', { part })} title={t('form.ids.added.add', { part })}
            onclick={() => pick(part)}><ScriptText text={part} script="han" titled={false} /></button>
        {/each}
      </div>
    {/if}
    <div class="add-row">
      <input id={`${uid}-form`} bind:this={field} bind:value lang="ja" spellcheck="false" autocomplete="off" enterkeyhint="done" disabled={disabled || busy}
        aria-label={t('form.ids.added.field')} placeholder={t('form.ids.added.field')} aria-invalid={Boolean(value.trim() && !form)} onkeydown={key} />
      {#if form && isSequence(form)}<span class="add-face"><ScriptText text={form} script="han" titled={false} /></span>{/if}
      <button type="button" class="add-save" disabled={disabled || busy || !form || listed} onclick={() => save(form)}>{t('form.ids.added.save')}</button>
    </div>
    {#if closest.length}
      <div class="add-near" role="group" aria-labelledby={`${uid}-near`}>
        <span class="add-label" id={`${uid}-near`}>{t('form.ids.added.near')}</span>
        {#each closest as had (had.text)}<span class="add-near-form" role="img" title={had.label} aria-label={had.label}><ScriptText text={had.text} script="han" titled={false} /></span>{/each}
      </div>
    {/if}
    {#if crop?.id}
      <div class="add-keep">
        <Switch size="sm" checked={keep} disabled={disabled || busy} onchange={on => { keep = on }}>{t('form.ids.added.keep')}</Switch>
        {#if pictured(crop)}<Glyph item={crop} alt="" class="add-crop" />{/if}
      </div>
    {/if}
    {#if failed}<p class="add-failed" role="status">{t('form.ids.added.failed')}</p>{/if}
  {/if}
</div>

<style>
  .add-form{display:flex;flex-direction:column;gap:6px}
  button,input{border:1px solid var(--line);border-radius:6px;background:var(--surface);color:var(--ink);font:inherit}
  button{cursor:pointer}
  button:disabled{cursor:default;opacity:.5}
  button:not(:disabled):hover{border-color:var(--accent)}
  button:focus-visible,input:focus-visible{outline:2px solid var(--focus-ring);outline-offset:1px}
  .add-toggle{display:grid;place-items:center;width:32px;height:32px;padding:0;color:var(--muted)}
  .add-toggle[aria-expanded="true"]{color:var(--accent);border-color:var(--accent)}
  .add-toggle svg{width:14px;height:14px}
  .add-bases{display:flex;flex-wrap:wrap;gap:6px}
  .add-base{display:grid;place-items:center;min-width:36px;min-height:36px;padding:2px 6px;font-size:20px;line-height:1.1}
  .add-base[aria-pressed="true"]{border-color:var(--accent);background:var(--surface-selected)}
  .add-row{display:flex;align-items:center;gap:6px;max-width:420px}
  .add-row input{flex:1;min-width:0;min-height:38px;padding:5px 8px;font-size:14px}
  .add-row input:not(:placeholder-shown){font-size:18px;font-family:var(--ids-font)}
  .add-face{flex:none;font-size:28px;line-height:1.1}
  .add-save{min-height:38px;padding:5px 12px;font-size:13px;white-space:nowrap}
  .add-near,.add-keep{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;font-size:12px}
  /* The track starts on the edge the field starts on. */
  .add-keep :global(.ga-switch){margin-left:-2px}
  .add-label{font-size:12px;color:var(--muted)}
  .add-near-form{display:grid;place-items:center;min-width:32px;min-height:36px;font-size:24px;line-height:1.1}
  .add-near .add-near-form{padding:2px 4px;border:1px solid var(--line);border-radius:6px}
  .add-form :global(.add-crop){width:44px;height:44px;flex:none}
  .add-failed{margin:0;font-size:12px;color:var(--fault)}
</style>
