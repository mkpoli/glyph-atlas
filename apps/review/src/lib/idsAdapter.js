// Shared ids-input adapter for the embedded IDS picker & parts palette.
// Uses ids-input's full shipped tables lazily on first open, wired to Glyph Atlas's han-compose
// painter so compound and unencoded components render as theme-aware inline SVG via IdsPartIcon.
import { babelStoneAdapter } from 'ids-input/adapter'
import ids from 'ids-input/data/babelstone-ids.tsv.gz?url'
import projectIds from 'ids-input/data/ids-project.tsv.gz?url'
import overwriteIds from 'ids-input/data/ids-overwrites.tsv?url'
import components from 'ids-input/data/ids-components.tsv?url'
import parts from 'ids-input/data/ids-parts.json?url'
import forms from 'ids-input/data/component-forms.tsv?url'
import positional from 'ids-input/data/positional-forms.tsv?url'
import names from 'ids-input/data/component-names.tsv?url'
import folds from 'ids-input/data/component-name-folds.tsv?url'
import characters from 'ids-input/data/character-vocabulary.tsv.gz?url'
import characterInfo from 'ids-input/data/character-info.json.gz?url'
import layers from 'ids-input/data/tangut-layers.json.gz?url'
import smallSeal from 'ids-input/data/small-seal.json.gz?url'
import sealIds from 'ids-input/data/seal-ids.tsv.gz?url'
import sealAssociations from 'ids-input/data/seal-component-associations.json.gz?url'
import sketches from 'ids-input/data/sketch-parts.json.gz?url'
import shuishu from 'ids-input/data/shuishu.json.gz?url'
import jurchen from 'ids-input/data/jurchen.json.gz?url'

export { cachedIdsMessages, idsLocale, loadIdsMessages } from './idsLocale.js'

let painterLoader = null
const loadPainter = () => painterLoader ??= Promise.all([
  import('./composer/config.js'),
  import('./composer/parts.js'),
]).then(([{ composerPainter }, { composerText }]) => ({ composerPainter, composerText }))
  .catch(error => { painterLoader = null; throw error })

const iconCache = new Map()
async function drawPartIcon(sequence) {
  if (typeof Worker === 'undefined' || !sequence) return null
  if (iconCache.has(sequence)) return iconCache.get(sequence)
  const pending = loadPainter()
    .then(async ({ composerPainter, composerText }) => {
      const normalized = await composerText(sequence)
      if (!normalized) return null
      const drawn = await composerPainter().paint(normalized)
      return drawn?.d ? drawn : null
    })
    .catch(() => null)
  iconCache.set(sequence, pending)
  const result = await pending
  if (!result) iconCache.delete(sequence)
  return result
}

let sharedAdapter = null

/** Shared ids-input adapter backed by ids-input's full shipped datasets and Glyph Atlas's han-compose painter. */
export function getIdsAdapter() {
  if (!sharedAdapter) {
    const base = babelStoneAdapter({
      ids,
      project: projectIds,
      overwrite: overwriteIds,
      components,
      parts,
      forms,
      positional,
      names,
      folds,
      characters,
      characterInfo,
      layers,
      smallSeal,
      sealIds,
      sealAssociations,
      sketches,
      shuishu,
      jurchen,
    })
    sharedAdapter = {
      ...base,
      icon: sequence => drawPartIcon(sequence),
    }
  }
  return sharedAdapter
}
