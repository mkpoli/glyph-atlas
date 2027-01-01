<script>
  import { untrack } from 'svelte'
  import { SvelteSet } from 'svelte/reactivity'
  import { devicePixelRatio } from 'svelte/reactivity/window'
  import { keptTiles, tileCanvas, tileGrid, tileNumbers, tileRange, tileReduction, tileSrc } from '../lib/pageTiles.js'
  // The page picture in tiles, on a plane of source pixels moved by `origin` and `scale` in a `view`.
  // Only the tiles in view are asked for, and the last ones asked for are kept. They are joined on one canvas
  // before the plane enlarges them: images placed side by side let the ground through where they meet.
  // `ready` says every tile in view is drawn, `failed` that one of them could not be read.
  let { tiles, box, origin, scale, view, visible = true, ready = $bindable(false), failed = $bindable(false) } = $props()
  const grid = $derived(tileGrid(tiles, box))
  const found = $derived(grid && scale > 0 ? tileRange(grid, { origin, scale, view }) : null)
  // A pan or zoom that stays on the same tiles leaves the canvas as it is.
  const key = $derived(found ? [found.x0, found.x1, found.y0, found.y1].join() : '')
  const range = $derived.by(() => { const [x0, x1, y0, y1] = key ? key.split(',').map(Number) : []; return key ? { x0, x1, y0, y1 } : null })
  const reduction = $derived(grid ? tileReduction(grid, { scale, density: devicePixelRatio.current ?? 1 }) : 1)
  const needed = $derived(grid ? tileNumbers(grid, range) : [])
  const plan = $derived(grid && range ? tileCanvas(grid, range, reduction) : null)
  let asked = []
  const loaders = $derived(asked = keptTiles(asked, needed))
  const loaded = new SvelteSet(), broken = new SvelteSet(), images = new Map()
  let canvas = $state(null)
  const settle = n => image => {
    const done = () => { if (image.naturalWidth) { images.set(n, image); loaded.add(n) } else broken.add(n) }
    const fail = () => broken.add(n)
    image.addEventListener('load', done)
    image.addEventListener('error', fail)
    // One from the server's page may have settled before this ran.
    if (image.complete) untrack(done)
    return () => {
      image.removeEventListener('load', done); image.removeEventListener('error', fail)
      images.delete(n); loaded.delete(n); broken.delete(n)
    }
  }
  let drawn = null
  $effect(() => {
    if (!canvas || !plan) return
    const target = canvas.getContext('2d')
    if (drawn?.plan !== plan || drawn.canvas !== canvas) {
      canvas.width = plan.width; canvas.height = plan.height
      target.imageSmoothingQuality = 'high'
      drawn = { plan, canvas, tiles: new Set() }
    }
    for (const n of needed) {
      if (!loaded.has(n) || drawn.tiles.has(n)) continue
      const at = plan.place(n)
      target.drawImage(images.get(n), at.x, at.y, at.w, at.h)
      drawn.tiles.add(n)
    }
    ready = needed.length > 0 && needed.every(n => loaded.has(n))
    failed = needed.some(n => broken.has(n))
  })
  $effect(() => () => { ready = false; failed = false })
</script>

{#each loaders as n (n)}<img class="tile" src={tileSrc(tiles, n)} alt="" fetchpriority="high" {@attach settle(n)} />{/each}
{#if plan}<canvas class="page-tiles" bind:this={canvas} style={`left:${plan.left}px;top:${plan.top}px;width:${plan.w}px;height:${plan.h}px;visibility:${visible ? 'visible' : 'hidden'}`}></canvas>{/if}

<style>
  .tile{display:none}
  .page-tiles{position:absolute;display:block;max-width:none;max-height:none;pointer-events:none}
</style>
