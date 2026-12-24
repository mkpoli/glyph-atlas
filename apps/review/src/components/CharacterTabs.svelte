<script>
  import ScriptText from './ScriptText.svelte'
  import { labelParts } from '$worker/graphemeLabel.ts'
  import { t } from '../lib/i18n.svelte.js'

  let {
    tabs = [],
    activeCodePoint = '',
    onselect = () => {},
    onclose = () => {},
    onadd = () => {},
  } = $props()

  let listEl = $state(null)

  // Keep the selected tab visible inside the horizontal scroller without scrolling the page.
  $effect(() => {
    void activeCodePoint
    const activeBtn = listEl?.querySelector('[aria-selected="true"]')
    if (activeBtn && typeof activeBtn.scrollIntoView === 'function') {
      try {
        activeBtn.scrollIntoView({ block: 'nearest', inline: 'nearest', container: 'nearest' })
      } catch {
        activeBtn.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      }
    }
  })

  // Roving-tabindex fallback for browsers without native `focusgroup` support.
  $effect(() => {
    const list = listEl
    void tabs
    void activeCodePoint
    if (!list || 'focusGroup' in HTMLElement.prototype) return
    const tabButtons = () => [...list.querySelectorAll('[role="tab"]')]
    const syncTabIndex = () => {
      const items = tabButtons()
      const selected = items.find(b => b.getAttribute('aria-selected') === 'true') ?? items[0]
      items.forEach(b => { b.tabIndex = b === selected ? 0 : -1 })
    }
    syncTabIndex()

    const onKeyDown = (event) => {
      const items = tabButtons()
      const idx = items.indexOf(document.activeElement)
      if (idx < 0) return
      const rtl = getComputedStyle(list).direction === 'rtl'
      const step = event.key === 'ArrowRight' ? (rtl ? -1 : 1)
        : event.key === 'ArrowLeft' ? (rtl ? 1 : -1)
        : 0
      if (step !== 0) {
        event.preventDefault()
        const next = items[(idx + step + items.length) % items.length]
        items.forEach(b => { b.tabIndex = b === next ? 0 : -1 })
        next?.focus()
      } else if (event.key === 'Home') {
        event.preventDefault()
        items.forEach((b, i) => { b.tabIndex = i === 0 ? 0 : -1 })
        items[0]?.focus()
      } else if (event.key === 'End') {
        event.preventDefault()
        items.forEach((b, i) => { b.tabIndex = i === items.length - 1 ? 0 : -1 })
        items[items.length - 1]?.focus()
      }
    }

    list.addEventListener('keydown', onKeyDown)
    return () => list.removeEventListener('keydown', onKeyDown)
  })
</script>

{#if tabs.length > 1}
  <div class="char-tabs-bar">
    <div
      class="char-tablist"
      role="tablist"
      focusgroup="tablist nomemory"
      aria-label={t('explore.tabs.aria')}
      bind:this={listEl}
    >
      {#each tabs as tab (tab.codePoint)}
        {@const selected = tab.codePoint === activeCodePoint}
        <div class="char-tab-item">
          <button
            type="button"
            role="tab"
            class="char-tab"
            aria-selected={selected}
            focusgroupstart={selected ? '' : undefined}
            onclick={() => onselect(tab)}
          >
            <span class="char-tab-glyph script-char"><ScriptText {...labelParts(tab.char)} titled={false} /></span>
          </button>
          <button
            type="button"
            class="char-tab-close"
            tabindex="-1"
            aria-label={t('explore.tabs.close', { char: tab.char })}
            title={t('explore.tabs.close', { char: tab.char })}
            onclick={event => { event.stopPropagation(); onclose(tab) }}
          >×</button>
        </div>
      {/each}
    </div>
    <button
      type="button"
      class="char-tabs-add"
      aria-label={t('explore.tabs.add')}
      title={t('explore.tabs.add')}
      onclick={onadd}
    >+</button>
  </div>
{/if}

<style>
  .char-tabs-bar {
    display: flex;
    align-items: stretch;
    gap: 6px;
    margin: 0 0 12px;
    border-bottom: 1px solid var(--line);
    position: sticky;
    top: 0;
    z-index: 6;
    background: var(--paper);
  }

  /* What the keyboard or a script scrolls to stays clear of the tabs. */
  :global(html:has(.char-tabs-bar)) {
    scroll-padding-top: 52px;
  }

  .char-tablist {
    display: flex;
    align-items: stretch;
    gap: 2px;
    overflow-x: auto;
    scrollbar-width: none;
    scroll-snap-type: inline proximity;
    min-width: 0;
  }

  .char-tablist::-webkit-scrollbar {
    display: none;
  }

  .char-tab-item {
    position: relative;
    display: flex;
    align-items: stretch;
    flex: none;
    scroll-snap-align: start;
  }

  .char-tab {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-inline-size: 48px;
    min-block-size: 38px;
    padding: 6px 26px 6px 14px;
    border: 0;
    border-radius: 6px 6px 0 0;
    background: transparent;
    color: var(--muted);
    font-size: 18px;
    line-height: 1;
  }

  .char-tab[aria-selected='true'] {
    color: var(--ink);
    background: var(--surface-subtle);
  }

  .char-tab[aria-selected='true']::after {
    content: '';
    position: absolute;
    inset: auto 0 0;
    border-block-end: 2px solid var(--accent);
  }

  .char-tab-close {
    position: absolute;
    right: 4px;
    top: 50%;
    transform: translateY(-50%);
    width: 18px;
    height: 18px;
    padding: 0;
    border: 0;
    border-radius: 4px;
    background: transparent;
    color: var(--muted);
    font-size: 13px;
    line-height: 1;
    display: grid;
    place-items: center;
    opacity: 0.65;
  }

  .char-tabs-add {
    flex: none;
    align-self: center;
    min-inline-size: 30px;
    min-block-size: 30px;
    padding: 0;
    margin-bottom: 4px;
    border: 1px solid var(--line);
    border-radius: 6px;
    background: var(--surface);
    color: var(--muted);
    font-size: 17px;
    line-height: 1;
    display: grid;
    place-items: center;
  }

  @media (hover: hover) {
    .char-tab:hover {
      color: var(--ink);
      background: var(--surface-subtle);
    }
    .char-tab-close:hover {
      opacity: 1;
      color: var(--ink);
      background: var(--surface-selected);
    }
    .char-tabs-add:hover {
      color: var(--accent);
      border-color: var(--accent);
      background: var(--accent-light);
    }
  }

  @media (pointer: coarse) {
    .char-tab {
      min-block-size: 42px;
    }
    .char-tabs-add {
      min-inline-size: 36px;
      min-block-size: 36px;
    }
  }

  @media (forced-colors: active) {
    .char-tab[aria-selected='true']::after {
      border-block-end-color: Highlight;
    }
  }
</style>
