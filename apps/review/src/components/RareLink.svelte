<script>
  import { locale, t } from '../lib/i18n.svelte.js'
  import { rareNewUrl } from '../lib/rareLink.js'
  let { character = '', cropId = '', grapheme = '', compact = false } = $props()
  const url = $derived(rareNewUrl({ ids: character, cropId, grapheme, loc: locale() }))
</script>

{#if url}
  <a class="rare-link" class:compact href={url}
     target="_blank" rel="noopener noreferrer" aria-label={t('rareLink.aria', { char: character })}
     onclick={event => event.stopPropagation()}>{t('rareLink.text')}</a>
{/if}

<style>
  .rare-link{font-size:11px;font-weight:400;white-space:nowrap;color:var(--muted);text-decoration:none;line-height:1.5}
  .rare-link:hover,.rare-link:focus-visible{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
  .compact{font-size:10px}
</style>
