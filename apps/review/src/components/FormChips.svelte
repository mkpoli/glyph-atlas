<script>
  // A grapheme's forms as a row of chips, each in its script's colour (a description marked as one),
  // the first ten with their number key. Quick Review's form bar marks a selection with them, and the
  // inspector marks its crop. `groups` sets the chips under a caption each, the 構形 its forms share
  // (`{ id, label, blocks }`, each block `{ id, label, own, forms }` the forms built as it or as a 構形
  // that stands under it, `own` where the crop's own form is; a form `proposed` there is marked). The
  // number keys follow the chips as they stand. `open` are the blocks, by id, that end in a chip
  // for a shape of theirs no form names, `{ chosen, current, title }` each, which `onopen` takes.
  import FormText from './FormText.svelte'
  import { chipsOf } from '../lib/formOffers.js'
  import { idsCard } from '../lib/idsCard.js'
  import IdsLabel from './IdsLabel.svelte'
  let { forms = [], groups = null, chosen = null, current = null, linked = null, disabled = false, label = '', title = form => form, card = null, oncompose = null, onchoose, open = new Map(), onopen = () => {}, unknown = null, onunknown = () => {}, children = null } = $props()
  const KEYS = '1234567890'
  const charOf = form => typeof form === 'string' ? form : form.char
  const place = $derived(new Map((groups ? chipsOf(groups) : forms).map((form, i) => [charOf(form), i])))
</script>

{#snippet chip(form)}
  {@const char = charOf(form)}
  {@const shortcut = place.get(char) < KEYS.length ? KEYS[place.get(char)] : undefined}
  {@const cardInfo = card?.(form) ?? null}
  <button type="button" class="form-chip" class:chosen={chosen === char} class:current={current === char && chosen == null} class:linked={linked === char} {disabled}
    aria-pressed={chosen === char || (current === char && chosen == null)} aria-keyshortcuts={shortcut} onclick={() => onchoose(char)}
    title={title(char)} aria-label={title(char)}
    {@attach cardInfo ? idsCard(cardInfo.text, cardInfo) : idsCard('')}>
    <FormText text={char} script={typeof form === 'string' ? '' : form.script} lang={typeof form === 'string' ? '' : form.lang} card={!cardInfo} />{#if form.proposed}<sup aria-hidden="true">*</sup>{/if}{#if shortcut}<kbd aria-hidden="true">{shortcut}</kbd>{/if}
  </button>
{/snippet}

<div class="form-chips" class:grouped={Boolean(groups)} role="group" aria-label={label}>
  {#if groups}
    {#each groups as group (group.id)}
      <div class="form-group" role={group.label ? 'group' : undefined} aria-label={group.label || undefined}>
        {#each group.blocks as block (block.id)}
          <div class="form-block" class:own={block.own} role={block.id === group.id ? undefined : 'group'} aria-label={block.id === group.id ? undefined : block.label}>
            {#if block.label}<span class="form-group-label"><IdsLabel text={block.label} caption {oncompose} /></span>{/if}
            <div class="form-group-chips">{#each block.forms as form (charOf(form))}{@render chip(form)}{/each}{#if open.has(block.id)}
              {@const shape = open.get(block.id)}
              <button type="button" class="form-chip form-open" class:chosen={shape.chosen} class:current={shape.current} {disabled} aria-pressed={shape.chosen || shape.current}
                title={shape.title} aria-label={shape.title} onclick={() => onopen(block)}>？</button>
            {/if}</div>
          </div>
        {/each}
      </div>
    {/each}
    {#if unknown}
      <div class="form-group form-group-unknown">
        <div class="form-block">
          {#if unknown.label}<span class="form-group-label">{unknown.label}</span>{/if}
          <div class="form-group-chips">
            <button type="button" class="form-chip form-open form-unknown-chip" class:chosen={unknown.chosen} class:current={unknown.current} {disabled}
              aria-pressed={unknown.chosen || unknown.current} title={unknown.title} aria-label={unknown.title} onclick={() => onunknown()}>？</button>
          </div>
        </div>
      </div>
    {/if}
  {:else}
    {#each forms as form (charOf(form))}{@render chip(form)}{/each}
    {#if unknown}
      <button type="button" class="form-chip form-open form-unknown-chip" class:chosen={unknown.chosen} class:current={unknown.current} {disabled}
        aria-pressed={unknown.chosen || unknown.current} title={unknown.title} aria-label={unknown.title} onclick={() => onunknown()}>？</button>
    {/if}
  {/if}
  {@render children?.()}
</div>

<style>
  .form-chips{display:flex;flex-wrap:wrap;gap:8px;flex:1;min-width:0}
  .form-chips.grouped{gap:12px 16px;align-items:flex-end}
  .form-group{display:flex;flex-wrap:wrap;gap:12px 8px;min-width:0}
  .form-block{display:flex;flex-direction:column;gap:4px;min-width:0}
  .form-block + .form-block{padding-left:8px;border-left:1px solid var(--line)}
  .form-group-label{font-size:11px;line-height:16px;color:var(--muted)}
  .form-block.own > .form-group-label{color:var(--ink)}
  .form-group-chips{display:flex;flex-wrap:wrap;gap:8px}
  .form-chip{position:relative;display:inline-flex;align-items:baseline;gap:6px;padding:4px 10px;font-size:22px;line-height:1.2;
    font-family:var(--char-font)}
  .form-chip:not(:disabled):hover{border-color:var(--accent)}
  .form-chip.form-open{border-style:dashed;color:var(--muted)}
  .form-chip.current{border-color:var(--line-strong)}
  .form-chip.linked:not(.chosen){outline:1px dashed var(--accent);outline-offset:2px}
  .form-chip.chosen{border:2px solid var(--accent);padding:3px 9px;background:var(--accent-light)}
  .form-chip sup{position:absolute;top:4px;right:4px;font-size:11px;line-height:1;color:var(--muted)}
  .form-chip kbd{font-family:ui-monospace,monospace;font-size:9px;color:var(--muted)}
  @media(max-width:700px){.form-chip{font-size:19px;padding:6px 8px}.form-chip.chosen{padding:5px 7px}.form-chip kbd{display:none}}
  @media(hover:none) and (pointer:coarse){.form-chip kbd{display:none}}
</style>
