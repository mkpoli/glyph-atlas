<script>
  import { onMount, tick } from 'svelte'
  import { placeBeside } from '../lib/popoverPlace.js'
  import { isComposing } from '../lib/keyboard.js'
  import { t } from '../lib/i18n.svelte.js'

  const id = $props.id()
  let trigger, popup
  let open = $state(false)

  const position = () => { if (popup && trigger) placeBeside(popup, trigger) }
  function show() {
    if (!popup) return
    if (typeof popup.showPopover === 'function') {
      if (!popup.matches(':popover-open')) popup.showPopover()
      position()
      popup.focus({ preventScroll: true })
    } else {
      open = true
      tick().then(() => { position(); popup?.focus({ preventScroll: true }) })
    }
  }
  function hide() {
    if (!popup) return
    if (typeof popup.hidePopover === 'function') {
      if (popup.matches(':popover-open')) popup.hidePopover()
    } else {
      open = false
    }
  }
  export function toggle() {
    if (open) hide()
    else show()
  }

  onMount(() => {
    function escape(event) {
      if (event.key === 'Escape' && open && !isComposing(event)) {
        event.preventDefault()
        event.stopPropagation()
        hide()
        trigger?.focus()
      }
    }
    function reposition(event) {
      if (event.type === 'scroll' && event.target instanceof Node && popup?.contains(event.target)) return
      if (open) position()
    }
    document.addEventListener('keydown', escape, true)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      document.removeEventListener('keydown', escape, true)
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
  })

  const items = $derived([
    { keys: ['V', 'Ctrl/⌘+↵'], label: t('shortcuts.save') },
    { keys: ['←', '→'], label: t('shortcuts.navigate') },
    { keys: ['1–0'], label: t('shortcuts.forms') },
    { keys: ['/'], label: t('form.add') },
    { keys: ['⇧1–9'], label: t('style.label') },
    { keys: ['W', 'M', 'B', 'X'], label: t('shortcuts.issues') },
    { keys: ['S'], label: t('common.skip') },
    { keys: ['N'], label: t('suggestions.noneOfThese') },
    { keys: ['F'], label: t('favourites.add') },
    { keys: ['A'], label: t('character.advance.label') },
    { keys: ['Esc'], label: t('common.closeReviewer') },
  ])
</script>

<button
  bind:this={trigger}
  type="button"
  class="icon-button shortcuts-toggle"
  aria-label={t('shortcuts.label')}
  aria-keyshortcuts="?"
  title={`${t('shortcuts.label')} (?)`}
  aria-haspopup="dialog"
  aria-controls={`${id}-shortcuts`}
  aria-expanded={open}
  onclick={toggle}
>?</button>

<div
  bind:this={popup}
  id={`${id}-shortcuts`}
  class="shortcuts-popover"
  class:is-open={open}
  popover="auto"
  role="dialog"
  tabindex="-1"
  aria-label={t('shortcuts.label')}
  ontoggle={event => { open = event.newState === 'open'; if (open) position() }}
>
  <strong>{t('shortcuts.label')}</strong>
  <dl class="shortcuts-list">
    {#each items as item}
      <div class="shortcuts-row">
        <dt>{#each item.keys as k, i}{#if i}<span class="key-sep" aria-hidden="true">/</span>{/if}<kbd>{k}</kbd>{/each}</dt>
        <dd>{item.label}</dd>
      </div>
    {/each}
  </dl>
</div>

<style>
  .shortcuts-toggle {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 28px;
    height: 28px;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 50%;
    background: transparent;
    color: var(--muted);
    font-size: 13px;
    font-weight: 600;
    line-height: 1;
    flex-shrink: 0;
  }
  .shortcuts-toggle:hover,
  .shortcuts-toggle[aria-expanded="true"] {
    border-color: var(--accent);
    background: var(--accent-hover);
    color: var(--accent);
  }
  @media (hover: none) and (pointer: coarse) {
    .shortcuts-toggle { display: none; }
  }
  .shortcuts-popover:is(:popover-open, .is-open) {
    position: fixed;
    inset: auto;
    margin: 0;
    width: 300px;
    max-width: calc(100vw - 16px);
    max-height: calc(100vh - 16px);
    overflow: auto;
    padding: 14px 16px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 8px 28px var(--shadow-menu);
    font-size: 12px;
    line-height: 1.5;
    z-index: 10;
  }
  @supports not selector(:popover-open) {
    .shortcuts-popover:not(.is-open) { display: none; }
  }
  .shortcuts-popover strong {
    display: block;
    font-size: 13px;
    font-weight: 600;
    margin-bottom: 10px;
  }
  .shortcuts-list {
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .shortcuts-row {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }
  .shortcuts-row dt {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex-shrink: 0;
  }
  .shortcuts-row kbd {
    display: inline-block;
    padding: 1px 5px;
    border: 1px solid var(--line);
    border-radius: 4px;
    background: var(--surface-subtle);
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
    font-size: 10px;
    line-height: 1.4;
    color: var(--ink);
  }
  .key-sep {
    font-size: 10px;
    color: var(--muted);
  }
  .shortcuts-row dd {
    margin: 0;
    color: var(--muted);
    text-align: right;
  }
</style>
