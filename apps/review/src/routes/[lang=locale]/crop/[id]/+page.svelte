<script>
  import { page } from '$app/state'
  import Seo from '$components/Seo.svelte'
  import { cropMeta } from '$lib/seo.js'
  import { cropEntry, linkedData } from '$worker/citation.ts'
  import { t } from '$lib/i18n.svelte.js'
  import Explore from '$views/Explore.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  import { useSession } from '$lib/session.svelte.js'
  let { data } = $props()
  const inspector = useInspector(), session = useSession()
  const record = $derived(data.record)
  const meta = $derived(cropMeta(record, t))
  const image = $derived(record.image && record.proxyable !== false ? new URL(record.image, page.url.origin).href : null)
</script>

<Seo title={meta.title} description={meta.description} {image} type="article"
     data={linkedData(cropEntry(record), page.url.origin, image)} />

<!-- The crop itself is drawn by the layout's inspector, over the collection. -->
<Explore inspect={inspector.inspect.bind(inspector)} ink={session.state.ink} onink={value => session.setInk(value)} />
