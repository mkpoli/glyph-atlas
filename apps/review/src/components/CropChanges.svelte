<script>
  import { formatDateTime, localize, t } from '../lib/i18n.svelte.js'
  import { number } from '../lib/client.js'
  import { actionLabel, predicateLabel } from '../lib/historyClaims.js'

  let { changes = [] } = $props()
  const initial = name => [...(name || '?')][0].toUpperCase()
  const when = at => { try { return formatDateTime(at) } catch { return String(at) } }

  // Distinct named contributors (up to 3) for the collapsed summary preview.
  const contributors = $derived.by(() => {
    const seen = new Set(), out = []
    for (const item of changes) {
      const key = item.user ?? 'anon'
      if (seen.has(key)) continue
      seen.add(key)
      out.push(item)
      if (out.length >= 3) break
    }
    return out
  })

  function describe(item) {
    if (item.type === 'undo') return t('crop.changes.undo')
    if (item.type === 'action') return actionLabel(item.kind, t) ?? item.kind
    if (item.type === 'claim') return predicateLabel(item.kind, t) ?? item.kind
    const parts = []
    if (item.state) parts.push(item.state)
    if (item.label) parts.push(item.label)
    if (item.style) parts.push(item.style)
    if (item.issue) parts.push(item.issue)
    return parts.join(' · ') || t('crop.changes.review')
  }
</script>

{#if changes.length}
  <details class="crop-changes">
    <summary>
      <span class="crop-changes-title">{t('crop.changes.title', { count: number(changes.length) })}</span>
      <span class="crop-changes-avatars" aria-hidden="true">
        {#each contributors as who (who.id)}
          <span class="avatar mini" class:unnamed={who.anonymous}>
            {#if who.image}<img src={who.image} alt="" loading="lazy" referrerpolicy="no-referrer" />
            {:else}{who.anonymous ? '?' : initial(who.name)}{/if}
          </span>
        {/each}
      </span>
    </summary>
    <ul class="crop-changes-list">
      {#each changes as item (item.id)}
        <li>
          <span class="avatar mini" class:unnamed={item.anonymous} aria-hidden="true">
            {#if item.image}<img src={item.image} alt="" loading="lazy" referrerpolicy="no-referrer" />
            {:else}{item.anonymous ? '?' : initial(item.name)}{/if}
          </span>
          <div class="crop-changes-body">
            <div class="crop-changes-row">
              {#if item.user}
                <a class="crop-changes-who" href={localize('/history') + '?user=' + encodeURIComponent(item.user)}>
                  {item.anonymous ? t('ranking.anonymous') : item.name}
                </a>
              {:else}
                <span class="crop-changes-who">{t('ranking.anonymous')}</span>
              {/if}
              <span class="crop-changes-what">{describe(item)}</span>
            </div>
            <time class="crop-changes-at" datetime={item.at}>{when(item.at)}</time>
          </div>
        </li>
      {/each}
    </ul>
  </details>
{/if}

<style>
  .crop-changes { margin-top: 14px; border-top: 1px solid var(--line); padding-top: 12px; font-size: 12px; }
  .crop-changes summary { display: flex; align-items: center; justify-content: space-between; gap: 10px; cursor: pointer; color: var(--muted); list-style: none; }
  .crop-changes summary::-webkit-details-marker { display: none; }
  .crop-changes-title { font-weight: 500; color: var(--ink); }
  .crop-changes-avatars { display: inline-flex; align-items: center; gap: 4px; }
  .avatar.mini { width: 18px; height: 18px; font-size: 9px; flex-shrink: 0; }
  .avatar.mini.unnamed { background: var(--surface-badge); color: var(--muted); }
  .crop-changes-list { list-style: none; margin: 10px 0 0; padding: 0; display: grid; gap: 8px; }
  .crop-changes-list li { display: flex; align-items: flex-start; gap: 8px; }
  .crop-changes-body { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 2px; }
  .crop-changes-row { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px; }
  .crop-changes-who { font-weight: 500; color: var(--ink); }
  a.crop-changes-who:hover { color: var(--accent); text-decoration: underline; }
  .crop-changes-what { color: var(--muted); }
  .crop-changes-at { font-size: 10px; color: var(--muted); font-variant-numeric: tabular-nums; }
</style>
