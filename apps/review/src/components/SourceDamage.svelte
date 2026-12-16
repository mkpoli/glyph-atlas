<script module>
  import { t } from '../lib/i18n.svelte.js'

  export function damageLabel(cause) {
    return cause === 'insect' ? t('damage.insect') : t('damage.unknown')
  }
</script>

<script>
  let { damage, cause } = $props()
  const reading = $derived(damage.reconstruction)
</script>

<div class="source-damage">
  <div><strong title={cause === damage.cause ? damage.attribution : undefined}>{damageLabel(cause)}</strong>
    {#if damage.unrecoverable}<span>{t('damage.unrecoverable')}</span>{/if}
  </div>
  {#if reading}
    <div>{t('damage.conjecture')} <bdi>{reading.reading}</bdi></div>
    <small>{reading.witness} · {reading.locator}</small>
  {/if}
</div>

<style>
  .source-damage{padding:10px 14px;border-inline-start:3px solid light-dark(#ab581a,#e9ae65);background:light-dark(#fff5e6,#382c21);border-radius:4px;font-size:13px;line-height:1.6;overflow-wrap:anywhere}
  strong{color:light-dark(#8c420a,#ffc689);margin-inline-end:10px}
  bdi{font-size:1.5em;margin-inline-start:4px}
  small{display:block;color:light-dark(#735633,#ddc5a6);font-size:12px}
</style>
