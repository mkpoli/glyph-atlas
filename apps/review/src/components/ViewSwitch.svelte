<script>
  import { localize } from '../lib/i18n.svelte.js'
  let { items = [], active = '', label = '' } = $props()
</script>

<nav class="view-switch" aria-label={label}>
  {#each items as item (item.id)}
    <a class:active={active === item.id} aria-current={active === item.id ? 'page' : undefined} href={localize(item.path)}>{item.label}</a>
  {/each}
</nav>

<style>
  .view-switch{display:inline-flex;align-items:center;gap:2px;padding:3px;border:1px solid var(--line);border-radius:8px;background:var(--surface-subtle);width:fit-content}
  .view-switch a{padding:6px 14px;border-radius:6px;font-size:13px;font-weight:500;color:var(--muted);text-decoration:none;white-space:nowrap;transition:background .15s,color .15s}
  .view-switch a:hover{color:var(--ink)}
  .view-switch a.active{background:var(--surface);color:var(--ink);box-shadow:0 1px 2px var(--shadow-menu)}
</style>
