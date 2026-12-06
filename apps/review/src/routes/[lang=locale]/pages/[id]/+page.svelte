<script>
  import Seo from '$components/Seo.svelte'
  import { t } from '$lib/i18n.svelte.js'
  import { page } from '$app/state'
  import Pages from '$views/Pages.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  let { data } = $props()
  const inspector = useInspector()
  const record = $derived(data.record)
  const title = $derived([record?.document_title, record && t('pages.pageNumber', { number: record.seq + 1 })].filter(Boolean).join(' · ') || t('nav.books'))
</script>

<svelte:head>
  {#if record?.image_url}<link rel="preload" as="image" href={record.image_url} fetchpriority="high" />{/if}
</svelte:head>

<Seo {title} index={Boolean(record)} />

<Pages pageId={page.params.id ?? ''} focus={page.url.searchParams.get('crop') ?? ''}
  initial={record} inspect={inspector.inspect.bind(inspector)} />
