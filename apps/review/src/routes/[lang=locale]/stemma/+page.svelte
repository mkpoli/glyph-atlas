<script>
  import { onMount } from 'svelte'
  import { page } from '$app/state'
  import { replaceState } from '$app/navigation'
  import Seo from '$components/Seo.svelte'
  import StemmaCollation from '$components/StemmaCollation.svelte'
  import { t, localize, delocalize, formatNumber } from '$lib/i18n.svelte.js'
  import { rememberLastBrowse } from '$lib/cropReturn.js'
  import { isSequence } from '$worker/representation.ts'
  import { glyphSlug, isIvsText } from '$worker/urlSlug.ts'

  const FAMILY_COLOR = {
    rhyme: 'var(--accent)',
    radical: 'var(--proposed)',
    'jp-dict': 'var(--good)',
    orthography: 'var(--uncertain)',
    'vn-dict': 'var(--wrong)',
  }

  let data = $state(null)
  let failed = $state(false)
  let activeTab = $state('editions')
  // 篇海 carries its 成化本・正德本 collation as a second view beside its stemma.
  const PIANHAI = 'pianhai'
  let workView = $state('stemma')
  let currentWork = $state('guangyun')
  let workMetric = $state('structural')
  let workTreeAlgo = $state('nj')
  let pairA = $state(0)
  let pairB = $state(1)
  let cbLevel = $state('work')
  let cbAlgo = $state('upgma_idf')
  // Live crop metadata hydrated from `/atlas/characters/<id>` so redrawn/recut crops reflect fixes immediately.
  let liveCrops = $state({})
  const liveRequested = new Set()

  const edMap = $derived(data ? Object.fromEntries(data.stage1.editions.map(e => [e.id, e])) : {})
  const workMap = $derived(data ? Object.fromEntries(data.stage1.works.map(w => [w.id, w])) : {})
  const multiWorks = $derived(
    data
      ? Object.values(data.stage1.per_work).sort(
          (a, b) => b.editions.length - a.editions.length || a.title.localeCompare(b.title),
        )
      : [],
  )
  const totalCrops = $derived(data ? data.stage1.editions.reduce((s, e) => s + e.crops, 0) : 0)
  const alignedTotal = $derived(
    data ? Object.values(data.stage2).reduce((s, w) => s + w.n_aligned_chars * w.editions.length, 0) : 0,
  )

  const workButtons = $derived(
    multiWorks.some(w => w.work_id === PIANHAI)
      ? multiWorks
      : [...multiWorks, { work_id: PIANHAI, title: '改併五音類聚四聲篇海', editions: [] }],
  )
  const wLex = $derived(data?.stage1.per_work[currentWork] ?? null)
  const wVis = $derived(data?.stage2[currentWork] ?? null)
  const wStr = $derived(data?.stage3[currentWork] ?? null)
  const rVal = $derived(wStr?.concordance?.mantel_combined_vs_visual ?? null)
  const edIds = $derived(wLex?.editions ?? [])
  const hasStemma = $derived(Boolean(wLex && wStr))
  const hasCollation = $derived(edIds.length >= 2 || currentWork === PIANHAI)
  const collationShown = $derived(hasCollation && (workView === 'collation' || !hasStemma))

  // A work whose glyphs could not be compared keeps its text measures; the glyph measures read as structural.
  const VISUAL_METRICS = new Set(['combined', 'dino', 'struct'])
  const shownMetric = $derived(!wVis && VISUAL_METRICS.has(workMetric) ? 'structural' : workMetric)

  const activeMatrix = $derived.by(() => {
    if (!wLex || !wStr) return []
    const workMetric = shownMetric
    if (workMetric === 'structural') return wStr.structural_combined
    if (workMetric === 'variant') return wStr.variant_sub_dist ?? wStr.structural_combined
    if (workMetric === 'order') return wStr.local_swap_rate
    if (workMetric === 'parsimony') return wStr.parsimony_dist
    if (workMetric === 'combined') return wVis.combined_dist
    if (workMetric === 'dino') return wVis.dino_dist
    if (workMetric === 'struct') return wVis.struct_dist
    if (workMetric === 'idf_cosine') return wLex.idf_cosine
    return wLex.overlap
  })

  const activeTree = $derived.by(() => {
    if (!wLex || !wStr) return null
    const workMetric = shownMetric
    const nj = workTreeAlgo === 'nj'
    if (workMetric === 'structural') return nj ? wStr.nj_structural : wStr.upgma_structural
    if (workMetric === 'variant') return nj ? (wStr.nj_variant ?? wStr.nj_structural) : (wStr.upgma_variant ?? wStr.upgma_structural)
    if (workMetric === 'order') return nj ? wStr.nj_order : wStr.upgma_order
    if (workMetric === 'parsimony') return nj ? wStr.nj_parsimony : wStr.upgma_parsimony
    if (workMetric === 'combined') return nj ? wVis.nj_combined : wVis.upgma_combined
    if (workMetric === 'dino') return nj ? wVis.nj_dino : wVis.upgma_dino
    if (workMetric === 'struct') return nj ? wVis.nj_struct : wVis.upgma_struct
    if (workMetric === 'idf_cosine') return nj ? wLex.nj_idf : wLex.upgma_idf
    return wLex.upgma_overlap
  })

  const maxMatrixVal = $derived.by(() => {
    let m = 0
    for (let i = 0; i < activeMatrix.length; i++)
      for (let j = 0; j < activeMatrix.length; j++)
        if (i !== j && activeMatrix[i][j] > m) m = activeMatrix[i][j]
    return m || 1
  })

  const pairOrdered = $derived.by(() => {
    const n = edIds.length
    if (n < 2) return [0, 0]
    let a = Math.min(Math.max(0, pairA), n - 1)
    let b = Math.min(Math.max(0, pairB), n - 1)
    if (a === b) b = (a + 1) % n
    return a < b ? [a, b] : [b, a]
  })

  const pairDiff = $derived.by(() => {
    if (!wVis || edIds.length < 2) return null
    const [a, b] = pairOrdered
    return wVis.pair_diffs[`${edIds[a]}|${edIds[b]}`] ?? null
  })

  $effect(() => {
    if (activeTab !== 'editions') return
    const ids = []
    if (pairDiff) {
      for (const grp of [pairDiff.divergent, pairDiff.similar]) {
        for (const item of grp ?? []) {
          if (item.crop_a && !liveRequested.has(item.crop_a)) ids.push(item.crop_a)
          if (item.crop_b && !liveRequested.has(item.crop_b)) ids.push(item.crop_b)
        }
      }
    }
    if (wStr) {
      for (const cv of (wStr.critical_variants ?? []).slice(0, 10)) {
        for (const f of cv.forms ?? []) {
          for (const id of f.editions ?? []) {
            const pid = f.crops?.[id]
            if (pid && !liveRequested.has(pid)) ids.push(pid)
          }
        }
      }
      for (const inv of (wStr.critical_inversions ?? []).slice(0, 10)) {
        for (const id of [...(inv.a_before_b ?? []), ...(inv.b_before_a ?? [])]) {
          const pid = inv.crops_a?.[id]
          if (pid && !liveRequested.has(pid)) ids.push(pid)
        }
      }
    }
    const uniqueIds = [...new Set(ids)]
    if (!uniqueIds.length) return
    for (const id of uniqueIds) liveRequested.add(id)
    let cursor = 0
    const workers = Array.from({ length: Math.min(6, uniqueIds.length) }, async () => {
      while (cursor < uniqueIds.length) {
        const id = uniqueIds[cursor++]
        try {
          const res = await fetch(`/atlas/characters/${encodeURIComponent(id)}`, {
            headers: { accept: 'application/json' },
          })
          if (!res.ok) continue
          liveCrops[id] = await res.json()
        } catch {}
      }
    })
    void Promise.all(workers)
  })

  // `expected` is the headword the build compared; a crop relabelled since then shows its label now.
  function liveCropView(pid, fallbackImg, expected = '') {
    const live = pid ? liveCrops[pid] : null
    const checked = live?.state === 'checked'
    const relabel = expected && live?.char && live.char !== expected ? live.char : ''
    if (live?.revision > 0 && live.context_image && live.context_box && live.box) {
      const c = live.context_box
      const b = live.box
      if (
        c.w > 0 && c.h > 0 && b.w > 0 && b.h > 0 &&
        b.x >= c.x && b.y >= c.y &&
        b.x + b.w <= c.x + c.w && b.y + b.h <= c.y + c.h
      ) {
        const rx = (b.x - c.x) / c.w
        const ry = (b.y - c.y) / c.h
        const rw = b.w / c.w
        const rh = b.h / c.h
        const aspect = b.w / b.h
        const wrapW = aspect >= 1 ? 100 : aspect * 100
        const wrapH = aspect >= 1 ? 100 / aspect : 100
        return {
          mode: 'window',
          src: live.context_image,
          checked,
          relabel,
          wrapStyle: `width:${wrapW.toFixed(2)}%;height:${wrapH.toFixed(2)}%`,
          imgStyle: `width:${(100 / rw).toFixed(2)}%;height:${(100 / rh).toFixed(2)}%;left:${((-rx / rw) * 100).toFixed(2)}%;top:${((-ry / rh) * 100).toFixed(2)}%`,
        }
      }
    }
    return { mode: 'image', src: live?.image || fallbackImg, checked, relabel }
  }

  function syncUrl() {
    try {
      const url = new URL(window.location.href)
      url.searchParams.set('tab', activeTab)
      if (activeTab === 'editions' && collationShown) {
        url.searchParams.set('work', currentWork)
        url.searchParams.set('view', 'collation')
        for (const key of ['metric', 'pair']) url.searchParams.delete(key)
        replaceState(url, {})
        rememberLastBrowse(url.pathname + url.search, p => delocalize(p).path)
        return
      }
      for (const key of ['view', 'filter', 'head', 'left', 'right']) url.searchParams.delete(key)
      url.searchParams.set('work', currentWork)
      url.searchParams.set('metric', workMetric)
      if (activeTab === 'editions' && edIds.length >= 2) {
        const [a, b] = pairOrdered
        url.searchParams.set('pair', `${edIds[a]},${edIds[b]}`)
      } else {
        url.searchParams.delete('pair')
      }
      replaceState(url, {})
      rememberLastBrowse(url.pathname + url.search, p => delocalize(p).path)
    } catch {}
  }

  function selectWork(wid) {
    currentWork = wid
    pairA = 0
    pairB = 1
    syncUrl()
  }

  function pickPair(i, j) {
    pairA = Math.min(i, j)
    pairB = Math.max(i, j)
    syncUrl()
  }

  function charHref(ch) {
    if (!ch) return localize('/')
    const chars = [...ch]
    if (chars.length === 1 || isIvsText(ch) || isSequence(ch)) {
      return localize('/form/' + glyphSlug(ch))
    }
    return localize('/sequence/' + encodeURIComponent(ch))
  }

  function cropHref(pid) {
    return pid ? localize('/crop/' + encodeURIComponent(pid)) : localize('/')
  }

  function shortTag(id) {
    const idx = edIds.indexOf(id) + 1
    const lbl = edMap[id]?.label ?? id
    return `#${idx} ${lbl.length > 10 ? lbl.slice(0, 10).replace(/[（(]+$/, '') + '…' : lbl}`
  }

  function heatBg(val, maxVal) {
    const t = Math.min(1, Math.max(0, val / (maxVal || 1)))
    return `rgba(99, 86, 229, ${((1 - t) * 0.28).toFixed(3)})`
  }

  function layoutPhylogram(tree, labelFn, colorFn, width = 640) {
    if (!tree) return { width, height: 120, lines: [], circles: [], labels: [], badges: [], scaleBar: null }
    const clone = JSON.parse(JSON.stringify(tree))
    const leaves = []
    function assignY(node) {
      if (!node.children || !node.children.length) {
        node._y = leaves.length
        leaves.push(node)
        return node._y
      }
      const ys = node.children.map(assignY)
      node._y = (Math.min(...ys) + Math.max(...ys)) / 2
      return node._y
    }
    assignY(clone)

    let maxDepth = 0
    function assignX(node, depth) {
      const len = Math.max(0.002, node.length || 0)
      node._x = depth + (node === clone ? 0 : len)
      if (node._x > maxDepth) maxDepth = node._x
      if (node.children) node.children.forEach(c => assignX(c, node._x))
    }
    assignX(clone, 0)
    if (maxDepth < 1e-6) maxDepth = 1

    const rowH = leaves.length > 25 ? 20 : 32
    const padL = 20, padR = 300, padT = 18, padB = 26
    const plotW = Math.max(200, width - padL - padR)
    const height = padT + padB + Math.max(1, leaves.length - 1) * rowH + 18
    const sx = x => padL + (x / maxDepth) * plotW
    const sy = y => padT + y * rowH

    const lines = [], circles = [], labels = [], badges = []
    function walk(node) {
      const x1 = sx(node._x), y1 = sy(node._y)
      if (node.children && node.children.length) {
        const ys = node.children.map(c => sy(c._y))
        lines.push({ x1, y1: Math.min(...ys), x2: x1, y2: Math.max(...ys) })
        for (const c of node.children) {
          const cx = sx(c._x), cy = sy(c._y)
          lines.push({ x1, y1: cy, x2: cx, y2: cy })
          walk(c)
        }
        if (node.bootstrap !== undefined) {
          const color = node.bootstrap >= 80 ? 'var(--good)' : node.bootstrap >= 50 ? 'var(--uncertain)' : 'var(--muted)'
          badges.push({ x: x1 - 4, y: y1 - 5, text: `${Math.round(node.bootstrap)}%`, color })
        }
      } else {
        circles.push({ cx: x1, cy: y1, fill: colorFn(node.name) })
        labels.push({ x: x1 + 9, y: y1 + 4, text: labelFn(node.name), size: leaves.length > 25 ? 11.5 : 13 })
      }
    }
    walk(clone)

    const barVal = +(maxDepth / 4).toPrecision(2)
    const barW = (barVal / maxDepth) * plotW
    const scaleY = height - 8
    return {
      width, height, lines, circles, labels, badges,
      scaleBar: { x1: padL, x2: padL + barW, y: scaleY, label: `d = ${barVal}` },
    }
  }

  const workTreeLayout = $derived(
    layoutPhylogram(
      activeTree,
      id => {
        const e = edMap[id]
        if (!e) return id
        return e.witness_label && e.witness_kind !== 'composed' ? `${e.label} (${e.witness_label})` : e.label
      },
      id => FAMILY_COLOR[edMap[id]?.family] ?? 'var(--accent)',
      680,
    ),
  )

  const cbAnalysis = $derived(
    data ? (cbLevel === 'work' ? data.stage1.work_analysis : data.stage1.edition_analysis) : null,
  )
  const cbIds = $derived(
    data ? (cbLevel === 'work' ? data.stage1.work_ids : data.stage1.edition_ids) : [],
  )
  const cbTreeLayout = $derived(
    layoutPhylogram(
      cbAnalysis?.[cbAlgo] ?? null,
      id => (cbLevel === 'work' ? workMap[id]?.title ?? id : edMap[id]?.full_label ?? id),
      id => FAMILY_COLOR[(cbLevel === 'work' ? workMap[id] : edMap[id])?.family] ?? 'var(--accent)',
      660,
    ),
  )

  const cbMdsLayout = $derived.by(() => {
    if (!cbAnalysis || !cbIds.length) return { width: 580, height: 460, edges: [], nodes: [] }
    const isWork = cbLevel === 'work'
    const W = 580, H = isWork ? 460 : 560, pad = 46
    const coords = cbAnalysis.mds_2d
    const xs = coords.map(c => c[0]), ys = coords.map(c => c[1])
    const minX = Math.min(...xs), maxX = Math.max(...xs)
    const minY = Math.min(...ys), maxY = Math.max(...ys)
    const px = x => pad + ((x - minX) / (maxX - minX || 1)) * (W - 2 * pad)
    const py = y => pad + ((y - minY) / (maxY - minY || 1)) * (H - 2 * pad)
    const idxMap = Object.fromEntries(cbIds.map((id, i) => [id, i]))
    const edges = cbAnalysis.mst.map(e => {
      const u = idxMap[e.source], v = idxMap[e.target]
      return { x1: px(coords[u][0]), y1: py(coords[u][1]), x2: px(coords[v][0]), y2: py(coords[v][1]) }
    })
    const nodes = cbIds.map((id, i) => ({
      id,
      cx: px(coords[i][0]),
      cy: py(coords[i][1]),
      r: isWork ? 5.5 : 4,
      fill: FAMILY_COLOR[(isWork ? workMap[id] : edMap[id])?.family] ?? 'var(--accent)',
      title: isWork ? workMap[id]?.title ?? id : edMap[id]?.full_label ?? id,
      label: isWork ? workMap[id]?.title ?? id : `${edMap[id]?.work_title}·${(edMap[id]?.label ?? '').slice(0, 6)}`,
      size: isWork ? 12 : 9.5,
    }))
    return { width: W, height: H, edges, nodes }
  })

  onMount(async () => {
    const qTab = page.url.searchParams.get('tab')
    const qWork = page.url.searchParams.get('work')
    const qMetric = page.url.searchParams.get('metric')
    const qPair = page.url.searchParams.get('pair')
    if (qTab === 'editions' || qTab === 'crossbook') activeTab = qTab
    if (page.url.searchParams.get('view') === 'collation') workView = 'collation'
    if (qMetric) workMetric = qMetric

    try {
      const res = await fetch('/atlas/stemma/editions.json', { headers: { accept: 'application/json' } })
      if (!res.ok) throw new Error(String(res.status))
      const loaded = await res.json()
      data = loaded
      const qLeft = page.url.searchParams.get('left')
      const workFromLeft = qLeft ? Object.entries(loaded.stage1.per_work).find(([, w]) => (w.editions ?? []).includes(qLeft))?.[0] : null
      if (qWork && (loaded.stage1.per_work[qWork] || qWork === PIANHAI)) currentWork = qWork
      else if (workFromLeft) currentWork = workFromLeft
      else if (loaded.stage1.per_work.guangyun) currentWork = 'guangyun'
      else currentWork = Object.keys(loaded.stage1.per_work)[0] ?? ''
      if (qPair && loaded.stage1.per_work[currentWork]) {
        const eds = loaded.stage1.per_work[currentWork].editions ?? []
        const [aId, bId] = qPair.split(',')
        const ia = eds.indexOf(aId)
        const ib = eds.indexOf(bId)
        if (ia >= 0 && ib >= 0 && ia !== ib) {
          pairA = Math.min(ia, ib)
          pairB = Math.max(ia, ib)
        }
      }
    } catch {
      failed = true
    }
  })
