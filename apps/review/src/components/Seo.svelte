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
  const OG_PAGES = new Set(['/about', '/blog', '/books', '/changelog', '/contact', '/crop-counts', '/datasets', '/graphemes', '/hierarchy', '/ranking', '/roadmap', '/stemma', '/style-space', '/timeline'])
  const OG_LOCALE = { en: 'en_US', ja: 'ja_JP', 'zh-Hant': 'zh_TW', 'zh-Hans': 'zh_CN', ko: 'ko_KR', vi: 'vi_VN' }
  const ogLocale = $derived(OG_LOCALE[tag] ?? null)
  const ogAlternates = $derived(ogLocale ? HREFLANG.map(locale => OG_LOCALE[locale.tag]).filter(code => code && code !== ogLocale) : [])
  const pageCard = $derived(!image && OG_PAGES.has(path) ? `/og/${tag || 'en'}/${path.slice(1)}.jpg` : null)
  const picture = $derived(new URL(image || pageCard || DEFAULT_IMAGE, page.url.origin).href)
  const isDynamicCard = $derived(Boolean(image && new URL(image, page.url.origin).pathname.startsWith('/og/v1/')))
  const cardMeta = $derived(
    isDynamicCard ? { type: 'image/png', width: '1200', height: '630', alt: title ? `${title} · ${site}` : site }
      : pageCard ? { type: 'image/jpeg', width: '1200', height: '630', alt: title ? `${title} · ${site}` : site }
      : !image ? { type: 'image/png', width: '1344', height: '756', alt: site }
      : null,
  )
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
  {#if ogLocale}<meta property="og:locale" content={ogLocale} />{#each ogAlternates as altLocale (altLocale)}<meta property="og:locale:alternate" content={altLocale} />{/each}{/if}
  <meta property="og:image" content={picture} />
  {#if cardMeta}<meta property="og:image:type" content={cardMeta.type} /><meta property="og:image:width" content={cardMeta.width} /><meta property="og:image:height" content={cardMeta.height} /><meta property="og:image:alt" content={cardMeta.alt} />{/if}
  <meta name="twitter:card" content="summary_large_image" />
  <meta name="twitter:title" content={title || site} />
  <meta name="twitter:description" content={description} />
  <meta name="twitter:image" content={picture} />
  {#if cardMeta}<meta name="twitter:image:alt" content={cardMeta.alt} />{/if}
  {#if ld}{@html `<script type="application/ld+json">${ld}</script>`}{/if}
</svelte:head>
