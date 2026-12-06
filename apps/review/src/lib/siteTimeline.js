// Attested project milestones of Glyph Atlas, verified against git history and public PRs.
// Categories: 'corpora' (data & cutting), 'site' (web & tools), 'community' (chat & bridges).

export const TIMELINE_CATEGORIES = ['all', 'corpora', 'site', 'community']

/** @typedef {{ id: string, date: string, category: 'corpora' | 'site' | 'community', ref?: string, href?: string, route?: string }} SiteMilestone */

/** @type {SiteMilestone[]} */
export const MILESTONES = [
  { id: 'founded', date: '2026-09-11', category: 'site', ref: '262a668ee', href: 'https://github.com/mkpoli/glyph-atlas/commit/262a668ee' },
  { id: 'ainu_cutting', date: '2026-09-13', category: 'corpora', ref: 'e1a4257e3', href: 'https://github.com/mkpoli/glyph-atlas/commit/e1a4257e3' },
  { id: 'hng_import', date: '2026-09-25', category: 'corpora', ref: '6165216e1', href: 'https://github.com/mkpoli/glyph-atlas/commit/6165216e1' },
  { id: 'web_launch', date: '2026-09-26', category: 'site', ref: '8a4204f9e', href: 'https://github.com/mkpoli/glyph-atlas/commit/8a4204f9e', route: '/' },
  { id: 'accounts_krm', date: '2026-10-01', category: 'site', ref: '0c313d25e', href: 'https://github.com/mkpoli/glyph-atlas/commit/0c313d25e', route: '/account' },
  { id: 'visual_search', date: '2026-10-03', category: 'site', ref: '7e10c3c18', href: 'https://github.com/mkpoli/glyph-atlas/commit/7e10c3c18' },
  { id: 'chat_bridges', date: '2026-10-25', category: 'community', ref: '3b02453e6', href: 'https://github.com/mkpoli/glyph-atlas/commit/3b02453e6', route: '/contact' },
  { id: 'qq_mirror', date: '2026-11-01', category: 'community', ref: '04b49bc12', href: 'https://github.com/mkpoli/glyph-atlas/commit/04b49bc12', route: '/contact' },
  { id: 'ids_workshop', date: '2026-11-07', category: 'community', ref: '15a319027', href: 'https://github.com/mkpoli/glyph-atlas/commit/15a319027' },
  { id: 'tangut_tongyin', date: '2026-11-16', category: 'corpora', ref: '1b9e61c1a', href: 'https://github.com/mkpoli/glyph-atlas/commit/1b9e61c1a' },
  { id: 'fish_bot', date: '2026-11-17', category: 'community', ref: '1ccfe4971', href: 'https://github.com/mkpoli/glyph-atlas/commit/1ccfe4971' },
  { id: 'roadmap_guangyun', date: '2026-11-20', category: 'corpora', ref: '32b954eb3', href: 'https://github.com/mkpoli/glyph-atlas/commit/32b954eb3', route: '/roadmap' },
  { id: 'dictionary_wave', date: '2026-12-02', category: 'corpora', ref: '#1443', href: 'https://github.com/mkpoli/glyph-atlas/pull/1443', route: '/roadmap' },
  { id: 'gamification', date: '2026-12-03', category: 'site', ref: '#1501', href: 'https://github.com/mkpoli/glyph-atlas/pull/1501', route: '/ranking' },
  { id: 'roadmap_iiif', date: '2026-12-05', category: 'community', ref: '#1604', href: 'https://github.com/mkpoli/glyph-atlas/pull/1604', route: '/roadmap' },
]
