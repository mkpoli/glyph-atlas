// Active Style Space 3D dataset revision(s) stored in R2 under `style-space/<version>/`.
// Each revision is the first 12 hex characters of SHA-256(meta.json || points.bin).
// Keep the previous revision in STYLE_SPACE_VERSIONS during a rollout so cached pages continue
// to fetch matching points and sprite sheets.
export const STYLE_SPACE_VERSION = '8efd1f3b04fa';
export const STYLE_SPACE_VERSIONS: readonly string[] = [STYLE_SPACE_VERSION];
