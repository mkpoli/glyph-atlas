<script>
  // A part of the tree edited in its own box: the field starts from `text`, selected. Enter or leaving
  // the field applies what it holds, Escape lets it go. `onapply(text)` answers what is wrong with the
  // text, or nothing once it is applied; `onclose({ refocus })` takes the field away. For a single part,
  // `at` names its operator and slot, and the components that most often fill that slot are offered below.
  import { t } from '../lib/i18n.svelte.js'
  import { OP_NAMES } from '../lib/ids.js'
  import { slots } from '../lib/slotHints.json'
  let { text, leaf = false, at = null, onapply, onclose } = $props()
  const COLUMNS = 8
  const uid = $props.id()
  // svelte-ignore state_referenced_locally
  let value = $state(text), problem = $state(''), composing = false, closed = false
  // svelte-ignore state_referenced_locally
  const hints = at ? slots[at.op]?.[at.slot] ?? [] : []
  let input = $state(null), panel = $state(null), place = $state(null)
  // The list is in the top layer, so no dialog clips it: under the field, or over it near the window's bottom.
  function position() {
    const field = input.getBoundingClientRect(), list = panel.getBoundingClientRect(), under = field.bottom + 6
    place = { x: Math.max(8, Math.min(field.left, innerWidth - 8 - list.width)),
      y: under + list.height <= innerHeight - 8 ? under : Math.max(8, field.top - 6 - list.height) }
  }
  function offer(element) {
    element.showPopover()
    position()
    addEventListener('scroll', position, true)
    addEventListener('resize', position)
    return () => { removeEventListener('scroll', position, true); removeEventListener('resize', position) }
  }
  function pick(part) {
    if (closed) return
    problem = part === text ? '' : onapply(part) ?? ''
    if (!problem) close(true)
  }
  function hintKey(event) {
    event.stopPropagation()
    if (event.key === 'Escape') { event.preventDefault(); close(true); return }
    const buttons = [...panel.querySelectorAll('button')], now = buttons.indexOf(event.target)
    const to = { ArrowLeft: now - 1, ArrowRight: now + 1, ArrowUp: now - COLUMNS, ArrowDown: now + COLUMNS, Home: 0, End: buttons.length - 1 }[event.key]
    if (to === undefined) return
    event.preventDefault()
    if (to < 0 && event.key === 'ArrowUp') input.focus()
    else buttons[to]?.focus()
  }
  function close(refocus) {
    if (closed) return
    closed = true
    onclose({ refocus })
  }
  function apply(refocus) {
    if (closed || composing) return
    const typed = value.trim()
    if (typed !== text) {
      problem = onapply(typed) ?? ''
      if (problem) return
    }
    close(refocus)
  }
  function key(event) {
    event.stopPropagation()
    if (event.isComposing || composing || event.keyCode === 229) return
    if (event.key === 'Escape') { event.preventDefault(); close(true) }
    else if (event.key === 'ArrowDown' && hints.length) { event.preventDefault(); panel.querySelector('button').focus() }
    else if (event.key === 'Enter') { event.preventDefault(); apply(true) }
  }
  const quiet = event => event.stopPropagation()
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<span class="ids-inline" class:leaf onpointerdown={quiet}
  onfocusout={event => { if (!event.currentTarget.contains(event.relatedTarget)) apply(false) }}>
  <input bind:value aria-label={t('form.ids.slot')} aria-invalid={problem ? 'true' : undefined} aria-describedby={problem ? `${uid}-problem` : undefined}
    lang="ja" spellcheck="false" autocomplete="off" enterkeyhint="done" bind:this={input} {@attach field => { field.focus(); field.select() }}
    oninput={() => { problem = '' }} onkeydown={key}
    oncompositionstart={() => { composing = true }} oncompositionend={event => { composing = false; if (document.activeElement !== event.currentTarget) apply(false) }}
    onclick={quiet} ondblclick={quiet} ondragstart={quiet} ondragover={quiet} ondrop={quiet} />
  {#if problem}<span id={`${uid}-problem`} class="ids-inline-problem" role="status">{problem}</span>{/if}
  {#if hints.length}
    {@const title = t('form.ids.hints', { n: at.slot + 1, name: t(`form.ids.op.${OP_NAMES[at.op]}`) })}
    <!-- Pressing a component leaves the focus in the field, so the press is not read as leaving it. -->
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <span class="ids-hints" popover="manual" role="group" aria-label={title} bind:this={panel} {@attach offer} style:--columns={COLUMNS}
      style:left="{place?.x ?? 0}px" style:top="{place?.y ?? 0}px" onkeydown={hintKey} onmousedown={event => event.preventDefault()} onclick={quiet} ondblclick={quiet}>
      <span class="ids-hints-title">{title}</span>
      {#each hints as [part, count], index (part)}
        <button type="button" lang="ja" tabindex={index ? -1 : 0} title={`${part} · ${count}`} aria-label={part} onclick={() => pick(part)}>{part}</button>
      {/each}
    </span>
  {/if}
</span>

<style>
  .ids-inline{position:relative;display:flex;flex:1;min-width:0;pointer-events:auto}
  input{width:100%;min-width:0;box-sizing:border-box;padding:0 4px;font-size:12px;line-height:1.3;font-family:var(--ids-font);
    border:1px solid var(--accent);border-radius:5px;background:var(--surface);color:var(--ink)}
  .leaf input{min-height:48px;padding:0 5px;text-align:center;font-size:24px;border-width:2px;border-radius:6px}
  input:focus-visible{outline:1px solid var(--focus-ring);outline-offset:0}
  input[aria-invalid="true"]{border-color:var(--fault)}
  .ids-inline-problem{position:absolute;z-index:5;top:calc(100% + 3px);left:0;width:max-content;max-width:220px;padding:3px 6px;
    border:1px solid var(--line);border-radius:5px;background:var(--surface);color:var(--fault);font:12px/1.35 system-ui,sans-serif}
  .ids-hints{position:fixed;inset:auto;margin:0;padding:6px;max-width:calc(100vw - 16px);border:1px solid var(--line);border-radius:10px;
    background:var(--surface);color:var(--ink);box-shadow:0 10px 30px var(--shadow-menu)}
  .ids-hints:popover-open{display:grid;grid-template-columns:repeat(var(--columns),32px);gap:3px}
  .ids-hints-title{grid-column:1/-1;margin:0 2px 2px;font:11px/1.4 system-ui,sans-serif;color:var(--muted)}
  .ids-hints button{display:grid;place-items:center;height:32px;padding:0;font-size:20px;line-height:1;font-family:var(--ids-font);border-radius:6px}
  .ids-hints button:hover,.ids-hints button:focus-visible{border-color:var(--accent);background:var(--accent-hover)}
</style>
