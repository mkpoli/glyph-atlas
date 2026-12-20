// IIIF Presentation v2/v3 manifest resolver, SSRF-safe fetcher, and metadata validator.
// Accepts direct IIIF manifest URLs or known library landing pages (NIJL Kokusho, NDL,
// Internet Archive, Gallica, Kyoto RMDA) and extracts title, canvas count, holder, and rights.

export class IiifError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export type ParsedIiifManifest = {
  manifest_url: string;
  canonical_url: string;
  source_url: string | null;
  title: string;
  holder: string | null;
  rights: string | null;
  page_count: number;
  iiif_version: 2 | 3;
  volume_manifests?: string[];
};

const MAX_BYTES = 5 * 1024 * 1024; // 5 MiB cap for large multi-volume manifests.
const FETCH_TIMEOUT_MS = 10_000;

const PRIVATE_HOST_PATTERNS = [
  /^localhost$/i,
  /\.local$/i,
  /\.internal$/i,
  /\.localhost$/i,
  /^127\./,
  /^10\./,
  /^0\./,
  /^169\.254\./,
  /^192\.168\./,
  /^172\.(1[6-9]|2\d|3[01])\./,
  /^\[?::1\]?$/,
  /^\[?fc/i,
  /^\[?fd/i,
  /^\[?fe80:/i,
];

/** Validate that a URL is a public HTTPS address safe for server-side fetching. */
export function validatePublicHttpsUrl(raw: string): URL {
  const trimmed = raw.trim();
  if (!trimmed || trimmed.length > 2048) throw new IiifError(400, 'Enter a valid HTTPS URL.');
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new IiifError(400, 'Enter a valid HTTPS URL.');
  }
  if (parsed.protocol !== 'https:') throw new IiifError(400, 'Only HTTPS URLs are supported.');
  if (parsed.username || parsed.password) throw new IiifError(400, 'URLs with credentials are not allowed.');
  const host = parsed.hostname.toLowerCase();
  if (!host || !host.includes('.') || PRIVATE_HOST_PATTERNS.some(rx => rx.test(host))) {
    throw new IiifError(400, 'URL must point to a public host.');
  }
  return parsed;
}

/** Normalize a manifest URL for consistent duplicate detection. */
export function canonicalizeManifestUrl(raw: string): string {
  const u = validatePublicHttpsUrl(raw);
  u.hash = '';
  const path = u.pathname.length > 1 ? u.pathname.replace(/\/+$/, '') : u.pathname;
  return `${u.protocol}//${u.hostname.toLowerCase()}${u.port ? `:${u.port}` : ''}${path}${u.search}`;
}

/** Map known library landing page URLs to their IIIF manifest URLs. */
export function resolveKnownManifestUrl(raw: string): { manifestUrl: string; sourceUrl: string | null } {
  const u = validatePublicHttpsUrl(raw);
  const host = u.hostname.toLowerCase();
  const path = u.pathname.replace(/\/+$/, '');

  // NIJL Kokusho DB: https://kokusho.nijl.ac.jp/biblio/300080902(/1?ln=ja)
  if (host === 'kokusho.nijl.ac.jp') {
    const m = path.match(/^\/biblio\/(\d+)(?:\/(manifest(?:\.json)?))?/);
    if (m) {
      const id = m[1];
      return {
        manifestUrl: `https://kokusho.nijl.ac.jp/biblio/${id}/manifest`,
        sourceUrl: m[2] ? `https://kokusho.nijl.ac.jp/biblio/${id}` : u.href,
      };
    }
  }

  // National Diet Library (NDL): https://dl.ndl.go.jp/pid/2592019 or /info:ndljp/pid/2592019
  if (host === 'dl.ndl.go.jp') {
    const m = path.match(/^\/(?:info:ndljp\/)?pid\/(\d+)/);
    if (m) {
      const id = m[1];
      return {
        manifestUrl: `https://dl.ndl.go.jp/api/iiif/${id}/manifest.json`,
        sourceUrl: `https://dl.ndl.go.jp/pid/${id}`,
      };
    }
    const apiMatch = path.match(/^\/api\/iiif\/(\d+)\/manifest\.json$/);
    if (apiMatch) {
      return {
        manifestUrl: `https://dl.ndl.go.jp/api/iiif/${apiMatch[1]}/manifest.json`,
        sourceUrl: `https://dl.ndl.go.jp/pid/${apiMatch[1]}`,
      };
    }
  }

  // Internet Archive: https://archive.org/details/<id>
  if (host === 'archive.org' || host === 'www.archive.org') {
    const m = path.match(/^\/details\/([^/]+)/);
    if (m) {
      const id = m[1];
      return {
        manifestUrl: `https://iiif.archive.org/iiif/${encodeURIComponent(id)}/manifest.json`,
        sourceUrl: `https://archive.org/details/${encodeURIComponent(id)}`,
      };
    }
  }

  // Gallica (BnF): https://gallica.bnf.fr/ark:/12148/<id>
  if (host === 'gallica.bnf.fr') {
    const m = path.match(/^\/ark:\/12148\/([a-z0-9]+)/i);
    if (m) {
      const id = m[1];
      return {
        manifestUrl: `https://gallica.bnf.fr/iiif/ark:/12148/${id}/manifest.json`,
        sourceUrl: `https://gallica.bnf.fr/ark:/12148/${id}`,
      };
    }
  }

  // Kyoto University Rare Materials Digital Archive (RMDA): https://rmda.kulib.kyoto-u.ac.jp/item/rb00008716
  if (host === 'rmda.kulib.kyoto-u.ac.jp') {
    const m = path.match(/^\/item\/([a-z0-9_-]+)/i);
    if (m) {
      const id = m[1];
      return {
        manifestUrl: `https://rmda.kulib.kyoto-u.ac.jp/iiif/metadata_manifest/${id}/manifest.json`,
        sourceUrl: `https://rmda.kulib.kyoto-u.ac.jp/item/${id}`,
      };
    }
  }

  // Staatsbibliothek zu Berlin (SBB):
  // https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN334366863X(&PHYSID=...)
  // or https://content.staatsbibliothek-berlin.de/dc/334366863X/manifest
  if (host === 'digital.staatsbibliothek-berlin.de') {
    const ppn = u.searchParams.get('PPN') ?? u.searchParams.get('ppn');
    const m = ppn?.match(/^(?:PPN)?([0-9A-Za-z]+)$/i);
    if (m) {
      const id = m[1].toUpperCase();
      return {
        manifestUrl: `https://content.staatsbibliothek-berlin.de/dc/${id}/manifest`,
        sourceUrl: `https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN${id}`,
      };
    }
  }
  if (host === 'content.staatsbibliothek-berlin.de') {
    const m = path.match(/^\/dc\/(?:PPN)?([0-9A-Za-z]+)\/manifest(?:\.json)?$/i);
    if (m) {
      const id = m[1].toUpperCase();
      return {
        manifestUrl: `https://content.staatsbibliothek-berlin.de/dc/${id}/manifest`,
        sourceUrl: `https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN${id}`,
      };
    }
  }

  // Bayerische Staatsbibliothek (BSB / MDZ):
  // https://ostasien.digitale-sammlungen.de/view/bsb00067064 or https://www.digitale-sammlungen.de/view/bsb00067064
  if (host === 'digitale-sammlungen.de' || host.endsWith('.digitale-sammlungen.de')) {
    const viewMatch = path.match(/^\/(?:[a-z]{2}\/)?view\/(bsb[0-9]+)/i);
    if (viewMatch) {
      const id = viewMatch[1].toLowerCase();
      return {
        manifestUrl: `https://api.digitale-sammlungen.de/iiif/presentation/v2/${id}/manifest`,
        sourceUrl: u.href,
      };
    }
    const apiMatch = path.match(/^\/iiif\/presentation\/v2\/(bsb[0-9]+)\/manifest(?:\.json)?$/i);
    if (apiMatch) {
      const id = apiMatch[1].toLowerCase();
      return {
        manifestUrl: `https://api.digitale-sammlungen.de/iiif/presentation/v2/${id}/manifest`,
        sourceUrl: `https://www.digitale-sammlungen.de/view/${id}`,
      };
    }
  }

  // National Archives of Japan Digital Archive (NAJDA / 內閣文庫):
  // - /img/<id> or /api/iiif/<id>/manifest.json → single volume IIIF manifest
  // - /file/<id> → HTML landing page (may list multiple child /img/<vol_id> volumes; resolved in fetchIiifManifest)
  if (host === 'www.digital.archives.go.jp' || host === 'digital.archives.go.jp') {
    const imgMatch = path.match(/^\/img\/(\d+)$/);
    if (imgMatch) {
      const id = imgMatch[1];
      return {
        manifestUrl: `https://www.digital.archives.go.jp/api/iiif/${id}/manifest.json`,
        sourceUrl: `https://www.digital.archives.go.jp/img/${id}`,
      };
    }
    const apiMatch = path.match(/^\/api\/iiif\/(\d+)\/manifest\.json$/);
    if (apiMatch) {
      const id = apiMatch[1];
      return {
        manifestUrl: `https://www.digital.archives.go.jp/api/iiif/${id}/manifest.json`,
        sourceUrl: `https://www.digital.archives.go.jp/img/${id}`,
      };
    }
    const fileMatch = path.match(/^\/file\/(\d+)$/);
    if (fileMatch) {
      const id = fileMatch[1];
      return {
        manifestUrl: `https://www.digital.archives.go.jp/file/${id}`,
        sourceUrl: `https://www.digital.archives.go.jp/file/${id}`,
      };
    }
  }

  return { manifestUrl: u.href, sourceUrl: null };
}

function stripHtml(text: string): string {
  return text.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

/** Extract a single readable string from IIIF v2 string/array/@value or v3 language map. */
export function extractIiifText(value: unknown, preferredLangs = ['ja', 'zh', 'zh-Hant', 'zh-Hans', 'ko', 'vi', 'en', 'none']): string | null {
  if (value == null) return null;
  if (typeof value === 'string') {
    const cleaned = stripHtml(value);
    return cleaned || null;
  }
  if (Array.isArray(value)) {
    // IIIF v2 localized array: [{ "@language": "ja", "@value": "..." }, ...]
    for (const lang of preferredLangs) {
      for (const item of value) {
        if (item && typeof item === 'object' && '@value' in item && String((item as any)['@language'] ?? '').toLowerCase() === lang.toLowerCase()) {
          const text = extractIiifText((item as any)['@value'], preferredLangs);
          if (text) return text;
        }
      }
    }
    for (const item of value) {
      const text = extractIiifText(item, preferredLangs);
      if (text) return text;
    }
    return null;
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    if ('@value' in obj) return extractIiifText(obj['@value'], preferredLangs);
    // IIIF v3 language map: { ja: ["..."], en: ["..."], none: ["..."] }
    for (const lang of preferredLangs) {
      if (lang in obj) {
        const text = extractIiifText(obj[lang], preferredLangs);
        if (text) return text;
      }
    }
    for (const v of Object.values(obj)) {
      const text = extractIiifText(v, preferredLangs);
      if (text) return text;
    }
  }
  return null;
}

function extractMetadataField(metadata: unknown, patterns: RegExp[]): string | null {
  if (!Array.isArray(metadata)) return null;
  for (const entry of metadata) {
    if (!entry || typeof entry !== 'object') continue;
    const label = extractIiifText((entry as any).label);
    if (!label) continue;
    if (patterns.some(rx => rx.test(label))) {
      const val = extractIiifText((entry as any).value);
      if (val) return val;
    }
  }
  return null;
}

function extractUrlField(value: unknown): string | null {
  if (!value) return null;
  if (typeof value === 'string') return /^https?:\/\//i.test(value) ? value : null;
  if (Array.isArray(value)) {
    for (const item of value) {
      const u = extractUrlField(item);
      if (u) return u;
    }
    return null;
  }
  if (typeof value === 'object') {
    const obj = value as Record<string, unknown>;
    const candidate = obj.id ?? obj['@id'];
    if (typeof candidate === 'string' && /^https?:\/\//i.test(candidate)) return candidate;
  }
  return null;
}

function knownHolderForHost(rawUrl: string): string | null {
  try {
    const host = new URL(rawUrl).hostname.toLowerCase();
    if (host === 'content.staatsbibliothek-berlin.de' || host === 'digital.staatsbibliothek-berlin.de') {
      return 'Staatsbibliothek zu Berlin';
    }
    if (host === 'digitale-sammlungen.de' || host.endsWith('.digitale-sammlungen.de')) {
      return 'Bayerische Staatsbibliothek';
    }
    if (host === 'dl.ndl.go.jp') return '国立国会図書館';
    if (host === 'www.digital.archives.go.jp' || host === 'digital.archives.go.jp') return '国立公文書館（内閣文庫）';
    if (host === 'gallica.bnf.fr') return 'Bibliothèque nationale de France';
    if (host === 'rmda.kulib.kyoto-u.ac.jp') return '京都大学附属図書館';
  } catch { /* ignore */ }
  return null;
}

/** Validate and extract metadata from a parsed IIIF Presentation v2 or v3 JSON document. */
export function parseIiifManifest(raw: unknown, manifestUrl: string, fallbackSourceUrl: string | null = null): ParsedIiifManifest {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new IiifError(422, 'The URL did not return a valid IIIF manifest object.');
  }
  const doc = raw as Record<string, unknown>;
  const typeV3 = doc.type;
  const typeV2 = doc['@type'];
  const isV3 = typeV3 === 'Manifest' || (Array.isArray(doc.items) && !doc.sequences);
  const isV2 = typeV2 === 'sc:Manifest' || Array.isArray(doc.sequences);

  if (!isV3 && !isV2) {
    throw new IiifError(422, 'This JSON document is not a recognized IIIF Presentation v2 or v3 Manifest.');
  }

  const title = extractIiifText(doc.label)?.slice(0, 300) ?? '';
  if (!title) throw new IiifError(422, 'The IIIF manifest does not include a readable title.');

  let pageCount = 0;
  if (isV3 && Array.isArray(doc.items)) {
    pageCount = doc.items.length;
  } else if (Array.isArray(doc.sequences) && doc.sequences[0] && typeof doc.sequences[0] === 'object') {
    const canvases = (doc.sequences[0] as Record<string, unknown>).canvases;
    if (Array.isArray(canvases)) pageCount = canvases.length;
  }
  if (pageCount <= 0) {
    throw new IiifError(422, 'The IIIF manifest contains no readable pages/canvases.');
  }

  let holder: string | null = null;
  if (isV3 && Array.isArray(doc.provider) && doc.provider[0] && typeof doc.provider[0] === 'object') {
    holder = extractIiifText((doc.provider[0] as Record<string, unknown>).label);
  }
  if (!holder && doc.requiredStatement && typeof doc.requiredStatement === 'object') {
    holder = extractIiifText((doc.requiredStatement as Record<string, unknown>).value);
  }
  if (!holder) holder = extractIiifText(doc.attribution);
  if (!holder) {
    holder = extractMetadataField(doc.metadata, [
      /holding|repository|institution|provider|library|collection/i,
      /所蔵|所藏|蔵書|藏書|館藏|機関|機關|図書館|圖書館/,
    ]);
  }
  if (!holder) holder = knownHolderForHost(manifestUrl) ?? (fallbackSourceUrl ? knownHolderForHost(fallbackSourceUrl) : null);
  if (holder && /^national archives of japan$/i.test(holder.trim())) {
    holder = '国立公文書館（内閣文庫）';
  }
  if (holder) holder = holder.slice(0, 200);

  const rightsRaw = doc.rights ?? doc.license;
  const rights = (typeof rightsRaw === 'string' ? rightsRaw.trim() : extractIiifText(rightsRaw))?.slice(0, 300) ?? null;

  const sourceUrl = fallbackSourceUrl
    ?? extractUrlField(doc.homepage)
    ?? extractUrlField(doc.related)
    ?? null;

  return {
    manifest_url: manifestUrl,
    canonical_url: canonicalizeManifestUrl(manifestUrl),
    source_url: sourceUrl,
    title,
    holder,
    rights,
    page_count: pageCount,
    iiif_version: isV3 ? 3 : 2,
  };
}

/** Extract ordered child volume IDs (/img/<id>) from a NAJDA /file/<parentId> HTML page. */
export function extractNajdaVolumeIds(html: string, parentId: string): string[] {
  const seen = new Set<string>();
  const add = (id: string) => {
    if (id && id !== parentId && !seen.has(id)) seen.add(id);
  };
  // Prefer explicit volume links (`result-image-link`) listed in the child items table.
  const anchorRe = /<a\b[^>]*>/gi;
  let m: RegExpExecArray | null;
  while ((m = anchorRe.exec(html)) !== null) {
    const tag = m[0];
    if (!/\bresult-image-link\b/.test(tag)) continue;
    const hrefMatch = tag.match(/href=["'](?:https?:\/\/(?:www\.)?digital\.archives\.go\.jp)?\/img\/(\d+)["']/i);
    if (hrefMatch?.[1]) add(hrefMatch[1]);
  }
  if (seen.size > 0) return [...seen];
  // Fallback: any /img/<id> link other than the parent cover ID.
  const imgRe = /\/img\/(\d+)\b/g;
  while ((m = imgRe.exec(html)) !== null) {
    if (m[1]) add(m[1]);
  }
  return [...seen];
}

function extractHtmlTitle(html: string): string | null {
  const m = html.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  if (!m?.[1]) return null;
  const cleaned = stripHtml(m[1]).slice(0, 300);
  return cleaned || null;
}

/** Discover an embedded IIIF manifest URL from an institution HTML page. */
export function discoverManifestInHtml(html: string, baseUrl: string): string | null {
  const linkMatch = html.match(/<link[^>]+rel=["'][^"']*alternate[^"']*["'][^>]+type=["']application\/ld\+json["'][^>]+href=["']([^"']+)["']/i)
    ?? html.match(/<link[^>]+type=["']application\/ld\+json["'][^>]+href=["']([^"']+)["']/i)
    ?? html.match(/href=["'](https?:\/\/[^"'\s]+manifest(?:\.json)?(?:\?[^"'\s]*)?)["']/i);
  if (!linkMatch?.[1]) return null;
  try {
    return validatePublicHttpsUrl(new URL(linkMatch[1], baseUrl).href).href;
  } catch {
    return null;
  }
}

async function readBoundedText(response: Response): Promise<string> {
  const len = Number(response.headers.get('content-length') ?? 0);
  if (len > MAX_BYTES) throw new IiifError(413, 'The IIIF manifest is larger than the 5 MB limit.');
  const reader = response.body?.getReader();
  if (!reader) return await response.text();
  const chunks: Uint8Array[] = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > MAX_BYTES) {
      reader.cancel().catch(() => {});
      throw new IiifError(413, 'The IIIF manifest is larger than the 5 MB limit.');
    }
    chunks.push(value);
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return new TextDecoder().decode(merged);
}

/** Extract child leaf volume PIDs from an NDL Digital Collections `/api/item/kn/branch` JSON payload. */
export function extractNdlBranchVolumeIds(raw: unknown): string[] {
  if (!raw || typeof raw !== 'object') return [];
  const hits = (raw as { searchHits?: unknown }).searchHits;
  if (!Array.isArray(hits)) return [];
  const seen = new Set<string>();
  for (const hit of hits) {
    if (!hit || typeof hit !== 'object') continue;
    const content = (hit as { content?: unknown }).content;
    if (!content || typeof content !== 'object') continue;
    const rec = content as { itemId?: unknown; pid?: unknown; type?: unknown };
    if (rec.type === 'branch') continue;
    const rawId = typeof rec.itemId === 'string' && /^\d+$/.test(rec.itemId)
      ? rec.itemId
      : (typeof rec.pid === 'string' ? (rec.pid.match(/pid\/(\d+)$/)?.[1] ?? '') : '');
    if (rawId) seen.add(rawId);
  }
  return [...seen];
}

/** Fetch, resolve, and validate an IIIF manifest from a direct URL or institution landing page. */
export async function fetchIiifManifest(
  inputUrl: string,
  fetcher: typeof fetch = fetch,
): Promise<ParsedIiifManifest> {
  const { manifestUrl, sourceUrl } = resolveKnownManifestUrl(inputUrl);
  const fetchOnce = async (target: string): Promise<{ response: Response; text: string }> => {
    validatePublicHttpsUrl(target);
    let response: Response;
    try {
      response = await fetcher(target, {
        headers: {
          accept: 'application/ld+json, application/json;q=0.9, text/html;q=0.5',
          'user-agent': 'GlyphAtlas/1.0 (+https://glyphatlas.org/roadmap)',
        },
        redirect: 'follow',
        signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
      });
    } catch (error) {
      throw new IiifError(502, `Could not reach ${new URL(target).hostname}: ${error instanceof Error ? error.message : 'network error'}`);
    }
    if (!response.ok) {
      throw new IiifError(502, `Manifest server returned HTTP ${response.status}.`);
    }
    const finalUrl = response.url || target;
    validatePublicHttpsUrl(finalUrl);
    const text = await readBoundedText(response);
    return { response, text };
  };

  let response: Response;
  let text: string;
  try {
    ({ response, text } = await fetchOnce(manifestUrl));
  } catch (error) {
    // NDL multi-volume parent records ("全号まとめ", type=branch) return 404 on /api/iiif/<pid>/manifest.json;
    // resolve their child volume PIDs via /api/item/kn/branch and combine into one multi-volume entry.
    const ndlMatch = manifestUrl.match(/^https:\/\/dl\.ndl\.go\.jp\/api\/iiif\/(\d+)\/manifest\.json$/i);
    if (ndlMatch && error instanceof IiifError && /HTTP 404\b/.test(error.message)) {
      const parentPid = ndlMatch[1];
      const parentSourceUrl = sourceUrl ?? `https://dl.ndl.go.jp/pid/${parentPid}`;
      const branchUrl = `https://dl.ndl.go.jp/api/item/kn/branch?pid=info:ndljp/pid/${parentPid}&pageNum=0&size=100`;
      const branchResp = await fetchOnce(branchUrl);
      let branchJson: unknown;
      try {
        branchJson = JSON.parse(branchResp.text);
      } catch {
        throw error;
      }
      const volumeIds = extractNdlBranchVolumeIds(branchJson).slice(0, 30);
      if (volumeIds.length === 0) throw error;
      const volumes = await Promise.all(
        volumeIds.map(async (volId) => {
          const volManifestUrl = `https://dl.ndl.go.jp/api/iiif/${volId}/manifest.json`;
          const volResp = await fetchOnce(volManifestUrl);
          let volParsed: unknown;
          try {
            volParsed = JSON.parse(volResp.text);
          } catch {
            throw new IiifError(422, `NDL volume manifest ${volId} did not return valid JSON.`);
          }
          return parseIiifManifest(volParsed, volResp.response.url || volManifestUrl, parentSourceUrl);
        }),
      );
      const first = volumes[0];
      const totalPages = volumes.reduce((sum, v) => sum + v.page_count, 0);
      const cleanTitle = volumes.length > 1
        ? (first.title.replace(/\.\s*\[\d+\]\s*$/, '').trim() || first.title)
        : first.title;
      return {
        ...first,
        title: cleanTitle,
        source_url: parentSourceUrl,
        page_count: totalPages,
        ...(volumes.length > 1 ? { volume_manifests: volumes.map(v => v.manifest_url) } : {}),
      };
    }
    throw error;
  }
  let activeManifestUrl = response.url || manifestUrl;
  let activeSourceUrl = sourceUrl;

  const contentType = (response.headers.get('content-type') ?? '').toLowerCase();
  if (contentType.includes('text/html') || text.trimStart().startsWith('<!') || text.trimStart().startsWith('<html')) {
    const najdaFileMatch = activeManifestUrl.match(/^https:\/\/(?:www\.)?digital\.archives\.go\.jp\/file\/(\d+)(?:\/|$|\?)/i);
    if (najdaFileMatch) {
      const parentId = najdaFileMatch[1];
      const pageSourceUrl = activeSourceUrl ?? `https://www.digital.archives.go.jp/file/${parentId}`;
      const volumeIds = extractNajdaVolumeIds(text, parentId).slice(0, 30);
      if (volumeIds.length > 0) {
        const htmlTitle = extractHtmlTitle(text);
        const volumes = await Promise.all(
          volumeIds.map(async (volId) => {
            const volManifestUrl = `https://www.digital.archives.go.jp/api/iiif/${volId}/manifest.json`;
            const volResp = await fetchOnce(volManifestUrl);
            let volParsed: unknown;
            try {
              volParsed = JSON.parse(volResp.text);
            } catch {
              throw new IiifError(422, `NAJDA volume manifest ${volId} did not return valid JSON.`);
            }
            return parseIiifManifest(volParsed, volResp.response.url || volManifestUrl, pageSourceUrl);
          }),
        );
        const first = volumes[0];
        const totalPages = volumes.reduce((sum, v) => sum + v.page_count, 0);
        return {
          ...first,
          title: htmlTitle || first.title,
          source_url: pageSourceUrl,
          page_count: totalPages,
          ...(volumes.length > 1 ? { volume_manifests: volumes.map(v => v.manifest_url) } : {}),
        };
      }
      // Single-volume NAJDA /file/<id> with no child /img/<vol_id> entries: fall back to parent manifest.
      const parentManifestUrl = `https://www.digital.archives.go.jp/api/iiif/${parentId}/manifest.json`;
      activeSourceUrl = pageSourceUrl;
      const second = await fetchOnce(parentManifestUrl);
      activeManifestUrl = second.response.url || parentManifestUrl;
      text = second.text;
    } else {
      const discovered = discoverManifestInHtml(text, activeManifestUrl);
      if (!discovered) {
        throw new IiifError(422, 'No IIIF manifest link was found on that page. Paste the IIIF manifest URL directly.');
      }
      activeSourceUrl = activeSourceUrl ?? activeManifestUrl;
      const second = await fetchOnce(discovered);
      activeManifestUrl = second.response.url || discovered;
      text = second.text;
    }
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new IiifError(422, 'The target URL did not return valid JSON.');
  }

  return parseIiifManifest(parsed, activeManifestUrl, activeSourceUrl);
}
