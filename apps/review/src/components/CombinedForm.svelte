<script>
  // A combination of forms no character has, drawn as the forms beside it are: the site's drawing of the
  // description, else the browser's. The description itself is shown only where neither can be made.
  import { loadDrawing } from '../lib/ids.js'
  import { paintDrawing } from '../lib/composer/paint.js'
  let { text } = $props()
  let made = $state.raw({})
  $effect(() => {
    const asked = text
    loadDrawing(asked).then(url => url ?? paintDrawing(asked)).then(url => { if (asked === text) made = { text: asked, url } })
  })
</script>

{#if made.text !== text}<span class="drawing" aria-hidden="true"></span>
{:else if made.url}<span class="drawing made" aria-hidden="true" style:--drawing={`url("${made.url}")`}></span>
{:else}<span class="written" lang="ja">{text}</span>{/if}

<style>
  .drawing{display:block;width:var(--form-size,28px);height:var(--form-size,28px)}
  .made{background:currentColor;-webkit-mask:var(--drawing) center/contain no-repeat;mask:var(--drawing) center/contain no-repeat}
  .written{padding:0 6px;font-size:14px;line-height:1.15;white-space:nowrap}
  @media (forced-colors: active){.made{forced-color-adjust:none;background:CanvasText}}
</style>