</script>

<Seo
  title={t('stemma.title')}
  description={t('stemma.description')}
  path="/stemma"
/>

{#snippet cropPill(pid, label, cls, title, expected = '')}
  {@const v = liveCropView(pid, '', expected)}
  <a class={`pill-tag pill-crop ${cls}`} href={cropHref(pid)} {title}>
    {#if v.src}
      <span class="mini-crop">
        {#if v.mode === 'window'}
          <span class="crop-win" style={v.wrapStyle}><img class="glyph-image crop-win-img" src={v.src} alt="" style={v.imgStyle} loading="lazy" /></span>
        {:else}
          <img class="glyph-image" src={v.src} alt="" loading="lazy" />
        {/if}
      </span>
      <span class="mini-zoom" aria-hidden="true">
        {#if v.mode === 'window'}
          <span class="crop-win" style={v.wrapStyle}><img class="glyph-image crop-win-img" src={v.src} alt="" style={v.imgStyle} loading="lazy" /></span>
        {:else}
          <img class="glyph-image" src={v.src} alt="" loading="lazy" />
        {/if}
      </span>
    {/if}
    <span>{label}{#if v.checked} <span class="chk" title="Checked / fixed">✓</span>{/if}{#if v.relabel} <span class="relabel" title={`現標「${v.relabel}」`}>{v.relabel}</span>{/if}</span>
  </a>
{/snippet}

<div class="stemma-page">
  <header class="stemma-head">
    <div>
      <p class="overline">DIGITAL STEMMATOLOGY · EDITION COLLATION</p>
      <h1>{t('stemma.title')}</h1>
    </div>
    <div class="stemma-tabs" role="tablist">
      <button
        role="tab"
        aria-selected={activeTab === 'editions'}
        class:active={activeTab === 'editions'}
        onclick={() => { activeTab = 'editions'; syncUrl() }}
      >版本系譜與對校 ({multiWorks.length || 10})</button>
      <button
        role="tab"
        aria-selected={activeTab === 'crossbook'}
        class:active={activeTab === 'crossbook'}
        onclick={() => { activeTab = 'crossbook'; syncUrl() }}
      >跨書系譜 ({data ? `${data.stage1.works.length} / ${data.stage1.editions.length}` : '22 / 53'})</button>
    </div>
  </header>

  {#if failed}
    <div class="error-message">Failed to load edition stemmatology data.</div>
  {:else if !data}
    <div class="stemma-loading">Loading stemmatology data…</div>
  {:else}
    <div class="collection-meta">
      <span class="live-dot"></span>
      <span><strong>{formatNumber(data.stage1.works.length)}</strong> classical works</span>
      <span class="meta-divider">·</span>
      <span><strong>{formatNumber(data.stage1.editions.length)}</strong> editions</span>
      <span class="meta-divider">·</span>
      <span><strong>{formatNumber(multiWorks.length)}</strong> multi-edition stemmata</span>
      <span class="meta-divider">·</span>
      <a href={localize('/books')}>{t('nav.books')} →</a>
      <span class="meta-divider">·</span>
      <a href={localize('/datasets')}>{t('datasets.title')} →</a>
      <span class="meta-divider">·</span>
      <span><strong>{formatNumber(totalCrops)}</strong> dictionary crops</span>
      <span class="meta-divider">·</span>
      <span><strong>{formatNumber(alignedTotal)}</strong> aligned collation crops</span>
      {#if data.generated_at}
        <span class="meta-divider">·</span>
        <span>updated <time datetime={data.generated_at}>{data.generated_at.slice(0, 16).replace('T', ' ')} UTC</time></span>
      {/if}
    </div>

    {#if activeTab === 'editions'}
      <div class="stemma-work-bar" role="group" aria-label="Dictionary works">
        {#each workButtons as w (w.work_id)}
          <button class:active={w.work_id === currentWork} onclick={() => selectWork(w.work_id)}>
            {w.title}{#if w.editions.length}<span class="cnt">{w.editions.length}</span>{/if}
          </button>
        {/each}
      </div>
      {#if hasCollation}
        <div class="stemma-subtabs" role="tablist">
          {#if hasStemma}
            <button role="tab" aria-selected={!collationShown} class:active={!collationShown} onclick={() => { workView = 'stemma'; syncUrl() }}>版本系譜</button>
          {/if}
          <button role="tab" aria-selected={collationShown} class:active={collationShown} onclick={() => { workView = 'collation'; syncUrl() }}>{t('stemma.collation.tab')}</button>
        </div>
      {/if}

      {#if collationShown}
        {#key currentWork}
          <StemmaCollation work={currentWork} editions={edIds.map(id => ({ id, label: edMap[id]?.label ?? id }))} />
        {/key}
      {:else if hasStemma}

      <section class="panel">
        <div class="panel-head">
          <h2>
            {wLex.title}
            <span class="badge">
              {edIds.length} editions · {formatNumber(wStr.informative_site_count)} parsimony sites · {wStr.critical_inversions.length} order inversions{#if wVis} · {wVis.n_aligned_chars} visual headwords{/if}
            </span>
          </h2>
          <div class="controls">
            <label>Metric
              <select bind:value={workMetric} onchange={syncUrl}>
                <option value="structural">Structural Combined (Order + Parsimony · Scan-Invariant)</option>
                <option value="variant">Orthographic Variant Substitutions (異體字替換 · Coverage-Immune)</option>
                <option value="order">Headword Order Inversions (字頭顛倒 · Scan-Invariant)</option>
                <option value="parsimony">Parsimony-Informative Splits (支序共有字頭 · Scan-Invariant)</option>
                <option value="combined" disabled={!wVis}>Visual Woodblock (0.7 DINOv3 + 0.3 Ink · Physical)</option>
                <option value="dino" disabled={!wVis}>Visual Style (DINOv3 ConvNeXt · Physical)</option>
                <option value="struct" disabled={!wVis}>Structural Ink (覆刻・同版幾何 · Physical)</option>
                <option value="idf_cosine">Lexical IDF (字頭生僻字)</option>
                <option value="overlap">Lexical Overlap (包含度)</option>
              </select>
            </label>
            <label>Tree
              <select bind:value={workTreeAlgo}>
                <option value="nj">Neighbor-Joining</option>
                <option value="upgma">UPGMA</option>
              </select>
            </label>
          </div>
        </div>

        <div class="concordance-bar">
          {#if workTreeAlgo === 'nj' && wLex.outgroup}
            <span class="pill-tag pos">
              定根: <strong>{edMap[wLex.outgroup]?.label}</strong> ({wLex.outgroup_label})
            </span>
          {/if}
          <span>
            <strong>文本系譜 vs. 版刻系譜 (Mantel):</strong>
            <span
              class="mono-val"
              style:color={rVal === null ? 'var(--muted)' : rVal >= 0.4 ? 'var(--good)' : rVal <= 0 ? 'var(--wrong)' : 'var(--uncertain)'}
            >{rVal === null ? 'n/a (2 editions)' : `r = ${rVal.toFixed(3)}`}</span>
          </span>
          {#if wStr.concordance.anomalies?.length}
            {#each wStr.concordance.anomalies.slice(0, 2) as anom}
              <span class="pill-tag">
                {edMap[anom.a]?.label} ↔ {edMap[anom.b]?.label}:
                <strong>{anom.kind === 'text_close_visual_far' ? '文本近・版刻遠 (重刻/寫本)' : '版刻近・文本遠 (風格/掃描相近)'}</strong>
              </span>
            {/each}
          {:else}
            <span class="muted">No major visual/textual rank inversions detected</span>
          {/if}
        </div>

        <div class="grid-2">
          <div class="svg-wrap">
            <svg width={workTreeLayout.width} height={workTreeLayout.height} viewBox={`0 0 ${workTreeLayout.width} ${workTreeLayout.height}`}>
              {#each workTreeLayout.lines as l}
                <line x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke="var(--line-strong)" stroke-width="1.5" />
              {/each}
              {#each workTreeLayout.badges as b}
                <text x={b.x} y={b.y} text-anchor="end" font-size="10" class="svg-mono" fill={b.color}>{b.text}</text>
              {/each}
              {#each workTreeLayout.circles as c}
                <circle cx={c.cx} cy={c.cy} r="4" fill={c.fill} />
              {/each}
              {#each workTreeLayout.labels as lbl}
                <text x={lbl.x} y={lbl.y} font-size={lbl.size}>{lbl.text}</text>
              {/each}
              {#if workTreeLayout.scaleBar}
                <line x1={workTreeLayout.scaleBar.x1} y1={workTreeLayout.scaleBar.y} x2={workTreeLayout.scaleBar.x2} y2={workTreeLayout.scaleBar.y} stroke="var(--line-strong)" stroke-width="1.5" />
                <text x={workTreeLayout.scaleBar.x2 + 6} y={workTreeLayout.scaleBar.y + 3} font-size="10" class="svg-mono" fill="var(--muted)">{workTreeLayout.scaleBar.label}</text>
              {/if}
            </svg>
          </div>

          <div class="matrix-wrap">
            <table class="matrix">
              <thead>
                <tr>
                  <th></th>
                  {#each edIds as id, i}
                    <th title={edMap[id]?.label}>#{i + 1}</th>
                  {/each}
                </tr>
              </thead>
              <tbody>
                {#each edIds as id, i}
                  <tr>
                    <th class="row-hdr" title={edMap[id]?.label}>#{i + 1} {edMap[id]?.label}</th>
                    {#each edIds as id2, j}
                      {#if i === j}
                        <td class="diag">—</td>
                      {:else}
                        {@const a = Math.min(i, j)}
                        {@const b = Math.max(i, j)}
                        <td
                          class="cell"
                          class:selected={pairOrdered[0] === a && pairOrdered[1] === b}
                          style:background={heatBg(activeMatrix[i][j], maxMatrixVal)}
                          onclick={() => pickPair(a, b)}
                          title={`${edMap[id]?.label} vs ${edMap[id2]?.label}: ${activeMatrix[i][j].toFixed(4)}`}
                        >{activeMatrix[i][j].toFixed(3)}</td>
                      {/if}
                    {/each}
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>關鍵版本差異 <span class="overline">Scan-Invariant Critical Differences</span></h2>
        </div>
        <div class="crit-grid">
          <div class="crit-box">
            <h3>字頭次序顛倒 (Order Inversions · Leitfehler)</h3>
            {#if wStr.critical_inversions.length}
              <table class="ed-table">
                <thead><tr><th>Swap</th><th>A → B</th><th>B → A</th></tr></thead>
                <tbody>
                  {#each wStr.critical_inversions.slice(0, 10) as inv}
                    <tr>
                      <td class="swap-cell">
                        <a href={charHref(inv.a)}>{inv.a}</a> ↔ <a href={charHref(inv.b)}>{inv.b}</a>
                      </td>
                      <td>
                        {#each inv.a_before_b as id}
                          {#if inv.crops_a?.[id]}
                            {@render cropPill(inv.crops_a[id], shortTag(id), 'pos', `檢視 ${edMap[id]?.label}「${inv.a}」切圖與書影`, inv.a)}
                          {:else}
                            <span class="pill-tag pos">{shortTag(id)}</span>
                          {/if}
                        {/each}
                      </td>
                      <td>
                        {#each inv.b_before_a as id}
                          {#if inv.crops_a?.[id]}
                            {@render cropPill(inv.crops_a[id], shortTag(id), 'neg', `檢視 ${edMap[id]?.label}「${inv.a}」切圖與書影`, inv.a)}
                          {:else}
                            <span class="pill-tag neg">{shortTag(id)}</span>
                          {/if}
                        {/each}
                      </td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            {:else}
              <p class="muted">No multi-edition local headword order inversions found in shared unique-occurrence headwords.</p>
            {/if}
          </div>

          <div class="crit-box">
            <h3>支序分裂譜 (Parsimony-Informative Splits)</h3>
            {#if wStr.top_splits.length}
              <table class="ed-table">
                <thead><tr><th class="num">Chars</th><th>Present Clade</th><th>Sample Headwords</th></tr></thead>
                <tbody>
                  {#each wStr.top_splits.slice(0, 8) as sp}
                    <tr>
                      <td class="num"><strong>{formatNumber(sp.count)}</strong></td>
                      <td>{#each sp.present as id}<span class="pill-tag pos">{shortTag(id)}</span>{/each}</td>
                      <td class="char-strip">{sp.sample.slice(0, 10).join('')}</td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            {:else}
              <p class="muted">Parsimony splits require ≥3 editions.</p>
            {/if}
          </div>
        </div>

        {#if wStr.critical_variants?.length}
          <div class="crit-box" style="margin-top:14px;">
            <h3>異體字替換 (Orthographic Variant Substitutions · {formatNumber(wStr.variant_sub_count ?? 0)} families)</h3>
            <table class="ed-table">
              <thead><tr><th>Family</th><th>Variants by Edition (click pill → crop &amp; scan)</th></tr></thead>
              <tbody>
                {#each wStr.critical_variants.slice(0, 10) as cv}
                  <tr>
                    <td class="swap-cell"><a href={charHref(cv.head)}>{cv.head}</a></td>
                    <td>
                      <div class="var-forms">
                        {#each cv.forms as f, fi}
                          <span class="var-group">
                            <a class="var-ch" href={charHref(f.form)}>{f.form}</a>
                            {#each f.editions as id}
                              {#if f.crops?.[id]}
                                {@render cropPill(f.crops[id], shortTag(id), fi === 0 ? 'pos' : 'neg', `檢視 ${edMap[id]?.label}「${f.form}」切圖與書影`, f.form)}
                              {:else}
                                <span class="pill-tag" class:pos={fi === 0} class:neg={fi > 0}>{shortTag(id)}</span>
                              {/if}
                            {/each}
                          </span>
                        {/each}
                      </div>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}

        <div class="crit-box" style="margin-top:14px;">
          <h3>歸卷差異 (Cross-Volume Headword Shifts)</h3>
          {#if wStr.vol_shifts_sample.length}
            <p class="muted" style="margin-bottom:8px;">
              Total cross-volume shifts detected: <strong>{formatNumber(wStr.vol_shifts_count)}</strong> (showing top {wStr.vol_shifts_sample.length})
            </p>
            <div class="volshift-list">
              {#each wStr.vol_shifts_sample.slice(0, 12) as vs}
                <a class="pill-tag" href={charHref(vs.char)}>
                  <strong class="vs-ch">{vs.char}</strong>
                  <span class="vs-meta">{Object.entries(vs.volumes).map(([id, v]) => `#${edIds.indexOf(id) + 1}:v${v}`).join(' · ')}</span>
                </a>
              {/each}
            </div>
          {:else}
            <p class="muted">All shared unique headwords fall in matching volume numbers across editions.</p>
          {/if}
        </div>
      </section>

      {#if pairDiff}
        {@const [a, b] = pairOrdered}
        <section class="panel">
          <div class="panel-head">
            <h2>校版本・字形對校 <span class="overline">Glyph-Level Collation</span></h2>
            <div class="controls">
              <select bind:value={pairA} onchange={syncUrl}>
                {#each edIds as id, i}<option value={i}>#{i + 1} {edMap[id]?.label}</option>{/each}
              </select>
              <span>vs</span>
              <select bind:value={pairB} onchange={syncUrl}>
                {#each edIds as id, i}<option value={i}>#{i + 1} {edMap[id]?.label}</option>{/each}
              </select>
            </div>
          </div>

          <div class="pair-header">
            <div><strong>#{a + 1} {edMap[edIds[a]]?.label}</strong> vs <strong>#{b + 1} {edMap[edIds[b]]?.label}</strong></div>
            <div class="pair-stats">
              <span>Shared <strong>{formatNumber(wLex.shared[a][b])}</strong></span>
              {#if wVis}<span>Visual <strong>{wVis.combined_dist[a][b].toFixed(3)}</strong> (DINO {wVis.dino_dist[a][b].toFixed(3)} · Ink {wVis.struct_dist[a][b].toFixed(3)})</span>{/if}
              <span>Lexical IDF <strong>{wLex.idf_cosine[a][b].toFixed(3)}</strong></span>
            </div>
          </div>

          <p class="overline" style="margin:10px 0 8px;">差異最大字頭 · Most Visually Divergent (click glyph to open crop &amp; page scan)</p>
          <div class="diff-grid">
            {#each pairDiff.divergent as item}
              {@const viewA = liveCropView(item.crop_a, item.img_a, item.char)}
              {@const viewB = liveCropView(item.crop_b, item.img_b, item.char)}
              <div class="diff-card">
                <div class="top">
                  <a class="ch" href={charHref(item.char)} title={`所有「${item.char}」字形`}>{item.char}</a>
                  <span class="sc">d={item.dist.toFixed(3)}</span>
                </div>
                <div class="imgs">
                  <a class="img-box" href={cropHref(item.crop_a)} title={`檢視 #${a + 1} ${edMap[edIds[a]]?.label}「${item.char}」切圖與書影・修正`}>
                    {#if viewA.mode === 'window'}
                      <span class="crop-win" style={viewA.wrapStyle}><img class="glyph-image crop-win-img" src={viewA.src} alt={`${item.char} #${a + 1}`} style={viewA.imgStyle} loading="lazy" /></span>
                    {:else}
                      <img class="glyph-image" src={viewA.src} alt={`${item.char} #${a + 1}`} loading="lazy" />
                    {/if}
                  </a>
                  <a class="img-box" href={cropHref(item.crop_b)} title={`檢視 #${b + 1} ${edMap[edIds[b]]?.label}「${item.char}」切圖與書影・修正`}>
                    {#if viewB.mode === 'window'}
                      <span class="crop-win" style={viewB.wrapStyle}><img class="glyph-image crop-win-img" src={viewB.src} alt={`${item.char} #${b + 1}`} style={viewB.imgStyle} loading="lazy" /></span>
                    {:else}
                      <img class="glyph-image" src={viewB.src} alt={`${item.char} #${b + 1}`} loading="lazy" />
                    {/if}
                  </a>
                </div>
                <div class="lbls">
                  <a href={cropHref(item.crop_a)}>#{a + 1}{#if viewA.checked} <span class="chk" title="Checked / fixed">✓</span>{/if}{#if viewA.relabel} <span class="relabel" title={`現標「${viewA.relabel}」`}>{viewA.relabel}</span>{/if} ↗</a>
                  <a href={cropHref(item.crop_b)}>#{b + 1}{#if viewB.checked} <span class="chk" title="Checked / fixed">✓</span>{/if}{#if viewB.relabel} <span class="relabel" title={`現標「${viewB.relabel}」`}>{viewB.relabel}</span>{/if} ↗</a>
                </div>
              </div>
            {/each}
          </div>

          <p class="overline" style="margin:18px 0 8px;">字形最相近字頭 · Most Visually Identical</p>
          <div class="diff-grid">
            {#each pairDiff.similar as item}
              {@const viewA = liveCropView(item.crop_a, item.img_a, item.char)}
              {@const viewB = liveCropView(item.crop_b, item.img_b, item.char)}
              <div class="diff-card">
                <div class="top">
                  <a class="ch" href={charHref(item.char)} title={`所有「${item.char}」字形`}>{item.char}</a>
                  <span class="sc">d={item.dist.toFixed(3)}</span>
                </div>
                <div class="imgs">
                  <a class="img-box" href={cropHref(item.crop_a)} title={`檢視 #${a + 1} ${edMap[edIds[a]]?.label}「${item.char}」切圖與書影・修正`}>
                    {#if viewA.mode === 'window'}
                      <span class="crop-win" style={viewA.wrapStyle}><img class="glyph-image crop-win-img" src={viewA.src} alt={`${item.char} #${a + 1}`} style={viewA.imgStyle} loading="lazy" /></span>
                    {:else}
                      <img class="glyph-image" src={viewA.src} alt={`${item.char} #${a + 1}`} loading="lazy" />
                    {/if}
                  </a>
                  <a class="img-box" href={cropHref(item.crop_b)} title={`檢視 #${b + 1} ${edMap[edIds[b]]?.label}「${item.char}」切圖與書影・修正`}>
                    {#if viewB.mode === 'window'}
                      <span class="crop-win" style={viewB.wrapStyle}><img class="glyph-image crop-win-img" src={viewB.src} alt={`${item.char} #${b + 1}`} style={viewB.imgStyle} loading="lazy" /></span>
                    {:else}
                      <img class="glyph-image" src={viewB.src} alt={`${item.char} #${b + 1}`} loading="lazy" />
                    {/if}
                  </a>
                </div>
                <div class="lbls">
                  <a href={cropHref(item.crop_a)}>#{a + 1}{#if viewA.checked} <span class="chk" title="Checked / fixed">✓</span>{/if}{#if viewA.relabel} <span class="relabel" title={`現標「${viewA.relabel}」`}>{viewA.relabel}</span>{/if} ↗</a>
                  <a href={cropHref(item.crop_b)}>#{b + 1}{#if viewB.checked} <span class="chk" title="Checked / fixed">✓</span>{/if}{#if viewB.relabel} <span class="relabel" title={`現標「${viewB.relabel}」`}>{viewB.relabel}</span>{/if} ↗</a>
                </div>
              </div>
            {/each}
          </div>
        </section>
      {/if}

      <section class="panel">
        <div class="panel-head">
          <h2>版式行款與獨見字頭 <span class="overline">Layout &amp; Exclusive Headwords</span></h2>
        </div>
        <div class="matrix-wrap">
          <table class="ed-table">
            <thead>
              <tr>
                <th>Edition</th>
                <th>Witness</th>
                <th class="num">Vols</th>
                <th class="num">Unique Chars</th>
                <th>Coverage</th>
                <th class="num">Edition-Only</th>
                <th>Sample Exclusive Headwords</th>
              </tr>
            </thead>
            <tbody>
              {#each edIds as id, i}
                {@const e = edMap[id]}
                {@const u = wLex.unique_per_edition[id]}
                {@const pct = Math.round((e.coverage_pct ?? 0) * 100)}
                <tr>
                  <td>
                    <strong>#{i + 1} {e.label}</strong>
                    <div class="sub-id">{e.id}{e.holder ? ` · ${e.holder}` : ''}</div>
                  </td>
                  <td class="witness-cell">{e.witness_label && e.witness_kind !== 'composed' ? e.witness_label : '—'}</td>
                  <td class="num">{e.volumes}</td>
                  <td class="num">{formatNumber(e.unique_chars)}</td>
                  <td>
                    <div class="cov-cell" title={`${formatNumber(e.unique_chars)} / ${formatNumber(workMap[wLex.work_id]?.unique_chars ?? 0)} work-union headwords`}>
                      <span class="cov-bar"><span class="cov-fill" class:low={e.low_coverage} style:width={`${pct}%`}></span></span>
                      <span class="cov-pct">{pct}%</span>
                      {#if e.low_coverage}<span class="cov-warn">partial</span>{/if}
                    </div>
                  </td>
                  <td class="num">{formatNumber(u.count)}</td>
                  <td class="char-strip">{u.sample.slice(0, 12).join('')}</td>
                </tr>
              {/each}
              {#if data.stage1.work_analysis.unicode_refs?.length}
                {#each data.stage1.work_analysis.unicode_refs as ref, ri}
                  <tr class:ref-sep={ri === 0}>
                    <th class="row-hdr ref-hdr">
                      <span class="ref-badge">REF</span> {ref.label}
                    </th>
                    {#each ref.shares as share, j}
                      <td
                        class="cont-cell"
                        style:background={`rgba(14, 138, 122, ${(share * 0.34).toFixed(3)})`}
                        title={`${workMap[data.stage1.work_ids[j]]?.title} in ${ref.label}: ${(share * 100).toFixed(1)}%`}
                      >{Math.round(share * 100)}</td>
                    {/each}
                  </tr>
                {/each}
              {/if}
            </tbody>
          </table>
        </div>
      </section>
      {/if}
    {:else if activeTab === 'crossbook' && cbAnalysis}
      <section class="panel">
        <div class="panel-head">
          <h2>跨書字頭系譜 <span class="overline">Cross-Book Lexical Phylogeny</span></h2>
          <div class="controls">
            <label>Granularity
              <select bind:value={cbLevel}>
                <option value="work">{data.stage1.works.length} Classical Works (書目層)</option>
                <option value="edition">{data.stage1.editions.length} Editions (版本層)</option>
              </select>
            </label>
            <label>Tree
              <select bind:value={cbAlgo}>
                <option value="upgma_idf">UPGMA (IDF-Cosine)</option>
                <option value="nj_idf">Neighbor-Joining (IDF-Cosine)</option>
                <option value="upgma_overlap">UPGMA (Overlap Containment)</option>
              </select>
            </label>
          </div>
        </div>

        <div class="legend">
          <span><span class="dot" style="background:var(--accent)"></span>韻書</span>
          <span><span class="dot" style="background:var(--proposed)"></span>部首字書</span>
          <span><span class="dot" style="background:var(--good)"></span>日本古辭書</span>
          <span><span class="dot" style="background:var(--uncertain)"></span>字樣小學</span>
          <span><span class="dot" style="background:var(--wrong)"></span>越南字書</span>
        </div>

        <div class="grid-2">
          <div class="svg-wrap">
            <svg width={cbTreeLayout.width} height={cbTreeLayout.height} viewBox={`0 0 ${cbTreeLayout.width} ${cbTreeLayout.height}`}>
              {#each cbTreeLayout.lines as l}
                <line x1={l.x1} y1={l.y1} x2={l.x2} y2={l.y2} stroke="var(--line-strong)" stroke-width="1.5" />
              {/each}
              {#each cbTreeLayout.circles as c}
                <circle cx={c.cx} cy={c.cy} r="4" fill={c.fill} />
              {/each}
              {#each cbTreeLayout.labels as lbl}
                <text x={lbl.x} y={lbl.y} font-size={lbl.size}>{lbl.text}</text>
              {/each}
              {#if cbTreeLayout.scaleBar}
                <line x1={cbTreeLayout.scaleBar.x1} y1={cbTreeLayout.scaleBar.y} x2={cbTreeLayout.scaleBar.x2} y2={cbTreeLayout.scaleBar.y} stroke="var(--line-strong)" stroke-width="1.5" />
                <text x={cbTreeLayout.scaleBar.x2 + 6} y={cbTreeLayout.scaleBar.y + 3} font-size="10" class="svg-mono" fill="var(--muted)">{cbTreeLayout.scaleBar.label}</text>
              {/if}
            </svg>
          </div>

          <div class="svg-wrap">
            <svg width={cbMdsLayout.width} height={cbMdsLayout.height} viewBox={`0 0 ${cbMdsLayout.width} ${cbMdsLayout.height}`}>
              {#each cbMdsLayout.edges as e}
                <line x1={e.x1} y1={e.y1} x2={e.x2} y2={e.y2} stroke="var(--line-strong)" stroke-width="1.4" opacity="0.65" />
              {/each}
              {#each cbMdsLayout.nodes as n}
                <g>
                  <circle cx={n.cx} cy={n.cy} r={n.r} fill={n.fill} stroke="var(--surface)" stroke-width="1.5">
                    <title>{n.title}</title>
                  </circle>
                  <text x={n.cx + 8} y={n.cy + 4} font-size={n.size}>{n.label}</text>
                </g>
              {/each}
            </svg>
          </div>
        </div>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>包含矩陣 <span class="overline">Asymmetric Containment · Row ∩ Col / Row (%)</span></h2>
        </div>
        <div class="matrix-wrap">
          <table class="matrix">
            <thead>
              <tr>
                <th>Row ⊂ Col</th>
                {#each data.stage1.work_ids as wid}
                  <th title={workMap[wid]?.title}>{workMap[wid]?.title.slice(0, 3)}</th>
                {/each}
              </tr>
            </thead>
            <tbody>
              {#each data.stage1.work_ids as wid, i}
                <tr>
                  <th class="row-hdr">
                    {workMap[wid]?.title}
                    <span class="muted">({formatNumber(workMap[wid]?.unique_chars ?? 0)})</span>
                  </th>
                  {#each data.stage1.work_ids as wid2, j}
                    {@const v = data.stage1.work_analysis.containment[i][j]}
                    <td
                      class="cont-cell"
                      style:background={i === j ? 'transparent' : `rgba(99, 86, 229, ${(v * 0.34).toFixed(3)})`}
                      title={`${workMap[wid]?.title} in ${workMap[wid2]?.title}: ${(v * 100).toFixed(1)}%`}
                    >{i === j ? '—' : Math.round(v * 100)}</td>
                  {/each}
                </tr>
              {/each}
              {#if data.stage1.work_analysis.unicode_refs?.length}
                {#each data.stage1.work_analysis.unicode_refs as ref, ri}
                  <tr class:ref-sep={ri === 0}>
                    <th class="row-hdr ref-hdr">
                      <span class="ref-badge">REF</span> {ref.label}
                    </th>
                    {#each ref.shares as share, j}
                      <td
                        class="cont-cell"
                        style:background={`rgba(14, 138, 122, ${(share * 0.34).toFixed(3)})`}
                        title={`${workMap[data.stage1.work_ids[j]]?.title} in ${ref.label}: ${(share * 100).toFixed(1)}%`}
                      >{Math.round(share * 100)}</td>
                    {/each}
                  </tr>
                {/each}
              {/if}
            </tbody>
          </table>
        </div>
      </section>
    {/if}
  {/if}
</div>

<style>
  .stemma-page {
    max-width: var(--ga-content-max);
    margin: 0 auto;
    padding: 24px var(--ga-gutter) 64px;
  }
  .stemma-head {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
    margin-bottom: 14px;
  }
  .stemma-head h1 {
    font-size: var(--ga-text-2xl);
    font-weight: 600;
    letter-spacing: -0.4px;
    margin-top: 4px;
  }
  .stemma-tabs {
    display: flex;
    gap: 2px;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-sm);
    padding: 2px;
    background: var(--surface);
  }
  .stemma-tabs button {
    border: 0;
    background: transparent;
    font-size: var(--ga-text-md);
    padding: 7px 13px;
    border-radius: var(--ga-radius-xs);
    color: var(--muted);
  }
  .stemma-tabs button.active {
    background: var(--surface-selected);
    color: var(--ink);
    font-weight: 500;
  }
  .stemma-loading {
    padding: 48px 0;
    text-align: center;
    color: var(--muted);
  }
  .stemma-work-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    align-items: center;
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
    padding: 12px 0;
    margin-bottom: 20px;
  }
  .stemma-work-bar button {
    border: 0;
    background: transparent;
    font-size: var(--ga-text-md);
    padding: 7px 12px;
    border-radius: 5px;
    color: var(--muted);
  }
  .stemma-work-bar button:hover {
    background: var(--surface-subtle);
    color: var(--ink);
  }
  .stemma-work-bar button.active {
    background: var(--accent-light);
    color: var(--accent);
    font-weight: 500;
  }
  .stemma-subtabs { display: flex; gap: 4px; margin: -4px 0 12px; border-bottom: 1px solid var(--line); }
  .stemma-subtabs button { background: none; border: 0; border-bottom: 2px solid transparent; padding: 6px 12px; color: var(--muted); font-size: var(--ga-text-md); cursor: pointer; }
  .stemma-subtabs button:hover { color: var(--ink); }
  .stemma-subtabs button.active { color: var(--ink); border-bottom-color: var(--accent); font-weight: 600; }
  .stemma-work-bar .cnt {
    font-family: var(--ga-font-mono);
    font-size: 10px;
    opacity: 0.78;
    margin-left: 5px;
  }
  .panel {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-lg);
    padding: 18px 20px;
    margin-bottom: 18px;
  }
  .panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 14px;
  }
  .panel-head h2 {
    font-size: var(--ga-text-xl);
    font-weight: 600;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .controls {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
    align-items: center;
    font-size: var(--ga-text-md);
    color: var(--muted);
  }
  select {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-sm);
    padding: 6px 10px;
    font-size: var(--ga-text-md);
    color: var(--ink);
  }
  .badge {
    display: inline-block;
    padding: 2px 8px;
    border-radius: var(--ga-radius-full);
    font-size: var(--ga-text-sm);
    font-family: var(--ga-font-mono);
    font-weight: 500;
    background: var(--surface-badge);
    color: var(--muted);
  }
  .concordance-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    padding: 9px 12px;
    margin-bottom: 14px;
    border-radius: var(--ga-radius-md);
    background: var(--surface-subtle);
    border: 1px solid var(--line);
    font-size: var(--ga-text-md);
  }
  .mono-val {
    font-family: var(--ga-font-mono);
    font-weight: 700;
  }
  .muted { color: var(--muted); font-size: var(--ga-text-md); }
  .pill-tag {
    display: inline-block;
    padding: 2px 7px;
    border-radius: var(--ga-radius-xs);
    font-size: var(--ga-text-sm);
    background: var(--surface);
    border: 1px solid var(--line);
    margin: 1px 3px 1px 0;
  }
  .pill-tag.pos { background: var(--accent-light); border-color: transparent; color: var(--accent); }
  .pill-tag.neg { background: var(--wrong-light); border-color: transparent; color: var(--wrong); }
  .grid-2 {
    display: grid;
    grid-template-columns: minmax(0, 1.25fr) minmax(0, 1fr);
    gap: 16px;
  }
  @media (max-width: 1024px) {
    .grid-2 { grid-template-columns: 1fr; }
  }
  .svg-wrap {
    width: 100%;
    overflow-x: auto;
    background: var(--surface-subtle);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md);
    padding: 12px;
  }
  .svg-wrap svg text { fill: var(--ink); }
  .svg-mono { font-family: var(--ga-font-mono); }
  .matrix-wrap { overflow-x: auto; }
  table.matrix {
    border-collapse: collapse;
    font-size: var(--ga-text-md);
    width: 100%;
    font-variant-numeric: tabular-nums;
  }
  table.matrix th, table.matrix td {
    border: 1px solid var(--line);
    padding: 6px 8px;
    text-align: center;
    white-space: nowrap;
  }
  table.matrix thead th {
    background: var(--surface-subtle);
    color: var(--muted);
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-sm);
    font-weight: 500;
  }
  table.matrix th.row-hdr {
    text-align: left;
    font-weight: 500;
    background: var(--surface);
    max-width: 230px;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  table.matrix td.diag { color: var(--faint); }
  table.matrix td.cell {
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-sm);
    cursor: pointer;
  }
  table.matrix td.cell:hover, table.matrix td.cell.selected {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }
  table.matrix td.cell.selected { font-weight: 700; color: var(--accent); }
  table.matrix td.cont-cell { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); }
  .crit-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
    gap: 14px;
  }
  .crit-box {
    background: var(--surface-subtle);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md);
    padding: 14px 16px;
  }
  .crit-box h3 { margin: 0 0 10px; font-size: var(--ga-text-base); font-weight: 600; }
  .swap-cell { font-family: var(--char-font); font-size: 17px; font-weight: 600; white-space: nowrap; }
  .swap-cell a:hover { color: var(--accent); }
  .volshift-list { display: flex; flex-wrap: wrap; gap: 6px; }
  .vs-ch { font-family: var(--char-font); font-size: 15px; margin-right: 4px; }
  .vs-meta { font-family: var(--ga-font-mono); font-size: 10.5px; color: var(--muted); }
  .pair-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    margin-bottom: 14px;
    padding: 10px 14px;
    background: var(--surface-subtle);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md);
    font-size: var(--ga-text-md);
  }
  .pair-stats {
    display: flex;
    gap: 12px;
    flex-wrap: wrap;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-sm);
    color: var(--muted);
  }
  .pair-stats strong { color: var(--ink); }
  .diff-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(162px, 1fr));
    gap: 1px;
    background: var(--line);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md);
    overflow: hidden;
  }
  .diff-card {
    background: var(--surface-tile);
    padding: 10px;
    display: flex;
    flex-direction: column;
    gap: 7px;
    transition: background 0.16s;
  }
  .diff-card:hover { background: var(--accent-tile); }
  .diff-card .top { display: flex; justify-content: space-between; align-items: baseline; }
  .diff-card .ch { font-family: var(--char-font); font-size: 19px; font-weight: 500; line-height: 1; }
  .diff-card .ch:hover { color: var(--accent); }
  .diff-card .sc { font-family: var(--ga-font-mono); font-size: var(--ga-text-xs); color: var(--muted); }
  .diff-card .imgs { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
  .diff-card .img-box {
    background: var(--scan-paper);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-xs);
    aspect-ratio: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    padding: 3px;
    transition: border-color 0.14s, transform 0.14s;
  }
  .diff-card .img-box:hover { border-color: var(--accent); transform: scale(1.03); }
  .diff-card img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .crop-win { position: relative; display: block; overflow: hidden; }
  img.crop-win-img { position: absolute; max-width: none; max-height: none; object-fit: fill; }
  .pill-crop {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 2px 6px 2px 2px;
    vertical-align: middle;
  }
  .mini-crop {
    width: 22px;
    height: 22px;
    flex: 0 0 22px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    background: var(--scan-paper);
    border: 1px solid var(--line);
    border-radius: 3px;
    overflow: hidden;
    padding: 1px;
  }
  .mini-crop img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .mini-crop img.crop-win-img { max-width: none; max-height: none; }
  .mini-zoom {
    position: absolute;
    left: 0;
    bottom: calc(100% + 6px);
    z-index: 30;
    width: 96px;
    height: 96px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--scan-paper);
    border: 1px solid var(--line-strong);
    border-radius: var(--ga-radius-md);
    box-shadow: 0 10px 26px rgba(0, 0, 0, 0.22);
    padding: 4px;
    overflow: hidden;
    opacity: 0;
    pointer-events: none;
    transform: translateY(4px) scale(0.94);
    transition: opacity 0.14s ease, transform 0.14s ease;
  }
  .mini-zoom img { max-width: 100%; max-height: 100%; object-fit: contain; display: block; }
  .mini-zoom img.crop-win-img { max-width: none; max-height: none; }
  .pill-crop:hover .mini-zoom,
  .pill-crop:focus-visible .mini-zoom {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
  .diff-card .lbls {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-2xs);
    color: var(--muted);
    text-align: center;
  }
  .diff-card .lbls a:hover { color: var(--accent); }
  .chk { color: var(--good); font-weight: 700; }
  .relabel { color: var(--uncertain); font-family: var(--char-font); font-weight: 600; }
  .legend {
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
    font-size: var(--ga-text-md);
    color: var(--muted);
    align-items: center;
    margin-bottom: 12px;
  }
  .dot {
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    margin-right: 6px;
    vertical-align: middle;
  }
  .char-strip { font-family: var(--char-font); font-size: 15px; letter-spacing: 0.12em; line-height: 1.7; word-break: break-all; }
  .ed-table { width: 100%; border-collapse: collapse; font-size: var(--ga-text-md); font-variant-numeric: tabular-nums; }
  .ed-table th {
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    letter-spacing: 0.6px;
    text-transform: uppercase;
    color: var(--muted);
    font-weight: 500;
    border-bottom: 1px solid var(--line);
    padding: 7px 8px;
    text-align: left;
  }
  .ed-table td { border-bottom: 1px solid var(--line); padding: 7px 8px; text-align: left; }
  .ed-table tbody tr:last-child td { border-bottom: 0; }
  .ed-table th.num, .ed-table td.num { font-family: var(--ga-font-mono); text-align: right; }
  .sub-id { font-size: var(--ga-text-sm); color: var(--muted); }
  .witness-cell { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); color: var(--muted); white-space: nowrap; }
  .cov-cell { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
  .cov-bar { width: 56px; height: 6px; border-radius: var(--ga-radius-full); background: var(--surface-sunken); overflow: hidden; display: inline-block; }
  .cov-fill { display: block; height: 100%; background: var(--accent); border-radius: var(--ga-radius-full); }
  .cov-fill.low { background: var(--uncertain); }
  .cov-pct { font-family: var(--ga-font-mono); font-size: var(--ga-text-sm); }
  .cov-warn { font-family: var(--ga-font-mono); font-size: var(--ga-text-2xs); padding: 1px 5px; border-radius: var(--ga-radius-xs); background: var(--uncertain-light); color: var(--uncertain); }
  .var-forms { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; }
  .var-group { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 3px; }
  .var-ch { font-family: var(--char-font); font-size: 16px; font-weight: 600; margin-right: 3px; }
  .var-ch:hover { color: var(--accent); }
  tr.ref-sep th, tr.ref-sep td { border-top: 2px solid var(--line-strong); }
  .ref-hdr { color: var(--muted); }
  .ref-badge { font-family: var(--ga-font-mono); font-size: var(--ga-text-2xs); padding: 1px 4px; border-radius: var(--ga-radius-xs); background: var(--surface-badge); color: var(--proposed); margin-right: 4px; }
</style>
