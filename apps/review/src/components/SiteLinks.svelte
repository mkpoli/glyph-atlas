<script>
  // The site's licence, key project links, and community chats in one compact line, for pages
  // whose footer an endless grid keeps out of reach.
  import { around, localize, t } from '../lib/i18n.svelte.js'
  import ChatLinks from './ChatLinks.svelte'
  import LinkMark from './LinkMark.svelte'
  const licence = $derived(around('links.licence', 'license'))
  const PROJECT_LINKS = [
    { path: '/datasets', labelKey: 'datasets.title' },
    { path: '/about', labelKey: 'about.title' },
    { path: '/roadmap', labelKey: 'roadmap.title' },
  ]
</script>

<p class="site-links">{licence[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{licence[1]}{' · '}<a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank"><LinkMark name="github" />GitHub</a>{#each PROJECT_LINKS as item (item.path)}{' · '}<a href={localize(item.path)}>{t(item.labelKey)}</a>{/each}{' · '}<ChatLinks /></p>

<style>
  .site-links{margin:0;font-size:.75rem;line-height:1.6;color:var(--muted)}
  .site-links :global(a){color:inherit;text-decoration:underline;text-underline-offset:2px;white-space:nowrap}
</style>
