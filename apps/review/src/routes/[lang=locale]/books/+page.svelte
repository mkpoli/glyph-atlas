<script>
  import Seo from '$components/Seo.svelte'
  import { t } from '$lib/i18n.svelte.js'
  import Books from '$views/Books.svelte'
  let { data } = $props()
</script>

<Seo title={t('books.heading')} index={false} />

<Books initialQuery={data.query} initial={data.catalogue} />
