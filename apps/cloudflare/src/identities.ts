// Contributor names, handles and aliases from data/identities.json, shared by every credit surface.
import identitiesCatalogue from '../../../data/identities.json';

export type IdentityRecord = {
  canonical: string;
  github: string;
  account_id: string;
  maintainer: boolean;
  /** Every spelling the person is credited under, canonical name first. */
  names: string[];
};

function normIdentityKey(raw: string): string {
  return raw
    .trim()
    .replace(/^https?:\/\/github\.com\//i, '')
    .replace(/^github\.com\//i, '')
    .replace(/^@/, '')
    .replace(/\/+$/, '')
    .toLowerCase();
}

const IDENTITY_BY_KEY = (() => {
  const map = new Map<string, IdentityRecord>();
  for (const row of identitiesCatalogue.identities ?? []) {
    const rec: IdentityRecord = {
      canonical: row.canonical.trim(),
      github: (row.github ?? '').trim().replace(/^@/, ''),
      account_id: (row.account_id ?? '').trim(),
      maintainer: Boolean('maintainer' in row && row.maintainer),
      names: [...new Set([row.canonical, row.github ?? '', ...(row.aliases ?? [])].map(n => n.trim()).filter(Boolean))],
    };
    const keys = [...rec.names, rec.account_id];
    for (const k of keys) {
      const norm = normIdentityKey(k);
      if (norm) map.set(norm, rec);
    }
  }
  return map;
})();

/** People in the catalogue, one record each. */
export const IDENTITIES: IdentityRecord[] = [...new Set(IDENTITY_BY_KEY.values())];

/** Look up a person by exact name, handle, alias or account ID, ignoring case. */
export function findIdentity(raw: string): IdentityRecord | null {
  return IDENTITY_BY_KEY.get(normIdentityKey(raw)) ?? null;
}
