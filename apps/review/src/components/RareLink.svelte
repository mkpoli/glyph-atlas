<script>
  import { locale, t } from '../lib/i18n.svelte.js'
  import { rareNewUrl, rareRecords, rareRecordUrl } from '../lib/rareLink.js'
  let { character = '', cropId = '', grapheme = '', compact = false } = $props()
  const url = $derived(rareNewUrl({ ids: character, cropId, grapheme, loc: locale() }))
  // The records the Compendium already holds for this description; until they are read, none.
  let records = $state({ of: '', codes: [] })
  $effect(() => {
    const of = character
    if (!url) return
    rareRecords(of).then(codes => { if (character === of) records = { of, codes } })
  })
  const codes = $derived(records.of === character ? records.codes : [])
</script>

{#if url && codes.length}
  {#each codes as code (code)}
    <a class="rare-link" class:compact href={rareRecordUrl(code, locale())}
       target="_blank" rel="noopener noreferrer" aria-label={t('rareLink.recordAria', { char: character, code })}
       onclick={event => event.stopPropagation()}>{t('rareLink.record', { code })}</a>
  {/each}
{:else if url}
  <a class="rare-link" class:compact href={url}
     target="_blank" rel="noopener noreferrer" aria-label={t('rareLink.aria', { char: character })}
     onclick={event => event.stopPropagation()}>{t('rareLink.text')}</a>
{/if}

<style>
  .rare-link{font-size:11px;font-weight:400;white-space:nowrap;color:var(--muted);text-decoration:none;line-height:1.5}
  .rare-link:hover,.rare-link:focus-visible{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
  .compact{font-size:10px}
</style>
