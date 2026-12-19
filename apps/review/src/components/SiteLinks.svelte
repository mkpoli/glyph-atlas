<script>
  // The site's licence, code and community links, for pages whose footer an endless grid keeps out
  // of reach.
  import { around, localize, t } from '../lib/i18n.svelte.js'
  import { CHATS } from '../lib/community.js'
  import LinkMark from './LinkMark.svelte'
  const licence = $derived(around('links.licence', 'license'))
</script>

<ul class="site-links">
  <li>{licence[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{licence[1]}</li>
  <li><a href="https://github.com/mkpoli/glyph-atlas" rel="noopener" target="_blank"><LinkMark name="github" />GitHub</a></li>
  {#each CHATS as chat (chat.name)}
    <li><a href={chat.href} rel="noopener" target="_blank"><LinkMark name={chat.mark} />{chat.name}</a></li>
  {/each}
  <li><a href={localize('/contact')}>{t('contact.title')}</a></li>
</ul>

<style>
  .site-links{list-style:none;display:flex;flex-wrap:wrap;gap:4px 16px;margin:0;padding:0;font-size:12px;line-height:1.7;color:var(--muted)}
  .site-links li{margin:0}
  .site-links a{color:inherit;text-decoration:underline;text-underline-offset:2px;white-space:nowrap}
</style>
