// Shared site navigation catalog so the header "More" dropdown, mobile navigation menu,
// compact SiteLinks bar (on infinite-scroll views), and site footer stay in sync.

export const SECONDARY_NAV_GROUPS = [
  {
    id: 'research',
    labelKey: 'nav.group.research',
    items: [
      { path: '/graphemes', labelKey: 'graphemes.title' },
      { path: '/stemma', labelKey: 'stemma.title' },
      { path: '/datasets', labelKey: 'datasets.title' },
      { path: '/crop-counts', labelKey: 'cropCounts.title' },
      { path: '/hierarchy', labelKey: 'hierarchy.title' },
    ],
  },
  {
    id: 'community',
    labelKey: 'nav.group.community',
    items: [
      { path: '/ranking', labelKey: 'ranking.title' },
      { path: '/favourites', labelKey: 'favourites.title' },
      { path: '/timeline', labelKey: 'timeline.title' },
      { path: '/changelog', labelKey: 'changelog.title' },
      { path: '/roadmap', labelKey: 'roadmap.title' },
    ],
  },
  {
    id: 'project',
    labelKey: 'nav.group.project',
    items: [
      { path: '/about', labelKey: 'about.title' },
      { path: '/blog', labelKey: 'blog.title' },
      { path: '/contact', labelKey: 'contact.title' },
      { path: '/design', labelKey: 'nav.design' },
      { path: '/privacy', labelKey: 'footer.privacy', mark: 'privacy' },
    ],
  },
]

export const SECONDARY_NAV_ITEMS = SECONDARY_NAV_GROUPS.flatMap(group => group.items)

/** True when `path` belongs to any page inside the secondary navigation groups. */
export function isSecondarySection(path) {
  return SECONDARY_NAV_ITEMS.some(item => path === item.path || path.startsWith(`${item.path}/`))
}
