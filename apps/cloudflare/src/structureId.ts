/** The id `glyph_atlas.structures` gives a canonical structure label under a scheme and a policy. */
export async function structureId(label: string, scheme: string, policy: string) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`structure\n${label}\n${scheme}\n${policy}`));
  return 'st:' + [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('').slice(0, 32);
}
