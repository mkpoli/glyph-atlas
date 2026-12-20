<script>
  // Where a crop's image comes from and on what terms, in one quiet line: the work, its holder and
  // licence, when its copy was made, who gave the label, the page it was cut from, and the record that
  // states the rights.
  import { t } from '../lib/i18n.svelte.js'
  import { licenceName, holderName, sourceLinks, pageLink } from '../lib/licence.js'
  import DateMark from './DateMark.svelte'
  import CopyValue from './CopyValue.svelte'
  // `omit` is a link the view offers on its own, which the line then leaves out.
  let { item, omit = null } = $props()
  // A no-break space keeps each · with the part before it.
  const SEPARATOR = '\u00a0· '
  const isCorpus = $derived(item?.origin === 'corpus')
  const sourceObject = $derived(typeof item?.source === 'object' && item.source !== null ? item.source : null)
  const shown = $derived([sourceObject ? sourceObject.title : item?.source,
    holderName(item?.attribution || sourceObject?.holder || item?.holder), licenceName(item?.licence)].filter(Boolean))
  const credit = $derived(item.text_attribution ? t('corpus.labelCredit', { credit: item.text_attribution }) : null)
  const linked = $derived(sourceLinks(item, isCorpus))
  const page = $derived(pageLink(item))
  const links = $derived([page, linked.record, linked.catalogue, linked.honkoku, linked.iiif].filter(link => link && link.href !== omit))
</script>

{#if shown.length || item.dating || credit || links.length}
  <!-- Each part stays whole and the line breaks only after a separator; a part longer than the line wraps inside itself. -->
  <p class="source-credit">{#each shown as part, i}{#if i}{SEPARATOR}{/if}<span class="part">{part}</span>{/each}{#if item.dating}{#if shown.length}{SEPARATOR}{/if}<DateMark {item} />{/if}{#if credit}{#if shown.length || item.dating}{SEPARATOR}{/if}<span class="part">{credit}</span>{/if}{#each links as link, i}{#if i || shown.length || item.dating || credit}{SEPARATOR}{/if}{#if link.copy}<span class="part copyable"><a href={link.href} target="_blank" rel="noreferrer">{link.label}</a><CopyValue value={link.href} /></span>{:else}<a class="part" href={link.href} target={link.internal ? undefined : '_blank'} rel={link.internal ? undefined : 'noreferrer'}>{link.label}</a>{/if}{/each}</p>
{/if}

<style>
  .source-credit{margin:0;font-size:11px;line-height:1.5;color:var(--faint);overflow-wrap:anywhere}
  .source-credit a{color:inherit;text-decoration:underline;text-underline-offset:2px}
  .source-credit a:hover{color:var(--muted)}
  .part{display:inline-block;max-width:100%;vertical-align:top}
  .source-credit :global(.date-mark > a),.source-credit :global(.date-mark > span:not(.disputed)){white-space:nowrap}
  .source-credit :global(.copy-value){width:18px;height:18px;margin-left:2px;vertical-align:-4px;opacity:.75}
  .source-credit :global(.copy-value svg){width:12px;height:12px}
</style>
