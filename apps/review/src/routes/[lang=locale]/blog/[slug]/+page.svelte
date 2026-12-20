<script>
  import { page } from '$app/state'
  import Seo from '$components/Seo.svelte'
  import IntroducingGlyphAtlas from '$lib/blog/IntroducingGlyphAtlas.svelte'
  import IntroducingGlyphAtlasZh from '$lib/blog/IntroducingGlyphAtlasZh.svelte'
  import IntroducingGlyphAtlasJa from '$lib/blog/IntroducingGlyphAtlasJa.svelte'
  import { resolveBlogPost } from '$lib/blog/posts.js'
  import { t, locale, localize, formatDate } from '$lib/i18n.svelte.js'

  let { data } = $props()
  const post = $derived(resolveBlogPost(data.post, locale()))

  let zoomed = $state(null)
  let dialogEl = $state(null)

  function openZoom(fig) {
    zoomed = fig
    dialogEl?.showModal()
  }

  function closeZoom() {
    dialogEl?.close()
    zoomed = null
  }

  function onDialogClick(event) {
    if (event.target === dialogEl) closeZoom()
  }

  const publishedDate = $derived(formatDate(new Date(`${post.published}T12:00:00`)))

  const jsonLd = $derived({
    '@type': 'BlogPosting',
    headline: post.title,
    description: post.summary,
    datePublished: post.published,
    inLanguage: post.lang,
    image: new URL(post.cover.og, page.url.origin).href,
    author: {
      '@type': 'Person',
      name: post.author.name,
      url: post.author.url,
    },
    publisher: {
      '@type': 'Organization',
      name: 'Glyph Atlas',
      url: page.url.origin,
    },
    mainEntityOfPage: {
      '@type': 'WebPage',
      '@id': new URL(localize(`/blog/${post.slug}`), page.url.origin).href,
    },
  })
</script>

<Seo
  title={post.title}
  description={post.summary}
  image={post.cover.og}
  type="article"
  data={jsonLd}
/>

