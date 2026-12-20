<script>
  import { t } from '../lib/i18n.svelte.js'
  import { useSession } from '../lib/session.svelte.js'
  import Switch from './Switch.svelte'
  // Whether a save, or a skip, goes on to the next crop of the list the inspector was opened from,
  // with an optional filter to skip crops that have already been reviewed.
  let { disabled = false, shortcut = false } = $props()
  const session = useSession()
</script>

<span class="advance-controls">
  <Switch
    class="advance-switch"
    checked={session.state.advance}
    knob="→"
    aria-keyshortcuts={shortcut ? 'a' : undefined}
    {disabled}
    onchange={value => session.setAdvance(value)}
  >
    <span class="advance-label">{t('character.advance.label')}</span>{#if shortcut}<kbd class="advance-key" aria-hidden="true">A</kbd>{/if}
  </Switch>
  {#if session.state.advance}
    <Switch
      class="skip-reviewed-switch"
      size="sm"
      checked={session.state.skipReviewed}
      {disabled}
      onchange={value => session.setSkipReviewed(value)}
    >
      <span class="advance-label">{t('character.advance.skipReviewed')}</span>
    </Switch>
  {/if}
</span>

<style>
  .advance-controls{display:inline-flex;align-items:center;gap:12px;flex-wrap:wrap}
  .advance-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:9px;padding:1px 4px;border:1px solid var(--line);border-radius:4px;color:var(--muted);line-height:1.2}
  @media(hover:none) and (pointer:coarse){.advance-key{display:none}}
  @media(max-width:700px){.advance-key{display:none}}
</style>
