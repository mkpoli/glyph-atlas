<script>
  import Seo from '$components/Seo.svelte'
  import { t } from '$lib/i18n.svelte.js'
  import Graphemes from '$views/Graphemes.svelte'
  let { data } = $props()
  const title = $derived(
    data.params.page > 1
      ? `${t('graphemes.title')} (${t('graphemes.pageNumber', { page: data.params.page })})`
      : t('graphemes.title'),
  )
</script>

<Seo {title} description={t('graphemes.description')} path="/graphemes" />

<Graphemes params={data.params} initial={data.initial} />
