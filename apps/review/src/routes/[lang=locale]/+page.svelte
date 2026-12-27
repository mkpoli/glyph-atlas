<script>
  import { page } from '$app/state'
  import Seo from '$components/Seo.svelte'
  import { indexCollection } from '$lib/seo.js'
  import { galleryName, galleryTitle } from '$lib/citation.js'
  import { HOME_FIRST_LIMIT, HOME_SAMPLE_LIMIT } from '$lib/client.js'
  import { t, locale } from '$lib/i18n.svelte.js'
  import Explore from '$views/Explore.svelte'
  import { useInspector } from '$lib/inspector.svelte.js'
  import { useSession } from '$lib/session.svelte.js'
  import { styleGroupsOf } from '$lib/style.js'
  let { data } = $props()
  const inspector = useInspector(), session = useSession()
  // A character or grapheme picked here turns the view into its page, address and title with it.
  let shown = $state(null)
  // Start fetching the unnarrowed first fold as soon as HTML arrives, in parallel with JS hydration.
  const preloadUrls = $derived.by(() => {
    const e = data.explore
    if (!e || e.result || e.q || e.grapheme || e.work) return null
    const atlasParams = new URLSearchParams(Object.entries({
      purpose: 'browse', group: e.group, style: styleGroupsOf(e.style) || null, state: e.hideReviewed ? 'open' : 'all',
      withheld: e.withheldShown ? 'show' : null, seed: e.seed, order: e.order || null, limit: HOME_FIRST_LIMIT, facets: 'counts',
    }).filter(([, v]) => v !== '' && v != null))
    // A listing in an order of characters has no corpus sample.
    if (e.order) return ['/atlas?' + atlasParams]
    const sampleParams = new URLSearchParams(Object.entries({
      limit: HOME_SAMPLE_LIMIT, seed: e.seed, group: e.group === 'all' ? '' : e.group,
    }).filter(([, v]) => v !== '' && v != null))
    return ['/atlas?' + atlasParams, '/layers/gallery?' + sampleParams]
  })
</script>

<svelte:head>
  {#if preloadUrls}
    {#each preloadUrls as href (href)}
      <link rel="preload" as="fetch" {href} crossorigin="anonymous" />
    {/each}
  {/if}
</svelte:head>

{#if shown}<Seo title={galleryTitle(shown)} description={t('meta.character.description', { character: galleryName(shown), codePoint: shown.code_point })} />
{:else}<Seo index={indexCollection(page.url.searchParams)} data={{
  '@type': 'WebSite',
  name: t('app.name'),
  alternateName: ['Glyph Atlas', '字形大圖譜', '字形大図譜'],
  description: t('meta.description'),
  url: page.url.origin + '/',
  inLanguage: locale(),
  potentialAction: {
    '@type': 'SearchAction',
    target: `${page.url.origin}/${locale()}/?q={search_term_string}`,
    'query-input': 'required name=search_term_string',
  },
}} />{/if}

<Explore initial={data.explore} addressed bind:shown inspect={inspector.inspect.bind(inspector)} ink={session.state.ink} onink={value => session.setInk(value)} />
