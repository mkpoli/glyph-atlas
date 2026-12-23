// Written by scripts/build_ids_search.mjs; do not edit.
export function createStructuralSearch(table: { get(char: string): string[] | undefined; keys(): Iterable<string> }, options?: { forms?: Map<string, string> }): {
  search(query: string, options?: { limit?: number }): { hits: { char: string }[]; total: number; problem?: 'empty' | 'pattern' };
};
