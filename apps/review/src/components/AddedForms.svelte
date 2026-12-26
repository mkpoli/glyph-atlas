<script>
  // The forms readers added to a component, under its list of forms: each one kept with a crop shows the
  // crop, its book and page, for every reader, and the reader's own can be taken away.
  import { localize, t } from '../lib/i18n.svelte.js'
  import { addedFormsOf, readEvidence, setAddedForm } from '../lib/addedForms.svelte.js'
  import { pageLink } from '../lib/licence.js'
  import { useSession } from '../lib/session.svelte.js'
  import Glyph from './Glyph.svelte'
  import ScriptText from './ScriptText.svelte'
  let { base, disabled = false } = $props()
  const session = useSession()
  const forms = $derived(addedFormsOf(base).filter(form => form.base === base))
  const kept = $derived(forms.filter(form => form.evidence).map(form => form.char).join(' '))
  // Held with the component it was read for, so that another one never shows it.
  let read = $state.raw({ of: null, list: [] })
  $effect(() => {
    const of = base
    if (!kept) { read = { of: null, list: [] }; return }
    let live = true
    readEvidence(of).then(list => { if (live) read = { of, list } }, () => { if (live) read = { of, list: [] } })
    return () => { live = false }
  })
  const crops = $derived(new Map(read.of === base ? read.list.map(({ form, item }) => [form, item]) : []))
  const rows = $derived(forms.map(form => ({ ...form, item: form.evidence ? crops.get(form.char) : undefined })).filter(form => form.mine || form.item))
  const pictured = item => Boolean(item.image) && (item.origin !== 'corpus' || Boolean(item.proxyable))
  const cropPage = item => localize('/crop/' + encodeURIComponent(item.id))
  let busy = $state(false), failed = $state(false)
  async function remove(form) {
    if (busy) return
    busy = true; failed = false
    try { await setAddedForm(base, form, false) }
    catch (error) { if (error.status === 401) session?.signIn(); failed = true }
    finally { busy = false }
  }
</script>

{#if rows.length}
  <ul class="added-forms" aria-label={`${t('chips.forms')} · ${base} · ${t('form.ids.added.tag')}`}>
    {#each rows as { char, mine, item } (char)}
      <li>
        <span class="added-form"><ScriptText text={char} script="han" titled={false} /></span>
        {#if item}
          {@const page = pageLink(item)}
          {#if pictured(item)}<a class="added-crop" href={cropPage(item)} target="_blank" rel="noreferrer" aria-label={`${t('glyphMenu.openCrop')} · ${char}`} title={t('glyphMenu.openCrop')}><Glyph {item} alt="" class="added-image" /></a>{/if}
          <a class="added-source" href={page?.href ?? cropPage(item)} target="_blank" rel="noreferrer"><span lang="ja">{item.source ?? ''}</span>{#if page}{(item.source ? ' · ' : '') + page.label}{:else if !item.source}{t('glyphMenu.openCrop')}{/if}</a>
        {/if}
        {#if mine}
          <button type="button" class="added-remove" disabled={disabled || busy} aria-label={t('form.ids.added.remove', { form: char })} title={t('form.ids.added.remove', { form: char })}
            onclick={() => remove(char)}><svg viewBox="0 0 12 12" aria-hidden="true"><path d="m3 3 6 6m0-6-6 6" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" /></svg></button>
        {/if}
      </li>
    {/each}
  </ul>
{/if}
{#if failed}<p class="added-failed" role="status">{t('form.ids.added.failed')}</p>{/if}

<style>
  .added-forms{display:flex;flex-direction:column;gap:8px;list-style:none;margin:0;padding:0}
  li{display:flex;align-items:center;gap:8px;min-width:0}
  .added-form{flex:none;min-width:28px;font-size:28px;line-height:1.1}
  .added-crop{flex:none;border-radius:4px}
  .added-forms :global(.added-image){display:block;width:44px;height:44px}
  .added-source{min-width:0;font-size:12px;line-height:1.4;color:var(--accent);overflow-wrap:anywhere;border-radius:4px}
  .added-remove{display:grid;place-items:center;flex:none;width:32px;height:32px;margin-left:auto;padding:0;border:1px solid transparent;border-radius:6px;background:none;color:var(--muted);cursor:pointer}
  .added-remove svg{width:12px;height:12px}
  .added-remove:disabled{cursor:default;opacity:.5}
  .added-remove:not(:disabled):hover{border-color:var(--accent);color:var(--ink)}
  a:focus-visible,button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:1px}
  .added-failed{margin:0;font-size:12px;color:var(--fault)}
</style>
