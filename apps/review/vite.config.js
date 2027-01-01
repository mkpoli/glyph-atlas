import { createHash } from 'node:crypto'
import { cpSync, createReadStream, existsSync, linkSync, mkdirSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { sveltekit } from '@sveltejs/kit/vite'
import { defineConfig } from 'vite'

// The image search fetches the onnxruntime-web WebAssembly of the version it bundles, from R2.
const ort = JSON.parse(readFileSync(new URL('./node_modules/onnxruntime-web/package.json', import.meta.url), 'utf8'))

// The bundle names its WebAssembly with `new URL(..., import.meta.url)`, which Vite would copy into the
// static assets; at 27 MB it is over what a Workers asset may be. The page hands the runtime the bytes
// it downloaded (`env.wasm.wasmBinary`), so that URL is never fetched and is left unresolved here.
const externalWasm = {
  name: 'onnxruntime-external-wasm',
  enforce: 'pre',
  transform(code, id) {
    if (!id.includes('/onnxruntime-web/dist/')) return null
    return code.replaceAll(/new URL\(("ort-wasm[\w.-]*\.wasm"),import\.meta\.url\)/g, 'new URL($1,self.location.href)')
  },
}

// han-compose's bundled outline files (Bopomofo, Tangut, Small Seal, Jurchen, Shuishu, New Korean,
// palette parts, custom forms, and Unicode fallback shards): emitted as static assets in the client
// build and served under `/composer-data/` in dev, then passed to the worker via `loaders`.
const COMPOSER_DATA = fileURLToPath(new URL('./node_modules/han-compose/data/', import.meta.url))
const HOST_OUTLINES_PATH = fileURLToPath(new URL('./src/lib/hostOutlines.json.gz', import.meta.url))
const HOST_OUTLINES_KEY = 'host/outlines.json.gz'
const COMPOSER_OUTLINES = [
  ...['tangut', 'bopomofo', 'new-korean', 'small-seal', 'shuishu', 'jurchen', 'palette'].map(name => `sources/${name}/outlines.json.gz`),
  'numbered-sans-outlines.json.gz',
  'custom-forms.json.gz',
  HOST_OUTLINES_KEY,
  ...readdirSync(join(COMPOSER_DATA, 'unicode/outlines')).map(file => `unicode/outlines/${file}`),
]
const outlineFile = name => name === HOST_OUTLINES_KEY ? HOST_OUTLINES_PATH : join(COMPOSER_DATA, name)
const COMPOSER_SET = new Set(COMPOSER_OUTLINES)
const COMPOSER_MODULE = '\0composer-outlines'
const COMPOSER_PREFIX = '/composer-data/'

function composerOutlines() {
  let linked = false
  return {
    name: 'composer-outlines',
    resolveId: id => id === 'composer-outlines' ? COMPOSER_MODULE : null,
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const path = decodeURIComponent((request.url ?? '').split('?')[0])
        if (!path.startsWith(COMPOSER_PREFIX)) return next()
        const name = path.slice(COMPOSER_PREFIX.length)
        if (!COMPOSER_SET.has(name)) return next()
        response.setHeader('content-type', 'application/octet-stream')
        response.end(readFileSync(outlineFile(name)))
      })
    },
    load(id) {
      if (id !== COMPOSER_MODULE) return null
      return `export default ${JSON.stringify(Object.fromEntries(COMPOSER_OUTLINES.map(path => [path, `${COMPOSER_PREFIX}${path}`])))}`
    },
    writeBundle(options) {
      if (linked || this.environment?.name !== 'client' || !options.dir) return
      linked = true
      for (const path of COMPOSER_OUTLINES) {
        const dest = join(options.dir, 'composer-data', path)
        mkdirSync(dirname(dest), { recursive: true })
        rmSync(dest, { force: true })
        try { linkSync(outlineFile(path), dest) } catch { cpSync(outlineFile(path), dest) }
      }
    },
  }
}

