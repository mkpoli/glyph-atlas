<script>
  import Seo from '$components/Seo.svelte'
  import { page } from '$app/state'
  import { t, delocalize } from '$lib/i18n.svelte.js'
  import { bookDescription, ogCardPath } from '$lib/seo.js'
  import Book from '$views/Book.svelte'
  let { data } = $props()
  const bookId = $derived(page.params.book ?? '')
  const title = $derived(data.book?.title || bookId)
  const description = $derived(bookDescription(data.book, t))
  const tag = $derived(delocalize(page.url.pathname).tag || 'en')
  const image = $derived(data.book ? ogCardPath('book', data.book.id || bookId, tag) : null)
</script>

<Seo {title} {description} {image} index={false} />

<Book {bookId} initial={data.book} />
