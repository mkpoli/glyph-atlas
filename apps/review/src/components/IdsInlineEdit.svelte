<script>
  // A part of the tree edited in its own box: the field starts from `text`, selected. Enter or leaving
  // the field applies what it holds, Escape lets it go. `onapply(text)` answers what is wrong with the
  // text, or nothing once it is applied; `onclose({ refocus })` takes the field away.
  import { t } from '../lib/i18n.svelte.js'
  let { text, leaf = false, onapply, onclose } = $props()
  const uid = $props.id()
  // svelte-ignore state_referenced_locally
  let value = $state(text), problem = $state(''), composing = false, closed = false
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
    else if (event.key === 'Enter') { event.preventDefault(); apply(true) }
  }
  const quiet = event => event.stopPropagation()
</script>

<span class="ids-inline" class:leaf>
  <input bind:value aria-label={t('form.ids.slot')} aria-invalid={problem ? 'true' : undefined} aria-describedby={problem ? `${uid}-problem` : undefined}
    lang="ja" spellcheck="false" autocomplete="off" enterkeyhint="done" {@attach input => { input.focus(); input.select() }}
    oninput={() => { problem = '' }} onkeydown={key} onblur={() => apply(false)}
    oncompositionstart={() => { composing = true }} oncompositionend={event => { composing = false; if (document.activeElement !== event.currentTarget) apply(false) }}
    onclick={quiet} ondblclick={quiet} ondragstart={quiet} ondragover={quiet} ondrop={quiet} />
  {#if problem}<span id={`${uid}-problem`} class="ids-inline-problem" role="status">{problem}</span>{/if}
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
</style>
