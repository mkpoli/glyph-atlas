<script>
  // Per-field human-verification locks on a crop record, with one-click release per field.
  // Renders nothing when no field is currently locked.
  import { request } from '../lib/client.js'
  import { lockedFields, releaseLockPath } from '../lib/fieldLocks.js'
  import { t } from '../lib/i18n.svelte.js'

  let { item = null, disabled = false, working = null, saved = null } = $props()
  let releasing = $state(null)
  let error = $state('')

  const fields = $derived(lockedFields(item?.field_status))

  // Clear any prior release error when switching to a different crop.
  $effect(() => {
    void item?.id
    error = ''
  })

  async function release(field) {
    if (!item || disabled || releasing) return
    releasing = field
    error = ''
    working?.(true)
    try {
      const payload = item.revision != null ? { field, revision: item.revision } : { field }
      const updated = await request(releaseLockPath(item.id), payload)
      saved?.(updated, item)
    } catch (e) {
      error = e?.message ?? String(e)
    } finally {
      releasing = null
      working?.(false)
    }
  }
</script>

{#if fields.length}
  <div class="field-locks" role="group" aria-label={t('locks.label')}>
    {#each fields as field (field)}
      {@const label = t(`locks.${field}`)}
      <span class="field-lock" title={t('locks.verifiedTip')}>
        <svg class="lock-icon" viewBox="0 0 12 12" width="11" height="11" fill="none" aria-hidden="true">
          <rect x="2.25" y="5.5" width="7.5" height="5" rx="1.25" stroke="currentColor" stroke-width="1.2" />
          <path d="M4 5.5V4a2 2 0 0 1 4 0v1.5" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" />
        </svg>
        <span>{label}</span>
        <button
          type="button"
          class="lock-release"
          disabled={disabled || releasing !== null}
          aria-label={t('locks.releaseField', { field: label })}
          title={t('locks.releaseField', { field: label })}
          onclick={() => release(field)}
        >×</button>
      </span>
    {/each}
    {#if error}<span class="lock-error" role="alert">{error}</span>{/if}
  </div>
{/if}

<style>
  .field-locks{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:6px 0 2px}
  .field-lock{display:inline-flex;align-items:center;gap:4px;font-size:11px;line-height:1.25;padding:3px 7px;border-radius:16px;color:var(--good);background:var(--good-light);border:1px solid color-mix(in srgb, var(--good) 30%, transparent)}
  .lock-icon{flex:none;opacity:.85}
  .lock-release{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;margin-inline-end:-3px;padding:0;border:0;border-radius:50%;background:transparent;color:inherit;font-size:13px;line-height:1;opacity:.7;cursor:pointer}
  .lock-release:hover:not(:disabled),.lock-release:focus-visible{opacity:1;background:color-mix(in srgb, var(--good) 18%, transparent)}
  .lock-release:focus-visible{outline:2px solid var(--accent);outline-offset:1px}
  .lock-release:disabled{opacity:.35;cursor:default}
  .lock-error{font-size:11px;color:var(--wrong)}
</style>
