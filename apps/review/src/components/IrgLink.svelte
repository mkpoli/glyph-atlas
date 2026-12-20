<script>
  import { t } from '../lib/i18n.svelte.js'
  import { candidateLabel } from '../lib/irgCandidates.js'
  // IRG Working Set 2024 candidates of a described character, each a link to its Online Review Tool entry.
  let { candidates = [], compact = false } = $props()
</script>

{#each candidates ?? [] as candidate (candidate.code)}
  <a class="irg-link" class:compact href={candidate.url} target="_blank" rel="noopener noreferrer"
     title={candidate.sources?.join(' ')} aria-label={t('irg.ortAria', { code: candidate.code })}
     onclick={event => event.stopPropagation()}>{candidateLabel(candidate, t)} {candidate.code} ↗</a>
{/each}

<style>
  .irg-link{font-size:11px;font-weight:400;white-space:nowrap;color:var(--muted);text-decoration:none;line-height:1.5}
  .irg-link:hover,.irg-link:focus-visible{color:var(--accent);text-decoration:underline;text-underline-offset:3px}
  .compact{font-size:10px}
</style>
