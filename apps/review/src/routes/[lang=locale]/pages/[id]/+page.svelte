<script>
  import Seo from '$components/Seo.svelte'
  import { t, delocalize } from '$lib/i18n.svelte.js'
  import { ogCardPath, pageDescription } from '$lib/seo.js'
  import { page } from '$app/state'
  import Pages from '$views/Pages.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  let { data } = $props()
  const inspector = useInspector()
  const record = $derived(data.record)
  const title = $derived([record?.document_title, record && t('pages.pageNumber', { number: record.seq + 1 })].filter(Boolean).join(' · ') || t('nav.books'))
  const description = $derived(pageDescription(record, t))
  const tag = $derived(delocalize(page.url.pathname).tag || 'en')
  const image = $derived(record ? ogCardPath('page', record.id || page.params.id, tag) : null)
</script>

<svelte:head>
  {#if record?.image_url}<link rel="preload" as="image" href={record.image_url} fetchpriority="high" />{/if}
</svelte:head>

<Seo {title} {description} {image} index={Boolean(record)} />

<Pages pageId={page.params.id ?? ''} focus={page.url.searchParams.get('crop') ?? ''}
  initial={record} inspect={inspector.inspect.bind(inspector)} />
