<script>
  import Seo from '$components/Seo.svelte'
  import { page } from '$app/state'
  import Book from '$views/Book.svelte'
  let { data } = $props()
  const title = $derived(data.book?.title || page.params.book || '')
</script>

<Seo {title} index={false} />

<Book bookId={page.params.book ?? ''} initial={data.book} />
