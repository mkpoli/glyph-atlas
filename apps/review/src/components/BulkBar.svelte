<script>
  // The bar under a selection in the collection view: how many tiles are chosen, "Looks right" for all of
  // them, the character to give them all or a form written as an ideographic description sequence (not
  // while a pair or trigram is chosen, `runs`: its crops are different characters), the result of the
  // last batch save with its undo, and the crops it could not save, by reason, each of which opens. On a
  // character's page, for a selection whose crops share a grapheme, and for the character last found in the
  // search (`onfind`), that card's forms (`choices`) are offered as the character to give, unsearched, with
  // sort (Most crops / By IDS / By structure) and optional grouping by structure.
  import { untrack } from 'svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import IdsPick from './IdsPick.svelte'
  import IdsLabel from './IdsLabel.svelte'
  import ContributionTerms from './ContributionTerms.svelte'
  import ScriptText from './ScriptText.svelte'
  import Glyph from './Glyph.svelte'
  import FormText from './FormText.svelte'
  import StyleOptions from './StyleOptions.svelte'
  import { CROP_STYLES } from '../lib/cropStyle.js'
  import { isDescription } from '../lib/ids.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { decomposable } from '../lib/decompose.js'
  import { reportByReason } from '../lib/corrections.js'
  import { buildIdsMap, buildStructureMap, groupFormList, idsKeyOf, sortFormList } from '../lib/formSort.js'
  import { remember, stored } from '../lib/client.js'
  import { around, formatNumber, t } from '../lib/i18n.svelte.js'

  let { selecting = false, count = 0, confirmable = count, runs = 0, items = [], choices = [], structures = [], twins = [], cardChar = '',
    target = $bindable(''), style = $bindable(null), busy = false, error = '', done = null, report = [],
    onconfirm, onblank = null, onapply, onapplyconfirm, onunknown = null, onfind = null, onselectall, onclear, onleave, onundo, onopen, ondismiss } = $props()
  const id = $props.id()
  let query = $state('')
  // A character the page lets go of leaves the search box too; what a person is typing stays.
  let held = ''
  $effect(() => {
    const now = target
    untrack(() => { if (!now && held && query === held) query = '' })
    held = now
  })
  const VALID_SORTS = new Set(['crops', 'ids', 'structure'])
  const savedSort = stored('atlas.bulkSort', 'crops')
  let choiceSort = $state(VALID_SORTS.has(savedSort) ? savedSort : 'crops')
  let choiceGrouped = $state(stored('atlas.bulkGroup', false) === true)
  function setChoiceSort(mode) { choiceSort = mode; remember('atlas.bulkSort', mode) }
  function toggleChoiceGroup() { choiceGrouped = !choiceGrouped; remember('atlas.bulkGroup', choiceGrouped) }

  const countOf = c => (c?.count ?? 0) + (c?.corpus_count ?? 0)
  const idsMap = $derived(buildIdsMap(structures, twins, cardChar))
  const structureMap = $derived(buildStructureMap(structures, twins, cardChar))
  const effectiveSort = $derived(choiceSort === 'structure' && !structures.length ? 'crops' : choiceSort)
  const effectiveGrouped = $derived(choiceGrouped && structures.length > 0)
  const canSortChoices = $derived(choices.length > 1 && (structures.length > 0 || choices.some(c => isDescription(c.char) || countOf(c) > 0)))
  const sortedChoices = $derived(sortFormList(choices, effectiveSort, idsMap, countOf, v => v, structureMap))
  const groupedChoices = $derived(effectiveGrouped ? groupFormList(choices, structures, effectiveSort, idsMap, countOf, v => v, structureMap) : [])

  const groups = $derived(reportByReason(report))
  const entries = $derived(new Map(report.map(entry => [entry.id, entry])))
  // What Apply gives the selection: the character or form chosen, the style chosen, or both.
  const isFormTarget = $derived(Boolean(target && (isDescription(target) || isFigure(target))))
  const applyParts = $derived(target && style ? around('bulk.applyBoth', 'char', { style: t(`style.kind.${style}`) })
    : target ? around('bulk.apply', 'char') : null)
  const applyConfirmParts = $derived(target && style ? around('bulk.applyBothConfirm', 'char', { style: t(`style.kind.${style}`) })
    : target ? around('bulk.applyConfirm', 'char') : null)
  const applyFallback = $derived(style ? t('bulk.applyStyle', { style: t(`style.kind.${style}`) }) : t('bulk.chooseFirst'))
  const hasApply = $derived(Boolean((target || style) && runs === 0))
  const canConfirm = $derived(count > 0 && confirmable > 0 && !busy)
  const canApply = $derived(count > 0 && hasApply && !busy)
  const canApplyConfirm = $derived(canApply && isFormTarget && confirmable > 0)
  const outside = char => { const p = char.codePointAt(0); return p > 0x3000 && !(p >= 0x4e00 && p <= 0x9fff) && !(p >= 0x3040 && p <= 0x30ff) }
