<script>
  import { onMount } from 'svelte'
  import Seo from '$components/Seo.svelte'
  import { t, localize, formatNumber as number } from '$lib/i18n.svelte.js'
  import { STYLE_SPACE_VERSION } from '$worker/styleSpaceVersion.ts'

  const DATA_BASE = `/atlas/style-space/${STYLE_SPACE_VERSION}`

  // Palette tuned for both light (#fafafa) and dark (#121215) Glyph Atlas surfaces;
  // Regular uses the site's signature indigo (--accent).
  const STYLE_PALETTE = {
    regular:  { color: '#6356e5', rgb: [99, 86, 229] },
    running:  { color: '#9333ea', rgb: [147, 51, 234] },
    cursive:  { color: '#c27803', rgb: [194, 120, 3] },
    clerical: { color: '#0e8a7a', rgb: [14, 138, 122] },
    seal:     { color: '#be3d49', rgb: [190, 61, 73] },
    ming:     { color: '#458665', rgb: [69, 134, 101] },
    gothic:   { color: '#64748b', rgb: [100, 116, 139] },
    fangsong: { color: '#c02678', rgb: [192, 38, 120] },
    display:  { color: '#0284c7', rgb: [2, 132, 199] },
  }

  let stageEl = $state(null)
  let glCanvas = $state(null)
  let ovCanvas = $state(null)
  let inspCropEl = $state(null)

  let loading = $state(true)
  let errorMsg = $state('')
  let streamProgress = $state('')
  let subtitle = $state('')
  let modelTitle = $state('')

  let panelCollapsed = $state(false)
  let autoSpin = $state(true)
  let searchQuery = $state('')
  let searchCount = $state(null)
  let colorMode = $state('true')
  let renderMode = $state('auto')
  let splitMode = $state('all')
  let tileScale = $state(1.0)
  let ptScale = $state(1.1)
  let zoomLabel = $state('2.85')

  let styleItems = $state([])
  let enabledMask = $state(0xffff)
  let inspectorData = $state(null)

  // Imperative engine hooks exposed to UI handlers
  let engine = null

  function styleLabel(code) {
    const key = `style.kind.${code}`
    const translated = t(key)
    return translated === key ? code : translated
  }

  function splitLabel(code) {
    switch (code) {
      case 'atlas': return t('styleSpace.splitName.atlas')
      case 'font': return t('styleSpace.splitName.font')
      case 'test': return t('styleSpace.splitName.test')
      case 'train': return t('styleSpace.splitName.train')
      case 'val': return t('styleSpace.splitName.val')
      default: return code
    }
  }

  function parseCssColor(raw, fallback) {
    if (!raw) return fallback
    const m = raw.match(/rgba?\(\s*([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*([\d.]+)/)
    if (m) return [Number(m[1]) / 255, Number(m[2]) / 255, Number(m[3]) / 255]
    return fallback
  }

  function readThemeTokens() {
    const rootStyle = getComputedStyle(document.documentElement)
    const stageStyle = stageEl ? getComputedStyle(stageEl) : rootStyle
    const bgCss = stageStyle.backgroundColor || ''
    const bg = parseCssColor(bgCss, [0.98, 0.98, 0.98])
    const dark = (bg[0] * 0.299 + bg[1] * 0.587 + bg[2] * 0.114) < 0.5
    // Canvas 2D cannot parse unresolved `light-dark(...)` custom properties; use computed colors.
    const ink = stageStyle.color || (dark ? '#e6e6ea' : '#19191c')
    const fontUi = stageStyle.fontFamily || rootStyle.fontFamily || 'Inter, system-ui, sans-serif'
    return {
      dark,
      bg,
      dimRGB: dark ? [0.27, 0.27, 0.31] : [0.76, 0.76, 0.79],
      errRGB: dark ? [1.0, 0.57, 0.62] : [0.75, 0.24, 0.29],
      pillBg: dark ? 'rgba(27, 27, 31, 0.92)' : 'rgba(255, 255, 255, 0.94)',
      accent: dark ? '#9c92ff' : '#6356e5',
      wrong: dark ? '#ff929f' : '#be3d49',
      uncertain: dark ? '#e3b967' : '#996c1f',
      ink,
      fontUi,
    }
  }

  function hanChar(code) {
    if (!code || !code.startsWith('U+')) return ''
    const cp = parseInt(code.slice(2), 16)
    return Number.isFinite(cp) ? String.fromCodePoint(cp) : ''
  }

  function toggleStyle(idx) {
    enabledMask ^= (1 << idx)
    engine?.setEnabledMask(enabledMask)
  }

  function flyToStyle(code) {
    autoSpin = false
    engine?.flyToStyle(code)
  }

  function enableAllStyles() {
    enabledMask = (1 << styleItems.length) - 1
    engine?.setEnabledMask(enabledMask)
  }

  function setColorMode(val) {
    colorMode = val
    engine?.setColorMode(val)
  }

  function setRenderMode(val) {
    renderMode = val
    engine?.setRenderMode(val)
  }

  function setSplitMode(val) {
    splitMode = val
    engine?.setSplitMode(val)
  }

  function onTileScaleInput(e) {
    tileScale = Number(e.currentTarget.value)
    engine?.setTileScale(tileScale)
  }

  function onPtScaleInput(e) {
    ptScale = Number(e.currentTarget.value)
    engine?.setPtScale(ptScale)
  }

  function onSearchInput(e) {
    searchQuery = e.currentTarget.value
    engine?.runSearch(searchQuery)
  }

  function clearSearch() {
    searchQuery = ''
    engine?.runSearch('')
  }

  function toggleSpin() {
    autoSpin = !autoSpin
    engine?.setAutoSpin(autoSpin)
  }

  function zoomIn() { engine?.zoomBy(0.68) }
  function zoomOut() { engine?.zoomBy(1.45) }
  function zoomReset() { engine?.resetCamera() }
  function unpin() { engine?.unpin() }

  onMount(() => {
    let disposed = false
    let rafId = 0
    const abort = new AbortController()

    if (window.innerWidth <= 700) panelCollapsed = true
    const prefersReducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    autoSpin = !prefersReducedMotion

    const gl = glCanvas.getContext('webgl2', { antialias: true, alpha: false, powerPreference: 'high-performance' })
    const ov = ovCanvas.getContext('2d')
    if (!gl) {
      errorMsg = t('styleSpace.noWebgl')
      loading = false
      return
    }

    let META = null
    let N = 0
    let posArr, isFont, pTrue, pPred, pSplit, pConf, colorArr
    let classRGB = [], classColor = []
    let sheets = []
    let prog = null, vao = null, posBuf = null, colBuf = null
    let uMvpLoc, uPtScaleLoc, uDprLoc, uBgLoc

    const homeCam = { yaw: 0.55, pitch: 0.28, dist: 2.85, tx: 0.0, ty: 0.0, tz: 0.0 }
    const cam = { ...homeCam }
    const MIN_DIST = 0.02
    let targetCam = null
    let spinning = autoSpin

    let dpr = Math.min(window.devicePixelRatio || 1, 2)
    let W = 0, H = 0
    let mvp = new Float32Array(16)

    let curEnabledMask = 0xffff
    let curColorMode = 'true'
    let curRenderMode = 'auto'
    let curSplitMode = 'all'
    let curTileScale = 1.0
    let curPtScale = 1.1
    let matchedIndices = null

    let hoveredIdx = -1, pinnedIdx = -1
    let dragMode = null
    let dragMoved = false
    let lastPtr = { x: 0, y: 0 }
    let needsColorUpload = false
    let needsDraw = true
    let drawnTiles = []
    let keptTiles = []
    let labels = []
    let labelSubset = null
    let tokens = readThemeTokens()

    function refreshTheme() {
      tokens = readThemeTokens()
      needsColorUpload = true
      needsDraw = true
    }

    const themeObserver = new MutationObserver(refreshTheme)
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'data-typeface', 'data-font-source'] })
    const darkMq = window.matchMedia('(prefers-color-scheme: dark)')
    darkMq.addEventListener('change', refreshTheme)

    function resize() {
      if (!stageEl) return
      dpr = Math.min(window.devicePixelRatio || 1, 2)
      const rect = stageEl.getBoundingClientRect()
      W = Math.max(1, Math.round(rect.width))
      H = Math.max(1, Math.round(rect.height))
      glCanvas.width = Math.round(W * dpr)
      glCanvas.height = Math.round(H * dpr)
      ovCanvas.width = Math.round(W * dpr)
      ovCanvas.height = Math.round(H * dpr)
      gl.viewport(0, 0, glCanvas.width, glCanvas.height)
      needsDraw = true
    }
    const resizeObserver = new ResizeObserver(resize)
    resizeObserver.observe(stageEl)
    resize()

    function mat4Mul(a, b) {
      const o = new Float32Array(16)
      for (let c = 0; c < 4; c++) {
        for (let r = 0; r < 4; r++) {
          o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3]
        }
      }
      return o
    }
    function mat4Perspective(fovy, aspect, near, far) {
      const f = 1.0 / Math.tan(fovy * 0.5), nf = 1 / (near - far)
      const o = new Float32Array(16)
      o[0] = f / aspect; o[5] = f; o[10] = (far + near) * nf; o[11] = -1; o[14] = 2 * far * near * nf
      return o
    }
    function mat4LookAt(ex, ey, ez, tx, ty, tz) {
      let zx = ex - tx, zy = ey - ty, zz = ez - tz
      const zl = Math.hypot(zx, zy, zz) || 1
      zx /= zl; zy /= zl; zz /= zl
      let xx = -zz, xy = 0, xz = zx
      const xl = Math.hypot(xx, xy, xz) || 1
      xx /= xl; xy /= xl; xz /= xl
      const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx
      const o = new Float32Array(16)
      o[0] = xx; o[1] = yx; o[2] = zx
      o[4] = xy; o[5] = yy; o[6] = zy
      o[8] = xz; o[9] = yz; o[10] = zz
      o[12] = -(xx * ex + xy * ey + xz * ez)
      o[13] = -(yx * ex + yy * ey + yz * ez)
      o[14] = -(zx * ex + zy * ey + zz * ez)
      o[15] = 1
      return o
    }

    function updateMVP() {
      const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch)
      const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw)
      const ex = cam.tx + cam.dist * cp * sy
      const ey = cam.ty + cam.dist * sp
      const ez = cam.tz + cam.dist * cp * cy
      const proj = mat4Perspective(Math.PI / 3.6, W / Math.max(H, 1), cam.dist * 0.04, 25.0)
      const view = mat4LookAt(ex, ey, ez, cam.tx, cam.ty, cam.tz)
      mvp = mat4Mul(proj, view)
    }

    function projectPoint(x, y, z) {
      const m = mvp
      const cx = m[0] * x + m[4] * y + m[8] * z + m[12]
      const cy = m[1] * x + m[5] * y + m[9] * z + m[13]
      const cz = m[2] * x + m[6] * y + m[10] * z + m[14]
      const cw = m[3] * x + m[7] * y + m[11] * z + m[15]
      if (cw <= cam.dist * 0.04) return null
      const invW = 1 / cw
      const ndcX = cx * invW, ndcY = cy * invW, ndcZ = cz * invW
      if (ndcZ < -1 || ndcZ > 1) return null
      return [(ndcX * 0.5 + 0.5) * W, (0.5 - ndcY * 0.5) * H, cw]
    }

    function initGL() {
      const vsSrc = `#version 300 es
        layout(location=0) in vec3 aPos;
        layout(location=1) in vec4 aCol;
        uniform mat4 uMvp;
        uniform float uPtScale;
        uniform float uDpr;
        out vec4 vCol;
        out float vDepth;
        void main() {
          if (aCol.a <= 0.01) {
            gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
            gl_PointSize = 0.0;
            return;
          }
          vec4 clip = uMvp * vec4(aPos, 1.0);
          gl_Position = clip;
          float dist = max(clip.w, 0.15);
          gl_PointSize = clamp((4.8 / dist) * uPtScale * uDpr, 1.5 * uDpr, 11.0 * uDpr);
          vCol = aCol;
          vDepth = dist;
        }`
      const fsSrc = `#version 300 es
        precision mediump float;
        in vec4 vCol;
        in float vDepth;
        uniform vec3 uBg;
        out vec4 outCol;
        void main() {
          vec2 c = gl_PointCoord - vec2(0.5);
          float r2 = dot(c, c);
          if (r2 > 0.25) discard;
          float edge = smoothstep(0.25, 0.14, r2);
          float fog = clamp((vDepth - 1.2) / 5.5, 0.0, 0.52);
          vec3 rgb = mix(vCol.rgb, uBg, fog);
          outCol = vec4(rgb, vCol.a * edge);
        }`
      const compile = (type, src) => {
        const s = gl.createShader(type)
        gl.shaderSource(s, src)
        gl.compileShader(s)
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
        return s
      }
      const vs = compile(gl.VERTEX_SHADER, vsSrc)
      const fs = compile(gl.FRAGMENT_SHADER, fsSrc)
      prog = gl.createProgram()
      gl.attachShader(prog, vs)
      gl.attachShader(prog, fs)
      gl.linkProgram(prog)
      gl.deleteShader(vs)
      gl.deleteShader(fs)

      uMvpLoc = gl.getUniformLocation(prog, 'uMvp')
      uPtScaleLoc = gl.getUniformLocation(prog, 'uPtScale')
      uDprLoc = gl.getUniformLocation(prog, 'uDpr')
      uBgLoc = gl.getUniformLocation(prog, 'uBg')

      vao = gl.createVertexArray()
      gl.bindVertexArray(vao)
      posBuf = gl.createBuffer()
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf)
      gl.bufferData(gl.ARRAY_BUFFER, posArr, gl.STATIC_DRAW)
      gl.enableVertexAttribArray(0)
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0)

      colBuf = gl.createBuffer()
      gl.bindBuffer(gl.ARRAY_BUFFER, colBuf)
      gl.bufferData(gl.ARRAY_BUFFER, colorArr, gl.DYNAMIC_DRAW)
      gl.enableVertexAttribArray(1)
      gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 0, 0)
      gl.bindVertexArray(null)

      gl.enable(gl.DEPTH_TEST)
      gl.enable(gl.BLEND)
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
    }

    function inSubset(i) {
      return curSplitMode === 'all' ? true
        : curSplitMode === 'font' ? isFont[i] === 1
        : META.meta.splits[pSplit[i]] === curSplitMode
    }
    function isWrong(i) {
      return pTrue[i] !== pPred[i] && pTrue[i] < META.meta.model_classes
    }
    function isVisible(i) {
      if ((curEnabledMask & (1 << pTrue[i])) === 0) return false
      return inSubset(i)
    }

    function placeLabels() {
      if (labelSubset === curSplitMode) return
      labelSubset = curSplitMode
      const members = META.meta.classes.map(() => [])
      for (let i = 0; i < N; i++) if (inSubset(i)) members[pTrue[i]].push(i)
      labels = members.flatMap((list, tIdx) => {
        if (!list.length) return []
        const [x, y, z] = [0, 1, 2].map(axis => Float32Array.from(list, i => posArr[i * 3 + axis]).sort()[list.length >> 1])
        return [{ t: tIdx, style: META.meta.classes[tIdx], x, y, z, count: list.length }]
      })
    }

    function rebuildColors() {
      const { dimRGB, errRGB } = tokens
      const hasSearch = matchedIndices !== null
      for (let i = 0; i < N; i++) {
        const tIdx = pTrue[i]
        const off = i * 4
        if ((curEnabledMask & (1 << tIdx)) === 0 || !inSubset(i)) {
          colorArr[off + 3] = 0.0
          continue
        }
        let r, g, b, a = 0.88
        if (hasSearch && !matchedIndices.has(i)) {
          r = dimRGB[0]; g = dimRGB[1]; b = dimRGB[2]; a = 0.16
        } else if (curColorMode === 'true') {
          const c = classRGB[tIdx]; r = c[0]; g = c[1]; b = c[2]
        } else if (curColorMode === 'pred') {
          const c = classRGB[pPred[i]]; r = c[0]; g = c[1]; b = c[2]
        } else if (curColorMode === 'err') {
          if (isWrong(i)) { r = errRGB[0]; g = errRGB[1]; b = errRGB[2]; a = 0.96 }
          else { r = dimRGB[0]; g = dimRGB[1]; b = dimRGB[2]; a = 0.16 }
        } else {
          const c = pConf[i] / 255
          r = 0.75 * (1 - c) + 0.39 * c
          g = 0.24 * (1 - c) + 0.34 * c
          b = 0.29 * (1 - c) + 0.90 * c
        }
        colorArr[off] = r; colorArr[off + 1] = g; colorArr[off + 2] = b; colorArr[off + 3] = a
      }
      placeLabels()
      gl.bindBuffer(gl.ARRAY_BUFFER, colBuf)
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, colorArr)
      needsColorUpload = false
    }

    function draw() {
      if (!META || disposed) return
      if (needsColorUpload) rebuildColors()
      updateMVP()

      const { bg, pillBg, ink, accent, wrong, uncertain, fontUi } = tokens

      gl.clearColor(bg[0], bg[1], bg[2], 1.0)
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
      gl.useProgram(prog)
      gl.uniformMatrix4fv(uMvpLoc, false, mvp)
      gl.uniform1f(uPtScaleLoc, curPtScale)
      gl.uniform1f(uDprLoc, dpr)
      gl.uniform3fv(uBgLoc, bg)
      gl.bindVertexArray(vao)
      gl.drawArrays(gl.POINTS, 0, N)
      gl.bindVertexArray(null)

      ov.setTransform(dpr, 0, 0, dpr, 0, 0)
      ov.clearRect(0, 0, W, H)
      drawnTiles = []

      const showGlyphs = curRenderMode === 'glyphs' || (curRenderMode === 'auto' && cam.dist < 1.95)
      const tilePx = META.meta.tile_size
      const cols = META.meta.sheet_cols
      const perSheet = cols * cols
      const hasSearch = matchedIndices !== null

      if (showGlyphs || (hasSearch && matchedIndices.size <= 240)) {
        const cellPx = Math.max(38, Math.round(54 * curTileScale * (dragMode ? 1.35 : 1.0)))
        const occCols = Math.ceil(W / cellPx) + 4
        const occ = new Map()
        const cands = []
        const cap = Math.ceil((W * H) / (cellPx * cellPx))
        const m = mvp
        const nearLimit = cam.dist * 0.25, farLimit = hasSearch ? Infinity : cam.dist * 1.18

        const consider = i => {
          const tIdx = pTrue[i]
          if ((curEnabledMask & (1 << tIdx)) === 0) return
          if (!inSubset(i)) return
          if (curColorMode === 'err' && !isWrong(i)) return
          const x = posArr[i * 3], y = posArr[i * 3 + 1], z = posArr[i * 3 + 2]
          const depth = m[3] * x + m[7] * y + m[11] * z + m[15]
          if (depth < nearLimit || depth > farLimit) return
          const sx = ((m[0] * x + m[4] * y + m[8] * z + m[12]) / depth * 0.5 + 0.5) * W
          if (sx < -40 || sx > W + 40) return
          const sy = (0.5 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / depth * 0.5) * H
          if (sy < -40 || sy > H + 40) return
          const sh = sheets[(i / perSheet) | 0]
          if (!sh) return

          const key = (Math.floor(sy / cellPx) + 2) * occCols + Math.floor(sx / cellPx) + 2
          for (let r = -1; r <= 1; r++) {
            for (let c = -1; c <= 1; c++) {
              const o = occ.get(key + r * occCols + c)
              if (o && Math.abs(o.sx - sx) < cellPx && Math.abs(o.sy - sy) < cellPx) return
            }
          }
          const sz = Math.max(22, Math.min(cellPx - 4, (52 / Math.max(depth / cam.dist, 0.35)) * curTileScale))
          const cand = { i, sx, sy, depth, sz, sh }
          occ.set(key, cand)
          cands.push(cand)
        }

        for (const i of keptTiles) if (!hasSearch || matchedIndices.has(i)) consider(i)
        if (hasSearch) {
          for (const i of matchedIndices) { if (cands.length >= cap) break; consider(i) }
        } else {
          for (let i = 0; i < N && cands.length < cap; i++) consider(i)
        }
        keptTiles = cands.map(c => c.i)

        cands.sort((a, b) => b.depth - a.depth)
        ov.imageSmoothingEnabled = !dragMode
        for (let k = 0; k < cands.length; k++) {
          const c = cands[k]
          const half = c.sz * 0.5
          const cell = c.i % perSheet
          ov.drawImage(c.sh, (cell % cols) * tilePx, ((cell / cols) | 0) * tilePx, tilePx, tilePx, c.sx - half, c.sy - half, c.sz, c.sz)
          ov.strokeStyle = curColorMode === 'err' ? wrong : (curColorMode === 'pred' ? classColor[pPred[c.i]] : classColor[pTrue[c.i]])
          ov.lineWidth = 1.5
          ov.strokeRect(c.sx - half, c.sy - half, c.sz, c.sz)
          drawnTiles.push({ i: c.i, x: c.sx, y: c.sy, half })
        }
        ov.imageSmoothingEnabled = true
      }

      for (const idx of [pinnedIdx, hoveredIdx]) {
        if (idx < 0 || !isVisible(idx)) continue
        const p = projectPoint(posArr[idx * 3], posArr[idx * 3 + 1], posArr[idx * 3 + 2])
        if (!p) continue
        const sh = sheets[(idx / perSheet) | 0]
        if (!sh) continue
        const sz = Math.max(44, 52 * curTileScale)
        const h2 = sz * 0.5
        const cell = idx % perSheet
        ov.drawImage(sh, (cell % cols) * tilePx, ((cell / cols) | 0) * tilePx, tilePx, tilePx, p[0] - h2, p[1] - h2, sz, sz)
        ov.strokeStyle = idx === pinnedIdx ? accent : uncertain
        ov.lineWidth = 2.6
        ov.strokeRect(p[0] - h2, p[1] - h2, sz, sz)
      }

      const labelAlpha = Math.max(0, Math.min(1, (cam.dist - 0.85) * 0.9))
      if (labelAlpha > 0.05) {
        ov.font = `600 12px ${fontUi}`
        ov.textAlign = 'center'
        ov.textBaseline = 'middle'
        const placed = []
        for (const c of labels) {
          if ((curEnabledMask & (1 << c.t)) === 0) continue
          const p = projectPoint(c.x, c.y, c.z)
          if (!p) continue
          const color = (STYLE_PALETTE[c.style] || { color: '#64748b' }).color
          const text = `${styleLabel(c.style)}  ${number(c.count)}`
          placed.push({ x: p[0], y: p[1] - 18, depth: p[2], w: ov.measureText(text).width + 20, text, color })
        }
        placed.sort((a, b) => a.y - b.y)
        for (let k = 1; k < placed.length; k++) {
          for (let n = 0; n < k; n++) {
            const a = placed[n], b = placed[k]
            if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 + 4 && Math.abs(a.y - b.y) < 28) { b.y = a.y + 29; n = -1 }
          }
        }
        for (const l of placed) {
          ov.globalAlpha = labelAlpha * Math.max(0.45, Math.min(1.0, 3.2 / Math.max(l.depth, 1.0)))
          ov.fillStyle = pillBg
          ov.beginPath()
          ov.roundRect(l.x - l.w * 0.5, l.y - 12.5, l.w, 25, 999)
          ov.fill()
          ov.strokeStyle = l.color
          ov.lineWidth = 1.5
          ov.stroke()
          ov.fillStyle = ink
          ov.fillText(l.text, l.x, l.y + 0.5)
        }
        ov.globalAlpha = 1
      }

      zoomLabel = cam.dist.toFixed(2)
    }

    function tick() {
      if (disposed) return
      if (spinning && !dragMode && !targetCam) {
        cam.yaw += 0.0022
        needsDraw = true
      }
      if (targetCam) {
        cam.yaw += (targetCam.yaw - cam.yaw) * 0.14
        cam.pitch += (targetCam.pitch - cam.pitch) * 0.14
        cam.dist += (targetCam.dist - cam.dist) * 0.14
        cam.tx += (targetCam.tx - cam.tx) * 0.14
        cam.ty += (targetCam.ty - cam.ty) * 0.14
        cam.tz += (targetCam.tz - cam.tz) * 0.14
        if (
          Math.abs(targetCam.dist - cam.dist) < 0.005 &&
          Math.hypot(targetCam.tx - cam.tx, targetCam.ty - cam.ty, targetCam.tz - cam.tz) < 0.005
        ) {
          Object.assign(cam, targetCam)
          targetCam = null
        }
        needsDraw = true
      }
      if (needsDraw) {
        needsDraw = false
        draw()
      }
      rafId = requestAnimationFrame(tick)
    }

    function pickAt(sx, sy) {
      if (!META) return -1
      for (let k = drawnTiles.length - 1; k >= 0; k--) {
        const tile = drawnTiles[k]
        if (Math.abs(sx - tile.x) <= tile.half && Math.abs(sy - tile.y) <= tile.half) return tile.i
      }
      const m = mvp
      let best = -1, bestScore = Infinity
      for (let i = 0; i < N; i++) {
        if (!isVisible(i)) continue
        const x = posArr[i * 3], y = posArr[i * 3 + 1], z = posArr[i * 3 + 2]
        const depth = m[3] * x + m[7] * y + m[11] * z + m[15]
        if (depth <= cam.dist * 0.04) continue
        const dx = ((m[0] * x + m[4] * y + m[8] * z + m[12]) / depth * 0.5 + 0.5) * W - sx
        if (dx > 8 || dx < -8) continue
        const dy = (0.5 - (m[1] * x + m[5] * y + m[9] * z + m[13]) / depth * 0.5) * H - sy
        if (dy > 8 || dy < -8) continue
        const score = depth / cam.dist + Math.hypot(dx, dy) * 0.12
        if (score < bestScore) { bestScore = score; best = i }
      }
      return best
    }

    function drawInspectorCrop(i) {
      if (!inspCropEl || !META) return
      const tilePx = META.meta.tile_size
      const cols = META.meta.sheet_cols
      const perSheet = cols * cols
      inspCropEl.width = tilePx
      inspCropEl.height = tilePx
      const ctx = inspCropEl.getContext('2d')
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(0, 0, tilePx, tilePx)
      const sh = sheets[(i / perSheet) | 0]
      if (sh) {
        const cell = i % perSheet
        ctx.drawImage(sh, (cell % cols) * tilePx, ((cell / cols) | 0) * tilePx, tilePx, tilePx, 0, 0, tilePx, tilePx)
      }
    }

    function showInspector(i) {
      if (i < 0 || !META) {
        inspectorData = null
        return
      }
      const row = META.meta_rows[i]
      const classes = META.meta.classes
      const ch = hanChar(row[0])
      const trueCode = classes[pTrue[i]]
      const predCode = classes[pPred[i]]
      inspectorData = {
        index: i,
        char: ch,
        code: row[0] || '',
        trueCode,
        trueColor: (STYLE_PALETTE[trueCode] || { color: '#64748b' }).color,
        predCode,
        predColor: (STYLE_PALETTE[predCode] || { color: '#64748b' }).color,
        confidence: (pConf[i] / 2.55).toFixed(1),
        wrong: isWrong(i),
        group: META.groups[row[1]] || '—',
        source: META.sources[row[2]] || '—',
        split: META.meta.splits[pSplit[i]],
        pinned: i === pinnedIdx,
      }
      queueMicrotask(() => drawInspectorCrop(i))
    }

    const pointers = new Map()
    function pinchState() {
      const [a, b] = [...pointers.values()]
      return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) || 1 }
    }
    function localPoint(e) {
      const rect = ovCanvas.getBoundingClientRect()
      return { x: e.clientX - rect.left, y: e.clientY - rect.top }
    }
    function panBy(dx, dy) {
      const scale = (2 * cam.dist * Math.tan(Math.PI / 7.2)) / Math.max(H, 1)
      const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch)
      cam.tx += scale * (-dx * cy - dy * sp * sy)
      cam.ty += scale * dy * cp
      cam.tz += scale * (dx * sy - dy * sp * cy)
    }
    function zoomAt(x, y, factor) {
      const next = Math.max(MIN_DIST, Math.min(7.5, cam.dist * factor))
      const k = next / cam.dist
      updateMVP()
      const hit = k < 1 ? pickAt(x, y) : -1
      if (hit >= 0) {
        const gain = 1 - k
        cam.tx += (posArr[hit * 3] - cam.tx) * gain
        cam.ty += (posArr[hit * 3 + 1] - cam.ty) * gain
        cam.tz += (posArr[hit * 3 + 2] - cam.tz) * gain
      } else if (k < 1) {
        panBy((W / 2 - x) * (1 - k), (H / 2 - y) * (1 - k))
      }
      cam.dist = next
    }

    const onContextMenu = e => e.preventDefault()
    const onMouseDown = e => { if (e.button === 1) e.preventDefault() }
    const onAuxClick = e => { if (e.button === 1) e.preventDefault() }
    const onPointerDown = e => {
      if (e.button === 1) e.preventDefault()
      const pt = localPoint(e)
      pointers.set(e.pointerId, pt)
      dragMode = (e.button === 1 || e.button === 2 || e.shiftKey) ? 'pan' : 'orbit'
      dragMoved = false
      targetCam = null
      if (spinning) { spinning = false; autoSpin = false }
      lastPtr = pt
      ovCanvas.classList.add('dragging')
      ovCanvas.setPointerCapture(e.pointerId)
    }
    const onPointerMove = e => {
      const pt = localPoint(e)
      if (pointers.size >= 2 && pointers.has(e.pointerId)) {
        const before = pinchState()
        pointers.set(e.pointerId, pt)
        const after = pinchState()
        zoomAt(after.x, after.y, before.d / after.d)
        panBy(after.x - before.x, after.y - before.y)
        lastPtr = pt
        dragMoved = true
        needsDraw = true
        return
      }
      if (pointers.has(e.pointerId)) pointers.set(e.pointerId, pt)
      if (dragMode) {
        const dx = pt.x - lastPtr.x, dy = pt.y - lastPtr.y
        if (Math.abs(dx) + Math.abs(dy) > 2) dragMoved = true
        if (dragMode === 'orbit') {
          cam.yaw -= dx * 0.006
          cam.pitch = Math.max(-1.45, Math.min(1.45, cam.pitch + dy * 0.006))
        } else {
          panBy(dx, dy)
        }
        lastPtr = pt
        needsDraw = true
        return
      }
      const hit = pickAt(pt.x, pt.y)
      if (hit !== hoveredIdx) {
        hoveredIdx = hit
        if (pinnedIdx < 0) showInspector(hoveredIdx)
        needsDraw = true
      }
    }
    const onPointerCancel = e => {
      pointers.delete(e.pointerId)
      if (!pointers.size) { dragMode = null; ovCanvas.classList.remove('dragging'); needsDraw = true }
    }
    const onPointerUp = e => {
      const pt = localPoint(e)
      pointers.delete(e.pointerId)
      if (!dragMode) return
      if (pointers.size) { lastPtr = { ...[...pointers.values()][0] }; return }
      dragMode = null
      ovCanvas.classList.remove('dragging')
      if (!dragMoved) {
        const hit = pickAt(pt.x, pt.y)
        pinnedIdx = hit
        showInspector(pinnedIdx >= 0 ? pinnedIdx : hoveredIdx)
      }
      needsDraw = true
    }
    const onWheel = e => {
      e.preventDefault()
      targetCam = null
      const pt = localPoint(e)
      zoomAt(pt.x, pt.y, Math.exp(e.deltaY * 0.0014))
      needsDraw = true
    }

    const onContextLost = e => {
      e.preventDefault()
    }
    const onContextRestored = () => {
      if (disposed || !META) return
      initGL()
      needsColorUpload = true
      needsDraw = true
    }
    glCanvas.addEventListener('webglcontextlost', onContextLost)
    glCanvas.addEventListener('webglcontextrestored', onContextRestored)

    ovCanvas.addEventListener('contextmenu', onContextMenu)
    ovCanvas.addEventListener('mousedown', onMouseDown)
    ovCanvas.addEventListener('auxclick', onAuxClick)
    ovCanvas.addEventListener('pointerdown', onPointerDown)
    ovCanvas.addEventListener('pointermove', onPointerMove)
    ovCanvas.addEventListener('pointercancel', onPointerCancel)
    ovCanvas.addEventListener('pointerup', onPointerUp)
    ovCanvas.addEventListener('wheel', onWheel, { passive: false })

    engine = {
      setEnabledMask(mask) { curEnabledMask = mask; needsColorUpload = true; needsDraw = true },
      setColorMode(val) { curColorMode = val; needsColorUpload = true; needsDraw = true },
      setRenderMode(val) { curRenderMode = val; needsDraw = true },
      setSplitMode(val) { curSplitMode = val; needsColorUpload = true; needsDraw = true },
      setTileScale(val) { curTileScale = val; needsDraw = true },
      setPtScale(val) { curPtScale = val; needsDraw = true },
      setAutoSpin(val) { spinning = val; needsDraw = true },
      zoomBy(factor) { targetCam = { ...cam, dist: Math.max(MIN_DIST, Math.min(7.5, cam.dist * factor)) } },
      resetCamera() { targetCam = { ...homeCam } },
      unpin() { pinnedIdx = -1; showInspector(-1); needsDraw = true },
      flyToStyle(code) {
        const c = labels.find(x => x.style === code)
        if (!c) return
        spinning = false
        targetCam = { yaw: cam.yaw, pitch: 0.22, dist: 1.05, tx: c.x, ty: c.y, tz: c.z }
      },
      runSearch(raw) {
        const qRaw = raw.trim()
        if (!qRaw || !META) {
          matchedIndices = null
          searchCount = null
          needsColorUpload = true
          needsDraw = true
          return
        }
        const q = qRaw.toLowerCase()
        const isSingleChar = [...qRaw].length === 1 && qRaw.codePointAt(0) > 0x2e00
        const targetCode = isSingleChar ? `U+${qRaw.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}` : null
        const set = new Set()
        for (let i = 0; i < N; i++) {
          const r = META.meta_rows[i]
          if (targetCode) {
            if (r[0] === targetCode) set.add(i)
          } else {
            const grp = (META.groups[r[1]] || '').toLowerCase()
            const src = (META.sources[r[2]] || '').toLowerCase()
            if (grp.includes(q) || src.includes(q) || (r[0] || '').toLowerCase() === q) set.add(i)
          }
        }
        matchedIndices = set
        searchCount = set.size
        needsColorUpload = true
        needsDraw = true
      },
    }

    async function streamSheets(numSheets) {
      let loaded = 0, nextIdx = 0
      const workers = Array.from({ length: 4 }, async () => {
        while (nextIdx < numSheets && !disposed) {
          const idx = nextIdx++
          try {
            const res = await fetch(`${DATA_BASE}/sheets/sheet_${String(idx).padStart(2, '0')}.webp`, { signal: abort.signal })
            if (res.ok && !disposed) {
              const bmp = await createImageBitmap(await res.blob())
              if (disposed) { bmp.close(); return }
              sheets[idx] = bmp
            }
          } catch {
            if (disposed) return
          }
          loaded++
          if (!disposed) {
            streamProgress = t('styleSpace.streamProgress', { loaded: number(loaded), total: number(numSheets) })
            if (loaded <= 4 || loaded % 4 === 0 || loaded === numSheets) needsDraw = true
          }
        }
      })
      await Promise.all(workers)
      if (!disposed) {
        streamProgress = ''
        needsDraw = true
        if (inspectorData) drawInspectorCrop(inspectorData.index)
      }
    }

    async function boot() {
      const [metaRes, binRes] = await Promise.all([
        fetch(`${DATA_BASE}/meta.json`, { signal: abort.signal }),
        fetch(`${DATA_BASE}/points.bin`, { signal: abort.signal }),
      ])
      if (!metaRes.ok || !binRes.ok) throw new Error('Failed to load style space data')
      META = await metaRes.json()
      const buf = await binRes.arrayBuffer()
      if (disposed) return

      const m = META.meta
      N = m.count
      if (buf.byteLength < N * 16) throw new Error('Style space binary buffer truncated')

      const dv = new DataView(buf)
      posArr = new Float32Array(N * 3)
      pTrue = new Uint8Array(N)
      const fontGroups = META.groups.map(g => g.startsWith('font:') ? 1 : 0)
      isFont = Uint8Array.from(META.meta_rows, r => fontGroups[r[1]])
      pPred = new Uint8Array(N)
      pSplit = new Uint8Array(N)
      pConf = new Uint8Array(N)
      colorArr = new Float32Array(N * 4)

      for (let i = 0; i < N; i++) {
        const off = i * 16
        posArr[i * 3] = dv.getFloat32(off, true)
        posArr[i * 3 + 1] = dv.getFloat32(off + 4, true)
        posArr[i * 3 + 2] = dv.getFloat32(off + 8, true)
        pTrue[i] = dv.getUint8(off + 12)
        pPred[i] = dv.getUint8(off + 13)
        pSplit[i] = dv.getUint8(off + 14)
        pConf[i] = dv.getUint8(off + 15)
      }

      classColor = m.classes.map(c => (STYLE_PALETTE[c] || { color: '#64748b' }).color)
      classRGB = m.classes.map(c => {
        const rgb = (STYLE_PALETTE[c] || { rgb: [100, 116, 139] }).rgb
        return [rgb[0] / 255, rgb[1] / 255, rgb[2] / 255]
      })

      const bookCount = META.groups.filter(g => !g.startsWith('font:')).length
      const fontCount = META.groups.filter(g => g.startsWith('font:')).length
      subtitle = t('styleSpace.summary', {
        glyphs: number(N),
        books: number(bookCount),
        fonts: number(fontCount),
      })
      modelTitle = m.model || ''

      const counts = new Array(m.classes.length).fill(0)
      for (let i = 0; i < N; i++) counts[pTrue[i]]++
      curEnabledMask = (1 << m.classes.length) - 1
      enabledMask = curEnabledMask
      styleItems = m.classes.map((code, idx) => ({
        code,
        idx,
        color: (STYLE_PALETTE[code] || { color: '#64748b' }).color,
        count: counts[idx],
      }))

      initGL()
      rebuildColors()
      sheets = new Array(m.num_sheets)
      loading = false
      needsDraw = true
      rafId = requestAnimationFrame(tick)
      streamSheets(m.num_sheets)
    }

    boot().catch(err => {
      if (disposed || err?.name === 'AbortError') return
      console.error(err)
      errorMsg = t('styleSpace.loadFailed')
      loading = false
    })

    return () => {
      disposed = true
      abort.abort()
      cancelAnimationFrame(rafId)
      themeObserver.disconnect()
      resizeObserver.disconnect()
      darkMq.removeEventListener('change', refreshTheme)
      glCanvas.removeEventListener('webglcontextlost', onContextLost)
      glCanvas.removeEventListener('webglcontextrestored', onContextRestored)
      ovCanvas.removeEventListener('contextmenu', onContextMenu)
      ovCanvas.removeEventListener('mousedown', onMouseDown)
      ovCanvas.removeEventListener('auxclick', onAuxClick)
      ovCanvas.removeEventListener('pointerdown', onPointerDown)
      ovCanvas.removeEventListener('pointermove', onPointerMove)
      ovCanvas.removeEventListener('pointercancel', onPointerCancel)
      ovCanvas.removeEventListener('pointerup', onPointerUp)
      ovCanvas.removeEventListener('wheel', onWheel)
      for (const sh of sheets) sh?.close?.()
      if (posBuf) gl.deleteBuffer(posBuf)
      if (colBuf) gl.deleteBuffer(colBuf)
      if (vao) gl.deleteVertexArray(vao)
      if (prog) gl.deleteProgram(prog)
      engine = null
    }
  })
