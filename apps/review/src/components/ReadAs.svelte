<script>
  import ScriptText from './ScriptText.svelte'
  import { UNASSIGNED_READING } from '../lib/addresses.js'
  import { t, formatNumber } from '../lib/i18n.svelte.js'
  // The graphemes a form's examples are recorded as read as, each with how many, and those recorded as none.
  let { char = '', attributions = [], value = '', onchange = () => {} } = $props()
  const size = group => group.count + group.corpus_count
  const total = $derived(attributions.reduce((n, group) => n + size(group), 0))
  const key = group => group.grapheme ?? UNASSIGNED_READING
</script>

{#if attributions.length}
  <div class="read-as" role="group" aria-label={t('readAs.label')}>
    <span class="label" aria-hidden="true">{t('readAs.label')}</span>
    <button type="button" class:active={!value} aria-pressed={!value} onclick={() => onchange('')}>{t('readAs.all')}<small>{formatNumber(total)}</small></button>
    {#each attributions as group (key(group))}
      <button type="button" class:active={value === key(group)} aria-pressed={value === key(group)} onclick={() => onchange(key(group))}
        title={group.char ? t('grapheme.readAs', { char, grapheme: group.char }) : undefined}>{#if group.char}<span class="glyph"><ScriptText text={group.char} titled={false} /></span>{:else}{t('corpus.unassigned')}{/if}<small>{formatNumber(size(group))}</small></button>
    {/each}
  </div>
{/if}

<style>
  .read-as{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:16px 0 6px}
  .label{font-size:11px;color:var(--muted);min-width:76px;margin-right:10px}
  button{display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:4px 12px;border:1px solid var(--line);border-radius:7px;background:transparent;color:var(--ink);font-size:12px;cursor:pointer}
  button:hover{border-color:var(--accent)}
  button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
  .glyph{font-size:22px;line-height:1.2}
  small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .active{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
  @media(max-width:600px){.label{flex-basis:100%;margin:0}}
</style>
