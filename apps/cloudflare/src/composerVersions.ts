// The composer exports the site serves (`composer.ts`), newest first. The review app's IDS editor draws
// its preview from the first. A new export is uploaded to R2 under its own version and named here.
export const COMPOSER_VERSIONS = [
  '6290a89809fd-sans-compose-layout-v4-f7',
  '6290a89809fd-serif-compose-layout-v4-serif-f7',
  '0bd3ee83a5e2-sans-compose-layout-v4-f7+kin',
  'a83fc941166b-sans-compose-layout-v4-f7+variants',
  'bd0829bc6fbf-sans-compose-layout-v4-f5+letters',
  '8156f838798c-serif-compose-layout-v4-serif-f6',
  'bd0829bc6fbf-sans-compose-layout-v4-f5',
  '6bf8919-kaisho-compose-layout-v4-kaisho-f5',
  'a1851bf-serif-bmp-compose-layout-v4-serif-f5',
  'e1e0af4b94e6-kaisho-compose-layout-v4-kaisho-f5',
  '62af8c26f961-serif-compose-layout-v4-serif-f5',
  '6bf8919-kaisho-compose-layout-v4-kaisho-f5+ownhosts',
] as const;
export const COMPOSER_VERSION = COMPOSER_VERSIONS[0];
