<script>
  import { page as pageState } from '$app/state'
  import { t, locale } from '$lib/i18n.svelte.js'
  import { useFeedback } from '$lib/feedback.svelte.js'
  import { useSession } from '$lib/session.svelte.js'

  const feedback = useFeedback()
  const session = useSession()

  let dialog = $state(null)
  let messageEl = $state(null)
  let kind = $state('bug')
  let message = $state('')
  let reply = $state('')
  let website = $state('')
  let status = $state('idle')

  const kinds = ['bug', 'data', 'suggestion', 'other']
  const currentSubject = $derived(feedback.state.subject || (typeof document !== 'undefined' ? document.title : '') || pageState.url.pathname)
  const currentPage = $derived(feedback.state.page || (typeof location !== 'undefined' ? location.href : pageState.url.href))

  $effect(() => {
    if (!dialog) return
    if (feedback.state.open) {
      kind = kinds.includes(feedback.state.kind) ? feedback.state.kind : 'bug'
      if (feedback.state.message) message = feedback.state.message
      if (!reply && session.state.user && !session.state.user.anonymous && session.state.user.name) {
        reply = session.state.user.name
      }
      status = 'idle'
      if (!dialog.open) dialog.showModal()
      queueMicrotask(() => messageEl?.focus())
    } else if (dialog.open) {
      dialog.close()
    }
  })

  function onClose() {
    if (feedback.state.open) feedback.close()
  }

  // Fallback for browsers without native <dialog closedby="any"> (e.g. Safari).
  function onDialogClick(event) {
    if ('closedBy' in HTMLDialogElement.prototype) return
    if (event.target !== dialog) return
    const rect = dialog.getBoundingClientRect()
    const inside = rect.top <= event.clientY && event.clientY <= rect.top + rect.height
      && rect.left <= event.clientX && event.clientX <= rect.left + rect.width
    if (!inside) dialog.close()
  }

  async function submit(event) {
    event.preventDefault()
    if (status === 'sending') return
    if (!message.trim()) {
      messageEl?.setCustomValidity(t('feedback.required'))
      messageEl?.reportValidity()
      messageEl?.focus()
      return
    }
    status = 'sending'
    try {
      const response = await fetch('/api/contact', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          message: message.trim(),
          reply: reply.trim() || undefined,
          website: website || undefined,
          locale: locale(),
          site: 'glyph-atlas',
          page: currentPage,
          subject: currentSubject || undefined,
          kind,
        }),
      })
      status = response.ok ? 'sent' : response.status === 429 ? 'busy' : 'failed'
      if (response.ok) message = ''
    } catch {
      status = 'failed'
    }
  }
</script>

<dialog
  bind:this={dialog}
  class="feedback-dialog"
  closedby="any"
  aria-labelledby="feedback-dialog-title"
  onclose={onClose}
  onclick={onDialogClick}
