import { describe, expect, it } from 'bun:test'
import { buildBookImagesZip, buildZip, crc32 } from './bookZip.js'

describe('bookZip', () => {
  it('computes standard IEEE CRC-32', () => {
    expect(crc32(new TextEncoder().encode('123456789'))).toBe(0xcbf43926)
  })

  it('builds a valid STORE-mode ZIP archive with UTF-8 filenames', async () => {
    const data = new TextEncoder().encode('hello 廣韻')
    const blob = buildZip([
      { name: 'index.tsv', data },
      { name: 'crops/abc.webp', data: new Uint8Array([0x52, 0x49, 0x46, 0x46]) },
    ])
    const buf = new Uint8Array(await blob.arrayBuffer())
    const view = new DataView(buf.buffer)
    // Local file header signature
    expect(view.getUint32(0, true)).toBe(0x04034b50)
    // EOCD signature at end of archive
    const eocdAt = buf.length - 22
    expect(view.getUint32(eocdAt, true)).toBe(0x06054b50)
    expect(view.getUint16(eocdAt + 10, true)).toBe(2)
  })

  it('packs index.tsv, index.json, hosted pages, and crops while skipping external IIIF URLs', async () => {
    const cropHash = 'a'.repeat(64)
    const pageHash = 'b'.repeat(64)
    const fetched = []
    const fetchImpl = async (url) => {
      fetched.push(url)
      if (url.includes('/export?format=json')) {
        return Response.json({
          schema_version: 1,
          book: { id: 'codh-tensho:TE00039', title: '說文解字', page_count: 2, box_count: 2 },
          origin: 'https://glyphatlas.org',
          items: [
            {
              id: 'c1', char: '說', head: '說', code_point: 'U+8AAA',
              page_id: 'codh-tensho:TE00039:p0001', page_number: 1, line_id: 'l1',
              box: { x: 1, y: 2, w: 3, h: 4 }, state: 'confirmed',
              image: `/atlas/media/${cropHash}.webp`,
              page_image: `/atlas/media/${pageHash}.webp`,
              page_width: 2000, page_height: 1500, context_image: '',
            },
            {
              id: 'c2', char: '文', head: '文', code_point: 'U+6587',
              page_id: 'codh-tensho:TE00039:p0002', page_number: 2, line_id: 'l2',
              box: { x: 5, y: 6, w: 7, h: 8 }, state: 'pending',
              image: `/atlas/media/${cropHash}.webp`, // duplicate URL should only fetch once
              page_image: 'https://example.org/iiif/p2/full/3000,/0/default.jpg',
              page_width: 2000, page_height: 1500, context_image: '',
            },
          ],
        })
      }
      if (url === `/atlas/media/${pageHash}.webp`) return new Response(new Uint8Array([1, 2, 3, 4]))
      if (url === `/atlas/media/${cropHash}.webp`) return new Response(new Uint8Array([5, 6, 7, 8]))
      return new Response('not found', { status: 404 })
    }

    const progress = []
    const result = await buildBookImagesZip('codh-tensho:TE00039', {
      fetchImpl,
      minIntervalMs: 0,
      onProgress: p => progress.push(p),
    })

    expect(result.filename).toBe('codh-tensho_TE00039-images.zip')
    expect(result.total).toBe(2) // 1 unique hosted page + 1 unique crop
    expect(result.downloaded).toBe(2)
    expect(result.skipped).toBe(0)
    expect(fetched).toEqual([
      '/atlas/books/codh-tensho%3ATE00039/export?format=json',
      `/atlas/media/${pageHash}.webp`,
      `/atlas/media/${cropHash}.webp`,
    ])
    expect(progress.at(-1)).toEqual({ done: 2, total: 2, phase: 'packing' })
    // Verify the zip contains 4 entries: index.tsv, index.json, 1 page, 1 crop.
    const bytes = new Uint8Array(await result.blob.arrayBuffer())
    const view = new DataView(bytes.buffer)
    expect(view.getUint16(bytes.length - 22 + 10, true)).toBe(4)
  })

  it('rejects archives exceeding the 65,535-entry standard ZIP limit', () => {
    const empty = new Uint8Array(0)
    const tooMany = Array.from({ length: 65536 }, (_, i) => ({ name: `f${i}`, data: empty }))
    expect(() => buildZip(tooMany)).toThrow(/65535/)
  })

  it('fails rather than producing an empty image archive when every image request fails', async () => {
    const cropHash = 'c'.repeat(64)
    const fetchImpl = async (url) => {
      if (url.includes('/export?format=json')) {
        return Response.json({
          book: { id: 'test:1' },
          items: [{ id: 'c1', image: `/atlas/media/${cropHash}.webp`, page_image: '' }],
        })
      }
      return new Response('rate limited', { status: 429 })
    }
    await expect(buildBookImagesZip('test:1', {
      fetchImpl,
      minIntervalMs: 0,
      sleepImpl: async () => {},
    })).rejects.toThrow(/Could not download any images/)
  })
})
