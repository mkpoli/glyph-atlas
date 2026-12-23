import { parseTypesetParams } from '$lib/typeset.js'

export function load({ url }) {
  return {
    options: parseTypesetParams(url.searchParams),
  }
}
