export const BLOG_POSTS = [
  {
    slug: 'introducing-glyph-atlas',
    title: 'Glyph Atlas: Cutting 4.37 Million Character Forms from Pre-Modern East Asian Books',
    summary:
      'Ninety-eight days after its first commit, Glyph Atlas holds 4.37 million character crops across 2,809 pre-modern Chinese, Japanese, Korean, and Vietnamese volumes—built on a "keep every cut" policy, a four-layer character model, open companion tools, and a live community workflow.',
    published: '2026-12-17',
    readingMinutes: 10,
    author: { name: 'mkpoli', url: 'https://mkpo.li' },
    cover: {
      src: '/blog/introducing-glyph-atlas/cover.webp',
      og: '/blog/introducing-glyph-atlas/cover.jpg',
      width: 2400,
      height: 1260,
      alt: 'Glyph Atlas cover showing historical character crops across East Asian books',
    },
    tags: ['Announcement', 'Dataset', 'Palaeography', 'OCR'],
    translations: [
      { lang: 'zh-Hans', label: '中文（知乎）', href: 'https://zhuanlan.zhihu.com/p/2116962498054190399' },
      { lang: 'ja', label: '日本語（note）', href: 'https://note.com/mkpoli/n/n2dd68868581b' },
    ],
    toc: [
      { id: 'why-build', label: 'Why build another historical character archive?' },
      { id: 'keep-every-cut', label: 'Keep every cut, and separate the layers' },
      { id: 'current-numbers', label: '98 days in: current numbers' },
      { id: 'touring-the-site', label: 'Touring the site' },
      { id: 'companion-tools', label: 'Companion open-source tools' },
      { id: 'live-conversation', label: 'Turning collation into a live conversation' },
      { id: 'join-in', label: 'Join in or support the project' },
    ],
  },
]

export function getBlogPost(slug) {
  return BLOG_POSTS.find(post => post.slug === slug) ?? null
}
