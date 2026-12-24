// Where a gallery is scrolled to, told by the first tile in view, so it can be returned to when what
// stands above the tiles has another height by then.
const idOf = tile => tile.dataset.unit ?? tile.dataset.corpus

/** The place on show: the scroll position, and the first tile below `under` with how far down it stands. */
export function scrollPlace(under = 0) {
  const tile = [...document.querySelectorAll('.glyph-tile')].find(each => idOf(each) && each.getBoundingClientRect().bottom > under)
  // At the head of the page nothing above the tiles is scrolled past, so the position alone tells it.
  return { y: scrollY, tile: scrollY > 0 && tile ? { id: idOf(tile), top: tile.getBoundingClientRect().top } : null }
}

/** Scrolls to `place` and keeps to it while the page settles, for `settle` ms or until the reader scrolls or presses. */
export function returnTo(place, settle = 2000) {
  const align = () => {
    const tile = place.tile && [...document.querySelectorAll('.glyph-tile')].find(each => idOf(each) === place.tile.id)
    scrollTo(0, tile ? scrollY + tile.getBoundingClientRect().top - place.tile.top : place.y)
  }
  const observer = new ResizeObserver(align), given = ['wheel', 'touchstart', 'pointerdown', 'keydown', 'popstate']
  const stop = () => { observer.disconnect(); clearTimeout(timer); for (const type of given) removeEventListener(type, stop, true) }
  const timer = setTimeout(stop, settle)
  for (const type of given) addEventListener(type, stop, { capture: true, passive: true })
  align()
  observer.observe(document.body)
  return stop
}
