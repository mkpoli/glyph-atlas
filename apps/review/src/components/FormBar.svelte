<script>
  // The bar over a round's selection: how many crops are chosen, the forms of the round's grapheme to
  // mark them as, any other character found by search, a form written as an ideographic description
  // sequence instead, and the result of the last marking with its undo. `onassign` is given the form, and
  // `true` where it is one of the chips, which names the character its chip stands for. `start` is the form a
  // description starts from: that of the crop selected last.
  import { graphemeLabel } from '$worker/graphemeLabel.ts'
  import FormChips from './FormChips.svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import IdsPick from './IdsPick.svelte'
  import StyleOptions from './StyleOptions.svelte'
  import { CROP_STYLES } from '../lib/cropStyle.js'
  import { groupForms } from '../lib/formOffers.js'
  import { isDescription } from '../lib/ids.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { jiboStructureMap } from '../lib/kanaJibo.js'
  import { composable, composerTemplates, standing } from '../lib/structures.js'
  import { t } from '../lib/i18n.svelte.js'
  let { count = 0, confirmable = count, items = [], forms = [], grapheme = '', start = '', busy = false, error = '', done = null, style = $bindable(null),
    onconfirm = null, onassign, onunknown = null, onstyle, onclear, onundo, ondismiss } = $props()
  let query = $state(''), target = $state('')
  // The character and the style are chosen for one selection; the next one starts without them.
  $effect(() => { if (!count && !busy) { query = ''; target = ''; style = null } })
  let structureOf = $state(new Map()), idsPick = $state(null)
  const templates = $derived(composerTemplates(forms.map(f => typeof f === 'string' ? { char: f } : f), structureOf))
  // A form opens as its template does: a small seal character by the description it stands under.
  const opened = form => templates.find(template => template.key === form)?.start ?? form
  const oncompose = $derived(busy ? null : text => idsPick?.compose(opened(text)))
  const requestedStructures = new Set()
  let structureSeq = 0
  const FORM_LIMIT = 10
  const formGroups = $derived.by(() => {
    const map = jiboStructureMap(forms)
    if (!map.size) return null
    return groupForms(forms.map(f => typeof f === 'string' ? { char: f } : f), { structureOf: map })
  })
  $effect(() => {
    if (!count || !forms.length) return
    const names = forms.map(f => typeof f === 'string' ? f : f.char).filter(composable)
    const missing = names.filter(char => !requestedStructures.has(char))
    if (!missing.length) return
    for (const char of missing) requestedStructures.add(char)
    const seq = ++structureSeq
    standing(missing, structureOf).then(next => {
      if (seq === structureSeq) structureOf = next
    }).catch(() => {
      for (const char of missing) requestedStructures.delete(char)
    })
  })
  function chipCard(form) {
    const char = typeof form === 'string' ? form : form.char
    const lang = typeof form === 'string' ? '' : form.lang ?? ''
    const script = typeof form === 'string' ? '' : form.script ?? ''
    if (isDescription(char)) return { text: char, lang, oncompose }
    if (!composable(char)) return null
    const stands = structureOf.get(char)
    const text = form?.ids || (isFigure(char) ? '' : (stands?.part ?? stands)?.label ?? '')
    const meta = [form?.mj, form?.regions].filter(Boolean).join(' · ')
    return { text, char, script, lang, meta, oncompose }
  }
</script>