>
  <header class="feedback-head">
    <h2 id="feedback-dialog-title">{t('feedback.title')}</h2>
    <button type="button" class="icon-button feedback-close" aria-label={t('feedback.close')} onclick={() => dialog?.close()}>×</button>
  </header>

  <form class="feedback-form" aria-labelledby="feedback-dialog-title" onsubmit={submit}>
    <div class="feedback-context">
      <strong>{t('feedback.about')}</strong>
      <span>{currentSubject}</span>
    </div>

    <fieldset class="feedback-kinds">
      <legend>{t('feedback.kind.label')}</legend>
      <div class="feedback-kind-list">
        {#each kinds as item (item)}
          <label class="feedback-kind-chip">
            <input type="radio" name="kind" value={item} bind:group={kind} />
            <span>{t(`feedback.kind.${item}`)}</span>
          </label>
        {/each}
      </div>
    </fieldset>

    <div class="feedback-field">
      <label for="feedback-message">{t('contact.form.message')}</label>
      <textarea
        bind:this={messageEl}
        id="feedback-message"
        name="message"
        rows="4"
        maxlength="4000"
        required
        placeholder={t('feedback.placeholder')}
        bind:value={message}
        oninput={() => messageEl?.setCustomValidity('')}
      ></textarea>
    </div>

    <div class="feedback-field">
      <label for="feedback-reply">{t('contact.form.reply')}</label>
      <input
        id="feedback-reply"
        name="reply"
        type="text"
        maxlength="200"
        autocorrect="off"
        autocapitalize="none"
        spellcheck="false"
        placeholder={t('contact.form.replyHint')}
        bind:value={reply}
      />
    </div>

    <input
      type="text"
      name="website"
      tabindex="-1"
      autocomplete="off"
      aria-hidden="true"
      class="visually-hidden"
      bind:value={website}
    />

    <p class="feedback-status" class:ok={status === 'sent'} class:err={status === 'busy' || status === 'failed'} role="status" aria-live="polite">
      {#if status === 'sent'}{t('feedback.sent')}{:else if status === 'busy'}{t('contact.form.busy')}{:else if status === 'failed'}{t('feedback.failed')}{/if}
    </p>

    <div class="feedback-actions">
      <button type="submit" class="feedback-submit" disabled={status === 'sending'}>
        {status === 'sending' ? t('contact.form.sending') : t('feedback.send')}
      </button>
    </div>
  </form>
</dialog>

<style>
  .feedback-dialog {
    margin: auto;
    padding: 0;
    width: min(440px, calc(100vw - 32px));
    max-height: calc(100dvh - 32px);
    border: 1px solid var(--line);
    border-radius: 16px;
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 30px 90px var(--shadow);
    overflow: auto;
  }
  .feedback-dialog[open] {
    animation: feedback-arrive 0.28s cubic-bezier(0.2, 0.8, 0.2, 1);
  }
  .feedback-dialog::backdrop {
    background: var(--backdrop);
    backdrop-filter: blur(6px);
    animation: feedback-fade 0.22s ease;
  }
  @keyframes feedback-arrive {
    from { opacity: 0; transform: translateY(12px) scale(0.985); }
  }
  @keyframes feedback-fade {
    from { opacity: 0; }
  }
  @media (prefers-reduced-motion: reduce) {
    .feedback-dialog[open], .feedback-dialog::backdrop { animation: none; }
  }
  .feedback-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 16px 20px 12px;
    border-bottom: 1px solid var(--line);
  }
  .feedback-head h2 {
    margin: 0;
    font-size: var(--ga-text-xl, 17px);
    font-weight: 600;
    letter-spacing: -0.01em;
  }
  .feedback-close {
    min-width: 34px;
    min-height: 34px;
    font-size: 1.2rem;
    color: var(--muted);
  }
  .feedback-form {
    display: flex;
    flex-direction: column;
    gap: 14px;
    padding: 16px 20px 20px;
  }
  .feedback-context {
    display: flex;
    align-items: baseline;
    gap: 8px;
    padding: 8px 12px;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md, 7px);
    background: var(--surface-subtle);
    font-size: var(--ga-text-md, 12px);
    color: var(--muted);
    overflow-wrap: anywhere;
  }
  .feedback-context strong {
    color: var(--ink);
    font-weight: 600;
    flex-shrink: 0;
  }
  .feedback-kinds {
    border: 0;
    margin: 0;
    padding: 0;
  }
  .feedback-kinds legend {
    font-size: var(--ga-text-md, 12px);
    font-weight: 600;
    color: var(--muted);
    margin-block-end: 8px;
  }
  .feedback-kind-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .feedback-kind-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    min-height: 34px;
    padding: 4px 11px;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-full, 999px);
    background: var(--paper);
    font-size: var(--ga-text-base, 13px);
    cursor: pointer;
    transition: border-color 120ms ease, background 120ms ease;
  }
  .feedback-kind-chip:hover {
    border-color: var(--line-hover);
  }
  .feedback-kind-chip:has(input:checked) {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--ink);
    font-weight: 500;
  }
  .feedback-kind-chip input {
    accent-color: var(--accent-solid);
    margin: 0;
  }
  .feedback-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .feedback-field label {
    font-size: var(--ga-text-md, 12px);
    font-weight: 600;
    color: var(--muted);
  }
  .feedback-field textarea,
  .feedback-field input {
    width: 100%;
    box-sizing: border-box;
    padding: 9px 12px;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md, 7px);
    background: var(--paper);
    color: var(--ink);
    font: inherit;
    font-size: max(1rem, 1em);
    line-height: 1.45;
  }
  .feedback-field textarea:focus-visible,
  .feedback-field input:focus-visible {
    outline: 2px solid var(--focus-ring, var(--accent));
    outline-offset: 1px;
  }
  .feedback-field textarea {
    min-height: 6.25rem;
    resize: vertical;
  }
  .feedback-field input {
    min-height: var(--ga-control-height-lg, 44px);
  }
  .feedback-field textarea:user-invalid,
  .feedback-field input:user-invalid {
    border-color: var(--wrong);
  }
  .feedback-status {
    margin: 0;
    min-height: 1.2em;
    font-size: var(--ga-text-base, 13px);
  }
  .feedback-status.ok {
    color: var(--good);
  }
  .feedback-status.err {
    color: var(--wrong);
  }
  .feedback-actions {
    display: flex;
    justify-content: flex-end;
  }
  .feedback-submit {
    min-height: var(--ga-control-height, 40px);
    padding: 0 18px;
    border: 0;
    border-radius: var(--ga-radius-md, 7px);
    background: var(--accent-solid);
    color: var(--on-color);
    font: inherit;
    font-size: var(--ga-text-lg, 14px);
    font-weight: 600;
    cursor: pointer;
    transition: background 120ms ease;
  }
  .feedback-submit:hover:not(:disabled) {
    background: var(--accent-solid-hover);
  }
  .feedback-submit:disabled {
    opacity: 0.65;
    cursor: progress;
  }
</style>
