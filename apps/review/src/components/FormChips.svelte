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
  import { placeBeside } from '../lib/popoverPlace.js'
  import IdsLabel from './IdsLabel.svelte'
  let { forms = [], groups = null, limit = 0, chosen = null, current = null, confirmed = false, linked = null, disabled = false, label = '', title = form => form, card = null, oncompose = null, onchoose, open = new Map(), onopen = () => {}, unknown = null, onunknown = () => {}, children = null } = $props()
  const KEYS = '1234567890'
  const uid = $props.id()
  const overflowId = `form-overflow-${uid}`
  let overflowOpen = $state(false), overflowTrigger = $state(null), overflowPopover = $state(null)
  const charOf = form => typeof form === 'string' ? form : form.char
  const place = $derived(new Map((groups ? chipsOf(groups) : forms).map((form, i) => [charOf(form), i])))
  const slicedFlat = $derived.by(() => {
    if (!limit || groups || forms.length <= limit) return { visible: forms, overflow: [] }
    return { visible: forms.slice(0, limit), overflow: forms.slice(limit) }
  })
  const slicedGroups = $derived.by(() => {
    if (!groups) return { visible: null, overflow: null, count: 0 }
    if (!limit) return { visible: groups, overflow: null, count: 0 }
    let left = limit, overCount = 0
    const visible = [], overflow = []
    for (const group of groups) {
      const visBlocks = [], overBlocks = []
      for (const block of group.blocks) {
        if (left >= block.forms.length) {
          visBlocks.push(block)
          left -= block.forms.length
        } else if (left > 0) {
          visBlocks.push({ ...block, forms: block.forms.slice(0, left) })
          const rest = block.forms.slice(left)
          overBlocks.push({ ...block, forms: rest })
          overCount += rest.length
          left = 0
        } else {
          overBlocks.push(block)
          overCount += block.forms.length
        }
      }
      if (visBlocks.length) visible.push({ ...group, blocks: visBlocks })
      if (overBlocks.length) overflow.push({ ...group, blocks: overBlocks })
    }
    return { visible, overflow: overCount ? overflow : null, count: overCount }
  })
  const overflowCount = $derived(groups ? slicedGroups.count : slicedFlat.overflow.length)
  function pick(char) {
    if (overflowPopover?.matches(':popover-open')) overflowPopover.hidePopover()
    onchoose(char)
  }
  function onOverflowToggle(event) {
    overflowOpen = event.newState === 'open'
    if (overflowOpen && overflowPopover && overflowTrigger && !CSS.supports('position-area: block-start')) {
      placeBeside(overflowPopover, overflowTrigger)
    }
  }
</script>