// Each kanji's Japanese readings, the inverse of `data/vocab/kanji-readings.json` (Unihan kJapanese, in
// hiragana): emitted as KANJI_SHARDS static files by code point, so the reading editor reads the one or two a run needs.
const KANJI_READINGS = fileURLToPath(new URL('../../data/vocab/kanji-readings.json', import.meta.url))
const KANJI_SHARDS = 64, KANJI_PREFIX = '/kanji-readings/', KANJI_MODULE = '\0kanji-readings'
function kanjiShards() {
  const shards = Array.from({ length: KANJI_SHARDS }, () => ({}))
  for (const [reading, kanji] of Object.entries(JSON.parse(readFileSync(KANJI_READINGS, 'utf8')).readings))
    for (const char of new Set(kanji)) (shards[char.codePointAt(0) % KANJI_SHARDS][char] ??= []).push(reading)
  for (const shard of shards) for (const char in shard) shard[char] = [...new Set(shard[char])].sort((a, b) => a.localeCompare(b, 'ja'))
  return shards.map(shard => JSON.stringify(shard))
}
function kanjiReadings() {
  let shards = null, emitted = false
  const built = () => shards ??= kanjiShards()
  return {
    name: 'kanji-readings',
    resolveId: id => id === 'kanji-readings' ? KANJI_MODULE : null,
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const found = /^\/kanji-readings\/(0|[1-9]\d*)\.json$/.exec((request.url ?? '').split('?')[0]), n = found ? Number(found[1]) : -1
        if (n < 0 || n >= KANJI_SHARDS) return next()
        response.setHeader('content-type', 'application/json')
        response.end(built()[n])
      })
    },
    load(id) {
      if (id !== KANJI_MODULE) return null
      if (!emitted && this.environment?.name === 'client' && this.meta && !this.meta.watchMode) {
        emitted = true
        built().forEach((source, n) => this.emitFile({ type: 'asset', fileName: `kanji-readings/${n}.json`, source }))
      }
      return `export const SHARDS = ${KANJI_SHARDS}, PREFIX = ${JSON.stringify(KANJI_PREFIX)}`
    },
  }
}