</script>

{#snippet choiceBtn(choice)}
  {@const n = countOf(choice)}
  {@const idsText = (idsKeyOf(choice, idsMap) || '').split('\0').at(-1) || ''}
  {@const rich = isDescription(choice.char) || isFigure(choice.char) || decomposable(choice.char)}
  <button type="button" class="bulk-choice" class:active={target === choice.char} aria-pressed={target === choice.char} disabled={busy || runs > 0}
    title={runs ? t('bulk.apply.runs') : rich ? undefined : choice.code_point ?? choice.char}
    onclick={() => { if (target === choice.char) { target = ''; query = '' } else { target = choice.char; query = choice.char } }}>
    <FormText text={choice.char} ids={idsText} script={choice.script} lang="zh" tag={false} />{#if !isDescription(choice.char) && !isFigure(choice.char) && outside(choice.char)}<small class="choice-code">{choice.code_point}</small>{/if}{#if n > 0}<small class="choice-count">{formatNumber(n)}</small>{/if}
  </button>
{/snippet}

<div class="bulk-bar" role="region" aria-label={t('bulk.label')}>
  {#if selecting}
    <div class="bulk-row">
      <b class="bulk-count" role="status">{t('bulk.selected', { count })}</b>
      <button class="bulk-confirm" class:primary={!hasApply && confirmable > 0} disabled={!canConfirm} onclick={onconfirm} title={t('bulk.looksRight.about')}><span aria-hidden="true">✓</span> {t('bulk.looksRight')}</button>
      {#if onblank}<button type="button" class="bulk-blank" disabled={busy || !count || runs > 0} title={runs ? t('bulk.apply.runs') : t('bulk.blank.about')} onclick={onblank}>{t('issue.blank.title')}</button>{/if}
      <div class="bulk-assign">
        <CharacterSearch compact bind:value={query} label={t('bulk.character.label')} placeholder={t('bulk.character.placeholder')}
          oninput={() => { target = ''; onfind?.('') }} onselect={item => { target = item.char; query = item.char; onfind?.(item.char) }} />
        <button class="bulk-apply" class:primary={hasApply && !(isFormTarget && onapplyconfirm && confirmable > 0)} disabled={!canApply} title={runs ? t('bulk.apply.runs') : undefined} onclick={onapply}>
          {#if applyParts}{applyParts[0]}<span class="bulk-apply-char"><FormText text={target} lang="zh" inline card={false} tag={false} /></span>{applyParts[1]}{:else}{applyFallback}{/if}
        </button>
        {#if isFormTarget && onapplyconfirm && applyConfirmParts}
          <button class="bulk-apply bulk-apply-confirm" class:primary={canApplyConfirm} disabled={!canApplyConfirm} title={runs ? t('bulk.apply.runs') : undefined} onclick={onapplyconfirm}>
            {applyConfirmParts[0]}<span class="bulk-apply-char"><FormText text={target} lang="zh" inline card={false} tag={false} /></span>{applyConfirmParts[1]}
          </button>
        {/if}
      </div>
      <IdsPick char={target || cardChar} {items} disabled={busy || runs > 0} title={runs ? t('bulk.apply.runs') : undefined} onuse={sequence => { target = sequence; query = sequence }} />
      {#if onunknown}
        <button type="button" class="bulk-unknown" disabled={busy || !count || runs > 0}
          title={runs ? t('bulk.apply.runs') : t('form.structureUnknown.title')}
          onclick={onunknown}>{t('form.structureUnknown')}</button>
      {/if}
      <span class="bulk-tools">
        <button class="quiet" disabled={busy} onclick={onselectall}>{t('bulk.selectAll')}</button>
        <button class="quiet" disabled={busy || !count} onclick={onclear}>{t('bulk.clear')}</button>
        <button class="bulk-leave" onclick={onleave} aria-keyshortcuts="Escape">{t('bulk.leave')}</button>
      </span>
    </div>
    {#if choices.length}
      <div class="bulk-choices-section">
        {#if canSortChoices}
          <div class="bulk-choices-controls">
            <div class="bulk-sort" role="group" aria-label={t('chips.formsSort.label')}>
              <button type="button" aria-pressed={effectiveSort === 'crops'} onclick={() => setChoiceSort('crops')}>{t('chips.formsSort.crops')}</button>
              <button type="button" aria-pressed={effectiveSort === 'ids'} onclick={() => setChoiceSort('ids')}>{t('chips.formsSort.ids')}</button>
              {#if structures.length}
                <button type="button" aria-pressed={effectiveSort === 'structure'} onclick={() => setChoiceSort('structure')}>{t('chips.formsSort.structure')}</button>
              {/if}
            </div>
            {#if structures.length}
              <button type="button" class="bulk-group-toggle" aria-pressed={effectiveGrouped} onclick={toggleChoiceGroup}>{t('bulk.groupByStructure')}</button>
            {/if}
          </div>
        {/if}
        {#if groupedChoices.length}
          <div class="bulk-choice-groups" role="group" aria-label={t('chips.forms')}>
            {#each groupedChoices as group, gi (group.id ?? '__none__')}
              <div class="bulk-choice-group" role="group" aria-labelledby="{id}-group-{gi}">
                <span class="bulk-group-label" class:none={!group.label} id="{id}-group-{gi}">
                  {#if group.label}<IdsLabel text={group.label} />{:else}{t('explore.structure.none')}{/if}
                </span>
                <div class="bulk-group-items">
                  {#each group.items as choice (choice.char)}
                    {@render choiceBtn(choice)}
                  {/each}
                </div>
              </div>
            {/each}
          </div>
        {:else}
          <div class="bulk-choices" role="group" aria-label={t('chips.forms')}>
            {#each sortedChoices as choice (choice.char)}
              {@render choiceBtn(choice)}
            {/each}
          </div>
        {/if}
      </div>
    {/if}
    <div class="bulk-style" role="group" aria-label={t('style.label')}>
      <span class="bulk-style-label" aria-hidden="true">{t('style.label')}</span>
      <StyleOptions styles={CROP_STYLES} pressed={style} disabled={busy || runs > 0} onpress={value => style = style === value ? null : value} />
    </div>
  {/if}
  {#if done || groups.length}
    <div class="bulk-row bulk-result">
      {#if done}
        <span class="bulk-done" role="status">{#if done.kind !== 'style'}{done.kind === 'confirm' ? t('bulk.confirmed', { count: done.count }) : done.kind === 'blank' ? t('bulk.blanked', { count: done.count })
          : t('bulk.done', { count: done.count, char: done.char })}{#if done.kept}{' · '}{t('bulk.kept', { count: done.kept })}{/if}{/if}{#if done.styled?.length}{done.kind !== 'style' ? ' · ' : ''}{t('bulk.styled', { count: done.styled.length, style: t(`style.kind.${done.style}`) })}{/if}</span>
        <button disabled={busy} onclick={onundo}>{t('bulk.undo')}</button>
      {/if}
      {#if !selecting}<button class="quiet" onclick={ondismiss} aria-label={t('bulk.dismiss')}>×</button>{/if}
    </div>
    {#if groups.length}
      <ul class="bulk-report" aria-label={t('bulk.report.label')}>
        {#each groups as [reason, ids] (reason)}
          <li><span class="bulk-reason">{t(`bulk.report.${reason}`, { count: ids.length })}</span>
            {#each ids as id (id)}{@const entry = entries.get(id)}<button class="report-crop" title={id} aria-label={entry.name} onclick={() => onopen(id)}>{#if entry.thumb}<Glyph item={entry.thumb} alt="" class="glyph-image report-thumb" />{/if}{#if entry.named}<ScriptText text={entry.label} titled={false} />{:else}<span class="report-id">{entry.label || id}</span>{/if}</button>{/each}</li>
        {/each}
      </ul>
    {/if}
  {/if}
  {#if error}<p class="bulk-error" role="alert">{error}</p>{/if}
  {#if selecting}<small class="bulk-hint">{t('bulk.hint')}</small><ContributionTerms />{/if}
</div>

<style>
  /* Above the phone's home bar and clear of a notch, where the page reaches under them. */
  .bulk-bar{position:sticky;bottom:max(12px,calc(env(safe-area-inset-bottom) + 8px));z-index:6;display:flex;flex-direction:column;gap:10px;margin:12px 0;
    padding:12px max(16px,env(safe-area-inset-right)) 12px max(16px,env(safe-area-inset-left));
    background:var(--surface);border:1px solid var(--line);border-radius:10px;box-shadow:0 12px 30px var(--shadow-menu);font-size:13px}
  .bulk-row{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}
  .bulk-count{font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums;min-width:7ch}
  .bulk-confirm{display:inline-flex;align-items:center;white-space:nowrap;min-width:0;gap:8px;justify-content:center;padding:10px 18px}
  .bulk-assign{display:flex;flex-wrap:wrap;align-items:center;gap:8px;flex:1 1 300px;min-width:0}
  .bulk-assign :global(.character-search){flex:1 1 180px;min-width:0}
  .bulk-assign :global(.find){min-width:0}
  .bulk-apply{flex:none;display:inline-flex;align-items:center;gap:2px;white-space:nowrap;padding:10px 14px}
  .bulk-apply-char{display:inline-flex;align-items:center;font-size:1.15em;line-height:1}
  .bulk-apply.primary .bulk-apply-char :global(*){color:inherit;fill:currentColor}
  .bulk-unknown{white-space:nowrap;font-size:13px;padding:6px 10px}
  .bulk-tools{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-left:auto}
  .bulk-leave{padding:8px 12px}
  .bulk-style{display:flex;align-items:center;gap:12px;flex-basis:100%;min-width:0}
  .bulk-style-label{flex:none;font-size:12px;color:var(--muted)}
  .bulk-choices-section{display:flex;flex-direction:column;gap:6px}
  .bulk-choices-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .bulk-sort{display:inline-flex;border:1px solid var(--line);border-radius:6px;overflow:hidden;background:var(--paper)}
  .bulk-sort button{border:0;border-radius:0;background:transparent;color:var(--muted);padding:3px 9px;font-size:11px;line-height:1.3;cursor:pointer}
  .bulk-sort button + button{border-left:1px solid var(--line)}
  .bulk-sort button:hover{color:var(--ink)}
  .bulk-sort button[aria-pressed="true"]{color:var(--accent);background:var(--accent-light);font-weight:500}
  .bulk-group-toggle{border:1px solid var(--line);border-radius:6px;background:var(--paper);color:var(--muted);padding:3px 9px;font-size:11px;line-height:1.3;cursor:pointer}
  .bulk-group-toggle:hover{color:var(--ink);border-color:var(--line-strong)}
  .bulk-group-toggle[aria-pressed="true"]{color:var(--accent);border-color:var(--accent);background:var(--accent-light);font-weight:500}
  .bulk-choices{display:flex;flex-wrap:wrap;gap:6px;max-height:10.5em;overflow:auto}
  .bulk-choice-groups{display:flex;flex-wrap:wrap;align-items:flex-start;gap:8px;max-height:12em;overflow:auto}
  .bulk-choice-group{display:inline-flex;flex-wrap:wrap;align-items:center;gap:5px;padding:4px 7px;border:1px solid var(--line);border-radius:8px;background:var(--paper)}
  .bulk-group-label{display:inline-flex;align-items:center;font-size:13px;color:var(--muted);padding-right:4px;border-right:1px solid var(--line)}
  .bulk-group-label.none{font-size:11px}
  .bulk-group-items{display:inline-flex;flex-wrap:wrap;gap:4px}
  .bulk-choice{display:inline-flex;align-items:baseline;min-width:36px;min-height:36px;padding:3px 8px;font-size:19px;line-height:1.2;justify-content:center;gap:4px;border-radius:6px}
  .choice-code,.choice-count{font-size:10px;color:var(--muted);font-variant-numeric:tabular-nums}
  .bulk-choice.active{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .bulk-choice.active .choice-count,.bulk-choice.active .choice-code{color:inherit}
  .quiet{border:0;background:transparent;color:var(--muted);text-decoration:underline;text-underline-offset:3px;padding:6px 4px}
  .bulk-result{gap:8px 12px}
  .bulk-report{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:6px;max-height:9.5em;overflow:auto}
  .bulk-report li{display:flex;flex-wrap:wrap;align-items:center;gap:4px 6px}
  .bulk-reason{color:var(--muted);margin-right:4px}
  .report-crop{display:inline-flex;align-items:center;gap:6px;min-width:32px;min-height:34px;padding:3px 7px;font-size:16px;line-height:1.2;border-radius:5px}
  .report-crop :global(.report-thumb){display:block;width:26px;height:26px}
  .report-id{font-size:11px;color:var(--muted);max-width:14ch;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .bulk-error{margin:0;color:var(--wrong)}
  .bulk-hint{color:var(--muted);font-size:11px}
  @media(max-width:700px){.bulk-bar{bottom:max(8px,calc(env(safe-area-inset-bottom) + 4px));padding-top:10px;padding-bottom:10px}
    .bulk-assign{flex-basis:100%}.bulk-tools{margin-left:0}.bulk-hint{display:none}}
</style>
