<script module>
  let cached = null
</script>

<script>
  import { onMount } from 'svelte'
  import { loadLazyComponent, reloadIfOutdated } from '../lib/lazyComponent.js'
  import { t } from '../lib/i18n.svelte.js'

  let props = $props()
  let Component = $state(cached)
  let failed = $state(false)
  let loading = $state(false)
  let alive = true

  async function load() {
    if (Component || loading) return
    failed = false
    loading = true
    try {
      const mod = await loadLazyComponent(() => import('./IdsComposer.svelte'), {
        onOutdated: () => (alive ? reloadIfOutdated({ reload: () => { if (alive) window.location.reload() } }) : false),
      })
      if (mod) {
        cached = mod
        if (alive) Component = mod
      }
    } catch {
      if (alive) failed = true
    } finally {
      if (alive) loading = false
    }
  }

  onMount(() => {
    if (!Component) load()
    return () => { alive = false }
  })
</script>

{#if Component}
  <Component {...props} />
{:else if failed}
  <p class="composer-load-error" role="alert">
    {t('layers.readError')}
    <button type="button" class="quiet-link" onclick={load}>{t('common.retry')}</button>
  </p>
{/if}

<style>
  .composer-load-error{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 10px;margin:0;padding:8px 2px;font-size:12px;color:var(--muted)}
</style>
