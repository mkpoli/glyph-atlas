<script>
  import { t } from '../lib/i18n.svelte.js'
  import { useSession } from '../lib/session.svelte.js'
  import Switch from './Switch.svelte'
  // Whether a save, or a skip, goes on to the next crop of the list the inspector was opened from.
  // The labels of both buttons follow it, so the reader always sees where the next click leads.
  let { disabled = false, shortcut = false } = $props()
  const session = useSession()
</script>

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

<style>
  .advance-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:9px;padding:1px 4px;border:1px solid var(--line);border-radius:4px;color:var(--muted);line-height:1.2}
  @media(hover:none) and (pointer:coarse){.advance-key{display:none}}
  @media(max-width:700px){.advance-key{display:none}}
</style>
