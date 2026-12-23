<script>
  import Seo from '$components/Seo.svelte'
  import { page } from '$app/state'
  import BookTriage from '$views/BookTriage.svelte'
  import { t } from '$lib/i18n.svelte.js'
  let { data } = $props()
  const title = $derived(`${data.initial?.book?.title || page.params.book || ''} · ${t('triage.title')}`)
</script>

<Seo {title} index={false} />

<BookTriage bookId={page.params.book ?? ''} initial={data.initial} initialSort={data.sort} initialG={data.g} initialOffset={data.offset} />
