<script>
  import Seo from '$components/Seo.svelte'
  import { BLOG_POSTS, resolveBlogPost } from '$lib/blog/posts.js'
  import { t, locale, localize, formatDate } from '$lib/i18n.svelte.js'

  const formattedDate = iso => formatDate(new Date(`${iso}T12:00:00`))
  const posts = $derived(BLOG_POSTS.map(post => resolveBlogPost(post, locale())))
</script>

<Seo title={t('blog.title')} description={t('blog.intro')} />

<section class="blog-index">
  <header class="blog-index-header">
    <h1>{t('blog.title')}</h1>
    <p class="blog-index-intro">{t('blog.intro')}</p>
  </header>

  <ol class="blog-list">
    {#each posts as post, i (post.slug)}
      <li class="blog-card">
        <a class="blog-card-link" href={localize(`/blog/${post.slug}`)}>
          <div class="blog-card-media">
            <img
              src={post.cover.src}
              alt={post.cover.alt}
              width={post.cover.width}
              height={post.cover.height}
              fetchpriority={i === 0 ? 'high' : undefined}
              loading={i === 0 ? undefined : 'lazy'}
              decoding="async"
            />
          </div>
          <div class="blog-card-body">
            <div class="blog-card-meta">
              <time datetime={post.published}>{formattedDate(post.published)}</time>
              <span aria-hidden="true">·</span>
              <span>{t('blog.readTime', { minutes: post.readingMinutes })}</span>
            </div>
            <h2>{post.title}</h2>
            <p class="blog-card-summary">{post.summary}</p>
            <ul class="blog-tags" aria-label={t('blog.tags')}>
              {#each post.tags as tag (tag)}
                <li>{tag}</li>
              {/each}
            </ul>
          </div>
        </a>
      </li>
    {/each}
  </ol>
</section>

<style>
  .blog-index {
    max-width: 780px;
    margin: 0 auto;
    padding: 40px 20px 72px;
  }
  .blog-index-header {
    margin-bottom: 28px;
  }
  .blog-index-header h1 {
    font-size: clamp(26px, 4vw, 34px);
    font-weight: 600;
    letter-spacing: -0.02em;
    color: var(--ink);
  }
  .blog-index-intro {
    margin-top: 8px;
    color: var(--muted);
    font-size: 15px;
    line-height: 1.65;
    max-width: 68ch;
  }
  .blog-list {
    list-style: none;
    padding: 0;
    margin: 0;
    display: grid;
    gap: 24px;
  }
  .blog-card {
    border: 1px solid var(--line);
    border-radius: 14px;
    background: var(--surface);
    overflow: hidden;
    transition: border-color 0.15s ease;
  }
  .blog-card:hover {
    border-color: var(--line-hover);
  }
  .blog-card-link {
    display: grid;
    grid-template-columns: 1fr;
    text-decoration: none;
    color: inherit;
  }
  .blog-card-media {
    background: var(--surface-subtle);
    border-bottom: 1px solid var(--line);
    aspect-ratio: 40 / 21;
    overflow: hidden;
  }
  .blog-card-media img {
    display: block;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .blog-card-body {
    padding: 22px 24px 24px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .blog-card-meta {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 12.5px;
    color: var(--muted);
  }
  .blog-card-body h2 {
    font-size: 22px;
    font-weight: 600;
    line-height: 1.32;
    letter-spacing: -0.015em;
    color: var(--ink);
  }
  .blog-card-summary {
    font-size: 14.5px;
    line-height: 1.68;
    color: var(--ink-soft);
  }
  .blog-tags {
    list-style: none;
    padding: 0;
    margin: 4px 0 0;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .blog-tags li {
    font-size: 11.5px;
    padding: 2px 8px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: var(--surface-subtle);
    color: var(--muted);
  }
  @media (max-width: 600px) {
    .blog-card-body {
      padding: 18px 18px 20px;
    }
    .blog-card-body h2 {
      font-size: 19px;
    }
  }
</style>
