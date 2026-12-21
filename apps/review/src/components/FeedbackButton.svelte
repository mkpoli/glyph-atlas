<script>
  import { t } from '$lib/i18n.svelte.js'
  import { useFeedback } from '$lib/feedback.svelte.js'

  let { subject = '', kind = 'data', label = '', compact = false, className = '' } = $props()
  const feedback = useFeedback()
  const text = $derived(label || t('feedback.button'))
</script>

<button
  type="button"
  class={compact ? `icon-button feedback-trigger-compact ${className}`.trim() : `feedback-trigger ${className}`.trim()}
  title={text}
  aria-label={text}
  onclick={() => feedback?.open({ subject, kind })}
>
  <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
  </svg>
  {#if !compact}<span>{text}</span>{/if}
</button>

<style>
  .feedback-trigger {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.25rem 0.6rem;
    border: 1px solid var(--line);
    border-radius: 999px;
    background: transparent;
    color: var(--muted);
    font: inherit;
    font-size: 0.82rem;
    cursor: pointer;
    transition: border-color 120ms ease, color 120ms ease;
  }
  .feedback-trigger:hover,
  .feedback-trigger:focus-visible {
    border-color: var(--accent);
    color: var(--ink);
  }
</style>
