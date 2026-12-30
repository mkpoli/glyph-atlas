#!/usr/bin/env bun
/**
 * Shared scaffolding for the tools that need a running service: a fixture dataset, the review
 * service over it, the page server in front of that, and a way to read back the events it recorded.
 *
 * `tools/check.mjs`, `tools/browser-check.mjs` and `tools/shots.mjs` all boot through here, so they
 * run against the same dataset and the same commands.
 */

import { Database } from 'bun:sqlite'
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

export const HERE = import.meta.dir
export const ROOT = resolve(HERE, '..', '..', '..')
export const APP = join(ROOT, 'apps', 'review')

const FOLDER = 'atlas-review-', OWNER = '.owner'
/** Whether the process that made a folder still runs: its pid and the time it started, which a later process of the same pid does not share. */
const started = pid => { try { return readFileSync(`/proc/${pid}/stat`, 'utf8').replace(/^.*\) /s, '').split(' ')[19] } catch { return null } }
/** Whether a process can still write; one that ended and nobody has waited for cannot. */
const running = pid => { try { return !/^.*\) [ZX] /s.test(readFileSync(`/proc/${pid}/stat`, 'utf8')) } catch { return false } }
/** Removes the folders of checks that were killed before they removed their own (one of a run still going, or kept with
 *  `--keep`, stays; so does a folder no check signed). */
export function sweep(parent = tmpdir()) {
  for (const name of readdirSync(parent).filter(name => name.startsWith(FOLDER))) {
    let owner
    try { owner = JSON.parse(readFileSync(join(parent, name, OWNER), 'utf8')) } catch { continue }
    if (!owner.keep && (owner.started === null || started(owner.pid) !== owner.started)) rmSync(join(parent, name), { recursive: true, force: true })
  }
}
/** A folder for one run, signed by this process, which removes it when it ends or is told to; the next run removes it
 *  where this one is killed outright. */
export function folder({ keep = false, parent = tmpdir() } = {}) {
  sweep(parent)
  const directory = mkdtempSync(join(parent, FOLDER))
  writeFileSync(join(directory, OWNER), JSON.stringify({ pid: process.pid, started: started(process.pid), keep }))
  if (!keep) {
    process.on('exit', () => rmSync(directory, { recursive: true, force: true }))
    // A handler takes the signal's own ending away, so it ends the run as the signal would have.
    for (const [signal, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]]) process.once(signal, () => process.exit(code))
  }
  return directory
}

/** The command-line options the three tools share. */
export function options(argv = process.argv.slice(2)) {
  const value = (name, fallback = null) => {
    const index = argv.indexOf(`--${name}`)
    if (index >= 0 && argv[index + 1] && !argv[index + 1].startsWith('--')) return argv[index + 1]
    return fallback
  }
  const keep = argv.includes('--keep')
  return {
    keep,
    python: value('python', join(ROOT, '.venv', 'bin', 'python')),
    port: Number(value('port', '0')),
    directory: resolve(value('directory') ?? folder({ keep })),
    external: value('server', null),
    // With `--server`, the review service the page server at that address forwards to.
    externalApi: value('api', null),
    headless: value('chrome', null),
  }
}

/** The Chromium of the Playwright cache, newest first; `--chrome` overrides it. */
export function chromePath(explicit = null) {
  if (explicit) return explicit
  const candidates = []
  const cache = join(process.env.HOME ?? '/root', '.cache', 'ms-playwright')
  if (existsSync(cache)) {
    for (const entry of new Bun.Glob('chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell').scanSync(cache)) {
      candidates.push(join(cache, entry))
    }
    for (const entry of new Bun.Glob('chromium-*/chrome-linux64/chrome').scanSync(cache)) {
      candidates.push(join(cache, entry))
    }
  }
  for (const path of ['/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/google-chrome']) {
    if (existsSync(path)) candidates.push(path)
  }
  const sorted = candidates
    .filter((path) => existsSync(path))
    .sort((a, b) => {
      const version = (path) => Number(/(\d{3,})/.exec(path)?.[1] ?? 0) + (path.includes('headless_shell') ? 100000 : 0)
      return version(b) - version(a)
    })
  return sorted[0] ?? null
}