const HAN2IDS_FILES = new Set(['itos.json', 'encoder-int8.onnx', 'decoder-int8.onnx'])
const ORT_WASM_DIR = fileURLToPath(new URL('./node_modules/onnxruntime-web/dist/', import.meta.url))
function han2idsDevAssets() {
  const modelDirs = [
    process.env.HAN2IDS_MODELS_DIR,
    fileURLToPath(new URL('../../../han2ids/demo/static/models/', import.meta.url)),
    fileURLToPath(new URL('../../../han2ids/build/onnx/', import.meta.url)),
    fileURLToPath(new URL('../../../../han2ids/demo/static/models/', import.meta.url)),
    fileURLToPath(new URL('../../../../han2ids/build/onnx/', import.meta.url)),
  ].filter(Boolean)
  const attach = middlewares => {
    middlewares.use('/atlas/han2ids/models', async (request, response, next) => {
      const name = decodeURIComponent((request.url ?? '').split('?')[0].replace(/^\//, ''))
      if (!HAN2IDS_FILES.has(name)) return next()
      for (const dir of modelDirs) {
        const file = join(dir, name)
        if (existsSync(file) && statSync(file).isFile()) {
          const data = readFileSync(file)
          response.setHeader('content-type', name.endsWith('.json') ? 'application/json; charset=utf-8' : 'application/octet-stream')
          response.setHeader('content-length', String(data.byteLength))
          response.end(data)
          return
        }
      }
      try {
        const upstream = await fetch(`https://ids.mkpo.li/ocr/models/${name}`)
        if (!upstream.ok) { response.statusCode = upstream.status; response.end(); return }
        const data = Buffer.from(await upstream.arrayBuffer())
        response.setHeader('content-type', upstream.headers.get('content-type') || 'application/octet-stream')
        response.setHeader('content-length', String(data.byteLength))
        response.end(data)
      } catch { response.statusCode = 502; response.end() }
    })
    middlewares.use('/atlas/similar/files/runtime', (request, response, next) => {
      const path = decodeURIComponent((request.url ?? '').split('?')[0])
      const match = /^\/onnxruntime-web-[^/]+\/(ort-wasm[\w.-]*\.wasm)$/.exec(path)
      if (!match) return next()
      const file = join(ORT_WASM_DIR, match[1])
      if (!existsSync(file)) return next()
      const data = readFileSync(file)
      response.setHeader('content-type', 'application/wasm')
      response.setHeader('content-length', String(data.byteLength))
      response.end(data)
    })
  }
  return {
    name: 'han2ids-dev-assets',
    configureServer(server) { attach(server.middlewares) },
    configurePreviewServer(server) { attach(server.middlewares) },
  }
}

// The cutter's models, served in development from the local folder `CUTTER_MODELS_DIR`. The live site serves them
// from its bucket. Worker files carry the header that `_headers` gives them there.
const WORKER_FILE = /^\/_app\/immutable\/(workers\/|assets\/pdf\.worker)|\/src\/lib\/.*worker\.js$|\/node_modules\/.*(pdf\.worker|onnxruntime)/i
function cutterDevAssets() {
  const folder = process.env.CUTTER_MODELS_DIR
  const attach = server => {
    server.middlewares.use((request, response, next) => {
      if (WORKER_FILE.test((request.url ?? '').split('?')[0])) response.setHeader('cross-origin-embedder-policy', 'credentialless')
      next()
    })
    if (folder) server.middlewares.use('/atlas/similar/files/cutter', (request, response, next) => {
      const name = /^\/[0-9a-f]{16}\/((?:detector|classifier)\.onnx)$/.exec(request.url ?? '')?.[1]
      if (!name || !existsSync(join(folder, name))) return next()
      response.setHeader('content-type', 'application/octet-stream')
      response.setHeader('content-length', String(statSync(join(folder, name)).size))
      createReadStream(join(folder, name)).pipe(response)
    })
  }
  return { name: 'cutter-dev-assets', configureServer(server) { attach(server) }, configurePreviewServer(server) { attach(server) } }
}

// Each non-English locale catalogue (`src/locales/<tag>.json`), split into small content-hashed
// JSON shards (~20–27 KB raw, ~7–9 KB compressed) so slow or lossy connections fetch and retry
// small static files instead of one monolithic ~100 KB JS chunk.
const LOCALES_DIR = fileURLToPath(new URL('./src/locales/', import.meta.url))
const LOCALE_SHARDS = 4, LOCALE_PREFIX = '/locale-shards/', LOCALE_MODULE = '\0locale-shards'
function buildLocaleShards() {
  const byTag = {}, files = new Map()
  for (const name of readdirSync(LOCALES_DIR).filter(f => f.endsWith('.json') && f !== 'en.json').sort()) {
    const tag = name.slice(0, -5)
    const { '@locale': _meta, ...messages } = JSON.parse(readFileSync(join(LOCALES_DIR, name), 'utf8'))
    const buckets = Array.from({ length: LOCALE_SHARDS }, () => ({ data: {}, bytes: 0 }))
    for (const [key, value] of Object.entries(messages)) {
      let lightest = buckets[0]
      for (const b of buckets) if (b.bytes < lightest.bytes) lightest = b
      lightest.data[key] = value
      lightest.bytes += Buffer.byteLength(key) + Buffer.byteLength(String(value)) + 6
    }
    byTag[tag] = buckets.map((bucket, n) => {
      const source = JSON.stringify(bucket.data)
      const hash = createHash('sha256').update(source).digest('hex').slice(0, 8)
      const fileName = `locale-shards/${tag}.${n}.${hash}.json`
      files.set(`/${fileName}`, source)
      return { fileName, url: `/${fileName}`, source }
    })
  }
  return { byTag, files }
}
function localeShards() {
  let cache = null, emitted = false
  const built = () => cache ??= buildLocaleShards()
  return {
    name: 'locale-shards',
    resolveId: id => id === 'locale-shards' ? LOCALE_MODULE : null,
    handleHotUpdate({ file, server }) {
      if (!file.startsWith(LOCALES_DIR) || !file.endsWith('.json')) return
      cache = null
      const mod = server.moduleGraph.getModuleById(LOCALE_MODULE)
      if (mod) server.moduleGraph.invalidateModule(mod)
    },
    configureServer(server) {
      server.middlewares.use((request, response, next) => {
        const path = (request.url ?? '').split('?')[0]
        if (!path.startsWith(LOCALE_PREFIX)) return next()
        const source = built().files.get(path)
        if (!source) return next()
        response.setHeader('content-type', 'application/json; charset=utf-8')
        response.end(source)
      })
    },
    load(id) {
      if (id !== LOCALE_MODULE) return null
      if (this.environment?.name !== 'client') return 'export const SHARDS = {}'
      const { byTag } = built()
      if (!emitted && this.meta && !this.meta.watchMode) {
        emitted = true
        for (const list of Object.values(byTag))
          for (const shard of list) this.emitFile({ type: 'asset', fileName: shard.fileName, source: shard.source })
      }
      const urls = Object.fromEntries(Object.entries(byTag).map(([tag, list]) => [tag, list.map(s => s.url)]))
      return `export const SHARDS = ${JSON.stringify(urls)}`
    },
  }
}

// The site's typefaces (Atlas Sans and Serif with their figure faces, Sealie) are kept in R2 and served
// by the Worker under /atlas/fonts/<version>/. A local server has no R2, so it takes them from the
// deployed site and keeps them on disk, shared by every checkout: a version's files never change.
// ATLAS_FONTS_ORIGIN names another site, or `none` to pass these paths on as any other API path.
const FONTS_PATH = /^\/atlas\/fonts\/[0-9a-f]+(?:\/[\w-]+)+\.(woff2|css|json|txt)$/
const FONT_TYPES = { woff2: 'font/woff2', css: 'text/css; charset=utf-8', json: 'application/json', txt: 'text/plain; charset=utf-8' }

function siteFonts() {
  const origin = (process.env.ATLAS_FONTS_ORIGIN ?? 'https://glyphatlas.org').replace(/\/$/, '')
  const kept = join(process.env.XDG_CACHE_HOME || join(homedir(), '.cache'), 'glyph-atlas', 'atlas-fonts')
  const loading = new Map()
  const load = async path => {
    const file = join(kept, path.slice('/atlas/fonts/'.length))
    if (existsSync(file)) return readFileSync(file)
    // Only a 404 means the version lacks the file; any other failure is passed on as one, to be asked again.
    const answer = await fetch(origin + path, { signal: AbortSignal.timeout(20000) })
    if (answer.status === 404) return null
    if (!answer.ok) throw new Error(`${origin}${path} answered ${answer.status}`)
    const bytes = Buffer.from(await answer.arrayBuffer())
    const part = `${file}.${process.pid}.part`
    try {
      mkdirSync(dirname(file), { recursive: true })
      writeFileSync(part, bytes)
      renameSync(part, file)
    } catch {
      rmSync(part, { force: true })
    }
    return bytes
  }
  const serve = (request, response, next) => {
    const path = (request.url ?? '').split('?')[0]
    const type = path.match(FONTS_PATH)?.[1]
    if (origin === 'none' || !type) return next()
    if (!loading.has(path)) loading.set(path, load(path).finally(() => loading.delete(path)))
    loading.get(path).then(bytes => {
      if (!bytes) { response.statusCode = 404; response.end(); return }
      response.setHeader('content-type', FONT_TYPES[type])
      response.setHeader('cache-control', 'public, max-age=31536000, immutable')
      response.end(bytes)
    }, () => { response.statusCode = 502; response.end() })
  }
  return { name: 'site-fonts', configureServer: server => { server.middlewares.use(serve) }, configurePreviewServer: server => { server.middlewares.use(serve) } }
}

// /style-space's data (meta.json, points.bin, sheets/sheet_XX.webp) is stored in R2 under
// style-space/ and served by the Worker at /atlas/style-space/. Locally, serve from STYLE_SPACE_DIR
// (or the local show page folder if present), falling back to the deployed site.
const STYLE_SPACE_PATH = /^\/atlas\/style-space\/[0-9a-f]{12}\/(meta\.json|points\.bin|sheets\/sheet_\d{2,3}\.webp)$/
const STYLE_SPACE_TYPES = { json: 'application/json; charset=utf-8', bin: 'application/octet-stream', webp: 'image/webp' }

function styleSpaceAssets() {
  const origin = (process.env.ATLAS_STYLE_SPACE_ORIGIN ?? process.env.ATLAS_FONTS_ORIGIN ?? 'https://glyphatlas.org').replace(/\/$/, '')
  const localDir = process.env.STYLE_SPACE_DIR || join(homedir(), '.local', 'share', 'show', 'pages', 'glyph-style-latent-3d')
  const serve = (request, response, next) => {
    const path = (request.url ?? '').split('?')[0]
    const match = path.match(STYLE_SPACE_PATH)
    if (!match) return next()
    const rel = match[1]
    const type = STYLE_SPACE_TYPES[rel.split('.').pop()] ?? 'application/octet-stream'
    const localFile = join(localDir, rel)
    if (existsSync(localFile)) {
      response.setHeader('content-type', type)
      response.setHeader('cache-control', 'public, max-age=3600')
      response.end(readFileSync(localFile))
      return
    }
    if (origin === 'none') return next()
    fetch(origin + path, { signal: AbortSignal.timeout(20000) }).then(async answer => {
      if (!answer.ok) { response.statusCode = answer.status; response.end(); return }
      response.setHeader('content-type', type)
      response.setHeader('cache-control', 'public, max-age=3600')
      response.end(Buffer.from(await answer.arrayBuffer()))
    }).catch(() => { if (!response.writableEnded) { response.statusCode = 502; response.end() } })
  }
  return { name: 'style-space-assets', configureServer: server => { server.middlewares.use(serve) }, configurePreviewServer: server => { server.middlewares.use(serve) } }
}

export default defineConfig({
  plugins: [externalWasm, siteFonts(), styleSpaceAssets(), composerOutlines(), kanjiReadings(), localeShards(), han2idsDevAssets(), cutterDevAssets(), sveltekit()],
  define: { __ORT_VERSION__: JSON.stringify(ort.version) },
  build: {
    target: 'es2022',
    sourcemap: false,
    assetsInlineLimit: filePath => filePath.includes('/ids-input/') ? false : undefined,
  },
  optimizeDeps: { exclude: ['ids-input', 'han-compose'] },
  worker: { format: 'es', plugins: () => [externalWasm] },
  server: { port: 5173, strictPort: true },
})
