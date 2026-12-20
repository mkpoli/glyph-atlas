export const BLOG_POSTS = [
  {
    slug: 'introducing-glyph-atlas',
    published: '2026-12-17',
    author: { name: 'mkpoli', url: 'https://mkpo.li' },
    externalEditions: [
      { lang: 'zh-Hans', label: '知乎', href: 'https://zhuanlan.zhihu.com/p/2116962498054190399' },
      { lang: 'ja', label: 'note', href: 'https://note.com/mkpoli/n/n2dd68868581b' },
    ],
    siteLanguages: [
      { key: 'en', locale: 'en', label: 'English' },
      { key: 'zh', locale: 'zh-Hans', label: '中文' },
      { key: 'ja', locale: 'ja', label: '日本語' },
    ],
    locales: {
      en: {
        lang: 'en',
        title: 'Glyph Atlas: Cutting 4.37 Million Character Forms from Pre-Modern East Asian Books',
        summary:
          'Ninety-eight days after its first commit, Glyph Atlas holds 4.37 million character crops across 2,809 pre-modern Chinese, Japanese, Korean, and Vietnamese volumes—built on a "keep every cut" policy, a four-layer character model, open companion tools, and a live community workflow.',
        readingMinutes: 10,
        cover: {
          src: '/blog/introducing-glyph-atlas/cover.webp',
          og: '/blog/introducing-glyph-atlas/cover.jpg',
          width: 2400,
          height: 1260,
          alt: 'Glyph Atlas cover showing historical character crops across East Asian books',
        },
        tags: ['Announcement', 'Dataset', 'Palaeography', 'OCR'],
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
      zh: {
        lang: 'zh-Hans',
        title: '字形大图谱｜Glyph Atlas：遍览中外典籍，广集古今字迹',
        summary:
          '从第一行代码到第98天、436万个古籍单字裁切：介绍字形大图谱“宁滥毋缺”的收录原则、四层字形模型、跨书版本系谱、珍字集览与han2ids等开源周边工具，以及围绕大肥鱼机器人的实时社区校勘工作流。',
        readingMinutes: 12,
        cover: {
          src: '/blog/introducing-glyph-atlas/zh/cover.webp',
          og: '/blog/introducing-glyph-atlas/zh/cover.jpg',
          width: 2400,
          height: 1260,
          alt: '字形大图谱｜Glyph Atlas：遍览中外典籍，广集古今字迹',
        },
        tags: ['项目介绍', '开放数据', '文字学', 'OCR'],
        toc: [
          { id: 'why-build', label: '一、为什么还要做一个「字形大图谱」？' },
          { id: 'current-numbers', label: '二、98天、436万个裁切：项目是怎么长出来的？' },
          { id: 'touring-the-site', label: '三、怎么用？核心功能速览' },
          { id: 'companion-tools', label: '四、不止一个网站：围绕字形大图谱的关联项目' },
          { id: 'live-conversation', label: '五、核心工作流：把「校勘」变成一场实时群聊' },
          { id: 'join-in', label: '六、欢迎加入与支持' },
        ],
      },
      ja: {
        lang: 'ja',
        title: '字形大図譜（Glyph Atlas）を公開しました',
        summary:
          '98日間で437万字形・2,809冊の古典籍単字切り出しを収録したオープンアーカイブ「字形大図譜」の紹介記事。寧濫毋缺の収録方針、4層モデル、版本系譜、珍字集覧やhan2idsなどの関連ツール、大肥魚ボットを軸にしたリアルタイム運用をまとめました。',
        readingMinutes: 12,
        cover: {
          src: '/blog/introducing-glyph-atlas/ja/cover.webp',
          og: '/blog/introducing-glyph-atlas/ja/cover.jpg',
          width: 2560,
          height: 1340,
          alt: '字形大図譜｜Glyph Atlas カバー',
        },
        tags: ['公開記事', 'オープンデータ', '文字学', 'OCR'],
        toc: [
          { id: 'why-build', label: 'なぜ自分で作り始めたのか' },
          { id: 'design-principles', label: '設計の基本方針' },
          { id: 'use-cases', label: 'こういう用途に使えると考えています' },
          { id: 'current-numbers', label: '98日間の歩みと現在の規模' },
          { id: 'touring-the-site', label: '主な機能と画面' },
          { id: 'companion-tools', label: '周辺で作っている関連ツール' },
          { id: 'live-conversation', label: '「大肥魚」とリアルタイムのコミュニティ運用' },
          { id: 'join-in', label: '参加とご支援について' },
        ],
      },
    },
  },
]

export function getBlogPost(slug) {
  return BLOG_POSTS.find(post => post.slug === slug) ?? null
}

/** Map a site locale tag (`en`, `ja`, `ja-x-classical`, `zh-Hans`, `zh-Hant`, `lzh`, ...) to a post edition key. */
export function resolvePostEditionKey(localeTag) {
  if (!localeTag) return 'en'
  if (localeTag === 'ja' || localeTag.startsWith('ja-')) return 'ja'
  if (localeTag.startsWith('zh') || localeTag === 'lzh') return 'zh'
  return 'en'
}

export function resolveBlogPost(post, localeTag) {
  const editionKey = resolvePostEditionKey(localeTag)
  const localized = post.locales[editionKey] ?? post.locales.en
  return { ...post, editionKey, ...localized }
}
