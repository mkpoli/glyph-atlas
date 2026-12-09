<script>
  import { page } from '$app/state'
  import { t, HREFLANG, localize, delocalize } from '$lib/i18n.svelte.js'
  // `title` is the page's own name; the site's name follows it. A page kept out of search results
  // (a reviewer's working view) passes `index={false}`. `data` is the page's JSON-LD, if any. `path` is the
  // address search engines keep the page at, without its language: its own, unless another page shows the same.
  let { title = '', description = t('meta.description'), image = null, index = true, type = 'website', data = null,
    path = delocalize(page.url.pathname).path } = $props()
  const site = $derived(t('app.name'))
  const full = $derived(title ? `${title} · ${site}` : site)
  const tag = $derived(delocalize(page.url.pathname).tag)
  const canonical = $derived(page.url.origin + localize(path, tag))
  // The same page in every interface language; the unprefixed address, which picks the reader's
  // language, is the default. Languages without a supported hreflang code stay outside this
  // reciprocal set, as they do in the sitemap.
  const alternates = $derived(HREFLANG.some(locale => locale.tag === tag)
    ? HREFLANG.map(locale => ({ tag: locale.tag, href: page.url.origin + localize(path, locale.tag) })) : [])
  const DEFAULT_IMAGE = '/og-image.png'
  const picture = $derived(new URL(image || DEFAULT_IMAGE, page.url.origin).href)
  const isDefaultPicture = $derived(!image)
  // A JSON-LD block is script text: `<` is escaped so no value can close the element.
  const ld = $derived(data ? JSON.stringify({ '@context': 'https://schema.org', ...data }).replaceAll('<', '\\u003c') : null)
</script>

<svelte:head>
  <title>{full}</title>
  <meta name="description" content={description} />
  {#if index}<link rel="canonical" href={canonical} />
    {#each alternates as alternate (alternate.tag)}<link rel="alternate" hreflang={alternate.tag} href={alternate.href} />{/each}
    {#if alternates.length}<link rel="alternate" hreflang="x-default" href={page.url.origin + path} />{/if}
  {:else}<meta name="robots" content="noindex, follow" />{/if}
  <meta property="og:site_name" content={site} />
  <meta property="og:title" content={title || site} />
  <meta property="og:description" content={description} />
  <meta property="og:type" content={type} />
  <meta property="og:url" content={canonical} />
  <meta property="og:image" content={picture} />
  {#if isDefaultPicture}<meta property="og:image:width" content="1344" /><meta property="og:image:height" content="756" /><meta property="og:image:alt" content={site} />{/if}
  <meta name="twitter:card" content="summary_large_image" />
  {#if ld}{@html `<script type="application/ld+json">${ld}</script>`}{/if}
</svelte:head>
