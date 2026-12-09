<script>
  // The site's licence, links and chats in one compact line, for pages whose footer an endless grid
  // keeps out of reach.
  import { around, localize, t } from '../lib/i18n.svelte.js'
  import { SECONDARY_NAV_ITEMS } from '../lib/navigation.js'
  import ChatLinks from './ChatLinks.svelte'
  import LinkMark from './LinkMark.svelte'
  const licence = $derived(around('links.licence', 'license'))
  const links = SECONDARY_NAV_ITEMS.filter(item => item.path !== '/contact')
</script>

<p class="site-links">{licence[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{licence[1]}
  · <a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank"><LinkMark name="github" />GitHub</a>{#each links as item (item.path)}
  · <a href={localize(item.path)}>{#if item.mark}<LinkMark name={item.mark} />{/if}{t(item.labelKey)}</a>{/each}
  · <ChatLinks /></p>