/** Build the fixture dataset and start the service over it. */
export async function boot(config) {
  // Let the kernel select free ports; an explicit occupied port must fail before a test can
  // accidentally attach to an older fixture server.
  const free = (port = 0) => { const probe = Bun.listen({ hostname: '127.0.0.1', port, socket: { data() {} } }); const chosen = probe.port; probe.stop(true); return chosen }
  let webPort = 0
  if (!config.external) { config.port = free(config.port); webPort = free() }
  const api = config.external ? (config.externalApi ?? config.external).replace(/\/$/, '') : `http://127.0.0.1:${config.port}`
  const base = config.external ? config.external.replace(/\/$/, '') : `http://127.0.0.1:${webPort}`
  let fixture = null
  let build = null
  let server = null
  let web = null
  const log = []
  // What writes in the folder goes before it, however the run ends.
  process.prependListener('exit', () => {
    const left = [build, web, server].filter(child => child && child.exitCode === null && !child.signalCode)
    for (const child of left) child.kill('SIGKILL')
    for (let tries = 0; tries < 200 && left.some(child => running(child.pid)); tries++) Bun.sleepSync(5)
  })

  if (!config.external) {
    // A dataset directory that a previous run left behind would carry its reviewed state in
    // `review.sqlite`, and the queue would answer with what that run already reviewed.
    for (const stale of ['review.sqlite', 'review.sqlite-wal', 'review.sqlite-shm', 'reviews.jsonl']) {
      rmSync(join(config.directory, stale), { force: true })
    }
    build = Bun.spawn([config.python, join(HERE, 'fixture.py'), config.directory], {
      stdout: 'pipe',
      stderr: 'pipe',
    })
    const [out, err, code] = await Promise.all([
      new Response(build.stdout).text(),
      new Response(build.stderr).text(),
      build.exited,
    ])
    if (code !== 0) throw new Error(`fixture.py failed (${code}): ${err.trim()}`)
    fixture = JSON.parse(out.trim().split('\n').pop())

    server = Bun.spawn(
      [config.python, '-m', 'glyph_atlas.cli', 'review', 'serve', config.directory, '--port', String(config.port)],
      {
        cwd: ROOT,
        env: {
          ...process.env,
          GLYPH_ATLAS_CACHE: join(config.directory, 'cache'),
          PYTHONPATH: join(ROOT, 'src'),
          ATLAS_OCR_MODEL_DIR: join(config.directory, 'models'),
          ATLAS_CLASSIFIER_MODEL: join(config.directory, 'no-classifier.onnx'),
        },
        stdout: 'pipe',
        stderr: 'pipe',
      },
    )
    for (const stream of [server.stdout, server.stderr]) {
      ;(async () => {
        for await (const chunk of stream) log.push(new TextDecoder().decode(chunk))
      })()
    }
    const deadline = Date.now() + 45000
    let up = false
    while (Date.now() < deadline && !up) {
      if (server.exitCode !== null) throw new Error(`the service exited with ${server.exitCode}:\n${log.join('')}`)
      try {
        up = (await fetch(`${api}/documents`)).status === 200
      } catch {
        /* not up yet */
      }
      if (!up) await Bun.sleep(200)
    }
    if (!up) throw new Error(`the service did not answer on ${api} within 45 s:\n${log.join('')}`)

    // The service reads its reference tables at the first character asked for, some ten seconds in which
    // it answers nothing else. They are read here, so that no check waits for them behind a save.
    for (const path of ['/layers/characters/U%2B3042?expand=none', '/layers/structures?c=%E3%81%82']) {
      const answer = await fetch(api + path, { signal: AbortSignal.timeout(120000) })
      if (!answer.ok) throw new Error(`the service answered ${path} with ${answer.status}`)
      await answer.arrayBuffer()
    }

    // The page server renders the interface and forwards API paths to the service. It serves the
    // last build of `apps/review`, so a check runs against what `bun run build` produced.
    if (!existsSync(join(APP, '.svelte-kit', 'output'))) throw new Error('apps/review has no build; run `bun run build` there first')
    // Vite itself: killed outright, `bunx` would leave it running.
    web = Bun.spawn([join(APP, 'node_modules', '.bin', 'vite'), 'preview', '--port', String(webPort), '--strictPort', '--host', '127.0.0.1'], {
      // Workers AI and Vectorize are billed and answer only over the network, so the checks leave them out.
      cwd: APP, env: { ...process.env, ATLAS_REVIEW_API: api, ATLAS_REMOTE_BINDINGS: 'off' }, stdout: 'pipe', stderr: 'pipe',
    })
    for (const stream of [web.stdout, web.stderr]) {
      ;(async () => {
        for await (const chunk of stream) log.push(new TextDecoder().decode(chunk))
      })()
    }
    const ready = Date.now() + 45000
    let serving = false
    while (Date.now() < ready && !serving) {
      if (web.exitCode !== null) throw new Error(`the page server exited with ${web.exitCode}:\n${log.join('')}`)
      try { serving = (await fetch(`${base}/atlas?purpose=browse&limit=1`)).status === 200 } catch { /* not up yet */ }
      if (!serving) await Bun.sleep(200)
    }
    if (!serving) throw new Error(`the page server did not answer on ${base} within 45 s:\n${log.join('')}`)
  }

  return {
    base,
    api,
    fixture,
    log,
    async stop({ keep = false } = {}) {
      for (const child of [web, server]) {
        if (!child || child.exitCode !== null) continue
        child.kill()
        const deadline = setTimeout(() => { if (child.exitCode === null) child.kill('SIGKILL') }, 5000)
        try { await child.exited } finally { clearTimeout(deadline) }
      }
      if (!keep && !config.external) rmSync(config.directory, { recursive: true, force: true })
    },
  }
}

/** Read-only connections wait for the service's writes instead of failing with `database is locked`. */
function reader(directory) {
  const database = new Database(join(directory, 'review.sqlite'), { readonly: true })
  database.exec('PRAGMA busy_timeout = 5000')
  return database
}

/** The events the service recorded, oldest first, with the JSON columns parsed. */
export function events(directory) {
  const database = reader(directory)
  try {
    return database
      .query(
        'SELECT id, target_type, target_id, field, old, new, role, actor, evidence, client_id, ' +
          'idempotency_key, result FROM events ORDER BY seq',
      )
      .all()
      .map((row) => ({
        ...row,
        old: row.old ? JSON.parse(row.old) : null,
        new: row.new ? JSON.parse(row.new) : null,
      }))
  } finally {
    database.close()
  }
}

/** The unit rows of the store, active or not, keyed by id. */
export function units(directory) {
  const database = reader(directory)
  try {
    return Object.fromEntries(
      database
        .query('SELECT id, active, data FROM units')
        .all()
        .map((row) => [row.id, { ...JSON.parse(row.data), active: Boolean(row.active) }]),
    )
  } finally {
    database.close()
  }
}