{#snippet chip(form)}
  {@const char = charOf(form)}
  {@const shortcut = place.get(char) < KEYS.length ? KEYS[place.get(char)] : undefined}
  {@const cardInfo = card?.(form) ?? null}
  <button type="button" class="form-chip" data-form={char} class:chosen={chosen === char} class:confirmed={confirmed && current === char && chosen == null} class:current={current === char && chosen == null} class:linked={linked === char} {disabled}
    aria-pressed={chosen === char || (current === char && chosen == null)} aria-keyshortcuts={shortcut} onclick={() => pick(char)}
    title={title(char)} aria-label={title(char)}
    {@attach cardInfo ? idsCard(cardInfo.text, cardInfo) : idsCard('')}>
    <FormText text={char} script={typeof form === 'string' ? '' : form.script} lang={typeof form === 'string' ? '' : form.lang} card={!cardInfo} />{#if form.proposed}<sup aria-hidden="true">*</sup>{/if}{#if shortcut}<kbd aria-hidden="true">{shortcut}</kbd>{/if}
  </button>
{/snippet}

{#snippet groupList(list, withOpen = true)}
  {#each list as group, i (group.id)}
    <div class="form-group" data-group-index={withOpen ? i : undefined} role={group.label ? 'group' : undefined} aria-label={group.label || undefined}>
      {#each group.blocks as block (block.id)}
        <div class="form-block" class:own={block.own} role={block.id === group.id ? undefined : 'group'} aria-label={block.id === group.id ? undefined : block.label}>
          {#if block.label}<span class="form-group-label"><IdsLabel text={block.label} caption {oncompose} /></span>{/if}
          <div class="form-group-chips">{#each block.forms as form (charOf(form))}{@render chip(form)}{/each}{#if withOpen && open.has(block.id)}
            {@const shape = open.get(block.id)}
            <button type="button" class="form-chip form-open" class:chosen={shape.chosen} class:confirmed={shape.current} class:current={shape.current} {disabled} aria-pressed={shape.chosen || shape.current}
              title={shape.title} aria-label={shape.title} onclick={() => onopen(block)}>？</button>
          {/if}</div>
        </div>
      {/each}
    </div>
  {/each}
{/snippet}

<div class="form-chips" class:grouped={Boolean(groups)} role="group" aria-label={label}>
  {#if groups}
    {@render groupList(slicedGroups.visible, true)}
    {#if overflowCount > 0}
      <button type="button" class="form-overflow-toggle" bind:this={overflowTrigger}
        popovertarget={overflowId} aria-expanded={overflowOpen} {disabled}
        aria-label={`${label ? `${label} ` : ''}+${overflowCount}`}
        title={`${label ? `${label} ` : ''}+${overflowCount}`}>…<small>+{overflowCount}</small></button>
      <div id={overflowId} class="form-overflow-popover grouped" popover="auto" bind:this={overflowPopover}
        role="group" aria-label={label} ontoggle={onOverflowToggle}>
        {@render groupList(slicedGroups.overflow, false)}
      </div>
    {/if}
    {#if unknown}
      <div class="form-group form-group-unknown">
        <div class="form-block">
          {#if unknown.label}<span class="form-group-label">{unknown.label}</span>{/if}
          <div class="form-group-chips">
            <button type="button" class="form-chip form-open form-unknown-chip" class:chosen={unknown.chosen} class:confirmed={unknown.current} class:current={unknown.current} {disabled}
              aria-pressed={unknown.chosen || unknown.current} title={unknown.title} aria-label={unknown.title} onclick={() => onunknown()}>？</button>
          </div>
        </div>
      </div>
    {/if}
  {:else}
    {#each slicedFlat.visible as form (charOf(form))}{@render chip(form)}{/each}
    {#if overflowCount > 0}
      <button type="button" class="form-overflow-toggle" bind:this={overflowTrigger}
        popovertarget={overflowId} aria-expanded={overflowOpen} {disabled}
        aria-label={`${label ? `${label} ` : ''}+${overflowCount}`}
        title={`${label ? `${label} ` : ''}+${overflowCount}`}>…<small>+{overflowCount}</small></button>
      <div id={overflowId} class="form-overflow-popover" popover="auto" bind:this={overflowPopover}
        role="group" aria-label={label} ontoggle={onOverflowToggle}>
        {#each slicedFlat.overflow as form (charOf(form))}{@render chip(form)}{/each}
      </div>
    {/if}
    {#if unknown}
      <button type="button" class="form-chip form-open form-unknown-chip" class:chosen={unknown.chosen} class:confirmed={unknown.current} class:current={unknown.current} {disabled}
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
  .form-chip.form-open:not(.chosen):not(.confirmed){border-style:dashed;color:var(--muted)}
  .form-chip.current:not(.confirmed){border-color:var(--line-strong)}
  .form-chip.linked:not(.chosen):not(.confirmed){outline:1px dashed var(--accent);outline-offset:2px}
  .form-chip.confirmed,.form-chip.chosen{border:2px solid var(--accent);padding:3px 9px;background:var(--accent-light)}
  .form-chip sup{position:absolute;top:4px;right:4px;font-size:11px;line-height:1;color:var(--muted)}
  .form-chip kbd{font-family:ui-monospace,monospace;font-size:9px;color:var(--muted)}
  .form-overflow-toggle{display:inline-flex;align-items:baseline;gap:4px;padding:4px 10px;border:1px dashed var(--line-strong);border-radius:7px;background:var(--surface-subtle);color:var(--ink-soft);font-size:18px;line-height:1.2}
  .form-overflow-toggle small{font-size:11px;font-weight:500;color:var(--muted);font-variant-numeric:tabular-nums}
  .form-overflow-toggle:hover:not(:disabled),.form-overflow-toggle[aria-expanded="true"]{border-color:var(--accent);border-style:solid;background:var(--accent-light);color:var(--accent)}
  .form-overflow-toggle:hover:not(:disabled) small,.form-overflow-toggle[aria-expanded="true"] small{color:var(--accent)}
  .form-overflow-popover{max-width:min(440px,calc(100vw - 24px));max-height:min(320px,50dvh);overflow:auto;padding:10px;border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--ink);box-shadow:0 12px 32px var(--shadow)}
  .form-overflow-popover:popover-open{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-start}
  .form-overflow-popover.grouped:popover-open{gap:12px 16px;align-items:flex-end}
  @supports(position-area:block-start){
    .form-overflow-popover{inset:auto;margin:0 0 6px;position-area:block-start span-inline-end;position-try-fallbacks:flip-block,flip-inline,flip-block flip-inline}
  }
  @media(max-width:700px){.form-chip{font-size:19px;padding:6px 8px}.form-chip.chosen,.form-chip.confirmed{padding:5px 7px}.form-chip kbd{display:none}.form-overflow-toggle{font-size:16px;padding:6px 8px}}
  @media(hover:none) and (pointer:coarse){.form-chip kbd{display:none}}
</style>