</script>

<Seo
  title={t('styleSpace.title')}
  description={t('styleSpace.description')}
/>

<section class="style-space-stage" bind:this={stageEl} aria-label={t('styleSpace.title')}>
  <canvas class="stage-canvas" bind:this={glCanvas}></canvas>
  <canvas class="stage-canvas stage-overlay" bind:this={ovCanvas} aria-label={t('styleSpace.canvasAria')}></canvas>

  {#if loading}
    <div class="stage-state" role="status">
      <strong>{t('styleSpace.loading')}</strong>
    </div>
  {:else if errorMsg}
    <div class="stage-state" role="alert">
      <div class="error-message"><span>{errorMsg}</span></div>
    </div>
  {/if}

  {#if streamProgress}
    <div class="hud stream-pill" role="status">{streamProgress}</div>
  {/if}

  <aside class="hud control-panel" class:collapsed={panelCollapsed}>
    <div class="panel-head">
      <div class="panel-title-wrap">
        <span class="overline">3D UMAP</span>
        <h1>{t('styleSpace.title')}</h1>
        {#if subtitle}
          <span class="panel-sub" title={modelTitle}>{subtitle}</span>
        {/if}
      </div>
      <div class="head-actions">
        <button
          type="button"
          class="tool-btn"
          class:on={autoSpin}
          aria-pressed={autoSpin}
          aria-label={t('styleSpace.autoRotate')}
          title={t('styleSpace.autoRotate')}
          onclick={toggleSpin}
        >↻</button>
        <button
          type="button"
          class="tool-btn"
          aria-expanded={!panelCollapsed}
          aria-label={panelCollapsed ? t('styleSpace.expandPanel') : t('styleSpace.collapsePanel')}
          title={panelCollapsed ? t('styleSpace.expandPanel') : t('styleSpace.collapsePanel')}
          onclick={() => { panelCollapsed = !panelCollapsed }}
        >{panelCollapsed ? '+' : '−'}</button>
      </div>
    </div>

    {#if !panelCollapsed}
      <div class="search-block">
        <div class="find space-find">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <circle cx="11" cy="11" r="7" />
            <path d="m20 20-3.5-3.5" />
          </svg>
          <input
            type="text"
            value={searchQuery}
            placeholder={t('styleSpace.searchPlaceholder')}
            aria-label={t('styleSpace.searchPlaceholder')}
            oninput={onSearchInput}
          />
          {#if searchQuery}
            <button type="button" class="find-clear" aria-label={t('styleSpace.clearSearch')} onclick={clearSearch}>×</button>
          {/if}
        </div>
        {#if searchCount !== null}
          <div class="search-meta">{t('styleSpace.matchCount', { count: number(searchCount) })}</div>
        {/if}
      </div>

      <div class="control-group">
        <div class="group-head">
          <span class="overline">{t('styleSpace.styles')}</span>
          <button type="button" class="link-action" onclick={enableAllStyles}>{t('styleSpace.selectAll')}</button>
        </div>
        <div class="style-pills">
          {#each styleItems as item (item.code)}
            {@const off = (enabledMask & (1 << item.idx)) === 0}
            <button
              type="button"
              class="style-pill"
              class:off
              aria-pressed={!off}
              title={t('styleSpace.doubleClickFly')}
              onclick={() => toggleStyle(item.idx)}
              ondblclick={() => flyToStyle(item.code)}
            >
              <span class="pill-dot" style:background={item.color}></span>
              <span>{styleLabel(item.code)}</span>
              <span class="pill-cnt">{number(item.count)}</span>
            </button>
          {/each}
        </div>
      </div>

      <div class="control-group">
        <div class="group-head"><span class="overline">{t('styleSpace.colorBy')}</span></div>
        <div class="seg-control" role="group" aria-label={t('styleSpace.colorBy')}>
          <button type="button" class:active={colorMode === 'true'} aria-pressed={colorMode === 'true'} onclick={() => setColorMode('true')}>{t('styleSpace.color.true')}</button>
          <button type="button" class:active={colorMode === 'pred'} aria-pressed={colorMode === 'pred'} onclick={() => setColorMode('pred')}>{t('styleSpace.color.pred')}</button>
          <button type="button" class:active={colorMode === 'err'} aria-pressed={colorMode === 'err'} onclick={() => setColorMode('err')}>{t('styleSpace.color.err')}</button>
          <button type="button" class:active={colorMode === 'conf'} aria-pressed={colorMode === 'conf'} onclick={() => setColorMode('conf')}>{t('styleSpace.color.conf')}</button>
        </div>
      </div>

      <div class="control-group">
        <div class="group-head"><span class="overline">{t('styleSpace.glyphDisplay')}</span></div>
        <div class="seg-control" role="group" aria-label={t('styleSpace.glyphDisplay')}>
          <button type="button" class:active={renderMode === 'auto'} aria-pressed={renderMode === 'auto'} onclick={() => setRenderMode('auto')}>{t('styleSpace.render.auto')}</button>
          <button type="button" class:active={renderMode === 'glyphs'} aria-pressed={renderMode === 'glyphs'} onclick={() => setRenderMode('glyphs')}>{t('styleSpace.render.glyphs')}</button>
          <button type="button" class:active={renderMode === 'dots'} aria-pressed={renderMode === 'dots'} onclick={() => setRenderMode('dots')}>{t('styleSpace.render.dots')}</button>
        </div>
      </div>

      <div class="control-group">
        <div class="group-head"><span class="overline">{t('styleSpace.subset')}</span></div>
        <div class="seg-control" role="group" aria-label={t('styleSpace.subset')}>
          <button type="button" class:active={splitMode === 'all'} aria-pressed={splitMode === 'all'} onclick={() => setSplitMode('all')}>{t('styleSpace.subset.all')}</button>
          <button type="button" class:active={splitMode === 'atlas'} aria-pressed={splitMode === 'atlas'} onclick={() => setSplitMode('atlas')}>{t('styleSpace.subset.atlas')}</button>
          <button type="button" class:active={splitMode === 'font'} aria-pressed={splitMode === 'font'} onclick={() => setSplitMode('font')}>{t('styleSpace.subset.font')}</button>
          <button type="button" class:active={splitMode === 'test'} aria-pressed={splitMode === 'test'} onclick={() => setSplitMode('test')}>{t('styleSpace.subset.test')}</button>
        </div>
      </div>

      <div class="sliders">
        <label class="slider-row">
          <span>{t('styleSpace.glyphSize')}</span>
          <input type="range" min="0.6" max="1.8" step="0.1" value={tileScale} oninput={onTileScaleInput} />
          <output>{tileScale.toFixed(1)}×</output>
        </label>
        <label class="slider-row">
          <span>{t('styleSpace.pointSize')}</span>
          <input type="range" min="0.5" max="2.4" step="0.1" value={ptScale} oninput={onPtScaleInput} />
          <output>{ptScale.toFixed(1)}×</output>
        </label>
      </div>
    {/if}
  </aside>

  {#if inspectorData}
    <aside class="hud point-inspector" aria-label={t('styleSpace.inspectorAria')}>
      <div class="insp-top">
        <canvas class="insp-crop" bind:this={inspCropEl} width="40" height="40"></canvas>
        <div class="insp-head">
          <div class="insp-char script-char">{inspectorData.char || '—'}</div>
          <div class="insp-code">{inspectorData.code || t('styleSpace.unencoded')}</div>
          {#if inspectorData.pinned}
            <div class="insp-pin-tag">{t('styleSpace.pinned')}</div>
          {/if}
        </div>
      </div>
      <dl class="insp-grid">
        <dt>{t('styleSpace.trueStyle')}</dt>
        <dd><span class="style-badge" style:background={inspectorData.trueColor}>{styleLabel(inspectorData.trueCode)}</span></dd>
        <dt>{t('styleSpace.predictedStyle')}</dt>
        <dd>
          <span class="style-badge" style:background={inspectorData.predColor}>{styleLabel(inspectorData.predCode)}</span>
          <span class="insp-conf" class:insp-err={inspectorData.wrong}>{inspectorData.confidence}%{inspectorData.wrong ? ' ✕' : ''}</span>
        </dd>
        <dt>{t('styleSpace.group')}</dt>
        <dd title={inspectorData.group}>{inspectorData.group}</dd>
        <dt>{t('styleSpace.source')}</dt>
        <dd title={inspectorData.source}>{inspectorData.source}</dd>
        <dt>{t('styleSpace.subset')}</dt>
        <dd>{splitLabel(inspectorData.split)}</dd>
      </dl>
      <div class="insp-actions">
        {#if inspectorData.char}
          <a href={localize(`/character/${encodeURIComponent(inspectorData.char)}`)}>{t('styleSpace.viewCharacter')} ↗</a>
        {/if}
        {#if inspectorData.pinned}
          <button type="button" onclick={unpin}>{t('styleSpace.unpin')}</button>
        {/if}
      </div>
    </aside>
  {/if}

  <div class="hud zoom-bar">
    <button type="button" class="tool-btn" aria-label={t('styleSpace.zoomOut')} title={t('styleSpace.zoomOut')} onclick={zoomOut}>−</button>
    <span class="zoom-readout">{zoomLabel}</span>
    <button type="button" class="tool-btn" aria-label={t('styleSpace.zoomIn')} title={t('styleSpace.zoomIn')} onclick={zoomIn}>+</button>
    <button type="button" class="tool-btn" aria-label={t('styleSpace.resetView')} title={t('styleSpace.resetView')} onclick={zoomReset}>⌖</button>
  </div>
</section>

<style>
  .style-space-stage {
    position: relative;
    width: 100%;
    height: calc(100dvh - 88px);
    min-height: 520px;
    overflow: hidden;
    background: var(--paper);
    color: var(--ink);
    user-select: none;
  }

  .stage-canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    display: block;
  }

  .stage-overlay {
    cursor: grab;
    touch-action: none;
  }
  .stage-overlay:global(.dragging) {
    cursor: grabbing;
  }

  .stage-state {
    position: absolute;
    inset: 0;
    z-index: 20;
    display: grid;
    place-items: center;
    background: var(--paper);
    font-size: var(--ga-text-lg);
  }

  .hud {
    position: absolute;
    z-index: 10;
    background: var(--overlay);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-lg);
    box-shadow: 0 12px 30px var(--shadow-menu);
  }

  .control-panel {
    top: var(--ga-space-4);
    left: var(--ga-space-4);
    width: min(332px, calc(100% - 32px));
    max-height: calc(100% - 32px);
    overflow-y: auto;
    padding: 14px 16px;
    display: grid;
    gap: 12px;
  }

  .panel-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }

  .panel-title-wrap {
    min-width: 0;
    display: grid;
    gap: 2px;
  }

  .panel-head h1 {
    font-size: var(--ga-text-xl);
    font-weight: 500;
    letter-spacing: -0.02em;
    line-height: 1.25;
  }

  .panel-sub {
    font-size: var(--ga-text-sm);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .head-actions {
    display: flex;
    gap: 6px;
    flex-shrink: 0;
  }

  .tool-btn {
    width: 30px;
    height: 30px;
    padding: 0;
    display: inline-grid;
    place-items: center;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-md);
    background: var(--surface);
    color: var(--ink);
    font-size: 14px;
    line-height: 1;
  }
  .tool-btn:hover {
    border-color: var(--line-strong);
  }
  .tool-btn.on {
    border-color: var(--accent);
    background: var(--accent-light);
    color: var(--accent);
  }

  .search-block {
    display: grid;
    gap: 4px;
  }

  .space-find {
    min-width: 0;
    width: 100%;
    padding: 0 9px;
  }
  .space-find input {
    padding: 7px 0;
    font-size: var(--ga-text-md);
  }

  .search-meta {
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .control-group {
    display: grid;
    gap: 6px;
  }

  .group-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .link-action {
    border: 0;
    background: transparent;
    padding: 0;
    color: var(--accent);
    font-size: var(--ga-text-sm);
  }
  .link-action:hover {
    text-decoration: underline;
    text-underline-offset: 2px;
  }

  .style-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 5px;
  }

  .style-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4px 8px;
    border-radius: var(--ga-radius-full);
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--ga-text-md);
    line-height: 1.2;
    transition: opacity 0.12s, border-color 0.12s;
  }
  .style-pill:hover {
    border-color: var(--line-strong);
  }
  .style-pill.off {
    opacity: 0.36;
  }

  .pill-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex: none;
  }

  .pill-cnt {
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .seg-control {
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: 1fr;
    gap: 2px;
    padding: 2px;
    border: 1px solid var(--line);
    border-radius: var(--ga-radius-sm);
    background: var(--surface-sunken);
  }

  .seg-control button {
    border: 0;
    background: transparent;
    color: var(--muted);
    padding: 5px 6px;
    border-radius: var(--ga-radius-xs);
    font-size: var(--ga-text-sm);
    white-space: nowrap;
  }
  .seg-control button:hover {
    color: var(--ink);
  }
  .seg-control button.active {
    background: var(--surface);
    color: var(--ink);
    box-shadow: 0 1px 2px var(--shadow-soft);
  }

  .sliders {
    display: grid;
    gap: 6px;
  }

  .slider-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: var(--ga-text-sm);
    color: var(--muted);
  }

  .slider-row input[type='range'] {
    flex: 1;
    padding: 0;
    border: 0;
    background: transparent;
    accent-color: var(--accent);
    cursor: pointer;
  }

  .slider-row output {
    min-width: 34px;
    text-align: right;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    font-variant-numeric: tabular-nums;
    color: var(--ink);
  }

  .stream-pill {
    bottom: var(--ga-space-4);
    left: 50%;
    transform: translateX(-50%);
    padding: 5px 12px;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }

  .zoom-bar {
    bottom: var(--ga-space-4);
    right: var(--ga-space-4);
    padding: 6px 8px;
    display: flex;
    align-items: center;
    gap: 5px;
  }

  .zoom-readout {
    min-width: 44px;
    text-align: center;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    font-variant-numeric: tabular-nums;
    color: var(--muted);
  }

  .point-inspector {
    top: var(--ga-space-4);
    right: var(--ga-space-4);
    width: 276px;
    padding: 14px;
    display: grid;
    gap: 12px;
  }

  .insp-top {
    display: flex;
    gap: 12px;
    align-items: center;
  }

  .insp-crop {
    width: 76px;
    height: 76px;
    border-radius: var(--ga-radius-sm);
    border: 1px solid var(--line);
    background: var(--scan-paper);
    flex: none;
  }

  :global(html[data-ink='bw']) .insp-crop {
    filter: grayscale(1) contrast(1.05);
  }

  .insp-head {
    min-width: 0;
    display: grid;
    gap: 2px;
  }

  .insp-char {
    font-size: 34px;
    line-height: 1.1;
  }

  .insp-code {
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    color: var(--muted);
  }

  .insp-pin-tag {
    font-size: var(--ga-text-xs);
    color: var(--accent);
    font-weight: 500;
  }

  .insp-grid {
    margin: 0;
    padding-top: 10px;
    border-top: 1px solid var(--line);
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 5px 10px;
    font-size: var(--ga-text-md);
    align-items: center;
  }

  .insp-grid dt {
    color: var(--muted);
    font-size: var(--ga-text-sm);
  }

  .insp-grid dd {
    margin: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .style-badge {
    display: inline-flex;
    align-items: center;
    padding: 2px 7px;
    border-radius: var(--ga-radius-full);
    font-size: var(--ga-text-xs);
    font-weight: 500;
    color: var(--on-color);
    line-height: 1.2;
  }

  .insp-conf {
    margin-left: 4px;
    font-family: var(--ga-font-mono);
    font-size: var(--ga-text-xs);
    font-variant-numeric: tabular-nums;
  }

  .insp-err {
    color: var(--wrong);
    font-weight: 600;
  }

  .insp-actions {
    display: flex;
    gap: 6px;
  }

  .insp-actions a,
  .insp-actions button {
    flex: 1;
    text-align: center;
    padding: 7px 10px;
    border-radius: var(--ga-radius-md);
    border: 1px solid var(--line);
    background: var(--surface);
    color: var(--ink);
    font-size: var(--ga-text-sm);
  }

  .insp-actions a:hover,
  .insp-actions button:hover {
    border-color: var(--line-strong);
  }

  @media (max-width: 700px) {
    .style-space-stage {
      height: calc(100dvh - 72px);
      min-height: 440px;
    }

    .control-panel {
      top: 10px;
      left: 10px;
      width: min(312px, calc(100% - 20px));
      max-height: calc(100% - 64px);
    }

    .point-inspector {
      top: auto;
      bottom: 58px;
      right: 10px;
      left: 10px;
      width: auto;
    }

    .zoom-bar {
      bottom: 10px;
      right: 10px;
    }
  }
</style>
