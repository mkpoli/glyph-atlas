<script>
  import Seo from '$components/Seo.svelte'
  import AboutHub from '$components/AboutHub.svelte'
  import { t } from '$lib/i18n.svelte.js'
</script>

<Seo title={t('timeline.title')} />

<AboutHub initialSection="timeline" />
