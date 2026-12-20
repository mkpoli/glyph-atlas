<script>
  // Per-field provenance summary (status + pipeline version) for a crop record, placed beside
  // SourceCredit and CropChanges in the crop inspector.
  import { LOCK_FIELDS } from '../lib/fieldLocks.js'
  import { t } from '../lib/i18n.svelte.js'

  let { provenance = null, status = null } = $props()

  const rows = $derived.by(() => {
    if (!provenance && !status) return []
    return LOCK_FIELDS.map(field => {
      const entry = provenance?.[field]
      const fieldStatus = entry?.status ?? status?.[field] ?? 'machine_predicted'
      const version = entry?.version ?? 'legacy'
      return { field, status: fieldStatus, version }
    })
  })

  const verifiedCount = $derived(rows.filter(r => r.status === 'human_verified').length)
  const flaggedCount = $derived(rows.filter(r => r.status === 'human_flagged').length)

  const statusTone = s => s === 'human_verified' ? 'verified' : s === 'human_flagged' ? 'flagged' : 'machine'
  const statusLabel = s => s === 'human_verified'
    ? t('provenance.status.verified')
    : s === 'human_flagged'
      ? t('provenance.status.flagged')
      : t('provenance.status.machine')
</script>

{#if rows.length}
  <details class="field-provenance">
    <summary>
      <span class="prov-title">{t('provenance.title')}</span>
      <span class="prov-summary">
        {#if verifiedCount > 0}
          <span class="prov-pill verified">{t('provenance.verifiedCount', { count: verifiedCount, total: rows.length })}</span>
        {:else if flaggedCount > 0}
          <span class="prov-pill flagged">{t('provenance.status.flagged')}</span>
        {:else}
          <span class="prov-pill machine">{t('provenance.status.machine')}</span>
        {/if}
      </span>
    </summary>
    <dl class="prov-grid">
      {#each rows as row (row.field)}
        <div class="prov-row">
          <dt>{t(`locks.${row.field}`)}</dt>
          <dd>
            <span class="prov-pill {statusTone(row.status)}">{statusLabel(row.status)}</span>
            <code class="prov-version">{row.version}</code>
          </dd>
        </div>
      {/each}
    </dl>
  </details>
{/if}

<style>
  .field-provenance{margin-top:12px;border-top:1px solid var(--line);padding-top:10px;font-size:12px}
  .field-provenance summary{display:flex;align-items:center;justify-content:space-between;gap:10px;cursor:pointer;color:var(--muted);list-style:none}
  .field-provenance summary::-webkit-details-marker{display:none}
  .prov-title{font-weight:500;color:var(--ink)}
  .prov-summary{display:inline-flex;align-items:center;gap:6px}
  .prov-grid{margin:8px 0 0;padding:0;display:grid;gap:6px}
  .prov-row{display:flex;align-items:center;justify-content:space-between;gap:8px;min-width:0}
  .prov-row dt{margin:0;color:var(--muted);font-size:11px;white-space:nowrap}
  .prov-row dd{margin:0;display:inline-flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap;justify-content:flex-end}
  .prov-pill{display:inline-flex;align-items:center;font-size:10px;line-height:1.25;padding:2px 7px;border-radius:12px;white-space:nowrap}
  .prov-pill.verified{color:var(--good);background:var(--good-light)}
  .prov-pill.flagged{color:var(--wrong);background:var(--wrong-light)}
  .prov-pill.machine{color:var(--muted);background:var(--surface-badge)}
  .prov-version{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:10px;color:var(--faint);overflow-wrap:anywhere}
</style>
