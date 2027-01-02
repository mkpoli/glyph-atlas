import { currentPointer } from './atlas3Answers';
import { publicationVersion } from './atlas3Stamps';
import { corpusPageIndex } from './corpusPages';

const stamps = new WeakMap<object, string>();
function corpusStamp(index: Record<string, number>): string {
  let stamp = stamps.get(index);
  if (stamp === undefined) {
    // FNV-1a over every book with its count, so a page moved from one book to another changes it too.
    let hash = 0x811c9dc5;
    for (const [book, pages] of Object.entries(index)) for (const char of `${book}=${pages};`)
      hash = Math.imul(hash ^ char.codePointAt(0)!, 0x01000193) >>> 0;
    stamp = `${Object.keys(index).length}.${hash.toString(36)}`;
    stamps.set(index, stamp);
  }
  return stamp;
}

/** The version a kept HTML page stands for. A publication moves its generation first and the pointer to
 *  its answers after, so both belong to it: a page drawn in between must not outlive the move. The book
 *  list also counts the pages of the corpus index, which is sent apart from publications. */
export async function pageVersion(env: Env, path: string): Promise<string> {
  const [publication, pointer, corpus] = await Promise.all([
    publicationVersion(env), currentPointer(env), path === '/books' ? corpusPageIndex(env) : null,
  ]);
  return [publication, pointer.pub, ...corpus ? [corpusStamp(corpus)] : []].join(':');
}
