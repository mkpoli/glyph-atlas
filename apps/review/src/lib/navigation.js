// Shared site navigation catalog so the header "More" dropdown, mobile navigation menu,
// and site footer stay in sync.

export const SECONDARY_NAV_GROUPS = [
  {
    id: 'research',
    labelKey: 'nav.group.research',
    items: [
      { path: '/typeset', labelKey: 'typeset.title' },
      { path: '/compare', labelKey: 'compare.title' },
      { path: '/datasets', labelKey: 'datasets.title' },
      { path: '/crop-counts', labelKey: 'cropCounts.title' },
      { path: '/unencoded', labelKey: 'unencoded.title' },
      { path: '/hierarchy', labelKey: 'hierarchy.title' },
      { path: '/style-space', labelKey: 'styleSpace.title' },
    ],
  },
  {
    id: 'community',
    labelKey: 'nav.group.community',
    items: [
      { path: '/history', labelKey: 'nav.history' },
      { path: '/ranking', labelKey: 'ranking.title' },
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

const ABOUT_SUBVIEWS = ['/timeline', '/changelog']

/** True when `path` belongs to any page inside the secondary navigation groups. */
export function isSecondarySection(path) {
  return SECONDARY_NAV_ITEMS.some(item => path === item.path || path.startsWith(`${item.path}/`))
    || ABOUT_SUBVIEWS.some(sub => path === sub || path.startsWith(`${sub}/`))
}
