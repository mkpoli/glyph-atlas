import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { SECONDARY_NAV_GROUPS, SECONDARY_NAV_ITEMS, isSecondarySection } from '../src/lib/navigation.js'

const here = path.dirname(fileURLToPath(import.meta.url))
const root = path.resolve(here, '..')
const en = JSON.parse(fs.readFileSync(path.join(root, 'src/locales/en.json'), 'utf8'))

const seen = new Set()
for (const group of SECONDARY_NAV_GROUPS) {
  assert.ok(en[group.labelKey], `missing en.json key for group ${group.labelKey}`)
  assert.ok(group.items.length > 0, `group ${group.id} should not be empty`)
  for (const item of group.items) {
    assert.ok(!seen.has(item.path), `duplicate path ${item.path}`)
    seen.add(item.path)
    assert.ok(en[item.labelKey], `missing en.json key for item ${item.labelKey}`)
    const routeFile = path.join(root, 'src/routes/[lang=locale]', item.path.replace(/^\//, ''), '+page.svelte')
    assert.ok(fs.existsSync(routeFile), `route missing for ${item.path}: ${routeFile}`)
    assert.equal(isSecondarySection(item.path), true)
    assert.equal(isSecondarySection(`${item.path}/sub`), true)
  }
}

assert.equal(seen.size, SECONDARY_NAV_ITEMS.length)
for (const primary of ['/', '/forms', '/graphemes', '/books', '/roadmap', '/stemma', '/flagged', '/favourites', '/review']) {
  assert.equal(isSecondarySection(primary), false, `${primary} should not be in secondary nav`)
}

console.log(`navigation.test.mjs: ${SECONDARY_NAV_ITEMS.length} secondary destinations verified`)
