<script>
  // Narrows the collection to the characters built as a pattern says: an ideographic description whose open
  // parts (⬚, X or nothing yet) stand for any part, or parts alone (衤, 木口), held anywhere (`idsPattern.ts`).
  // A pattern that names a part applies as it is typed; one of operators alone, which half the characters
  // answer, waits for Enter. The operators open under the field while it has the focus.
  import { onDestroy } from 'svelte'
  import OperatorIcon from './OperatorIcon.svelte'
  import { OPEN_SLOT, idsPattern, narrows } from '$worker/idsPattern.ts'
  import { OPERATORS, OP_NAMES } from '../lib/ids.js'
  import { t } from '../lib/i18n.svelte.js'
  let { value = '', onchange = () => {} } = $props()
  const id = $props.id()
  let draft = $state(''), sent = '', open = $state(false), refused = $state(false), root = $state(null), field = $state(null), timer, waiting = false
  // A pattern set elsewhere (the address, the search box) takes the field; the one sent from here leaves what was typed.
  $effect.pre(() => { if (value !== sent) { halt(); sent = value; draft = value; refused = false } })
  onDestroy(() => halt())
  function halt() { clearTimeout(timer); waiting = false }
  // A press on another control takes the place of a pattern still waiting to apply, which would undo it.
  function outside(event) {
    if (root?.contains(event.target)) return
    open = false
    if (waiting && event.target.closest?.('a,button,input,select')) { halt(); draft = value }
  }
  function send(pattern) {
    halt()
    if (pattern === value) return
    sent = pattern
    onchange(pattern)
  }
  function typed(event) {
    halt(); refused = false
    if (event?.isComposing) return
    if (!draft.trim()) { send(''); return }
    const pattern = idsPattern(draft)
    if (pattern && narrows(pattern)) { waiting = true; timer = setTimeout(() => send(pattern), 450) }
  }
  function submit() {
    if (!draft.trim()) { send(''); return }
    const pattern = idsPattern(draft)
    refused = !pattern; open = refused
    if (pattern) send(pattern)
  }
  function insert(text) {
    const from = field.selectionStart ?? draft.length, to = field.selectionEnd ?? from
    draft = draft.slice(0, from) + text + draft.slice(to)
    queueMicrotask(() => { field?.focus(); field?.setSelectionRange(from + text.length, from + text.length) })
    typed()
  }
  function clear() { draft = ''; refused = false; send(''); field?.focus() }
  function keyed(event) {
    if (event.isComposing) return
    if (event.key === 'Enter') { event.preventDefault(); submit() }
    else if (event.key === 'Escape' && open) { event.preventDefault(); open = false; field?.focus() }
  }
  // A press on a button gives it no focus in Safari, so focus that goes nowhere has not left the control.
  function left(event) {
    if (root?.contains(event.relatedTarget)) return
    if (event.relatedTarget) open = false
  }
</script>

<svelte:window onpopstate={halt} onpointerdown={outside} />

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="ids-filter" class:active={Boolean(value)} class:refused bind:this={root} onfocusout={left} onkeydown={keyed}>
  <label for={`${id}-field`}>{t('form.ids.tag')}</label>
  <span class="divider" aria-hidden="true"></span>
  <input id={`${id}-field`} bind:this={field} bind:value={draft} lang="zh" placeholder="衤 / ⿰衤X" aria-label={t('form.ids.label')} aria-invalid={refused}
         aria-describedby={refused ? `${id}-refused` : undefined} autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="search"
         onfocus={() => open = true} onpointerdown={() => open = true} oninput={typed} oncompositionend={() => typed()} />
  {#if draft}<button type="button" class="clear" aria-label={t('common.clear')} title={t('common.clear')} onclick={clear}>×</button>{/if}
  {#if open}
    <div class="panel">
      <div class="operators" role="group" aria-label={t('form.ids.operators')}>
        {#each OPERATORS as [op] (op)}
          <button type="button" aria-label={t(`form.ids.op.${OP_NAMES[op]}`)} title={`${op} ${t(`form.ids.op.${OP_NAMES[op]}`)}`} onclick={() => insert(op)}><OperatorIcon {op} size={20} /></button>
        {/each}
        <button type="button" class="slot" aria-label={t('form.ids.empty')} title={`${OPEN_SLOT} ${t('form.ids.empty')}`} onclick={() => insert(OPEN_SLOT)}><span aria-hidden="true"></span></button>
      </div>
      {#if refused}<p id={`${id}-refused`} role="alert">{t('structure.invalid')}</p>{/if}
    </div>
  {/if}
</div>

<style>
  .ids-filter{position:relative;display:inline-flex;align-items:center;height:33px;padding:2px;border:1px solid var(--line);border-radius:8px;box-sizing:border-box;flex-shrink:0;transition:border-color .15s}
  .ids-filter.active{border-color:color-mix(in srgb,var(--accent) 55%,var(--line))}
  .ids-filter:focus-within{border-color:var(--accent)}
  .ids-filter.refused{border-color:var(--wrong)}
  label{padding:0 8px 0 9px;font-size:12px;font-weight:500;line-height:27px;color:var(--muted);cursor:text}
  .active label{color:var(--ink-soft)}
  .divider{width:1px;height:14px;background:var(--line)}
  input{width:128px;height:27px;padding:0 8px;border:0;background:transparent;color:var(--ink);font:16px/1 var(--char-font);outline:none}
  input::placeholder{color:var(--muted);opacity:.7}
  .clear{width:25px;height:27px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--muted);font-size:16px;line-height:1;cursor:pointer}
  .clear:hover{background:var(--accent-light);color:var(--ink)}
  .panel{position:absolute;z-index:30;top:calc(100% + 6px);left:-1px;width:max-content;padding:8px;border:1px solid var(--line);border-radius:10px;background:var(--surface);box-shadow:var(--ga-shadow-popover,0 8px 24px rgb(0 0 0 / .14))}
  .operators{display:grid;grid-template-columns:repeat(10,32px);gap:2px}
  .operators button{display:grid;place-items:center;width:32px;height:32px;padding:0;border:0;border-radius:6px;background:transparent;cursor:pointer}
  .operators button:hover{background:var(--accent-light)}
  .slot span{width:16px;height:16px;border:1.5px dashed var(--ink-soft);border-radius:2px;box-sizing:border-box}
  .panel p{margin:8px 2px 0;font-size:12px;color:var(--wrong)}
  button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:-1px}
  @media (max-width:760px){
    .ids-filter{flex:1 1 100%}
    input{flex:1;min-width:0}
    .panel{right:-1px;width:auto}
    .operators{grid-template-columns:repeat(auto-fill,minmax(36px,1fr))}
    .operators button{width:100%;height:36px}
  }
</style>
