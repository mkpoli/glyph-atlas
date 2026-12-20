<script>
  /**
   * Accessible binary toggle switch (`role="switch"`).
   *
   * Renders a self-contained pill track and sliding knob whose geometry is decoupled
   * from button padding so descendant button rules in parent containers cannot clip
   * or offset the thumb. Supports standalone switches (paired with an external label
   * via `aria-labelledby` / `aria-label`) and inline-labelled switches via `children`.
   */
  let {
    checked = false,
    disabled = false,
    size = 'md',
    knob = '',
    class: className = '',
    onclick = undefined,
    onchange = undefined,
    children = undefined,
    ...rest
  } = $props()

  function handleClick(event) {
    onclick?.(event)
    if (!event.defaultPrevented) onchange?.(!checked)
  }
</script>

<button
  type="button"
  role="switch"
  class={['ga-switch', `ga-switch-${size}`, !children && 'ga-switch-standalone', className]}
  aria-checked={Boolean(checked)}
  {disabled}
  onclick={handleClick}
  {...rest}
>
  <span class="ga-switch-track" aria-hidden="true">
    <span class="ga-switch-knob">{knob}</span>
  </span>
  {#if children}{@render children()}{/if}
</button>

<style>
  .ga-switch {
    --sw-w: 40px;
    --sw-h: 22px;
    --sw-pad: 3px;
    --sw-knob: 16px;
    --sw-gap: 10px;
    display: inline-flex;
    align-items: center;
    gap: var(--sw-gap);
    min-height: 0;
    padding: 4px 2px;
    border: 0;
    border-radius: 6px;
    background: transparent;
    font-size: 12px;
    color: var(--muted);
    white-space: nowrap;
    cursor: pointer;
    flex-shrink: 0;
  }

  .ga-switch-standalone {
    padding: 0;
    border-radius: 999px;
  }

  .ga-switch-sm {
    --sw-w: 30px;
    --sw-h: 17px;
    --sw-pad: 2px;
    --sw-knob: 13px;
    --sw-gap: 7px;
  }

  .ga-switch:not(:disabled):hover {
    color: var(--ink);
  }

  .ga-switch:disabled {
    cursor: default;
    opacity: .45;
  }

  .ga-switch:focus-visible {
    outline: 3px solid var(--focus-ring);
    outline-offset: 2px;
  }

  /* Off, the knob stays lighter than its track in both schemes so the control reads as a switch. */
  .ga-switch-track {
    position: relative;
    flex-shrink: 0;
    width: var(--sw-w);
    height: var(--sw-h);
    border-radius: 999px;
    background: var(--surface-sunken);
    box-shadow: inset 0 0 0 1px light-dark(var(--line), #5a5866);
    transition: background .18s, box-shadow .18s;
  }

  .ga-switch-knob {
    position: absolute;
    top: var(--sw-pad);
    left: var(--sw-pad);
    width: var(--sw-knob);
    height: var(--sw-knob);
    border-radius: 50%;
    background: light-dark(var(--surface), #c9c7d2);
    box-shadow: 0 1px 3px var(--shadow);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 10px;
    line-height: 1;
    color: transparent;
    transition: transform .2s cubic-bezier(.3, 1.4, .5, 1), background .18s, color .18s;
  }

  .ga-switch[aria-checked='true'] {
    color: var(--ink);
  }

  .ga-switch[aria-checked='true'] .ga-switch-track {
    background: var(--accent-solid);
    box-shadow: inset 0 0 0 1px var(--accent-solid);
  }

  .ga-switch[aria-checked='true'] .ga-switch-knob {
    transform: translateX(calc(var(--sw-w) - var(--sw-knob) - var(--sw-pad) * 2));
    background: var(--on-color);
    color: var(--accent-solid);
  }

  @media (prefers-reduced-motion: reduce) {
    .ga-switch-track,
    .ga-switch-knob {
      transition: none;
    }
  }
</style>
