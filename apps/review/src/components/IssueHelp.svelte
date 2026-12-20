<script>
  import { onMount } from 'svelte'
  import { issueTitle, issueHint, issueNote } from '../lib/issues.js'
  import { placeBeside } from '../lib/popoverPlace.js'
  import { t } from '../lib/i18n.svelte.js'

  let { issue } = $props()
  const id = $props.id()
  let trigger, popup
  let open = $state(false)
  let pinned = false
  let returningFocus = false
  let timer

  const position = () => placeBeside(popup, trigger)
  function show() {
    clearTimeout(timer)
    if (!popup.matches(':popover-open')) popup.showPopover()
    position()
    open = true
  }
  function hide() {
    clearTimeout(timer)
    pinned = false
    if (popup?.matches(':popover-open')) popup.hidePopover()
    open = false
  }
  function leave() {
    clearTimeout(timer)
    timer = setTimeout(() => { if (!pinned && document.activeElement !== trigger && !popup.contains(document.activeElement)) hide() }, 120)
  }
  function toggle() {
    if (pinned) hide()
    else { pinned = true; show() }
  }
  onMount(() => {
    function escape(event) {
      if (event.key === 'Escape' && popup.matches(':popover-open')) {
        event.preventDefault()
        event.stopPropagation()
        const returnFocus = popup.contains(document.activeElement)
        hide()
        if (returnFocus) {
          returningFocus = true
          trigger.focus()
          returningFocus = false
        }
      }
    }
    function reposition(event) {
      if (event.type === 'scroll' && event.target instanceof Node && popup.contains(event.target)) return
      if (popup.matches(':popover-open')) position()
    }
    document.addEventListener('keydown', escape, true)
    window.addEventListener('resize', reposition)
    window.addEventListener('scroll', reposition, true)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('keydown', escape, true)
      window.removeEventListener('resize', reposition)
      window.removeEventListener('scroll', reposition, true)
    }
  })
</script>

<button bind:this={trigger} type="button" class="issue-help" aria-label={t('issue.example.help', { issue: issueTitle(issue.id) })} aria-haspopup="dialog" aria-controls={`${id}-example`} aria-expanded={open}
  onpointerenter={event => { if (event.pointerType === 'mouse') show() }} onpointerleave={event => { if (event.pointerType === 'mouse') leave() }}
  onfocus={() => { if (!returningFocus) show() }} onblur={leave} onclick={toggle}>?</button>
<div bind:this={popup} id={`${id}-example`} class="issue-popover" popover="auto" role="dialog" tabindex="-1" aria-label={issueTitle(issue.id)}
  onpointerenter={() => clearTimeout(timer)} onpointerleave={leave} onfocusout={leave} ontoggle={event => { open = event.newState === 'open'; if (!open) pinned = false }}>
  <strong>{issueTitle(issue.id)}</strong>
  <span>{issueHint(issue.id)}</span>
  <p class="issue-popover-note">{issueNote(issue.id)}</p>
  {#each issue.examples as example}
    <figure class="issue-popover-example">
      <div class="issue-popover-frame">
        <img src={`/issue-examples/${example.image}`} alt="" decoding="async" />
      </div>
      <figcaption>{t(`issue.example.${issue.id}.${example.case}`)}</figcaption>
    </figure>
  {/each}
  <small>{t('issue.example.notice')} <a href="https://codh.rois.ac.jp/char-shape/book/200021851/manifest.json" lang="ja" target="_blank" rel="noopener">日本古典籍データセット（国文研所蔵）CODH配信</a> · <a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="license noopener">CC BY-SA 4.0</a></small>
</div>