<div class="form-bar" role="region" aria-label={t('bulk.label')}>
  {#if done}
    <span class="form-done" role="status">{#if done.kind === 'confirm'}{t('bulk.confirmed', { count: done.count })}{:else if done.kind !== 'style'}{t('bulk.done', { count: done.count, char: done.char })}{#if done.kept}{' · '}{t('bulk.kept', { count: done.kept })}{/if}{/if}{#if done.styled?.length}{done.kind !== 'style' ? ' · ' : ''}{t('bulk.styled', { count: done.styled.length, style: t(`style.kind.${done.style}`) })}{/if}</span>
    <button type="button" class="form-undo" disabled={busy} title={t('forms.undo.title')} onclick={onundo}><span aria-hidden="true">↶</span> {t('bulk.undo')}</button>
    {#if !count}<button type="button" class="quiet" onclick={ondismiss} aria-label={t('bulk.dismiss')}>×</button>{/if}
  {/if}
  {#if count}
    <b class="selection-count">{t('bulk.selected', { count })}</b>
    {#if onconfirm}<button type="button" class="bulk-confirm" class:primary={!target && confirmable > 0} disabled={busy || !confirmable} onclick={onconfirm} title={t('bulk.looksRight.about')}><span aria-hidden="true">✓</span> {t('bulk.looksRight')}</button>{/if}
    <FormChips {forms} groups={formGroups} limit={FORM_LIMIT} card={chipCard} unknown={onunknown ? { label: formGroups ? t('form.structureUnknown.short') : '', title: t('form.structureUnknown.title'), chosen: false, current: false } : null} {onunknown} disabled={busy} label={t('quiz.forms.label', { char: graphemeLabel(grapheme) })} title={char => t('bulk.apply', { char })} onchoose={char => onassign(char, true)} />
    <div class="form-assign">
      <CharacterSearch compact bind:value={query} label={t('bulk.character.label')} placeholder={t('bulk.character.placeholder')}
        oninput={() => target = ''} onselect={item => { target = item.char; query = item.char }} />
      <button class="assign-searched" class:primary={Boolean(target)} disabled={!target || busy} onclick={() => onassign(target)}>{target ? t('bulk.apply', { char: target }) : t('bulk.chooseFirst')}</button>
    </div>
    <IdsPick bind:this={idsPick} char={grapheme} start={opened(start)} {templates} {items} disabled={busy} onuse={onassign} />
    <button class="quiet" disabled={busy} onclick={onclear}>{t('bulk.clear')}</button>
    <div class="form-style" role="group" aria-label={t('style.label')}>
      <span class="form-style-label" aria-hidden="true">{t('style.label')}</span>
      <StyleOptions styles={CROP_STYLES} pressed={style} disabled={busy} onpress={value => style = style === value ? null : value} />
      {#if style}<button disabled={busy} onclick={onstyle}>{t('bulk.applyStyle', { style: t(`style.kind.${style}`) })}</button>{/if}
    </div>
  {/if}
  {#if error}<p class="form-error" role="alert">{error}</p>{/if}
  {#if count}<small class="form-hint">{t('quiz.forms.hint')}</small>{/if}
</div>

<style>
  .form-bar{flex-basis:100%;display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;padding:10px 14px;
    background:var(--surface);border:1px solid var(--line);border-radius:10px;box-shadow:0 12px 30px var(--shadow-menu);font-size:13px}
  .selection-count{font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}
  .bulk-confirm{display:inline-flex;align-items:center;white-space:nowrap;min-width:0;gap:7px;justify-content:center;padding:8px 14px;font-size:12px}
  .bulk-confirm span{font-size:13px}
  .form-bar :global(.form-chips){flex:1 1 100%}
  .form-assign{display:flex;align-items:center;gap:8px;flex:1 1 280px;min-width:0}
  .form-assign :global(.character-search){flex:1;min-width:0}
  .form-assign button{white-space:nowrap;padding:10px 14px;gap:8px}
  .form-style{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;flex-basis:100%;min-width:0}
  .form-style-label{flex:none;font-size:12px;color:var(--muted)}
  .form-style button:not(.style-option){white-space:nowrap}
  .form-undo{display:inline-flex;align-items:center;gap:4px;min-height:28px;padding:4px 10px;border:1px solid var(--line-strong);border-radius:6px;background:var(--surface-sunken);color:var(--ink);font-size:12px;font-weight:500;white-space:nowrap}
  .form-undo:hover:not(:disabled){border-color:var(--accent-solid);color:var(--accent)}
  .quiet{border:0;background:transparent;color:var(--muted);text-decoration:underline;text-underline-offset:3px;padding:6px 4px;font-size:12px}
  .form-error{flex-basis:100%;margin:0;color:var(--wrong)}
  .form-hint{flex-basis:100%;color:var(--muted);font-size:11px}
  @media(max-width:700px){.form-bar{padding:8px 10px;justify-content:space-between}.form-bar :global(.form-chips){flex-basis:100%;order:1}.form-assign{flex-basis:100%;order:2}.form-style{order:3}.form-hint{display:none}}
</style>