<article class="blog-post" lang={post.lang}>
  <header class="blog-header">
    <nav class="blog-breadcrumb" aria-label={t('blog.title')}>
      <a href={localize('/blog')}>← {t('blog.back')}</a>
    </nav>

    <ul class="blog-tags" aria-label={t('blog.tags')}>
      {#each post.tags as tag (tag)}
        <li>{tag}</li>
      {/each}
    </ul>

    <h1>{post.title}</h1>

    <div class="blog-meta">
      <span>
        <a href={post.author.url} rel="noopener" target="_blank">{post.author.name}</a>
      </span>
      <span aria-hidden="true">·</span>
      <time datetime={post.published}>{publishedDate}</time>
      <span aria-hidden="true">·</span>
      <span>{t('blog.readTime', { minutes: post.readingMinutes })}</span>
    </div>

    <div class="blog-translations">
      <span class="blog-translations-label">{t('blog.alsoIn')}</span>
      {#each post.siteLanguages as item, i (item.key)}
        {#if i > 0}<span aria-hidden="true">·</span>{/if}
        {#if item.key === post.editionKey}
          <strong class="blog-lang-current">{item.label}</strong>
        {:else}
          <a href={localize(`/blog/${post.slug}`, item.locale)} lang={item.locale}>{item.label}</a>
        {/if}
      {/each}
      {#if post.externalEditions?.length}
        <span aria-hidden="true">|</span>
        {#each post.externalEditions as ext, i (ext.href)}
          {#if i > 0}<span aria-hidden="true">·</span>{/if}
          <a href={ext.href} rel="noopener" target="_blank" lang={ext.lang}>{ext.label} ↗</a>
        {/each}
      {/if}
    </div>
  </header>

  <figure class="blog-hero">
    <img
      src={post.cover.src}
      alt={post.cover.alt}
      width={post.cover.width}
      height={post.cover.height}
      fetchpriority="high"
      decoding="async"
    />
  </figure>

  {#if post.toc?.length}
    <nav class="blog-toc" aria-label={t('blog.toc')}>
      <div class="blog-toc-title">{t('blog.toc')}</div>
      <ol>
        {#each post.toc as item (item.id)}
          <li><a href={`#${item.id}`}>{item.label}</a></li>
        {/each}
      </ol>
    </nav>
  {/if}

  <div class="blog-prose">
    {#if post.slug === 'introducing-glyph-atlas'}
      {#if post.editionKey === 'zh'}
        <IntroducingGlyphAtlasZh onZoom={openZoom} />
      {:else if post.editionKey === 'ja'}
        <IntroducingGlyphAtlasJa onZoom={openZoom} />
      {:else}
        <IntroducingGlyphAtlas onZoom={openZoom} />
      {/if}
    {/if}
  </div>

  <footer class="blog-footer">
    <a class="blog-back-btn" href={localize('/blog')}>← {t('blog.back')}</a>
  </footer>
</article>

<dialog
  bind:this={dialogEl}
  class="blog-lightbox"
  aria-label={zoomed?.alt ?? t('blog.title')}
  onclick={onDialogClick}
  onclose={() => { zoomed = null }}
>
  {#if zoomed}
    <div class="blog-lightbox-inner">
      <button type="button" class="blog-lightbox-close" onclick={closeZoom} aria-label={t('blog.close')}>
        ×
      </button>
      <img src={zoomed.src} alt={zoomed.alt} width={zoomed.w} height={zoomed.h} />
      {#if zoomed.caption}
        <p class="blog-lightbox-caption">{zoomed.caption}</p>
      {/if}
    </div>
  {/if}
</dialog>

<style>
  .blog-post {
    max-width: 780px;
    margin: 0 auto;
    padding: 32px 20px 80px;
    color: var(--ink);
  }
  .blog-breadcrumb {
    margin-bottom: 16px;
    font-size: 13.5px;
  }
  .blog-breadcrumb a {
    color: var(--muted);
    text-decoration: none;
  }
  .blog-breadcrumb a:hover {
    color: var(--ink);
    text-decoration: underline;
    text-underline-offset: 3px;
  }
  .blog-tags {
    list-style: none;
    padding: 0;
    margin: 0 0 12px;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .blog-tags li {
    font-size: 12px;
    padding: 2px 9px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--muted);
  }
  .blog-header h1 {
    font-size: clamp(26px, 4.2vw, 36px);
    font-weight: 650;
    line-height: 1.24;
    letter-spacing: -0.025em;
    color: var(--ink);
  }
  .blog-meta {
    margin-top: 14px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 13.5px;
    color: var(--muted);
  }
  .blog-meta a {
    color: var(--ink);
    font-weight: 500;
    text-decoration: none;
  }
  .blog-meta a:hover {
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .blog-translations {
    margin-top: 10px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    color: var(--muted);
  }
  .blog-translations-label {
    color: var(--muted);
  }
  .blog-lang-current {
    color: var(--ink);
    font-weight: 600;
  }
  .blog-translations a {
    color: var(--ink-soft);
    text-decoration: underline;
    text-underline-offset: 2px;
  }
  .blog-hero {
    margin: 24px 0 28px;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid var(--line);
    background: var(--surface);
  }
  .blog-hero img {
    display: block;
    width: 100%;
    height: auto;
  }
  .blog-toc {
    margin: 0 0 28px;
    padding: 16px 20px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
    font-size: 13.5px;
  }
  .blog-toc-title {
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
    margin-bottom: 8px;
  }
  .blog-toc ol {
    margin: 0;
    padding-left: 18px;
    display: grid;
    gap: 4px;
  }
  .blog-toc a {
    color: var(--ink-soft);
    text-decoration: none;
  }
  .blog-toc a:hover {
    color: var(--ink);
    text-decoration: underline;
    text-underline-offset: 2px;
  }

  /* Editorial prose styling */
  .blog-prose {
    font-size: 16px;
    line-height: 1.78;
    color: var(--ink);
  }
  .blog-prose :global(h2) {
    font-size: 23px;
    font-weight: 650;
    letter-spacing: -0.015em;
    margin: 44px 0 14px;
    padding-top: 12px;
    border-top: 1px solid var(--line);
    scroll-margin-top: 72px;
  }
  .blog-prose :global(h3) {
    font-size: 18px;
    font-weight: 600;
    margin: 30px 0 10px;
    color: var(--ink);
  }
  .blog-prose :global(p) {
    margin: 0 0 16px;
  }
  .blog-prose :global(ul) {
    margin: 0 0 18px;
    padding-left: 22px;
    display: grid;
    gap: 8px;
  }
  .blog-prose :global(li) {
    line-height: 1.72;
  }
  .blog-prose :global(a) {
    color: var(--ink);
    text-decoration: underline;
    text-decoration-color: var(--line-strong);
    text-underline-offset: 3px;
  }
  .blog-prose :global(a:hover) {
    text-decoration-color: var(--ink);
  }
  .blog-prose :global(code) {
    font-family: var(--ga-font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
    font-size: 0.88em;
    padding: 1px 5px;
    border-radius: 5px;
    background: var(--surface-subtle);
    border: 1px solid var(--line);
  }
  .blog-prose :global(.blog-code) {
    margin: 14px 0 18px;
    padding: 14px 16px;
    border-radius: 10px;
    border: 1px solid var(--line);
    background: var(--surface);
    overflow-x: auto;
    font-size: 13.5px;
    line-height: 1.55;
  }
  .blog-prose :global(.blog-code code) {
    padding: 0;
    border: none;
    background: transparent;
    font-size: inherit;
  }
  .blog-prose :global(.blog-epigraph) {
    margin: 0 0 28px;
    padding: 18px 22px;
    border-left: 3px solid var(--line-strong);
    background: var(--surface);
    border-radius: 0 10px 10px 0;
    color: var(--ink-soft);
  }
  .blog-prose :global(.blog-epigraph p) {
    font-family: var(--char-font);
    font-size: 15.5px;
    line-height: 1.9;
    margin-bottom: 10px;
    color: var(--ink);
  }
  .blog-prose :global(.blog-epigraph p:last-child) {
    margin-bottom: 0;
  }
  .blog-prose :global(.blog-epigraph-en) {
    font-family: inherit;
    font-style: italic;
    font-size: 14.5px;
    line-height: 1.7;
    color: var(--muted);
    margin-bottom: 0;
  }
  .blog-prose :global(.blog-figure) {
    margin: 24px 0 28px;
  }
  .blog-prose :global(.blog-figure-btn) {
    display: block;
    width: 100%;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 10px;
    overflow: hidden;
    background: var(--surface);
    cursor: zoom-in;
    transition: border-color 0.15s ease;
  }
  .blog-prose :global(.blog-figure-btn:hover) {
    border-color: var(--line-hover);
  }
  .blog-prose :global(.blog-figure-btn img) {
    display: block;
    width: 100%;
    height: auto;
  }
  .blog-prose :global(.blog-figure figcaption) {
    margin-top: 8px;
    font-size: 13px;
    line-height: 1.5;
    color: var(--muted);
    text-align: center;
  }

  /* Responsive table following modern-web-guidance */
  .blog-prose :global(.blog-table-wrapper) {
    margin: 20px 0 28px;
    overflow: auto;
    max-inline-size: 100%;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: var(--surface);
    container-type: inline-size;
  }
  .blog-prose :global(.blog-metrics-table) {
    width: 100%;
    border-collapse: separate;
    border-spacing: 0;
    font-size: 14px;
    --label-2: "Count (2026-12-17)";
    --label-3: "Notes";
  }
  .blog-prose :global(.blog-metrics-table caption) {
    text-align: left;
    padding: 10px 14px;
    font-size: 12.5px;
    color: var(--muted);
    border-bottom: 1px solid var(--line);
    background: var(--surface-subtle);
  }
  .blog-prose :global(.blog-metrics-table thead) {
    position: sticky;
    inset-block-start: 0;
    z-index: 1;
    background: var(--surface-subtle);
  }
  .blog-prose :global(.blog-metrics-table th),
  .blog-prose :global(.blog-metrics-table td) {
    padding: 10px 14px;
    text-align: left;
    border-bottom: 1px solid var(--line);
    vertical-align: top;
  }
  .blog-prose :global(.blog-metrics-table tbody tr:last-child th),
  .blog-prose :global(.blog-metrics-table tbody tr:last-child td) {
    border-bottom: none;
  }
  .blog-prose :global(.blog-metrics-table tbody th) {
    position: sticky;
    inset-inline-start: 0;
    background: var(--surface);
    font-weight: 500;
    color: var(--ink);
  }
  .blog-prose :global(.blog-metrics-table .num) {
    text-align: right;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  @container (width < 560px) {
    .blog-prose :global(.blog-metrics-table),
    .blog-prose :global(.blog-metrics-table caption),
    .blog-prose :global(.blog-metrics-table thead),
    .blog-prose :global(.blog-metrics-table tbody),
    .blog-prose :global(.blog-metrics-table tr),
    .blog-prose :global(.blog-metrics-table th),
    .blog-prose :global(.blog-metrics-table td) {
      display: block;
      width: auto;
    }
    .blog-prose :global(.blog-metrics-table thead) {
      display: none;
    }
    .blog-prose :global(.blog-metrics-table tbody tr) {
      border-bottom: 1px solid var(--line);
      padding: 8px 0;
    }
    .blog-prose :global(.blog-metrics-table tbody th),
    .blog-prose :global(.blog-metrics-table tbody td),
    .blog-prose :global(.blog-metrics-table .num) {
      border-bottom: none;
      padding: 4px 14px;
      text-align: left;
      white-space: normal;
    }
    .blog-prose :global(.blog-metrics-table tbody th) {
      position: static;
      font-weight: 600;
    }
    .blog-prose :global(.blog-metrics-table tbody td:nth-child(2)::before) {
      content: var(--label-2) ": ";
      color: var(--muted);
      font-weight: 400;
    }
    .blog-prose :global(.blog-metrics-table tbody td:nth-child(3)::before) {
      content: var(--label-3) ": ";
      color: var(--muted);
    }
  }

  .blog-footer {
    margin-top: 48px;
    padding-top: 20px;
    border-top: 1px solid var(--line);
  }
  .blog-back-btn {
    display: inline-flex;
    align-items: center;
    padding: 8px 14px;
    border: 1px solid var(--line);
    border-radius: 8px;
    background: var(--surface);
    color: var(--ink);
    font-size: 14px;
    font-weight: 500;
    text-decoration: none;
  }
  .blog-back-btn:hover {
    border-color: var(--line-hover);
  }

  /* Native lightbox dialog */
  .blog-lightbox {
    max-width: min(94vw, 1360px);
    max-height: 92vh;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 12px;
    background: var(--surface);
    color: var(--ink);
    margin: auto;
  }
  .blog-lightbox::backdrop {
    background: rgba(0, 0, 0, 0.72);
  }
  .blog-lightbox-inner {
    position: relative;
    padding: 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .blog-lightbox-inner img {
    display: block;
    max-width: 100%;
    max-height: calc(88vh - 64px);
    width: auto;
    height: auto;
    margin: 0 auto;
    border-radius: 6px;
  }
  .blog-lightbox-close {
    position: absolute;
    top: 10px;
    right: 10px;
    width: 32px;
    height: 32px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font-size: 20px;
    line-height: 1;
    cursor: pointer;
    display: grid;
    place-items: center;
  }
  .blog-lightbox-caption {
    margin: 0;
    font-size: 13px;
    color: var(--muted);
    text-align: center;
  }
</style>
