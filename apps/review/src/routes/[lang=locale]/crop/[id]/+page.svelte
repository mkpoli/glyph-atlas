<script>
  import { page } from '$app/state'
  import CharacterDialog from '$components/CharacterDialog.svelte'
  import Seo from '$components/Seo.svelte'
  import { cropMeta, ogCardPath } from '$lib/seo.js'
  import { cropEntry, linkedData } from '$worker/citation.ts'
  import { t, delocalize } from '$lib/i18n.svelte.js'
  import { useInspector } from '$lib/inspector.svelte.js'
  import { useSession } from '$lib/session.svelte.js'
  let { data } = $props()
  const inspector = useInspector(), session = useSession()
  inspector.registerDialog(CharacterDialog)
  const record = $derived(data.record)
  const meta = $derived(cropMeta(record, t))
  const tag = $derived(delocalize(page.url.pathname).tag || 'en')
  const rawImage = $derived(record.image && record.proxyable !== false ? new URL(record.image, page.url.origin).href : null)
  const ogImage = $derived(record?.id ? ogCardPath('crop', record.id, tag) : rawImage)
  // Load the collection behind the crop dialog only once the reader closes the dialog.
  let ExploreView = $state(null)
  $effect(() => {
    if (page.state.closed && !ExploreView) {
      import('$views/Explore.svelte').then(mod => { ExploreView = mod.default })
    }
  })
</script>

<Seo title={meta.title} description={meta.description} image={ogImage} type="article"
     data={linkedData(cropEntry(record), page.url.origin, rawImage)} />

<!-- The crop itself is drawn by the layout's inspector, over the collection. -->
{#if ExploreView}
  <ExploreView addressed={Boolean(page.state.closed)} inspect={inspector.inspect.bind(inspector)} ink={session.state.ink} onink={value => session.setInk(value)} />
{/if}
