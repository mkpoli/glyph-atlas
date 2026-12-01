// API answers are data for the interface; the crop images under /atlas/media stay open to image search,
// while SEO link crawlers keep the same exclusions without the media allow.
// A run of characters has a page for every run in the corpus and none is indexed, so crawlers stay out.
const DISALLOW = `Disallow: /atlas
Disallow: /layers
Disallow: /images/
Disallow: /reviews
Disallow: /api/auth
Disallow: /api/account
Disallow: /api/admin
Disallow: /api/favourites
Disallow: /sequence/
Disallow: /*/sequence/`

export const GET = ({ url }) => new Response(`User-agent: AhrefsBot
User-agent: SemrushBot
User-agent: MJ12bot
Disallow: /atlas/media/
${DISALLOW}

User-agent: *
Allow: /atlas/media/
${DISALLOW}

Sitemap: ${url.origin}/sitemap.xml
`, { headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'public, max-age=3600' } })
