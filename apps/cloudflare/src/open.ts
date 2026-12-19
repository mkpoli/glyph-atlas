// Reads any site may make: a document's characters, a citation and the composer's export. Their
// answers carry the header, refusals and errors included, so the asking page can read the status.
export const OPEN = { 'access-control-allow-origin': '*' };
export const API_V1_CORS: Record<string, string> = {
  ...OPEN,
  'access-control-expose-headers': 'ETag, Retry-After',
  'cross-origin-resource-policy': 'cross-origin',
  'x-content-type-options': 'nosniff',
};
export const opened = (path: string) =>
  path.startsWith('/atlas/documents/') || path.startsWith('/atlas/cite/') || path.startsWith('/atlas/composer/')
  || path === '/atlas/datasets' || path.startsWith('/atlas/datasets/')
  || path === '/api/changelog' || path.startsWith('/api/changelog/')
  || path.startsWith('/api/v1/');
export const openHeaders = (path: string): Record<string, string> =>
  path.startsWith('/api/v1/') ? API_V1_CORS : opened(path) ? OPEN : {};
