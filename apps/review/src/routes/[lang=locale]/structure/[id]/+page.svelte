<script>
  import Seo from '$components/Seo.svelte'
  import SiteLinks from '$components/SiteLinks.svelte'
  import IdsLabel from '$components/IdsLabel.svelte'
  import FormText from '$components/FormText.svelte'
  import ScriptText from '$components/ScriptText.svelte'
  import Glyph from '$components/Glyph.svelte'
  import { characterAddress, graphemeAddress, structureAddress } from '$lib/addresses.js'
  import { cropAddress } from '$lib/inspector.svelte.js'
  import { isDescription } from '$lib/ids.js'
  import { t, localize } from '$lib/i18n.svelte.js'
  let { data } = $props()
  const structure = $derived(data.structure)
  const graphemeCode = $derived(structure.grapheme?.code_point ?? '')
</script>

<Seo title={`${structure.label} · ${t('chips.structure')}`} description={t('forms.glyphs.count', { count: structure.count })} />

<section class="explore structure-page">
  <div class="page-status">
    <h1 class="visually-hidden">{t('chips.structure')}</h1>
    <SiteLinks />
    <div class="collection-meta"><span class="live-dot"></span><span>{t('forms.glyphs.count', { count: structure.count })}</span></div>
  </div>
  <header class="structure-head">
    <span class="structure-mark"><IdsLabel text={structure.label} /></span>
    <div class="structure-meta">
      {#if structure.grapheme}
        <div class="meta-row">
          <span class="meta-label">{t('chips.grapheme')}</span>
          <a class="chip-link" href={localize(graphemeAddress(structure.grapheme.code_point, structure.grapheme.char))}>
            <ScriptText text={structure.grapheme.char} titled={false} />
          </a>
        </div>
      {/if}
      {#if structure.parent}
        <div class="meta-row">
          <span class="meta-label">{t('chips.structure')}</span>
          <a class="chip-link" href={localize(structureAddress(structure.parent.id, graphemeCode))}>
            <IdsLabel text={structure.parent.label} />
          </a>
        </div>
      {/if}
      {#if structure.forms?.length}
        <div class="meta-row">
          <span class="meta-label">{t('chips.forms')}</span>
          <div class="meta-chips">
            {#each structure.forms as item (item.char)}
              {#if item.code_point}
                <a class="chip-link" href={localize(characterAddress(item.code_point))}><ScriptText text={item.char} lang="zh" titled={false} /></a>
              {:else if isDescription(item.char)}
                <span class="chip-static"><FormText text={item.char} /></span>
              {:else}
                <span class="chip-static"><ScriptText text={item.char} lang="zh" titled={false} /></span>
              {/if}
            {/each}
          </div>
        </div>
      {/if}
      {#if structure.folded?.length}
        <div class="meta-row">
          <span class="meta-label">{t('chips.structure')}</span>
          <div class="meta-chips">
            {#each structure.folded as part (part.id)}
              <a class="chip-link layout-link" href={localize(structureAddress(part.id, graphemeCode))}><IdsLabel text={part.label} /></a>
            {/each}
          </div>
        </div>
      {/if}
    </div>
  </header>
  {#if structure.items.length}
    <ol class="structure-crops">
      {#each structure.items as item (item.id)}
        <li>
          <a href={cropAddress(item.id)} aria-label={t('chips.showCharacter', { char: item.label })}>
            <Glyph {item} alt="" />
            <span class="crop-label"><ScriptText text={item.label} titled={false} /></span>
          </a>
        </li>
      {/each}
    </ol>
  {:else}
    <p class="empty">{t('explore.empty.noCharacters')}</p>
  {/if}
</section>

<style>
  .structure-page{padding-bottom:48px}
  .structure-head{display:flex;flex-wrap:wrap;align-items:flex-start;gap:18px 24px;border-top:1px solid var(--line);border-bottom:1px solid var(--line);padding:18px 0 20px;margin-bottom:20px}
  .structure-mark{font-size:32px;line-height:1.2;color:var(--accent)}
  .structure-meta{display:flex;flex-direction:column;gap:8px;flex:1;min-width:220px}
  .meta-row{display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px}
  .meta-label{font-size:11px;color:var(--muted);min-width:64px}
  .meta-chips{display:flex;flex-wrap:wrap;gap:6px}
  .chip-link,.chip-static{display:inline-flex;align-items:center;gap:4px;padding:3px 9px;border:1px solid var(--line);border-radius:7px;font-size:18px;line-height:1.2;color:var(--ink);text-decoration:none}
  .chip-link:hover,.chip-link:focus-visible{border-color:var(--accent)}
  .layout-link{font-size:14px}
  .structure-crops{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:8px}
  .structure-crops a{display:flex;flex-direction:column;align-items:center;gap:5px;min-width:0;padding:6px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:inherit;text-decoration:none}
  .structure-crops a:hover,.structure-crops a:focus-visible{border-color:var(--accent)}
  .structure-crops :global(.crop-paint){width:100%;aspect-ratio:1}
  .crop-label{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:11px;color:var(--muted)}
  .empty{color:var(--muted);padding:24px 0;font-size:14px}
</style>
