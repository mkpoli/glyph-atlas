<script>
  import { onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import { graphemeCounts } from '$lib/client.js'
  import { cropRanking } from '$lib/graphemeGroups.js'
  import { graphemeAddress } from '$lib/addresses.js'
  import { t, localize, formatNumber } from '$lib/i18n.svelte.js'

  const PAGE_SIZE = 50
  let rows = $state([]), loading = $state(true), failed = $state(false)
  let order = $state('most'), offset = $state(0)
  const ranked = $derived(cropRanking(rows, order === 'fewest'))
  const visible = $derived(ranked.slice(offset, offset + PAGE_SIZE))

  async function load() {
    loading = true; failed = false
    try { rows = await graphemeCounts(); offset = 0 }
    catch { failed = true }
    finally { loading = false }
  }

  onMount(() => { load() })
</script>

<Seo title={t('cropCounts.title')} />

<section class="explore crop-counts">
  <header>
    <h1>{t('cropCounts.title')}</h1>
    <label>
      {t('roadmap.sort.label')}
      <select bind:value={order} onchange={() => { offset = 0 }}>
        <option value="most">{t('cropCounts.most')}</option>
        <option value="fewest">{t('cropCounts.fewest')}</option>
      </select>
    </label>
  </header>
  {#if loading}
    <p role="status">{t('search.loading')}</p>
  {:else if failed}
    <p role="alert">{t('cropCounts.failed')}</p>
    <button type="button" onclick={load}>{t('common.retry')}</button>
  {:else if !ranked.length}
    <p>{t('cropCounts.empty')}</p>
  {:else}
    <table>
      <thead><tr><th scope="col">{t('timeline.corpora.rank')}</th><th scope="col">{t('chips.grapheme')}</th><th scope="col" class="count">{t('datasets.crops')}</th></tr></thead>
      <tbody>
        {#each visible as row, index (row.key)}
          <tr>
            <td>{formatNumber(offset + index + 1)}</td>
            <td><a href={localize(graphemeAddress(row.key, row.char))}>{row.char}</a></td>
            <td class="count">{formatNumber(row.count)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
    <div class="paging">
      <button type="button" disabled={offset === 0} onclick={() => { offset -= PAGE_SIZE }}>{t('form.parts.prev')}</button>
      <span role="status">{t('cropCounts.range', { start: formatNumber(offset + 1), end: formatNumber(offset + visible.length), total: formatNumber(ranked.length) })}</span>
      <button type="button" disabled={offset + PAGE_SIZE >= ranked.length} onclick={() => { offset += PAGE_SIZE }}>{t('form.parts.next')}</button>
    </div>
  {/if}
</section>

<style>
  .crop-counts { max-width: calc(820px + 8.8vw); margin: auto; padding-bottom: 48px; }
  header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 20px; }
  h1 { font-size: 28px; font-weight: 500; margin: 6px 0; }
  label { display: flex; align-items: center; gap: 8px; font-size: 13px; }
  select, button { padding: 8px 12px; border: 1px solid var(--line); border-radius: 6px; background: var(--surface); color: var(--ink); }
  button:disabled { opacity: .5; }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--line); font-variant-numeric: tabular-nums; }
  th { font-size: 12px; color: var(--muted); font-weight: 500; }
  td a { font-size: 24px; color: var(--accent); overflow-wrap: anywhere; }
  .count { text-align: right; }
  .paging { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; margin-top: 16px; font-size: 12px; }
</style>
