<script>
  import { damageCause } from '../lib/sourceDamage.js'
  import { damageLabel } from '../components/SourceDamage.svelte'
  import CropRoles from '../components/CropRoles.svelte'
  import { cropRole, defaultRolesFor, hasRoles, inRoles, isAuxiliary, offeredRoles, roleCounts, roleGroups, roleName, readRoles, roleParam } from '../lib/cropRoles.js'
  import { onDestroy, onMount, tick, untrack } from 'svelte'
  import { afterNavigate, beforeNavigate, pushState, replaceState } from '$app/navigation'
  import { consumeEditedCrops, entry, keepView, keptView } from '../lib/keptViews.js'
  import { returnTo, scrollPlace } from '../lib/scrollPlace.js'
  import { page } from '$app/state'
  import { cropDetails, repairOf, workTitle } from '../lib/cropDetails.js'
  import { tileDate, datingLine, eventLabel } from '../lib/dating.js'
  import { showsCropContext } from '../lib/cropContextHover.svelte.js'
  import StyleFilter from '../components/StyleFilter.svelte'
  import LayerFilter from '../components/LayerFilter.svelte'
  import IdsFilter from '../components/IdsFilter.svelte'
  import MatchedCharacters from '../components/MatchedCharacters.svelte'
  import { idsPattern, isOpenPattern } from '$worker/idsPattern.ts'
  import PeriodFilter from '../components/PeriodFilter.svelte'
  import { FINE_STYLES, fineStyleOf, matchesStyleFilter, parseStyleParam, styleRank } from '../lib/style.js'
  import { REVIEWED_COOKIE, sendReviewedChoice } from '../lib/reviewedFilter.js'
  import { isUnassigned, selectionChars, writtenLabel, visualGroup, matchesVisualGroup, graphemeChar, claimedGrapheme, kanaFolded, UNRESOLVED } from '../lib/identity.js'
  import { UNKNOWN_LAYERS, unknownLayerLabel, isUnknownLayer, matchesLayerFilter } from '../lib/unknownStates.js'
  import { categoryOf } from '../../../cloudflare/src/category.ts'
  import Glyph from '../components/Glyph.svelte'
  import ScriptText from '../components/ScriptText.svelte'
  import ScriptLine from '../components/ScriptLine.svelte'
  import ImageStyleToggle from '../components/ImageStyleToggle.svelte'
  import TileSizeSlider from '../components/TileSizeSlider.svelte'
  import CharacterSearch from '../components/CharacterSearch.svelte'
  import CharacterTabs from '../components/CharacterTabs.svelte'
  import CharacterChips from '../components/CharacterChips.svelte'
  import ReadAs from '../components/ReadAs.svelte'
  import { addCharacterTab, readStoredTabs, removeCharacterTab, writeStoredTabs } from '../lib/characterTabs.js'
  import IdsLabel from '../components/IdsLabel.svelte'
  import FormText from '../components/FormText.svelte'
  import { standing } from '../lib/structures.js'
  import { cardForms, sharedForms, withLastChoice } from '../lib/bulkForms.js'
  import { cropForm, cropStructureNames, groupCropsByStructure } from '../lib/structureCrops.js'
  import { groupByJibo, jiboStructureMap } from '../lib/kanaJibo.js'
  import WorkFilter from '../components/WorkFilter.svelte'
  import { charOf, codesOf, countedUnder, cropTotals, gatherGraphemes, rowNamed, sortGraphemes, tileOpens } from '../lib/graphemeGroups.js'
  import { NGRAM_KINDS, ngramCounts, runAddress, runOccurrences } from '../lib/ngrams.js'
  import { runText } from '../lib/runs.js'
  import { mergeCropPatch } from '../lib/sequenceReview.js'
  import { collage, collageStyle, tileAspect, LAYOUT_KEY, storedLayout, ZOOMS, ZOOM, BARE, ZOOM_KEY, storedZoom } from '../lib/collage.js'
  import RunCandidate from '../components/RunCandidate.svelte'
  import RunOccurrence from '../components/RunOccurrence.svelte'
  import RunStrip from '../components/RunStrip.svelte'
  import RunTile from '../components/RunTile.svelte'
  import { KEPT, frequent, runsWith } from '../lib/frequentRuns.js'
  import SiteLinks from '../components/SiteLinks.svelte'
  import RankingStrip from '../components/RankingStrip.svelte'
  import Switch from '../components/Switch.svelte'
  import { catalogue, character, cropPixels, layerFilterListing, request, shuffleSeed, HOME_FIRST_LIMIT, HOME_SAMPLE_LIMIT, number, stored, remember, saveFile, graphemeCounts, unknownListing, unknownCounts } from '../lib/client.js'
  import { holderName, licenceName } from '../lib/licence.js'
  import { markForms, setForm, unmarkForms } from '../lib/cropForms.js'
  import { styleCrops, styleOf, unstyleCrops } from '../lib/cropStyle.js'
  import { isDescription } from '../lib/ids.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { blankBatches, blankBody, blankPlan, confirmationBatches, confirmationBody, confirmationOutcome, chosenCrops, confirmationPlan, correctionBatches, describedOutcome, restoredCrops, sendBatches, sendEach } from '../lib/corrections.js'
  import { arrowTarget, sectionChosen, toggled, withRange, withSection, rememberedRows } from '../lib/selection.js'
  import { dragSelect } from '../lib/dragSelect.js'
  import { ROUND_MAX } from '../../../cloudflare/src/rounds.ts'
  import { character as layerCharacter, occurrences, candidates as layerCandidates, gallery as layerGallery, decades, bookGallery as layerBooks } from '../lib/layers.js'
  import { t, around, withText, localName, locale, localize, delocalize, formatNumber, formatCompactNumber } from '../lib/i18n.svelte.js'
  import { rememberLastBrowse } from '../lib/cropReturn.js'
  import { SearchGroups, groupOf } from '../lib/searchGroups.svelte.js'
  import { UNASSIGNED_READING, readAsParam, CHARACTER_ORDERS, LISTING_ORDERS, collectionAddress, expandFor, formAddress, galleryAddress, galleryPage, graphemeAddress, graphemeOf, readCollectionParams, readDisplayParams, selectedGroups, structureAddress, toggleGroupParam, workMatchesDocument } from '../lib/addresses.js'
  import { compareAddress } from '../lib/compare.js'
  import { structureDetail } from '../lib/layers.js'
  import { formGlyphs } from '../lib/forms.js'
  import { corpusScope, bookPage, bookScope, bookSortParam, styleCounts, BOOK_MORE_PER, BOOK_PER_OPTIONS, BOOK_PER_DEFAULT, BOOK_PER_KEY, bookPerParam, bookRemaining, nextEmptyBook, removeFromBooks } from '../lib/gallery.js'
  import { keyText } from '../lib/codePoints.js'
  import { useSession } from '../lib/session.svelte.js'
  import { galleryName, galleryTitle } from '../lib/citation.js'
  import { graphemeLabel, labelParts } from '$worker/graphemeLabel.ts'
  import { roundAddress } from '../lib/reviewRounds.js'
  import { hasCharacterPage, pointOf } from '../lib/issues.js'
  import BulkBar from '../components/BulkBar.svelte'
  import { cardTargets, cardTiers, galleryCount, isSeal } from '../lib/cardTiers.js'
  import { WIDENED_CAP } from '$worker/graphemeTotals.ts'
  import { afterBurst, countsMoved, latest, listDone, owed, savedTile, withSummary } from '../lib/galleryCounts.js'
  // `initial` is the collection page the server rendered: the seed it shuffled with, the filters in the
  // address, the progress line and, for a search, a grapheme or a work, the collection's rows; without
  // rows the view loads them and the corpus sample itself, with the same seed and filters.
  // `gallery` is a character's or a grapheme's page instead (`lib/gallery.js`).
  // `addressed` is the collection, character and grapheme pages, whose address this view keeps; the Flagged view
  // and the collection behind a crop's dialog leave theirs alone.
  // `shown` is the character or grapheme on show, for the page's title; the view changes it in place.
  let { flagged: initialFlagged = false, addressed = false, inspect, ink = 'original', onink = () => {}, initial = null, gallery = null, shown = $bindable() } = $props()
  const urlCollection = untrack(() => readCollectionParams(page.url.searchParams, { defaultFlagged: initialFlagged }))
  let flagged = $state(urlCollection.flagged)
  const session = useSession()
  const asked = untrack(() => initial), first = asked?.result ? asked : null, opened = untrack(() => gallery)
  let data = $state(first?.result ?? (opened ? { query: opened.picked.char, total: opened.total, available: opened.available,
    categories: [], documents: [], counts: {} } : null))
  let items = $state(first?.result ? listedRows(first.result, first.result.order) : []), error = $state(''), refused = $state(false), loading = $state(!first && !opened)
  // On a form's page the address's `grapheme` narrows its examples (`readAs`), and is no filter of the collection.
  let grapheme = $state(asked?.grapheme ?? (opened?.attributions ? '' : urlCollection.grapheme)), work = $state(asked?.work ?? urlCollection.work), seed = $state(asked?.seed ?? shuffleSeed())
  let layerG = $state(asked?.g ?? urlCollection.g), layerSt = $state(asked?.st ?? urlCollection.st), layerFm = $state(asked?.fm ?? urlCollection.fm)
  const hasLayerFilter = $derived(Boolean(layerG || layerSt || layerFm))
  const unknown = $derived(!flagged && ((layerG === 'unknown' && !layerSt && !layerFm) ? 'grapheme' : (layerSt === 'unknown' && !layerG && !layerFm) ? 'structure' : (layerFm === 'unknown' && !layerG && !layerSt) ? 'form' : ''))
  // The IDS pattern the collection is narrowed to: the characters built so, listed one after another.
  let ids = $state(asked?.ids ?? urlCollection.ids)
  // Every character the pattern finds, as its listing's first page counted them.
  let matched = $state.raw(first?.result?.matched ?? null)
  // The layer filters and the pattern, which a search, a grapheme or a character each take the place of.
  const clearLayerFilters = () => { layerG = ''; layerSt = ''; layerFm = ''; ids = '' }
  // The collection's crops are dealt from the seed (`random`) or listed character by character in one of
  // `LISTING_ORDERS` (code-point order, or grapheme by grapheme by their crops), which the address names. A
  // grapheme is always dealt from the seed, and so is a work the server lists in no order (more than eight
  // works, or works too large to count by character): the reader's order stays chosen, and comes back with another work or none.
  let deal = $state(
    asked
      ? (LISTING_ORDERS.includes(asked.order) && (asked.order !== 'page' || Boolean(asked.work))
          ? asked.order
          : (asked.work && asked.order !== 'random' ? 'page' : 'random'))
      : urlCollection.order
  )
  const orderable = $derived(!flagged && !picked && !grapheme)
  const pageOrderable = $derived(!flagged && !picked && Boolean(work))
  const ordered = $derived(deal === 'page' ? pageOrderable : deal !== 'random' && orderable)
  // On phones, secondary query filters and display controls fold behind compact disclosure toggles so
  // the search box and gallery tiles appear immediately without scrolling past a wall of controls.
  const foldId = $props.id()
  const mobileFiltersId = `${foldId}-filters`, mobileFilterStripId = `${foldId}-filter-strip`, mobileViewId = `${foldId}-view`
  let mobileFiltersOpen = $state(false), mobileViewOpen = $state(false)
  const mobileFilterCount = $derived(
    (filter !== 'all' ? 1 : 0) +
    (!picked && style ? 1 : 0) +
    (!picked && ids ? 1 : 0) +
    (!picked && layerG ? 1 : 0) +
    (!picked && layerSt ? 1 : 0) +
    (!picked && layerFm ? 1 : 0) +
    (orderable && deal !== 'random' && !unordered ? 1 : 0)
  )
  const mobileViewCount = $derived(
    (ink !== 'original' ? 1 : 0) +
    (layout !== 'collage' ? 1 : 0) +
    (showWithheld ? 1 : 0) +
    (hideReviewed ? 1 : 0) +
    (showReported ? 1 : 0) +
    (selecting ? 1 : 0)
  )
  // Whether the server listed the last first page from the seed though an order was asked (works too large to count).
  let unordered = $state(Boolean(first?.result && LISTING_ORDERS.includes(asked?.order) && first.result.order !== asked.order))
  /** A page's rows as listed in `order`: each crop keeps the heading it was listed under and that heading's
   *  crops, which head it wherever a save relabels it to. A heading already on show keeps the count it came
   *  with, so a count that moved between pages does not split it. A listing without an order is as it came. */
  function listedRows(result, order, shown = []) {
    if (!LISTING_ORDERS.includes(order) || order === 'page') return result.items
    const earlier = new Map(shown.filter(item => item.listedUnder !== undefined).map(item => [item.listedUnder, item.listedTotal]))
    return result.items.map(item => {
      const [under, total, strokes] = result.heads?.[item.label] ?? [item.label, null]
      return { ...item, listedUnder: under, listedTotal: earlier.get(under) ?? total, ...(order === 'strokes' ? { listedStrokes: strokes ?? null } : {}) }
    })
  }
  // The order the crops on show were listed in, or null: until the listing asked for answers, the crops of
  // the order before stay, without headings.
  let orderedRows = $state(LISTING_ORDERS.includes(first?.result?.order) ? first.result.order : null)
  let query = $state(asked?.q ?? opened?.picked.char ?? urlCollection.q)
  let choosing = $state(false), catalogueRequest = null
  // Search by image: open with the image the box was given, or none yet.
  let imaging = $state(null)
  let ImageSearchComponent = $state.raw(null)
  let imageSearchLoad = null
  function loadImageSearch() {
    if (ImageSearchComponent || imageSearchLoad) return
    imageSearchLoad = import('../components/ImageSearch.svelte').then(m => {
      ImageSearchComponent = m.default
    }).catch(() => {
      imageSearchLoad = null
      imaging = null
    })
  }
  function openImageSearch(file) {
    loadImageSearch()
    if (file || !imaging) imaging = { file, key: (imaging?.key ?? 0) + 1 }
  }
  let GraphemeGridComponent = $state.raw(null), graphemeGridLoad = null
  let NgramGridComponent = $state.raw(null), ngramGridLoad = null
  let VisualGroupsComponent = $state.raw(null), visualGroupsLoad = null
  function loadGraphemeGrid() {
    if (GraphemeGridComponent || graphemeGridLoad) return
    graphemeGridLoad = import('../components/GraphemeGrid.svelte').then(m => { GraphemeGridComponent = m.default }).catch(() => { graphemeGridLoad = null })
  }
  function loadNgramGrid() {
    if (NgramGridComponent || ngramGridLoad) return
    ngramGridLoad = import('../components/NgramGrid.svelte').then(m => { NgramGridComponent = m.default }).catch(() => { ngramGridLoad = null })
  }
  function loadVisualGroups() {
    if (VisualGroupsComponent || visualGroupsLoad) return
    visualGroupsLoad = import('../components/VisualGroups.svelte').then(m => { VisualGroupsComponent = m.default }).catch(() => { visualGroupsLoad = null })
  }
  $effect(() => { if (counting) loadNgramGrid() })
  $effect(() => { if (picked && !structure && !form && expand === 'grapheme' && !byBook && !byStructure) loadVisualGroups() })
  let filter = $state(asked?.group ?? urlCollection.group), requestId = 0, closed = false
  // Set once the view runs in the browser: a page without scripts never loads its rows, so it is not busy.
  let mounted = $state(false), routed = false
  onMount(() => { mounted = true })
  const urlDisplay = untrack(() => readDisplayParams(page.url.searchParams))
  const bookFiltered = $derived(Boolean(work))
  let roles = $state(untrack(() => flagged ? roleGroups : readRoles(page.url.searchParams.get('roles'), Boolean(work))))
  const roleVisible = item => inRoles(item, roles)
  const roleLabel = item => t(`cropRole.${roleName(item)}`)
  function changeRoles(value) {
    roleLoads = 0
    roles = value
    bookAutoLoads = new Map()
    showInAddress()
  }
  function applyWork(nextWork) {
    const wasBook = Boolean(work)
    const isBook = Boolean(nextWork)
    work = nextWork
    if (!flagged && wasBook !== isBook) {
      roles = defaultRolesFor(isBook)
      roleLoads = 0
    }
    if (isBook && deal === 'random') deal = 'page'
    else if (!isBook && deal === 'page') deal = 'random'
  }
  // The Flagged view hides crops already reviewed in the inspector by default; the choice is
  // remembered across visits, and an explicit URL param overrides it.
  let showReported = $state(urlDisplay.reported ? urlDisplay.reported === 'show' : stored('atlas.showReported', false))
  function toggleReported() {
    showReported = !showReported
    remember('atlas.showReported', showReported)
    showInAddress()
    load()
  }
  // Crops the alignment repair withheld are left out of browsing unless asked for; the choice is
  // remembered too. The Flagged view always shows them.
  let showWithheld = $state(urlDisplay.withheld ? urlDisplay.withheld === 'show' : stored('atlas.showWithheld', false))
  function toggleWithheld() {
    showWithheld = !showWithheld
    remember('atlas.showWithheld', showWithheld)
    load()
  }
  const withheldParam = () => !flagged && showWithheld ? 'show' : null
  // Crops already reviewed (confirmed, flagged or hard to read) can be left out of the gallery, so what
  // still needs work is all there is to see and select; the choice is remembered. The Flagged view lists
  // only such crops, so it shows them all. A crop leaves as soon as it is reviewed.
  let hideReviewed = $state(urlDisplay.reviewed ? urlDisplay.reviewed === 'hide' : stored(REVIEWED_COOKIE, asked?.hideReviewed ?? false))
  // A pair or trigram is reviewed when every crop of its place is.
  const reviewed = item => item.origin === 'run' ? Boolean(item.crops?.length) && item.crops.every(reviewed)
    : (state => state === 'checked' || waiting(state))(tileState(item))
  const hidden = item => hideReviewed && !flagged && !unknown && reviewed(item)
  // A listing of the collection asks for the crops still to review alone while the reviewed ones are hidden, so
  // it never reads pages of crops it would not show (`open`); the state it was read in stays with its rows, and
  // a further page asks in that state. Unknown-layer crops are marked by reviewers themselves, so like Flagged
  // they are shown regardless of `hideReviewed` while keeping `reviewed=hide` in the URL for when turned off.
  // Composable layer filters (`g`, `st`, `fm`) are orthogonal to review status, so the Reviewed toggle works
  // normally in layer-filter mode too.
  const listState = () => flagged ? 'attention' : !unknown && hideReviewed ? 'open' : 'all'
  // Whether a listing found no crop at all, those it left out as reviewed counted.
  const foundNone = result => result.total + (result.reviewed_count ?? 0) <= 0
  const unreviewed = list => list.filter(item => !hidden(item))
  function toggleReviewed() {
    hideReviewed = !hideReviewed
    remember(REVIEWED_COOKIE, hideReviewed); sendReviewedChoice(hideReviewed)
    if (hideReviewed) bookAutoLoads = new Map()
    if (!picked && !flagged) load()
    else showInAddress()
    anchor = null
  }
  // How many withheld crops the view leaves out: a picked character's from its gallery, else the listing's.
  const withheldCount = $derived(picked ? localWithheld : data?.withheld_count ?? null)
  // A picked character's withheld crops its gallery left out, or null when not counted.
  let localWithheld = $state(untrack(() => gallery)?.withheld ?? null)
  // A picked character has a gallery of its own: the occurrences this collection holds and the
  // located glyphs the corpus index knows about. They are separate lists with separate paging —
  // different services page them — and they are merged for display only.
  let picked = $state(opened?.picked ?? null), expand = $state(opened?.expand ?? 'none'), structure = $state(opened?.structure ?? null), form = $state(opened?.form ?? null), local = $state(opened?.local ?? []), corpus = $state(opened?.corpus ?? [])
  let visual = $state(opened?.visual ?? ''), analysis = $state(opened?.analysis ?? null), familyTotal = $state(opened?.familyTotal ?? null), unassignedCount = $state(opened?.unassignedCount ?? null)
  // The grapheme one form's examples are narrowed to, by its key, 'unassigned' for those recorded as none, or
  // '' for all; and how many of the form's examples are recorded as read as each.
  let readAs = $state(opened?.readAs ?? ''), attributions = $state.raw(opened?.attributions ?? [])
  const readAsOf = () => expand === 'none' && readAs ? readAs : undefined
  const attributionSize = group => group ? group.count + group.corpus_count : 0
  const readAsGroup = $derived(readAs ? attributions.find(group => (group.grapheme ?? UNASSIGNED_READING) === readAs) ?? null : null)
  const readAsCount = $derived(attributionSize(readAsGroup))
  const formCount = $derived(attributions.length ? attributions.reduce((n, group) => n + attributionSize(group), 0) : galleryCount(picked, 'none') ?? 0)
  // A grapheme no example is recorded as has no group to take its text from.
  const readAsChar = $derived(readAsGroup?.char ?? (readAs && readAs !== UNASSIGNED_READING ? charOf(readAs) : ''))
  function chooseReadAs(value) { readAs = value; load() }
  let corpusTotal = $state(opened?.corpusTotal ?? 0), pickId = 0, readingPick = 0, corpusFault = $state(opened?.corpusFault ?? null)
  // Where each list's next page starts: the cursor its last page named, or null at its end.
  let localAfter = $state(opened?.localAfter ?? null), corpusAfter = $state(opened?.corpusAfter ?? null)
  // Whether the collection's list has answered a page since it was last cleared.
  let localAnswered = $state(Boolean(opened))
  // The style group the gallery is narrowed to ('' for all), and each list's counts by style group.
  // `styled` is whether the server files crops by style at all.
  let style = $state(opened?.style ?? asked?.style ?? urlCollection.style), styled = $state(opened?.styled ?? false)
  // A gallery placed by its books' dates (`year`, oldest first) instead of by style, and the years it is
  // narrowed to ('1600-1699', `undated`, or '' for all), with each decade's crops for the period filter.
  let dateOrder = $state(opened?.order ?? ''), bookSort = $state(opened?.sort ?? ''), yearRange = $state(opened?.years ?? ''), galleryWork = $state(opened?.work ?? ''), decadeCounts = $state(null)
  const dateParams = () => expand === 'variants' ? {} : { order: dateOrder === 'year' ? 'year' : undefined, years: yearRange || undefined }
  // Grouped by book (`book`) or narrowed to one work (`galleryWork`), the gallery is its books, the most crops first, each with the crops of
  // it read so far; `booksAfter` is where the next books start and a book's `next` where its own crops do.
  let galleryBooks = $state(opened?.books ?? []), booksAfter = $state(opened?.booksAfter ?? null), growingBook = $state(''), failedBook = $state(''), bookAutoLoads = $state(new Map()), booksRead = 0
  let galleryWorkList = $state([]), galleryWorksLoading = $state(false), galleryWorksFailed = $state(false), galleryWorksFor = '', galleryWorksRequest = 0
  const canFilterGalleryBook = $derived(Boolean(picked && !structure && !form && expand !== 'variants'))
  let bookPer = $state(opened?.per ?? untrack(() => bookPerParam(page.url.searchParams.get('per'))) ?? bookPerParam(stored(BOOK_PER_KEY, BOOK_PER_DEFAULT)) ?? BOOK_PER_DEFAULT)
  function setBookPer(value) {
    if (value === bookPer) return
    bookPer = value
    remember(BOOK_PER_KEY, value)
    if (picked && byBook) load()
  }
  const byBook = $derived(expand !== 'variants' && (dateOrder === 'book' || Boolean(galleryWork)))
  const byStructure = $derived(dateOrder === 'structure' && expand === 'grapheme')
  let cropStructures = $state(new Map())
  // The names already asked for: one with no 構形 has no entry in `cropStructures`, and is not asked again.
  const askedStructures = new Set()
  $effect(() => {
    if (!picked || !byStructure) return
    const names = cropStructureNames(baseDisplay)
    const missing = names.filter(name => !askedStructures.has(name) && !untrack(() => cropStructures).has(name))
    if (!missing.length) return
    for (const name of missing) askedStructures.add(name)
    let live = true, settled = false
    const forget = () => { for (const name of missing) askedStructures.delete(name) }
    standing(missing, untrack(() => cropStructures)).then(found => { settled = true; if (live) cropStructures = found; else forget() }, () => { settled = true; forget() })
    return () => { live = false; if (!settled) forget() }
  })
  let localStyles = $state(opened?.localStyles ?? null), corpusStyles = $state(opened?.corpusStyles ?? null)
  let localStylesReviewed = $state(opened?.localStylesReviewed ?? null), corpusStylesReviewed = $state(opened?.corpusStylesReviewed ?? null)
  let localStylesFlagged = $state(opened?.localStylesFlagged ?? null), corpusStylesFlagged = $state(opened?.corpusStylesFlagged ?? null)
  // Whether the corpus has answered this gallery's first page; a page the server rendered has it.
  let corpusAnswered = $state(Boolean(opened))
  // A run the collection holds no crop of, read one character at a time: its characters are tabs, and
  // the gallery on show is the chosen one's.
  let split = $state(null), splitting = false
  const subject = $derived(picked?.code_point ? { char: picked.char, code_point: picked.code_point, of: expand === 'grapheme' ? 'grapheme' : 'character' } : null)
  $effect(() => { shown = subject })
  /**
   * The address says what is on show, so it can be shared and reloaded: a character's page or a
   * grapheme's with what it is narrowed to, or the collection with its search and filters. The view changes what it
   * shows in place and rewrites the address to match, so typing never leaves the page.
   */
  const displayOptions = () => ({
    roles: flagged ? '' : roleParam(roles, bookFiltered),
    reviewed: hideReviewed ? 'hide' : '',
    withheld: showWithheld ? 'show' : '',
    layout: layout === 'grid' ? 'grid' : '',
    ink: ink === 'bw' ? 'bw' : '',
  })
  const structureGrapheme = () => graphemeOf(picked)?.code_point || picked?.code_point || ''
  const shownAddress = () => structure
    ? structureAddress(structure.id, structureGrapheme(), displayOptions())
    : form
      ? formAddress(form.id, form.grapheme, displayOptions(), form.form)
      : picked?.code_point
      ? galleryAddress(picked, expand, { grapheme: readAs, visual, style, ...(expand === 'variants' ? {} : { order: dateOrder, sort: byBook ? bookSort : '', per: byBook && bookPer !== BOOK_PER_DEFAULT ? bookPer : '', years: yearRange, work: galleryWork }), ...displayOptions() })
      // Text still being chosen from the candidate list is not a search yet.
      : collectionAddress({ q: choosing ? '' : query.trim(), grapheme, work, group: filter, style, order: deal, g: layerG, st: layerSt, fm: layerFm, ids, flagged: flagged ? '1' : '', reported: flagged && showReported ? 'show' : '', ...displayOptions() })
  let suppressNextHistory = false
  function showInAddress(mode = 'push') {
    // While a crop is open the address is the crop's; the list's own entry keeps the list's. Until the
    // router is up it cannot be rewritten, and the view writes it once it is (`routed`).
    if (mode === 'none' || page.state.inspect || !routed) return
    const write = mode === 'replace' ? replaceState : pushState
    if (flagged) {
      const onFlaggedRoute = delocalize(location.pathname).path === '/flagged'
      const [, search = ''] = collectionAddress({
        q: choosing ? '' : query.trim(), grapheme, work, group: filter, style, order: deal,
        g: layerG, st: layerSt, fm: layerFm, ids,
        flagged: onFlaggedRoute ? '' : '1', reported: showReported ? 'show' : '',
        ...displayOptions(),
      }).split('?')
      const target = location.pathname + (search ? '?' + search : '')
      if (location.pathname + location.search !== target) write(target, page.state)
      rememberLastBrowse(target, p => delocalize(p).path)
      return
    }
    if (!addressed) return
    const [path, search = ''] = shownAddress().split('?')
    const target = localize(path) + (search && '?' + search)
    // A shallow rewrite leaves `page.url` as it was loaded, so the address bar is what is compared.
    if (location.pathname + location.search !== target) write(target, page.state)
    rememberLastBrowse(target, p => delocalize(p).path)
  }
  // The unfiltered homepage, or one narrowed to a script group, shows the collection's own rows and then
  // a bounded corpus sample of the same group. The
  // sample is normalised by the same adapter and deduplicated against what is already on the page. The
  // view reads it with the rows, once it shows.
  let sample = $state([]), sampleFault = $state(null)
  let collection = $state(asked?.collection ?? null)
  let groupStats = $state(asked?.groupStats ?? null)
  async function readCollection() {
    try { collection = await request('/atlas/collection/status') } catch { /* retry on the next interval */ }
  }
  async function readGroupStats() {
    try { groupStats = await request('/atlas/groups/stats') } catch { /* retry on the next interval */ }
  }
  const FILTER_GROUP_ORDER = ['kanji', 'kana', 'seal', 'tangut', 'hangul', 'gugyeol']
  const groupMap = $derived(new Map((groupStats?.groups ?? []).map(entry => [entry.group, entry])))
  const filterGroups = $derived([
    'all',
    ...[...FILTER_GROUP_ORDER].sort((a, b) => {
      const entryA = groupMap.get(a), entryB = groupMap.get(b)
      const countA = entryA ? (flagged ? entryA.need_fixing : entryA.total) : -1
      const countB = entryB ? (flagged ? entryB.need_fixing : entryB.total) : -1
      return countB - countA
    }),
  ])
  const activeGroups = $derived(selectedGroups(filter))
  const activeGroup = $derived.by(() => {
    if (!activeGroups.length) return groupMap.get('all') ?? null
    if (activeGroups.length === 1) return groupMap.get(activeGroups[0]) ?? null
    const entries = activeGroups.map(g => groupMap.get(g)).filter(Boolean)
    if (!entries.length) return null
    const sumCounts = key => {
      const out = Object.fromEntries(FINE_STYLES.map(s => [s, 0]))
      let any = false
      for (const e of entries) {
        if (!e[key]) continue
        any = true
        for (const s of FINE_STYLES) out[s] += e[key][s] ?? 0
      }
      return any ? out : null
    }
    return {
      group: filter,
      total: entries.reduce((sum, e) => sum + (e.total ?? 0), 0),
      checked: entries.reduce((sum, e) => sum + (e.checked ?? 0), 0),
      reviewed: entries.reduce((sum, e) => sum + (e.reviewed ?? 0), 0),
      need_fixing: entries.reduce((sum, e) => sum + (e.need_fixing ?? 0), 0),
      styles: sumCounts('styles'),
      styles_reviewed: sumCounts('styles_reviewed'),
      styles_flagged: sumCounts('styles_flagged'),
    }
  })
  const browseStyles = $derived(!flagged && !query.trim() && !grapheme && !work ? (activeGroup?.styles ?? data?.styles ?? null) : (data?.styles ?? null))
  const browseStylesReviewed = $derived(!flagged && !query.trim() && !grapheme && !work ? (activeGroup?.styles_reviewed ?? data?.styles_reviewed ?? null) : (data?.styles_reviewed ?? null))
  const browseStylesFlagged = $derived(!flagged && !query.trim() && !grapheme && !work ? (activeGroup?.styles_flagged ?? data?.styles_flagged ?? null) : (data?.styles_flagged ?? null))
  const bottomChecked = $derived(!picked && activeGroup ? activeGroup.checked : data?.counts?.checked)
  const workFlagged = $derived.by(() => {
    if (!work || !data?.documents?.length) return null
    const matched = data.documents.filter(doc => workMatchesDocument(work, doc.id))
    if (!matched.length) return null
    return matched.reduce((sum, doc) => sum + (doc.flagged ?? 0) + (doc.hard ?? 0), 0)
  })
  const bottomFlagged = $derived(!picked && work ? (workFlagged ?? data?.counts?.flagged) : !picked && activeGroup ? activeGroup.need_fixing : data?.counts?.flagged)
  // Unfiltered, the catalogue's own list: a further page keeps it, and so leaves everything gathered from it alone.
  const categories = $derived(flagged ? (data?.categories ?? []).filter(c => c.flagged || c.hard) : data?.categories ?? [])
  // Whether the graphemes are listed from the most crops, from the fewest or by code point; the choice is remembered.
  let order = $state((order => ['fewest', 'code'].includes(order) ? order : 'most')(stored('atlas.browseOrder', 'most')))
  function orderBy(value) { order = value; remember('atlas.browseOrder', value) }
  // Every crop by character and grapheme (`graphemeCounts`), read once the first rows show, and again
  // after a save that moves a crop between them; the Flagged view has no use for them. Without them (the
  // local review service has none, or a read failed) the grapheme browser counts the catalogue's crops, and a
  // tile states no count.
  // The frequent graphemes above the collection need them too, and offer to read them again after a failure.
  let cropCounts = $state(null), countsAsked = false, countsFailed = $state(false)
  const countsRead = latest()
  /** Answers whether the counts stand as read, by this read or a later one. */
  async function loadCounts(again = false) {
    if (flagged || countsAsked && !again) return true
    countsAsked = true
    // Of reads that overlap the last begun is the one taken, whichever comes in last.
    const current = countsRead()
    if (!cropCounts) countsFailed = false
    try {
      const found = await graphemeCounts()
      if (closed || !current()) return true
      cropCounts = found; countsFailed = false
      // Under a script group, an empty listing waits for these counts to tell whether the corpus holds its grapheme.
      if (filter !== 'all' && !picked && !loading && data) openEmptyGrapheme(data)
      return true
    }
    // Counts read before stand.
    catch { if (!closed && current() && !cropCounts) countsFailed = true; return !current() }
  }
  let unknownTotals = $state(null)
  const unknownCountsRead = latest()
  let unknownCountsScope = ''
  function unknownFilterParams() {
    const q = choosing ? '' : query.trim()
    const st = style || ''
    const grp = filter && filter !== 'all' ? filter : ''
    const scoped = Boolean(work || q || grapheme || grp || st || showWithheld)
    if (!scoped) return {}
    return {
      document: work || null,
      q: q || null,
      grapheme: grapheme || null,
      group: grp || null,
      style: st || null,
      withheld: showWithheld ? 'show' : 'hide',
    }
  }
  async function loadUnknownCounts(force = false) {
    if (flagged) return
    const params = unknownFilterParams()
    const key = JSON.stringify(params)
    if (!force && key === unknownCountsScope) return
    unknownCountsScope = key
    const current = unknownCountsRead()
    try {
      const found = await unknownCounts(params)
      if (!closed && current()) unknownTotals = found
    } catch { if (current()) unknownCountsScope = '' }
  }
  /** The label of the unknown layer on show, or null when the collection is not narrowed to one. */
  const unknownLabel = $derived(unknown ? t(unknownLayerLabel(unknown)) : null)
  function toggleFlagged() {
    const next = !flagged
    clearTimeout(searchTimer); pickId += 1; catalogueRequest?.abort()
    flagged = next
    if (next) {
      roles = roleGroups
      roleLoads = 0
      choosing = false; split = null; visual = ''; analysis = null; familyTotal = null; unassignedCount = null
      picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false
    } else {
      roles = defaultRolesFor(Boolean(work))
      roleLoads = 0
      loadUnknownCounts()
    }
    showInAddress(); load()
  }
  function setLayerFilter({ g = '', st = '', fm = '' }) {
    if (g === layerG && st === layerSt && fm === layerFm) return
    clearTimeout(searchTimer); pickId += 1; catalogueRequest?.abort()
    layerG = g; layerSt = st; layerFm = fm
    if (g || st || fm) {
      ids = ''
      if (picked) clearSelection()
      choosing = false; split = null; visual = ''; analysis = null; familyTotal = null; unassignedCount = null
      picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false
    }
    load()
  }
  // The order a pattern put in place of the shuffle, which lifting the pattern brings back.
  let shuffledBefore = ''
  /** Narrow the collection to the characters a pattern finds, in place of a search; '' lifts it. */
  function setIds(pattern) {
    if (pattern === ids) return
    clearTimeout(searchTimer); pickId += 1; catalogueRequest?.abort()
    if (pattern) {
      clearSelection(); clearLayerFilters()
      choosing = false; split = null; visual = ''; analysis = null; familyTotal = null; unassignedCount = null
      query = ''; grapheme = ''
      picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false
      // Characters found so are listed one after another; a work keeps its own pages' order.
      if (deal === 'random' && !flagged) { deal = work ? 'page' : 'code'; shuffledBefore = deal }
    } else if (shuffledBefore && deal === shuffledBefore) deal = 'random'
    if (!pattern) shuffledBefore = ''
    ids = pattern; matched = null
    load()
  }
  // The catalogue's own array, which a further page keeps, so paging does not gather them again.
  const wholeCategories = $derived(data?.categories ?? [])
  // How many crops the site holds of each written form and of each grapheme, the collection's and the
  // corpus's together and withheld ones among them, whatever the filters: a tile reads its form's count
  // and its grapheme's.
  // Without them a tile shows no count: the catalogue's own leave out the corpus.
  const tileCounts = $derived.by(() => {
    if (!cropCounts) return null
    const { forms, groups, keys, shapes, under } = cropTotals(cropCounts)
    return { forms, groups, keys, shapes, under, formRank: ranking(forms.values()), groupRank: ranking(groups.values()) }
  })
  /** Each count's place among `counts`, most first; equal counts share a place. */
  function ranking(counts) {
    const sorted = [...counts].sort((a, b) => b - a), first = new Map()
    sorted.forEach((n, i) => { if (!first.has(n)) first.set(n, i + 1) })
    return { of: n => first.get(n), total: sorted.length }
  }
  /** A tile's count: its form's glyphs, then its grapheme's where that holds more (`text`); what they
   *  are, with their places among all forms and graphemes (`lines`, the count's title); and the places
   *  alone (`ranks`, the hover panel's, below the count it no longer puts in the collage caption). A
   *  crop that names no grapheme takes its form's from the counts. */
  function tileCount(item) {
    if (!tileCounts || isUnassigned(item)) return null
    const key = countedUnder(tileCounts, item.label, item.grapheme?.code_point ?? item.grapheme)
    const form = tileCounts.forms.get(item.label), all = tileCounts.groups.get(key)
    if (!form) return null
    const place = { form: item.label, count: form, rank: tileCounts.formRank.of(form), total: tileCounts.formRank.total }
    const lines = [t('tile.countForm', place)], ranks = [t('tile.rankForm', place)]
    if (all > form) {
      const percent = form / all * 100
      const share = percent < 1 ? t('tile.countShareBelow', { percent: 1 }) : percent > 99 ? t('tile.countShareAbove', { percent: 99 }) : t('tile.countShare', { percent: Math.round(percent) })
      const group = { grapheme: graphemeLabel(charOf(key)), count: all, forms: tileCounts.shapes.get(key) ?? 0,
        rank: tileCounts.groupRank.of(all), total: tileCounts.groupRank.total, share }
      lines.push(t('tile.countGrapheme', group)); ranks.push(t('tile.rankGrapheme', group))
    }
    return { text: all > form ? t('tile.countWithin', { count: form, all }) : t('tile.count', { count: form }), lines, ranks }
  }
  // Read once the first rows show: the database answers one read at a time, and the rows come first.
  $effect(() => { if (!flagged && !loading) untrack(loadCounts) })
  // The hover panel's details, less what the caption under it shows whole. A line the caption also
  // gives comes as `{ cut, whole, short }`: the panel shows `whole` where the caption cuts its `cut`
  // part short or hides it (`markCut`), and `short`, what the line adds, where it shows it whole: the
  // work's page and the copy's date of composition beside its year.
  function panelDetails(item) {
    const dating = datingLine(item), composed = item.dating?.composed
    const work = workTitle(item), page = item.page_number ? t('tile.page', { page: item.page_number }) : null
    return cropDetails(item).map(line => line === dating && tileDate(item) ? { cut: 'year', whole: line, short: composed ? eventLabel('composed', composed) : null }
      : work && line === [work, page].filter(Boolean).join(' · ') ? { cut: 'work', whole: line, short: page } : line)
  }
  /** Marks each part of a tile's caption that is cut short or hidden, so its hover panel gives it whole. */
  function markCut(tile) {
    for (const part of ['work', 'year']) {
      const shown = tile.querySelector('.tile-' + part)
      tile.toggleAttribute('data-cut-' + part, !!shown && (!shown.offsetParent || shown.scrollWidth > shown.clientWidth + 1))
    }
  }
  // A tile opens its gallery only while corpus glyphs are listed: with a work chosen, it narrows the
  // work's listing instead, and corpus glyphs belong to no work.
  const countsCorpus = $derived(!flagged && !work)
  // The characters the site counts, gathered under their graphemes: 仮 and 假 are one tile, and its count
  // the grapheme's total, whatever the filters. A script group keeps its own script's characters, and a
  // work the graphemes the collection holds crops of.
  const graphemes = $derived.by(() => {
    const groups = gatherGraphemes({ categories, counts: cropCounts, flagged, collected: Boolean(work),
      ...(activeGroups.length ? { inScript: text => activeGroups.includes(categoryOf(text)) } : {}) })
    return sortGraphemes(groups, order)
  })
  // Read only with a grapheme chosen: gathering the graphemes sorts thousands of them, and every page of
  // the collection brings their counts again.
  // The browse panel waits for its graphemes while none are in and a read that brings them is on its way.
  const graphemesLoading = $derived(!graphemes.length && (!data && !error || loading || summaryReading || !flagged && !cropCounts && !countsFailed))
  const chosenGrapheme = $derived(grapheme ? graphemes.find(group => group.key === grapheme) : undefined)
  // The browse panel counts single graphemes, pairs or trigrams; the choice is remembered. Runs are
  // counted for the work chosen, or the whole collection, and read when the panel first shows them.
  // A save can relabel part of a run, so it drops the counts and the panel reads them again.
  let unit = $state(stored('atlas.browseUnit', 'grapheme')), runs = $state(null), runsFailed = $state(false), runsFor = null, runsRequest = 0
  const counting = $derived(Object.hasOwn(NGRAM_KINDS, unit) && !flagged)
  function countBy(value) { unit = value; remember('atlas.browseUnit', value) }
  async function loadRuns() {
    const scope = work, kind = unit, id = ++runsRequest
    runsFor = kind + '|' + scope; runs = null; runsFailed = false
    try {
      const found = await ngramCounts(kind, scope)
      if (!closed && id === runsRequest) runs = found.items
    } catch { if (!closed && id === runsRequest) runsFailed = true }
  }
  function runsChanged() { if (counting) loadRuns(); else { runsFor = null; runsRequest += 1 } }
  $effect(() => { if (counting && unit + '|' + work !== runsFor) untrack(loadRuns) })
  // The works are on their way while no listing has come, while one came without them, or while the summary is read.
  const worksLoading = $derived(!data?.documents?.length && (!data && !error || loading || summaryReading))
  const works = $derived((data?.documents ?? []).filter(w => !flagged || w.flagged || w.hard)
    .map(w => ({ ...w, count: flagged ? w.flagged + w.hard : w.total })))
  /** The label a tile shows. `identity.js` names an unassigned crop and a group without a label in
   * English, because it also runs outside the interface; the interface says it in the reader's language. */
  const shownLabel = item => isUnassigned(item) ? t('corpus.unassigned') : item.label
  // The grapheme a crop's written form belongs to: its own, or the one the counts file its form under.
  const tileGrapheme = item => graphemeChar(item) ?? (tileCounts?.keys.has(item.label) ? charOf(tileCounts.keys.get(item.label)) : null)
  // The grapheme beside the written form: always when the form is unassigned, else only when it is written
  // otherwise than the form; katakana counts as its own writing (ハ stands alone, 𛂞 は and 嶋 島 do not).
  // Alone it stands for the grapheme, by its label; beside a form it is the head.
  const shownGrapheme = item => { const g = tileGrapheme(item); return !g ? null : isUnassigned(item) ? graphemeLabel(g) : kanaFolded(g) !== kanaFolded(item.label ?? '') ? g : null }
  // A tile's name for a screen reader: its form, then its grapheme where the caption shows one.
  const tileName = item => shownGrapheme(item) ? `${shownLabel(item)} (${shownGrapheme(item)})` : shownLabel(item)
  const groupLabel = group => group.id === 'unassigned' ? t('corpus.unassigned')
    : group.label === 'Similar forms' ? t('explore.similarForms') : group.label
  /** Whether a crop still waits for a person: flagged, or hard to read after two reviewers skipped it. */
  const waiting = state => state === 'flagged' || state === 'hard'
  /** One state per tile: checked, flagged or hard get a corner badge and outline; withheld and plain a dot.
   * Needs fixing lists only crops waiting for a person, so there they carry no mark of it. */
  function tileState(item) {
    if (item.state === 'checked' || item.state === 'flagged' || item.state === 'hard') return item.state
    const kind = repairOf(item)?.kind
    return kind === 'verified' ? 'checked' : kind === 'withheld' ? 'withheld' : 'plain'
  }
  // The units the inspector may step through: the character's own records when a gallery is open, the
  // collection's rows otherwise. It is never empty on the ordinary homepage, so Next keeps working.
  const visibleLocal = $derived(local.filter(item => matchesVisualGroup(item, visual)))
  const editable = $derived((picked ? visibleLocal : items).filter(item => (item.origin ?? 'collection') === 'collection'))
  /** The same record from two services: an exact id match is the only dedup that is certain. */
  function sameInk(unit, other) {
    return Boolean(unit?.id) && (unit.id === other.id || unit.id === other.identity_key)
  }
  const corpusOnly = $derived(picked ? corpus.filter(other => !visibleLocal.some(unit => sameInk(unit, other))) : [])
  // With no style group chosen, a character's or grapheme's gallery reads as one list in style order:
  // running and cursive first, each group's own crops before its corpus glyphs. The two lists page
  // apart, each in that order, so a tile is shown once neither list can still bring one that goes
  // before it. A tile's place is its group's rank, doubled, plus one for the corpus; a list with
  // nothing more to bring holds nothing back. A variants widening lists each character in turn, in
  // style order within it, so its two lists are shown one after the other, as are those of a server
  // that files no crop by style.
  // Placed by date, the two lists merge the same way by their books' years, the undated last.
  const byYear = $derived(dateOrder === 'year' && expand !== 'variants')
  const merged = $derived(styled && !style && expand !== 'variants' && !byYear && !byBook)
  // A list is done once its last page named no next one, or it holds all a variants widening lists.
  const listsTo = $derived(expand === 'variants' ? WIDENED_CAP : Infinity)
  const localDone = $derived(Boolean(visual) || listDone(localAnswered, localAfter, local.length, listsTo))
  // The corpus has said nothing until its first page arrives, and may yet bring running and cursive glyphs.
  const corpusDone = $derived(Boolean(corpusFault) || listDone(corpusAnswered, corpusAfter, corpus.length, listsTo))
  const localNext = $derived(localDone ? Infinity : 2 * (local.length ? styleRank(local.at(-1)) : 0))
  const corpusNext = $derived(corpusDone ? Infinity : 2 * (corpus.length ? styleRank(corpus.at(-1)) : 0) + 1)
  const yearKey = item => { const date = item.dating?.witness; return date ? date.start ?? date.end ?? Infinity : Infinity }
  const localNextYear = $derived(localDone ? Infinity : local.length ? yearKey(local.at(-1)) : -Infinity)
  const corpusNextYear = $derived(corpusDone ? Infinity : corpus.length ? yearKey(corpus.at(-1)) : -Infinity)
  // The counts by style group. Under a visual group the collection's own crops are narrowed here, in
  // the view, so theirs are counted from the tiles shown.
  const shownStyles = items => Object.fromEntries(FINE_STYLES.map(s => [s, items.filter(item => fineStyleOf(item) === s).length]))
  const styles = $derived(styleCounts(visual ? shownStyles(visibleLocal) : localStyles, corpusStyles))
  const stylesReviewed = $derived(styleCounts(visual ? shownStyles(visibleLocal.filter(reviewed)) : localStylesReviewed, corpusStylesReviewed))
  const stylesFlagged = $derived(styleCounts(visual ? shownStyles(visibleLocal.filter(item => waiting(tileState(item)))) : localStylesFlagged, corpusStylesFlagged))
  const bookPlace = $derived(new Map(galleryBooks.flatMap((book, i) => book.records.map(record => [record, i]))))
  const bookLoaded = $derived.by(() => {
    if (!byBook) return new Map()
    const counts = new Map()
    for (const item of galleryTiles) {
      const i = bookPlace.get(item.document)
      if (i === undefined) continue
      const key = galleryBooks[i].document
      counts.set(key, (counts.get(key) ?? 0) + 1)
    }
    return counts
  })
  const galleryTiles = $derived.by(() => {
    if (byBook) return [...visibleLocal, ...corpusOnly].map((item, i) => [bookPlace.get(item.document) ?? galleryBooks.length, i, item])
      .sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, , item]) => item)
    if (byYear) {
      // A tile's place is its year and then its list, the collection's first: a corpus glyph of 1650 waits
      // while the collection may still bring one of 1650, and the undated wait the same way.
      const before = (a, b) => a[0] < b[0] || (a[0] === b[0] && a[1] <= b[1])
      // A list with nothing more to bring holds nothing back.
      const localNext = localDone ? [Infinity, 2] : [localNextYear, 0], corpusNext = corpusDone ? [Infinity, 2] : [corpusNextYear, 1]
      const upTo = before(localNext, corpusNext) ? localNext : corpusNext
      return [...visibleLocal.map(item => [yearKey(item), 0, item]), ...corpusOnly.map(item => [yearKey(item), 1, item])]
        .filter(place => before(place, upTo)).sort((a, b) => before(a, b) ? (before(b, a) ? 0 : -1) : 1).map(([, , item]) => item)
    }
    if (!merged) return [...visibleLocal, ...corpusOnly]
    const shownUpTo = Math.min(localNext, corpusNext)
    return [...visibleLocal.map(item => [2 * styleRank(item), item]), ...corpusOnly.map(item => [2 * styleRank(item) + 1, item])]
      .filter(([place]) => place <= shownUpTo).sort((a, b) => a[0] - b[0]).map(([, item]) => item)
  })
  // The collection's own crops are listed before the corpus sample: their labels are this atlas's own
  // judgement of the crop and are what a reviewer should reach first, while a corpus record's label is
  // the source's own transcription and is mostly right already.
  const homeCorpus = $derived(sample.filter(other => !items.some(unit => sameInk(unit, other))))
  const listed = $derived(choosing ? [] : picked ? galleryTiles : [...items, ...homeCorpus])
  const counts = $derived(roleCounts(listed, dealtRuns))
  const hasTaggedRoles = $derived(hasRoles(counts))
  const currentCompareTarget = $derived.by(() => {
    if (!picked) return null
    if (structure?.id) return { kind: 'structure', id: structure.id, grapheme: picked.code_point || graphemeOf(picked)?.code_point || '' }
    if (form?.id) return { kind: 'described', id: form.id, grapheme: form.grapheme || picked.code_point || '' }
    if (expand === 'grapheme') return { kind: 'grapheme', codePoint: graphemeOf(picked)?.code_point || picked.code_point }
    return picked.code_point ? { kind: 'form', codePoint: picked.code_point } : null
  })
  const showRoles = $derived(!flagged && ((bookFiltered && hasTaggedRoles) || Boolean(roleParam(roles, bookFiltered))))
  const tagged = $derived(showRoles && hasTaggedRoles)
  const roleFiltered = $derived(listed.filter(roleVisible))
  const roleHidden = $derived(listed.length - roleFiltered.length + dealtRuns.length - roleRuns.length)
  const baseDisplay = $derived(unreviewed(roleFiltered))
  // How many of the crops and runs loaded are reviewed: left out, or that could be.
  const reviewedCount = $derived(flagged ? 0 : hideReviewed && !picked && data?.listed_state === 'open' && data.reviewed_count != null ? data.reviewed_count
    : hideReviewed ? roleFiltered.length - baseDisplay.length + roleRuns.length - runTiles.length
    : roleFiltered.filter(reviewed).length + roleRuns.filter(reviewed).length)
  function groupOrder(item) {
    const group = visualGroup(item)
    const index = (analysis?.groups ?? []).findIndex(entry => entry.id === group.id)
    // Crops in no group come first, under no heading, so none sits beneath another group's.
    return group.id === 'ungrouped' ? -1 : index >= 0 ? index : group.id === 'unassigned' ? Number.MAX_SAFE_INTEGER : 10000
  }
  // Group ids compare by code point: a locale collation would call た and タ equal.
  const byId = (a, b) => (a < b ? -1 : a > b ? 1 : 0)
  const kanaGrapheme = $derived(Boolean(picked && groupByJibo(cardTiers(picked).members)))
  const structureGroups = $derived(picked && byStructure
    ? groupCropsByStructure(baseDisplay, jiboStructureMap(baseDisplay.map(cropForm), cropStructures), (picked?.grapheme?.members ?? []).map(m => m.char))
    : [])
  const display = $derived(picked && byStructure
    ? structureGroups.flatMap(group => group.items)
    : picked && expand === 'grapheme' && !byBook
      ? [...baseDisplay].sort((a, b) => groupOrder(a) - groupOrder(b) || byId(visualGroup(a).id, visualGroup(b).id))
      : baseDisplay)
  // The counts above a listing are of the crops it shows.
  const shownIn = list => list.filter(item => roleVisible(item) && !hidden(item)).length
  // Those above a gallery are of every crop it lists, the withheld it leaves out counted apart.
  const listedLocal = $derived(visual ? visibleLocal.length : localAnswered ? data?.total ?? 0 : 0)
  // The page's count is its subject's total.
  const shareShown = $derived(Boolean(readAsOf() && picked && !structure && !form))
  const pageCount = $derived(structure || form ? listedLocal + corpusTotal : readAsOf() ? readAsCount : galleryCount(picked, expand) ?? listedLocal + corpusTotal + (localWithheld ?? 0))
  const shownItems = $derived(shownIn(items)), shownHomeCorpus = $derived(shownIn(homeCorpus))
  // The grapheme view puts a heading over each shape group; crops in no group have none. Grouped by
  // book, each book has one; after them the books of a single crop share one, and the crops of no recorded book.
  const bookHead = (book, item = null) => ({ key: 'book:' + book.document, book, count: book.count.local + book.count.corpus,
    text: book.document === 'unrecorded' ? t('explore.book.unrecorded') : book.title, date: item && book.document !== 'unrecorded' ? tileDate(item) : '' })
  const headingOf = item => {
    if (hasLayerFilter) return { key: 'unknown:' + unknown, text: unknownLabel ?? '' }
    // In an order of characters each character's crops stand under it, or each grapheme's under its head;
    // those of a few crops share a heading, in code-point order by their range, otherwise by their count. By
    // stroke count, a band over the headings names each count, and a shared heading stays within its count.
    if (orderedRows) {
      if (item.origin === 'run') return null
      if (orderedRows === 'page') {
        const pid = item.page_id || item.source?.page_id || ''
        if (!pid) return null
        const pnum = item.page_number ?? (() => { const m = /:p?(\d+)$/i.exec(pid); return m ? Number(m[1]) : null })()
        return { key: 'page:' + pid, text: pnum != null ? `p. ${pnum}` : pid.slice(pid.lastIndexOf(':') + 1), pageId: pid }
      }
      const under = codeLabel(item), total = item.listedTotal ?? codeCounts.get(under) ?? 0
      if (orderedRows === 'code') return total < FEW ? { key: 'few', code: true } : { key: 'char:' + under, text: under, code: true }
      if (orderedRows === 'strokes') {
        const strokes = item.listedStrokes ?? null
        return total < FEW ? { key: 'few@' + strokes, code: true, strokes } : { key: 'char:' + under, text: under, code: true, strokes }
      }
      return total < FEW ? { key: 'each:' + total, text: t('explore.order.each', { count: total }), each: true } : { key: 'grapheme:' + under, text: under, count: total, ranked: true }
    }
    if (picked && byBook) {
      const book = galleryBooks[bookPlace.get(item.document)]
      if (!book) return null
      return book.document !== 'unrecorded' && book.count.local + book.count.corpus === 1 ? { key: 'single', text: t('explore.book.single') } : bookHead(book, item)
    }
    if (!picked || expand !== 'grapheme' || visualGroup(item).id === 'ungrouped') return null
    const group = visualGroup(item)
    return { key: group.id, text: groupLabel(group) }
  }
  const FEW = 4
  const codeLabel = item => item.listedUnder ?? item.label
  const codeCounts = $derived(orderedRows ? display.reduce((counts, item) => counts.set(codeLabel(item), (counts.get(codeLabel(item)) ?? 0) + 1), new Map()) : null)
  const headings = $derived(picked && (byBook || byStructure) || display.some(headingOf))
  // The next page arrives as the reader nears the end of the gallery. While there is one to come, the
  // grid of squares shows whole rows only: the crops of a part-filled last row wait for the page that
  // fills it. The collage has no rows to fill (`columns` is 0).
  let grid = $state(), sentinel = $state(), columns = $state(0), nearEnd = $state(false)
  // While the first page loads, the collage holds placeholders of crops' usual proportions.
  const skeleton = collage(Array.from({ length: 32 }, (_, i) => [1, 1.25, 0.85, 1.1, 1.4, 0.95, 1.2, 0.8][i % 8]))
  const hasMore = $derived(!choosing && (picked && byBook ? Boolean(booksAfter) || (byStructure && galleryBooks.some(book => Boolean(book.next))) : picked ? !localDone || Boolean(corpusAfter) && corpus.length < listsTo
    : Boolean(data?.next)))
  // The homepage's runs stand among the crops (`runTiles`), so the rows are counted with those before the cut.
  const whole = $derived.by(() => {
    if (!(hasMore && columns && !headings)) return display.length
    let shown = display.length
    while (shown > 0 && (shown + runTiles.filter(run => run.at < shown).length) % columns) shown -= 1
    return shown
  })
  // Tiles join the page a slice at a time, each slice in a task of its own, so a page of crops
  // arriving never holds a slow machine up; the tiles the server rendered are there at once. The
  // collage is placed for every tile to come, so its blocks hold their height while the slices fill in.
  const SLICE = 12
  let reach = $state(untrack(() => display.length))
  const target = $derived(whole || display.length)
  $effect(() => {
    if (reach >= target) return
    const timer = setTimeout(() => { reach = Math.min(target, reach + SLICE) }, 0)
    return () => clearTimeout(timer)
  })
  const tiles = $derived(display.slice(0, Math.min(target, reach)))
  // The gallery is a collage by default (`lib/collage.js`), or a grid of squares; the choice is the
  // reader's, remembered, and set on the document before the first paint (`app.html`), so the page
  // the server rendered, which holds both, opens in it.
  let layout = $state('collage')
  function layOut(value) {
    layout = value; remember(LAYOUT_KEY, value)
    document.documentElement.dataset.gallery = value
    showInAddress('replace')
  }
  function setInk(value) {
    onink(value)
    tick().then(() => showInAddress('replace'))
  }
  const collageRules = `<style>${collageStyle()}</style>`
  // The tile size is the reader's too, remembered and set on the document the same way.
  let zoom = $state(ZOOM)
  // A bare tile has no caption and no hover details, so it names itself, its year and its work to a pointer resting on it.
  const tileTitle = item => zoom < BARE ? [tileName(item), tagged && roleLabel(item), tileDate(item), workTitle(item)].filter(Boolean).join(' · ') : undefined
  const runTitle = run => zoom < BARE && run.text ? `${run.text} · ${t('run.occurrences', { count: run.n })}` : undefined
  function zoomTo(value) {
    zoom = value; remember(ZOOM_KEY, value)
    document.documentElement.dataset.tileSize = String(value)
  }
  // Each shape group of the grapheme view, and each book of a gallery grouped by book, is a block of
  // its own under its heading; any other gallery is one block. A tile's number counts through the whole gallery.
  const sections = $derived.by(() => {
    if (picked && byStructure) {
      let offset = 0
      return structureGroups.map(group => {
        const chunk = group.items.slice(0, Math.max(0, target - offset))
        const indexed = chunk.map((item, j) => [item, offset + j])
        offset += chunk.length
        const placed = indexed.length ? collage(indexed.map(([item]) => tileAspect(item))) : { block: '', tiles: [] }
        const label = [group.structure?.label, group.layout?.label, group.form || t('corpus.unassigned')].filter(Boolean).join(' · ')
        return {
          key: group.key,
          heading: label,
          head: { structureGroup: true, structure: group.structure, structureStart: group.structureStart, structureCount: group.structureCount, layout: group.layout, form: group.form, count: group.count },
          block: placed.block,
          tiles: indexed.map(([item, i], at) => [item, i, placed.tiles[at]]),
        }
      }).filter(part => part.tiles.length)
    }
    const parts = [], shown = display.slice(0, target).map((item, i) => [item, i])
    // The homepage's runs stand among its crops, each before the crop at its place; placed from the
    // last, the places before it still count crops alone.
    for (const run of runTiles.toSorted((a, b) => b.at - a.at)) if (run.at < shown.length) shown.splice(run.at, 0, [run, run.at])
    shown.forEach(([item, i]) => {
      const heading = headingOf(item), key = heading?.key ?? ''
      if (!parts.length || parts.at(-1).key !== key) parts.push({ key, heading: heading?.text ?? '', head: heading, items: [] })
      parts.at(-1).items.push([item, i])
    })
    // A book whose crops read so far have all left the gallery keeps its heading while it has more.
    if (picked && byBook) {
      const headed = new Set(parts.map(part => part.key)), place = part => part.head?.book ? galleryBooks.indexOf(part.head.book) : bookPlace.get(part.items[0][0].document) ?? galleryBooks.length
      for (const book of galleryBooks) if (book.next && !headed.has('book:' + book.document)) { const head = bookHead(book); parts.push({ key: head.key, heading: head.text, head, items: [] }) }
      parts.sort((a, b) => place(a) - place(b))
    }
    // A heading's key is its section's alone, should a character's crops stand in two places.
    const keys = new Set()
    let strokesBefore
    return parts.map(part => {
      const placed = part.items.length ? collage(part.items.map(([item]) => tileAspect(item))) : { block: '', tiles: [] }
      // A heading in code-point order names its first and last characters.
      if (part.head?.code) {
        const first = codeLabel(part.items[0][0]), last = codeLabel(part.items.at(-1)[0])
        part = { ...part, key: /^few(@|$)/.test(part.key) ? 'few:' + first : part.key, heading: first === last ? first : `${first}–${last}`, head: { ...part.head, first, last } }
      }
      if (part.head && 'strokes' in part.head) {
        part = { ...part, head: { ...part.head, strokeStart: part.head.strokes !== strokesBefore } }
        strokesBefore = part.head.strokes
      }
      let key = part.key || 'all'
      while (keys.has(key)) key += '+'
      keys.add(key)
      return { key, heading: part.heading, head: part.head, block: placed.block, tiles: part.items.map(([item, i], at) => [item, i, placed.tiles[at]]) }
    })
  })
  // The crop inspector steps on past the rows loaded so far: it reads the gallery's rows as they grow and asks for the next page.
  const following = {
    items: () => display,
    more: () => hasMore && !error,
    load: () => { if (!(hasMore && !error)) return false; if (!loading && !growingBook) more(); return true },
  }
  function more() {
    // The list whose next page goes first; with a style group chosen, the collection's own crops first.
    if (picked && byBook) {
      if (booksAfter) load(true)
      else if (byStructure) {
        const nextBook = galleryBooks.find(book => book.next && book.document !== failedBook)
        if (nextBook) moreOfBook(nextBook)
      }
    }
    else if (picked) { if (!localDone && (byYear ? corpusDone || localNextYear <= corpusNextYear : !merged || localNext < corpusNext)) load(true); else moreCorpus() }
    else load(true)
  }
  // A run of hidden crops can leave the sentinel on screen indefinitely. With less than a screenful
  // on show the list reads further, since a book's first pages often hold none of a role found throughout it.
  let roleLoads = $state(0)
  const moreByHand = $derived(roleHidden > 0 && roleLoads >= (display.length < 40 ? 12 : 3))
  $effect(() => {
    if (!nearEnd) { roleLoads = 0; return }
    if (hasMore && !loading && !error && reach >= target && !moreByHand) {
      if (roleHidden) roleLoads++
      untrack(more)
    }
  })
  // When hiding reviewed crops leaves a book empty while the server still has more of it, fetch its next batch automatically.
  $effect(() => {
    if (!picked || !byBook || (!hideReviewed && !roleHidden) || flagged || loading || growingBook) return
    const book = nextEmptyBook(sections, { failedBook, autoLoads: bookAutoLoads })
    if (!book) return
    untrack(() => {
      bookAutoLoads = new Map(bookAutoLoads).set(book.document, (bookAutoLoads.get(book.document) ?? 0) + 1)
      moreOfBook(book, { auto: true })
    })
  })
  $effect(() => {
    if (!grid) return
    void layout
    // The collage has no rows to fill; a grid's columns are counted from its template.
    const measure = () => { columns = document.documentElement.dataset.gallery === 'grid' ? getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length : 0 }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(grid)
    return () => observer.disconnect()
  })
  $effect(() => {
    if (!sentinel) return
    const observer = new IntersectionObserver(entries => { nearEnd = entries.at(-1).isIntersecting }, { rootMargin: '0px 0px 1200px 0px' })
    observer.observe(sentinel)
    return () => observer.disconnect()
  })
  const settled = $derived(data && data.query === query ? data : null)
  // A character no font on the machine can draw is a blank box, which would leave a reviewer unable
  // to see what they searched for. The code point is shown beside it when it is outside the
  // basic plane, where coverage is the exception rather than the rule.
  const readable = $derived(query && [...query].some(c => c.codePointAt(0) > 0xffff)
    ? `${query} (${[...query].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')})`
    : query)

  // `shuffled` deals a character's crops from the seed, within each style; its further pages follow by their cursors.
  async function load(append = false, { history = 'push', shuffled = false } = {}) {
    choosing = false
    catalogueRequest?.abort()
    // A further page goes before the corpus glyphs shown after the collection's own crops, so the tiles
    // from the end of those crops on are drawn again, a slice at a time.
    if (!append) {
      roleLoads = 0
      if (previewing && (!bare || showWithheld)) { items = []; sample = []; previewing = false }
      const effectiveHistory = suppressNextHistory ? 'none' : history
      suppressNextHistory = false
      if (effectiveHistory !== 'none') showInAddress(effectiveHistory)
    }
    const id = ++requestId; loading = true; error = ''; refused = false; growing = append
    try {
      if (picked && structure) {
        if (append) return
        const found = await structureDetail(structure.id, structureGrapheme())
        if (closed || id !== requestId) return
        const rows = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
        const corp = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
        local = rows; corpus = corp; localAfter = null; corpusAfter = null; localAnswered = true; corpusAnswered = true
        corpusTotal = corp.length; familyTotal = found.count ?? rows.length + corp.length
        data = { ...(data ?? {}), query: picked.char, total: rows.length, available: rows.length, categories: data?.categories ?? [], documents: data?.documents ?? [], counts: data?.counts ?? {} }
        reach = 0
        return
      }
      if (picked && form) {
        if (append) return
        const found = await formGlyphs(form.id)
        if (closed || id !== requestId) return
        const rows = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
        const corp = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
        local = rows; corpus = corp; localAfter = null; corpusAfter = null; localAnswered = true; corpusAnswered = true
        corpusTotal = corp.length; familyTotal = found.count ?? rows.length + corp.length
        data = { ...(data ?? {}), query: picked.char, total: rows.length, available: rows.length, categories: data?.categories ?? [], documents: data?.documents ?? [], counts: data?.counts ?? {} }
        reach = 0
        return
      }
      if (picked) {
        if (!append) { local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false; localStyles = null; corpusStyles = null; localStylesReviewed = null; corpusStylesReviewed = null; localStylesFlagged = null; corpusStylesFlagged = null; corpusAnswered = false }
        if (byBook) { await loadBooks(id, append); return }
        // Local records page by their own count, and they are shown before the corpus is asked:
        // a corpus that cannot answer must not hide the records this collection does hold.
        const dealt = shuffled ? seed : undefined
        const found = await occurrences(picked.code_point, { expand, grapheme: readAsOf(), limit: 60, after: append ? localAfter : null, seed: dealt, style: style || undefined, withheld: withheldParam(), ...dateParams() })
        if (closed || id !== requestId) return
        localWithheld = found.withheld ?? null; localAfter = found.next ?? null; localAnswered = true
        const rows = found.items.map(item => ({ ...item, origin: 'collection' }))
        // A new list is drawn from its start; a further page goes before the corpus glyphs shown after
        // the collection's own crops, so the tiles from the end of those crops on are drawn again.
        reach = append ? Math.min(reach, local.length) : 0
        local = append ? [...local, ...rows] : rows
        localStyles = found.styles ?? null; localStylesReviewed = found.styles_reviewed ?? null; localStylesFlagged = found.styles_flagged ?? null; styled = Boolean(found.style_groups)
        data = { ...(data ?? {}), query: picked.char, total: found.counts.total, available: found.counts.exact_total,
                 categories: data?.categories ?? [], documents: data?.documents ?? [], counts: data?.counts ?? {} }
        if (append) return
        readAs = found.grapheme ?? readAs; attributions = found.attributions ?? []
        loadDecades(picked.code_point, expand)
        // The corpus leads are fetched whole, because their service pins located anchors first and a
        // page of text hits would bury them.
        corpusFault = null
        try {
          const leads = await layerCandidates(picked.code_point, 60, null,
            { scope: corpusScope(expand), grapheme: readAsOf(), seed: dealt, visual_group: visual || undefined, style: style || undefined, ...dateParams() })
          if (closed || id !== requestId) return
          corpusStyles = leads.styles ?? null; corpusStylesReviewed = leads.styles_reviewed ?? null; corpusStylesFlagged = leads.styles_flagged ?? null; corpusAnswered = true
          corpus = (leads.glyph_items ?? []).map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
          corpusTotal = leads.glyphs ?? 0; corpusAfter = leads.next ?? null
          analysis = leads.visual_analysis ?? picked.visual_analysis ?? null
          familyTotal = leads.family_total ?? null; unassignedCount = leads.unassigned_count ?? null
        } catch (e) {
          if (!closed && id === requestId) { corpusFault = e.status === 502 ? 'error' : 'not-loaded'; corpusStyles = {}; corpusStylesReviewed = {}; corpusStylesFlagged = {} }
        }
        return
      }
      catalogueRequest = new AbortController()
      const firstFold = !append && !flagged && !query && !grapheme && !work && !hasLayerFilter && !ids && !data
      // The corpus half is requested alongside the crops, and deduplicated against them once both are in.
      const sampled = append || hasLayerFilter || (ids && !flagged) ? null : requestSample(firstFold ? HOME_SAMPLE_LIMIT : 60)
      // Paint the corpus sample as soon as it arrives so cold `/atlas` hits do not hold the skeleton.
      if (!append && !flagged && !hasLayerFilter && sampled) {
        sampled.then(({ page }) => {
          if (!closed && id === requestId && !items.length && !previewing && page?.items?.length) {
            sample = sampleRows(page, [])
            sampleFault = page.status === 'ok' ? null : page.status
          }
        })
      }
      // A further page continues from the cursor the last one handed back. A view still without the
      // counts by character and by work asks for its rows without them, and reads them once the rows show.
      const light = !append && !flagged && (hasLayerFilter || !data?.categories?.length), asOrder = ordered ? deal : null
      const asState = append ? data?.listed_state ?? 'all' : listState()
      if (!append && !flagged) loadUnknownCounts()
      const result = unknown && !ordered
        ? await unknownListing({ layer: unknown, document: work, q: query, grapheme, group: filter, style: style || null, state: asState, withheld: withheldParam(), cursor: append ? data?.next : null, limit: firstFold ? HOME_FIRST_LIMIT : 60 },
          { signal: catalogueRequest.signal, priority: data ? 'low' : 'high' })
        : hasLayerFilter
        ? await layerFilterListing({ g: layerG, st: layerSt, fm: layerFm, document: work, q: query, grapheme, group: filter, style: style || null, state: asState, withheld: flagged ? 'show' : withheldParam(), order: asOrder, seed, cursor: append ? data?.next : null, limit: firstFold ? HOME_FIRST_LIMIT : 60 },
          { signal: catalogueRequest.signal, priority: data ? 'low' : 'high' })
        : await catalogue({ grapheme, ids, document: work, q: query, group: filter, style: style || null, state: asState,
        reported: flagged ? (showReported ? 'show' : 'hide') : null, withheld: withheldParam(), cursor: append ? data?.next : null, seed, order: asOrder, limit: firstFold ? HOME_FIRST_LIMIT : 60,
        facets: light ? 'counts' : null },
        // The rows of a page the server rendered without them are its first screen.
        { signal: catalogueRequest.signal, priority: data ? 'low' : 'high' })
      if (closed || id !== requestId) return
      result.listed_state = asState
      if (!append) matched = result.matched ?? null
      // A key of a grapheme's member, in an address or a view kept from before a table joined the two, lists the
      // grapheme, which takes its place; a further page of the member's own crops is dealt again from the start.
      // A ranked listing whose publication changed since its last page starts again from the first.
      if (append && result.moved) { load(); return }
      const named = grapheme && result.head
      if (named && named !== grapheme) {
        grapheme = named
        if (append) { load(); return }
        showInAddress('replace')
      }
      if (!append && !hasLayerFilter && (openEmptyGrapheme(result) || openSplit(result))) return
      // A further page keeps the counts by character and work it came with: they answer the same filters,
      // and replacing them redraws the work menu and regathers thousands of graphemes for every page.
      // A page read without them keeps the works already read for the same withheld crops, as the work menu shows them.
      const keepWorks = !result.documents?.length && Boolean(data?.documents?.length)
      data = append && data ? { ...result, categories: data.categories, documents: data.documents } : keepWorks ? { ...result, documents: data.documents } : result
      previewing = false
      reach = append ? Math.min(reach, items.length) : 0
      // A crop a page before listed already is not listed again.
      const listedIn = asOrder && result.order === asOrder ? asOrder : null, held = new Set(items.map(item => item.id))
      if (!append) unordered = Boolean(asOrder && !listedIn)
      const rows = listedRows(result, listedIn, append ? items : [])
      items = append ? [...items, ...rows.filter(item => !held.has(item.id))] : rows
      orderedRows = listedIn
      if (light) readSummary()
      if (!append) {
        await showSample(id, sampled, result.items, result.found)
        if (!closed && id === requestId && bare && !showWithheld && (result.items.length || sample.length)) {
          remember(HOME_PREVIEW_KEY, { v: 1, items: result.items.slice(0, HOME_FIRST_LIMIT), sample: sample.slice(0, 12) })
        }
      }
    } catch (e) { if (!closed && id === requestId && e.name !== 'AbortError') {
      error = e.message; refused = e.code === 'ids-broad'
      // What another pattern or work found is not left standing under the refusal.
      if (refused) { matched = null; items = [] }
    } }
    finally { if (!closed && id === requestId) { loading = false; growing = false } }
  }
  // A page of the books of a gallery grouped by book, the collection's crops and the corpus's together.
  async function loadBooks(id, append) {
    if (!append) { galleryBooks = []; booksAfter = null; failedBook = ''; bookAutoLoads = new Map(); booksRead += 1 }
    const found = await layerBooks(picked.code_point, bookParams(append ? { after: booksAfter } : {}))
    if (closed || id !== requestId) return
    const rows = bookPage(found), held = new Set(galleryBooks.flatMap(book => book.records))
    if (!append) { localStyles = found.styles.local; corpusStyles = found.styles.corpus; localStylesReviewed = found.styles_reviewed?.local ?? null; corpusStylesReviewed = found.styles_reviewed?.corpus ?? null; localStylesFlagged = found.styles_flagged?.local ?? null; corpusStylesFlagged = found.styles_flagged?.corpus ?? null }
    styled = Boolean(found.style_groups); localWithheld = found.withheld ?? null; localAnswered = true; corpusAnswered = true; corpusFault = null
    corpusTotal = found.listed.corpus
    // A book whose place moved since the page before is shown where it first was.
    const fresh = rows.books.filter(book => !book.records.some(record => held.has(record))), added = item => !held.has(item.document)
    reach = append ? reach : 0
    local = [...local, ...rows.local.filter(added)]; corpus = [...corpus, ...rows.corpus.filter(added)]
    galleryBooks = [...galleryBooks, ...fresh]; booksAfter = found.next ?? null
    data = { ...(data ?? {}), query: picked.char, total: found.listed.local, available: found.listed.local,
             categories: data?.categories ?? [], documents: data?.documents ?? [], counts: data?.counts ?? {} }
    if (append) return
    readAs = found.grapheme ?? readAs; attributions = found.attributions ?? attributions
    loadDecades(picked.code_point, expand)
  }
  const bookParams = params => ({ scope: bookScope(expand), grapheme: readAsOf(), document: galleryWork || undefined, attributions: galleryWork && expand === 'none' ? 1 : undefined, style: style || undefined, sort: bookSort || (dateOrder === 'year' ? 'year' : undefined), per: bookPer, years: yearRange || undefined, withheld: withheldParam(), ...params })
  const galleryWorksKey = () => picked?.code_point ? `${picked.code_point}|${bookScope(expand) ?? 'character'}|${readAsOf() ?? ''}|${yearRange}|${withheldParam() ?? ''}` : ''
  async function loadGalleryWorks(force = false) {
    if (!canFilterGalleryBook || !picked?.code_point) return
    const key = galleryWorksKey()
    if (!force && key === galleryWorksFor && (galleryWorkList.length || galleryWorksLoading)) return
    const id = ++galleryWorksRequest
    galleryWorksFor = key
    galleryWorksLoading = true
    galleryWorksFailed = false
    try {
      const found = await layerBooks(picked.code_point, { scope: bookScope(expand), grapheme: readAsOf(), years: yearRange || undefined, withheld: withheldParam(), list: '1' })
      if (closed || id !== galleryWorksRequest) return
      galleryWorkList = (found.books ?? []).map(book => ({
        id: book.id,
        title: book.id === 'unrecorded' ? t('explore.book.unrecorded') : (book.title ?? book.id),
        count: book.count,
      }))
    } catch {
      if (!closed && id === galleryWorksRequest) { galleryWorksFailed = true; galleryWorksFor = '' }
    } finally {
      if (!closed && id === galleryWorksRequest) galleryWorksLoading = false
    }
  }
  $effect(() => {
    const key = galleryWorksKey()
    if (!canFilterGalleryBook || !key) {
      if (galleryWorksFor) { galleryWorkList = []; galleryWorksFor = ''; galleryWorksFailed = false }
      return
    }
    if (galleryWorksFor && galleryWorksFor !== key) {
      galleryWorkList = []; galleryWorksFor = ''; galleryWorksFailed = false
    }
    if (galleryWork) untrack(() => loadGalleryWorks())
  })
  /** More of one book's crops. A read that fails is offered again on the book itself, and the rest stands. */
  async function moreOfBook(book, { auto = false } = {}) {
    if (growingBook) return
    const read = booksRead, from = document.activeElement
    growingBook = book.document; failedBook = ''
    try {
      const found = await layerBooks(picked.code_point, bookParams({ document: book.document, after: book.next, per: BOOK_MORE_PER }))
      if (closed || read !== booksRead || !byBook) return
      const rows = bookPage(found), known = new Set([...local, ...corpus].map(item => item.id))
      const added = { local: rows.local.filter(item => !known.has(item.id)), corpus: rows.corpus.filter(item => !known.has(item.id)) }
      // The tiles after the book's stay drawn as its new ones go in before them.
      reach += added.local.length + added.corpus.length
      local = [...local, ...added.local]; corpus = [...corpus, ...added.corpus]
      const next = rows.books[0]?.next ?? null
      galleryBooks = galleryBooks.map(entry => entry.document === book.document ? { ...entry, next } : entry)
      // The button that was pressed leaves with the book's last crops: focus moves to the first of them.
      if (!next && !auto) {
        await tick()
        const first = (added.local[0] ?? added.corpus[0])?.id
        if (first && !from?.isConnected) [...grid.querySelectorAll('.glyph-tile')].find(tile => tileId(tile) === first)?.focus()
      }
    } catch { if (!closed && read === booksRead) failedBook = book.document }
    finally { if (growingBook === book.document) growingBook = '' }
  }
  // A gallery the server rendered reads its decades once it is in the browser.
  $effect(() => { const code = picked?.code_point, scope = expand; void readAs; if (code) untrack(() => loadDecades(code, scope)) })
  // The decades of the gallery on show, for the period filter; they depend on the character and scope only.
  let decadesFor = ''
  function loadDecades(code, scope) {
    const named = readAsOf(), key = `${code} ${scope} ${named ?? ''}`
    if (scope === 'variants') { decadeCounts = null; decadesFor = ''; return }
    if (key === decadesFor) return
    decadesFor = key; decadeCounts = null
    decades(code, { scope: scope === 'grapheme' ? 'grapheme' : 'character', grapheme: named })
      .then(found => { if (!closed && decadesFor === key) decadeCounts = [...found.local, ...found.corpus] })
      .catch(() => { if (!closed && decadesFor === key) { decadesFor = ''; decadeCounts = [] } })
  }
  /** The homepage's corpus half: bounded, deduplicated against the local rows, never a scan. */
  function requestSample(limit = 60) {
    // A listing in code-point order is the collection's crops alone.
    const sampled = !query && !picked && !grapheme && !work && !ordered
    const pending = flagged ? request('/atlas/corpus/reviews?state=flagged') : sampled ? layerGallery(limit, seed, filter, style) : null
    // Settled here, so a failure waits for `showSample` instead of surfacing as unhandled.
    return pending?.then(page => ({ page }), error => ({ error })) ?? null
  }
  async function showSample(id, sampled, localRows, found = null) {
    if (flagged) {
      const { page: result, error } = await sampled, built = found && new Set(found)
      if (error) throw error
      if (closed || id !== requestId) return
      // A corpus glyph belongs to no work of this collection, so choosing a work leaves them out.
      const wantedStyles = parseStyleParam(style)
      sample = work ? [] : result.items.filter(row => (!built || built.has(row.label)) && (!query || row.label.includes(query)) && (!grapheme || rowNamed(row, grapheme)) && (!wantedStyles.length || wantedStyles.includes(fineStyleOf(row))))
      sampleFault = null
      return
    }
    if (!sampled) { sample = []; sampleFault = null; return }
    try {
      const { page, error } = await sampled
      if (error) throw error
      if (closed || id !== requestId) return
      sample = sampleRows(page, localRows)
      sampleFault = page.status === 'ok' ? null : page.status
    } catch (e) {
      if (!closed && id === requestId) { sample = []; sampleFault = e.status === 502 ? 'error' : 'not-loaded' }
    }
  }

  /** A gallery page as tiles: images this site may show, none the collection's own rows already hold. */
  function sampleRows(page, localRows) {
    const known = new Set(localRows.flatMap(row => [row.id, row.identity_key].filter(Boolean)))
    return (page?.items ?? [])
      .filter(row => row.proxyable && row.image)
      .filter(row => !known.has(row.id) && !known.has(row.identity_key))
      .map(row => ({ ...row, label: writtenLabel(row), origin: 'corpus' }))
  }

  // Runs are shown with the gallery without being asked for: the collection's most frequent graphemes,
  // pairs or trigrams on the bare collection page, and the runs a picked character is part of on its
  // gallery. The server renders the first list of each; another is read when the view moves to it. The
  // graphemes are those the grapheme browser counts, crops and corpus glyphs under their grapheme, so they
  // wait for the corpus's counts; a list with the same counts as the one shown is kept, which keeps what
  // "More" has opened.
  const bare = $derived(!flagged && !picked && !choosing && !query.trim() && !grapheme && !work && !hasLayerFilter && !ids && filter === 'all' && !style && !ordered)
  let runKind = $state('pair'), homeRuns = $state(asked?.runs ? { kind: 'pair', items: asked.runs } : null), homeRunsFailed = $state(false)
  async function loadHomeRuns(kind) {
    homeRunsFailed = false
    try { const items = (await frequent(kind)).slice(0, KEPT); if (!closed && runKind === kind) homeRuns = { kind, items } }
    catch { if (!closed && runKind === kind) homeRunsFailed = true }
  }
  $effect(() => {
    if (!bare) return
    if (runKind === 'grapheme') untrack(loadCounts)
    else if (homeRuns?.kind !== runKind) untrack(() => loadHomeRuns(runKind))
  })
  let shownGraphemes = null
  const frequentGraphemes = $derived.by(() => {
    if (runKind !== 'grapheme' || !cropCounts) return null
    const next = graphemes.filter(group => group.count > 0).sort((a, b) => b.count - a.count || a.key.localeCompare(b.key)).slice(0, KEPT)
      .map(group => ({ text: graphemeLabel(group.char), parts: labelParts(group.char), char: group.char, n: group.count, key: group.key }))
    const same = shownGraphemes?.length === next.length && next.every((group, i) => group.key === shownGraphemes[i].key && group.n === shownGraphemes[i].n)
    return same ? shownGraphemes : (shownGraphemes = next)
  })
  // A few pairs and trigrams scattered through the homepage's first page of crops, each as one place it
  // was written, drawn from the frequent ones by the gallery's seed, so a shuffle deals others. Their
  // places and their tiles' shape come from the seed alone: the page the server renders holds them
  // already, and a run fills its place when it arrives without moving a crop. Each run reads one
  // occurrence past the first, as the first page of a run also counts it (`runOccurrences`).
  const RUN_TILES = 6, RUN_DEPTH = 40, RUN_ASPECT = 1.6
  function seeded(key) {
    let state = key >>> 0 || 1
    return () => { state ^= state << 13; state ^= state >>> 17; state ^= state << 5; return (state >>> 0) / 4294967296 }
  }
  const slots = $derived.by(() => {
    const random = seeded(seed)
    return Array.from({ length: RUN_TILES }, (_, k) => ({ id: 'run:' + k, origin: 'run', at: Math.floor(random() * 60), aspect: RUN_ASPECT }))
  })
  // Each slot's run once read; `undefined` while it is on its way, `null` where no run could be chosen.
  let scattered = $state([]), scatteredFor = null
  const dealtRuns = $derived(bare ? slots.flatMap((slot, k) => scattered[k] === null ? [] : [{ ...scattered[k], ...slot }]) : [])
  const roleRuns = $derived(dealtRuns.filter(roleVisible))
  const runTiles = $derived(unreviewed(roleRuns))
  let openRunId = $state(null), runOpener = null
  const openRun = $derived(openRunId ? dealtRuns.find(run => run.id === openRunId && run.crops?.length) ?? null : null)
  function showRun(item, trigger) {
    if (!item.crops?.length) return
    runOpener = trigger
    openRunId = item.id
  }
  async function closeRun() {
    const trigger = runOpener
    openRunId = null; runOpener = null
    await tick()
    if (trigger?.isConnected) trigger.focus()
    else grid?.querySelector('.glyph-tile')?.focus()
  }
  async function scatter(key) {
    scatteredFor = key; scattered = []; openRunId = null; runOpener = null
    // The places are numbered by slot, so a new deal's runs must not inherit the old ones' selection.
    if ([...selected].some(id => id.startsWith('run:'))) setSelection(new Set([...selected].filter(id => !id.startsWith('run:'))))
    const random = seeded(key ^ 0x5bd1e995)
    try {
      // Each run keeps its place among its kind's counts, which its tile names.
      const pool = (await Promise.all(['pair', 'trigram'].map(kind => frequent(kind).then(items => { const place = ranking(items.map(run => run.n))
        return items.slice(0, KEPT).map(run => ({ ...run, kind, rank: place.of(run.n) })) })))).flat()
      const chosen = Array.from({ length: Math.min(RUN_TILES, pool.length) }, () => pool.splice(Math.floor(random() * pool.length), 1)[0])
      const found = await Promise.all(Array.from({ length: RUN_TILES }, (_, k) => {
        const run = chosen[k]
        if (!run) return null
        const offset = run.n > 1 ? 1 + Math.floor(random() * Math.min(RUN_DEPTH, run.n - 1)) : 0
        // A run whose occurrence cannot be read keeps its place as its text.
        const named = { text: run.text, n: run.n, kind: run.kind, rank: run.rank }
        return runOccurrences(run.text, { offset, limit: 1 }).then(page => ({ ...page?.items?.[0], ...named }), () => named)
      }))
      if (!closed && scatteredFor === key) scattered = found
    } catch {
      // The lists could not be read: the places go, and the next visit to the homepage asks again.
      if (scatteredFor === key) { scattered = slots.map(() => null); scatteredFor = null }
    }
  }
  // The runs are placed once the rows they stand among are in, so their reads wait behind the rows'.
  $effect(() => { const key = seed; if (bare && !loading && key !== scatteredFor) untrack(() => scatter(key)) })
  // A character's runs show once they are here, and not at all when it has none among the counted
  // ones or they cannot be read: the strip is extra to the gallery, which loads below it meanwhile.
  let charRuns = $state(opened?.runs ? { char: opened.picked.char, items: opened.runs } : null), charRunsFor = untrack(() => charRuns?.char ?? '')
  async function loadCharRuns(char) {
    try { const items = await runsWith(char); if (!closed && picked?.char === char) charRuns = { char, items } }
    catch { /* no strip for this character */ }
  }
  $effect(() => { const char = picked?.char; if (char && char !== charRunsFor) { charRunsFor = char; untrack(() => loadCharRuns(char)) } })
  const runWords = { grapheme: () => t('explore.graphemes'), pair: () => t('explore.pairs'), trigram: () => t('explore.trigrams') }
  const runFailed = kind => kind === 'trigram' ? t('explore.trigrams.failed') : t('explore.pairs.failed')

  // A query of two to eight characters is also a run, which the candidate list offers (`RunCandidate`).
  const run = $derived(flagged ? '' : runText(query))

  let searchTimer
  function seek(value) {
    if (addTabMode && picked) {
      query = value
      return
    }
    query = value; visual = ''; analysis = null; familyTotal = null; unassignedCount = null; split = null
    // Typing is leaving the character that was chosen: its gallery, its widening and any answer still
    // on its way belong to the query that is being replaced.
    pickId += 1; requestId += 1
    catalogueRequest?.abort()
    if (picked || expand !== 'none' || structure || form) { picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0 }
    corpusAfter = null; localAfter = null; localAnswered = false
    // A direct character search answers its own question, so it drops the grapheme, unknown and script
    // filters rather than intersecting with them: with シ selected, searching ア used to answer nothing
    // and say there was no such occurrence, when the filter was what excluded it. A work stays, so a
    // search under it lists the character's crops within that work.
    if (value) { clearLayerFilters(); grapheme = ''; filter = 'all' }
    clearTimeout(searchTimer)
    // Readings such as トモ ask the candidate index first. Scanning the crop catalogue for every
    // intermediate spelling only competes with the list the reader is trying to choose from.
    choosing = Boolean(value.trim()) && !hasCharacterPage(value.trim()) && !/^(U\+[0-9a-f]{4,6})(\s+U\+[0-9a-f]{4,6})*$/i.test(value.trim())
    // The character that was on show is gone as soon as typing starts, and the address says so.
    clearSelection()
    showInAddress('replace')
    // The candidate list draws no gallery, so nothing chosen in it is left to act on.
    if (choosing) { loading = false; return }
    // Typing one code point at a time would otherwise search the intermediate text, and a
    // supplementary character arrives as two UTF-16 units while it is being entered.
    searchTimer = setTimeout(() => { submitQuery(value) }, 220)
  }
  function submitQuery(value = query) {
    const term = value.trim()
    // A description with a part left open asks for the characters built so.
    if (isOpenPattern(term)) { setIds(idsPattern(term)); return }
    const explicitCode = keyText(term)
    const written = explicitCode ?? term
    if (hasCharacterPage(written)) {
      if (work) query = written
      else return pick({ code_point: pointOf(written), char: written }, explicitCode ? 'character' : 'grapheme')
    }
    load()
  }
  function clearQuery() {
    choosing = false
    clearTimeout(searchTimer); pickId += 1
    clearSelection()
    visual = ''; analysis = null; familyTotal = null; unassignedCount = null; split = null; galleryWork = ''
    query = ''; clearLayerFilters(); picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false; load()
  }
  /** Choosing a candidate or form while a work is selected narrows that work's listing, keeping its
   *  crops on show instead of leaving for the character's gallery across every work. */
  function searchInWork(item) {
    choosing = false
    clearTimeout(searchTimer); pickId += 1
    clearSelection()
    visual = ''; analysis = null; familyTotal = null; unassignedCount = null; split = null; galleryWork = ''
    picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0
    corpusAfter = null; localAfter = null; localAnswered = false
    query = item.char ?? ''; grapheme = ''; clearLayerFilters(); filter = 'all'
    load()
  }
  /** A work narrows the collection's listing, or filters the active character/grapheme gallery by book.
   *  Clearing the work filter while a single character is searched opens its gallery across all works,
   *  matching a reload of the address. */
  function chooseWork(value) {
    if (canFilterGalleryBook) {
      if (value === galleryWork) return
      galleryWork = value
      if (value) visual = ''
      load()
      return
    }
    if (!value && !work && picked) return
    if (hasLayerFilter) clearLayerFilters()
    choosing = false
    clearTimeout(searchTimer); pickId += 1
    applyWork(value)
    if (!value && !picked) {
      const term = query.trim()
      const explicitCode = keyText(term)
      const written = explicitCode ?? term
      if (hasCharacterPage(written)) return pick({ code_point: pointOf(written), char: written }, explicitCode ? 'character' : 'grapheme', null, '', { keepSelection: true })
    }
    if (!picked) { load(); return }
    visual = ''; analysis = null; familyTotal = null; unassignedCount = null; split = null; galleryWork = ''
    picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0
    corpusAfter = null; localAfter = null; localAnswered = false
    load()
  }
  /** The next page of corpus leads, kept on its own offset: it is paged by another service. */
  async function moreCorpus() {
    if (!picked || loading) return
    // The character and the generation are captured: a page that arrives after the reader has picked
    // something else belongs to the old query and is dropped rather than appended to the new one.
    const target = picked.code_point
    const current = ++pickId
    const id = ++requestId
    growing = true
    loading = true
    try {
      const page = await layerCandidates(target, 60, corpusAfter,
        { scope: corpusScope(expand), grapheme: readAsOf(), visual_group: visual || undefined, style: style || undefined, ...dateParams() })
      if (closed || current !== pickId || id !== requestId || picked?.code_point !== target) return
      const rows = (page.glyph_items ?? []).map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
      corpusAfter = page.next ?? null
      corpus = [...new Map([...corpus, ...rows].map(row => [row.id, row])).values()]
      corpusTotal = page.glyphs ?? corpusTotal
    } catch (e) {
      if (!closed && current === pickId && id === requestId) corpusFault = e.status === 502 ? 'error' : 'not-loaded'
    } finally { if (!closed && id === requestId) { loading = false; growing = false } }
  }
  // Choosing a candidate is choosing what to look at: the grid becomes that character's gallery.
  // `of` is whether it is chosen as a character or as a grapheme, or says so for the card; `scope` is a
  // character address's, and `years` the range an address narrows it to. A grapheme is shown by its head's
  // card, whichever member names it.
  async function pick(item, of = 'character', scope = null, years = '', { keepRoles = false, keepSelection = false, work: nextGalleryWork = '', grapheme: nextReadAs = '' } = {}) {
    let expansionWillLoad = false
    // Any choice but one of the run's tabs leaves the run.
    if (!splitting) split = null
    splitting = false
    choosing = false
    clearTimeout(searchTimer)
    if (!keepSelection) clearSelection()
    requestId += 1; bookAutoLoads = new Map(); booksRead += 1
    const current = readingPick = ++pickId
    picked = null; structure = null; form = null
    // A year range or work filter is the last character's unless explicitly passed.
    yearRange = years; galleryWork = nextGalleryWork; readAs = nextReadAs; attributions = []
    // A chip passes a code point and a candidate row passes itself; whichever it is, the card is
    // given the fields the chips read so a half-known character never renders as undefined.
    const bare = { char: '', characters: [], derived: [], jibo: [], expansions: [], candidates: null }
    query = item.char ?? ''; grapheme = ''; clearLayerFilters(); filter = 'all'; if (keepRoles) work = ''; else applyWork(''); expand = 'none'
    local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false; corpusFault = null
    visual = ''; analysis = null; familyTotal = null; unassignedCount = null
    if (item.code_point) {
      try {
        let card = await layerCharacter(item.code_point, 'none')
        const nextExpand = expandFor(typeof of === 'function' ? of(card) : of, scope), head = graphemeOf(card).code_point
        if (nextExpand === 'grapheme' && head !== card.code_point) card = await layerCharacter(head, 'none')
        if (closed || current !== pickId) return   // a newer choice owns the gallery now
        picked = { ...bare, ...item, ...card }; query = card.char
        expansionWillLoad = expand !== nextExpand
        expand = nextExpand
        analysis = card.visual_analysis ?? null
      } catch { if (!closed && current === pickId) picked = { ...bare, ...item } }
    }
    if (!closed && current === pickId) { readingPick = 0; if (!picked) picked = { ...bare, ...item }; if (!expansionWillLoad) load() }
  }
  // Choosing a structure filters the gallery to it; choosing it again returns to the whole gallery.
  function chooseStructure(next) {
    structure = next ? { id: next.id, label: next.label } : null
    if (structure) form = null
    load()
  }
  // Whether a choice waits for its card: nothing is picked yet, and no search is on show.
  const picking = () => readingPick !== 0 && readingPick === pickId
  /** The group of `attributions` a crop is in: its claim may name another character of the grapheme's family. */
  function readAsOfRow(row) {
    const claimed = claimedGrapheme(row)
    return claimed ? attributions.find(group => group.grapheme === claimed || group.keys?.includes(claimed))?.grapheme ?? claimed : UNASSIGNED_READING
  }
  function fitsGallery(row) {
    if (!flagged && !matchesStyleFilter(row, style)) return false
    if (!picked) {
      if (unknown) return isUnknownLayer(row, unknown)
      if (hasLayerFilter) return matchesLayerFilter(row, { g: layerG, st: layerSt, fm: layerFm })
      return true
    }
    if (form) return ['asserted', 'accepted', 'adjudicated'].includes(row.form?.status) && (row.form?.values ?? []).some(v => v.form === form.id)
    if (!matchesVisualGroup(row, visual)) return false
    if (expand === 'variants') return !isUnassigned(row)
      && [picked.char, ...(picked.variants?.items ?? []).map(v => v.char)].includes(writtenLabel(row))
    if (expand !== 'grapheme') return !isUnassigned(row) && writtenLabel(row) === picked.char
      && (!readAs || readAsOfRow(row) === readAs)
    // A grapheme claim files a crop under the family it names, whatever its character.
    const claimed = claimedGrapheme(row)
    if (claimed) return claimed === picked.grapheme?.code_point
    if (isUnassigned(row)) return (row.grapheme?.code_point ?? row.grapheme) === picked.grapheme?.code_point
    return (picked.grapheme?.members ?? [picked]).some(member => member.char === writtenLabel(row))
  }
  /** A save can take its tile off the page (Needs fixing drops a cleared crop). Focus then moves to the
   * tile that took its place, so a keyboard reviewer keeps their position in the grid. */
  async function keepPlace(id, apply) {
    const tiles = () => [...document.querySelectorAll('.glyph-grid .glyph-tile')]
    const at = tiles().findIndex(tile => (tile.dataset.unit ?? tile.dataset.corpus) === id)
    apply()
    await tick()
    if (at < 0 || document.activeElement !== document.body) return
    const left = tiles()
    left[Math.min(at, left.length - 1)]?.focus()
  }
  const tileById = id => [...local, ...corpus, ...items, ...sample, ...scattered.flatMap(run => run?.crops ?? [])].find(row => row.id === id) ?? selectedRecords.get(id)
  // A save that moves a crop moves counts: between characters or graphemes the tiles', the card's and the
  // open gallery's, between style groups the gallery's alone. They are read again once a burst of saves is
  // over and no page is on its way, and the crops on show stay.
  const totals = owed(), galleryRead = latest()
  async function readCountsAgain() {
    if (closed) return
    if (!flagged) loadUnknownCounts(true)
    if (loading) return countAgain()
    const { due: whole, done } = totals.begin(), listed = whole && countsAsked ? loadCounts(true) : true
    const code = picked?.code_point, id = requestId, current = galleryRead()
    if (!code || !localAnswered) { if (await listed) done(); return }
    if (structure || form) {
      corpusTotal = corpus.length
      familyTotal = local.length + corpus.length
      data = { ...(data ?? {}), total: local.length, available: local.length }
      if (whole) {
        try {
          const [counted, card] = await Promise.all([listed, layerCharacter(code, 'none')])
          if (!closed && current() && picked?.code_point === code && card) picked = { ...picked, ...card }
          if (counted) done()
        } catch { /* The counts stand, and what moved stays due, until the next save or visit. */ }
      } else if (await listed) done()
      return
    }
    try {
      const [counted, card, found, leads, dated] = await Promise.all([listed, whole ? layerCharacter(code, 'none') : null,
        byBook ? layerBooks(code, bookParams({ limit: 1, per: 1 })) : occurrences(code, { expand, grapheme: readAsOf(), limit: 1, style: style || undefined, withheld: withheldParam(), ...dateParams() }),
        byBook ? null : layerCandidates(code, 1, null, { scope: corpusScope(expand), grapheme: readAsOf(), visual_group: visual || undefined, style: style || undefined, ...dateParams() }).catch(() => null),
        whole && expand !== 'variants' ? decades(code, { scope: expand === 'grapheme' ? 'grapheme' : 'character', grapheme: readAsOf() }).catch(() => null) : null])
      if (closed || !current() || picked?.code_point !== code) return
      // A page read meanwhile answers for another view of it: the counts are read for that one.
      if (id !== requestId) return countAgain()
      if (card) picked = { ...picked, ...card }
      localWithheld = found.withheld ?? null; attributions = found.attributions ?? attributions
      data = { ...(data ?? {}), ...byBook ? { total: found.listed.local, available: found.listed.local } : { total: found.counts.total, available: found.counts.exact_total } }
      localStyles = byBook ? found.styles.local : found.styles ?? null
      localStylesReviewed = byBook ? (found.styles_reviewed?.local ?? null) : (found.styles_reviewed ?? null)
      localStylesFlagged = byBook ? (found.styles_flagged?.local ?? null) : (found.styles_flagged ?? null)
      // A corpus that cannot answer keeps what it answered, and so do the decades.
      if (byBook) { corpusStyles = found.styles.corpus; corpusStylesReviewed = found.styles_reviewed?.corpus ?? null; corpusStylesFlagged = found.styles_flagged?.corpus ?? null; corpusTotal = found.listed.corpus }
      else if (leads) { corpusStyles = leads.styles ?? null; corpusStylesReviewed = leads.styles_reviewed ?? null; corpusStylesFlagged = leads.styles_flagged ?? null; corpusTotal = leads.glyphs ?? 0; familyTotal = leads.family_total ?? null; unassignedCount = leads.unassigned_count ?? null }
      if (dated) decadeCounts = [...dated.local, ...dated.corpus]
      if (counted) done()
    } catch { /* The counts stand, and what moved stays due, until the next save or visit. */ }
  }
  const countAgain = afterBurst(readCountsAgain, 800)
  function moved(what) { if (!what) return; if (what === 'totals') totals.mark(); countAgain() }
  onDestroy(() => countAgain.cancel())
  /** A crop as a save left it. `was` is the record it was saved from, which states its claim; else its tile. */
  const RECORD_KEYS = ['state', 'label', 'written_character', 'grapheme', 'grapheme_claim', 'form', 'structure', 'style', 'identity_status', 'withheld', 'repair']
  function applyTileRecord(id, record, before = tileById(id)) {
    let removed = false
    const replace = item => {
      if (item.id !== id) return [item]
      const next = savedTile(item, record)
      if ((flagged && !waiting(next.state)) || !fitsGallery(next)) { removed = true; return [] }
      return [next]
    }
    keepPlace(id, () => {
      if (Array.isArray(corpus)) corpus = corpus.flatMap(replace)
      if (Array.isArray(sample)) sample = sample.flatMap(replace)
      local = local.flatMap(replace)
      items = items.flatMap(replace)
    })
    if (removed && byBook && before) galleryBooks = removeFromBooks(galleryBooks, [before])
    if (record.state === 'checked') confirmedHere = new Set([...confirmedHere, id])
    if (structure || form) {
      corpusTotal = corpus.length
      familyTotal = local.length + corpus.length
      data = { ...(data ?? {}), total: local.length, available: local.length }
    }
    runCrops({ [id]: record })
    return removed
  }
  // Each character tab keeps the gallery it showed and where it was scrolled to, with the crops saved since
  // from another tab (`edited`), whose tiles are read again when it is shown. A tab a crop saved since now
  // belongs to and does not list is read afresh, as is one with more of them than `TAB_REREADS`.
  const tabViews = new Map(), TAB_REREADS = 24
  // The crops the tab on show still has to read again.
  let tabOwed = new Set()
  // Saves whose record is still being read: until it arrives, no kept tab is known to list its crop.
  let savesReading = 0
  function tabEdited(id, record = null) {
    tabOwed.delete(id)
    for (const [code, { view, edited }] of tabViews) {
      const listed = [...view.local, ...view.corpus].some(item => item.id === id)
      const of = [view.picked.char, ...(view.picked.grapheme?.members ?? []).map(member => member.char),
        ...(view.picked.variants?.items ?? []).map(variant => variant.char)]
      if (listed) edited.add(id)
      else if (record && (of.includes(writtenLabel(record)) || claimedGrapheme(record) === view.picked.grapheme?.code_point && claimedGrapheme(record))) tabViews.delete(code)
    }
  }
  async function rereadTile(id) {
    const at = pickId, updated = await character(id).catch(() => null)
    // Another tab shows by now, or the crop was saved again: that tab, or that save, has it.
    if (closed || at !== pickId || !updated || !tabOwed.delete(id)) return
    const before = tileById(id)
    if (!before) return
    moved(countsMoved(before, savedTile(before, updated)))
    applyTileRecord(id, updated, before)
  }
  async function updateItem(id, result, how = 'saved', was = null) {
    // A skip writes nothing, so the tile stands.
    if (!result) return
    tabEdited(id)
    const before = tileById(id)
    // Apply any fields the save response already returned synchronously so closing the inspector
    // reflects the edit on the exact frame the dialog closes instead of waiting on a second round-trip.
    const immediate = result?.crop && typeof result.crop === 'object' ? result.crop : result
    const hasImmediate = Boolean(immediate && typeof immediate === 'object' && RECORD_KEYS.some(key => key in immediate))
    if (hasImmediate) {
      applyTileRecord(id, immediate, before)
    }
    try {
      savesReading += 1
      const updated = await character(id).finally(() => { savesReading -= 1 })
      if (closed) return
      moved(countsMoved(was ?? before, savedTile(was ?? before, updated)))
      tabEdited(id, updated)
      applyTileRecord(id, updated, before)
      if (updated.origin !== 'corpus') runsChanged()
      readGroupStats()
      if (!flagged) loadUnknownCounts(true)
      if (updated.origin !== 'corpus' && !structure && !form && !hasLayerFilter) {
        const summary = await catalogue({ grapheme, ids, document: work, q: query, group: filter, style: style || null, state: data?.listed_state ?? listState(),
          reported: flagged ? (showReported ? 'show' : 'hide') : null, withheld: withheldParam(), order: orderedRows, limit: 1 })
        if (!closed) data = withSummary(data, summary, picked)
      }
    } catch (e) { if (!closed && !hasImmediate) error = e.message }
  }
  // A signed-in reviewer can select many tiles and confirm them all as they are labelled ("Looks right"),
  // or give them all one written character, as when the same misreading repeats. Select mode is turned
  // on by its button, by S, by a long press on a phone, or by Ctrl/⌘- or Shift-clicking a tile. In it a
  // click, a tap or Space toggles a tile, Shift takes the range from the last one in display order, the
  // arrow keys move between tiles, and Esc leaves the mode.
  const reviewer = $derived(Boolean(session.state.user && !session.state.user.anonymous))
  let selecting = $state(false), selected = $state(new Set()), selectedRecords = $state(new Map()), anchor = null, bulkTarget = $state(''), bulkStyle = $state(null), bulkBusy = $state(false), bulkError = $state('')
  // The last batch save, with its undo, and the crops it could not save, by reason.
  let bulkDone = $state(null), bulkReport = $state([])
  let cardStructInfo = $state({ items: [], twins: [] })
  $effect(() => { if (!picked) cardStructInfo = { items: [], twins: [] } })
  // The forms the bar offers: those of the character last found in its search, while the search
  // still holds it, else the picked character's, else those of the grapheme every selected crop shares.
  let bulkBasis = $state(''), bulkForms = $state(null), pickedForms = $state(null)
  // The bar's search box empties when the bar closes, and its character goes with it.
  $effect(() => { if (!(selecting || bulkDone || bulkError || bulkReport.length)) bulkBasis = '' })
  const bulkFormsOf = $derived(bulkBasis ? bulkBasis : picked || !selecting ? '' : selectionChars(selectedItems).join('\n'))
  $effect(() => {
    const key = bulkFormsOf
    bulkForms = null
    if (!key) return
    let live = true, timer = null, attempts = 0
    const read = () => sharedForms(key.split('\n')).then(found => {
      if (!live) return
      bulkForms = found
      if (found?.retry && attempts < 2) { attempts += 1; timer = setTimeout(read, 1500 * attempts) }
    }, () => { if (live) bulkForms = null })
    read()
    return () => { live = false; clearTimeout(timer) }
  })
  // On a character's page, the forms the card's bar adds (registered figures and regional shapes) are read too.
  $effect(() => {
    const card = picked
    if (!card || !(selecting || bulkDone || bulkError || bulkReport.length)) { pickedForms = null; return }
    let live = true, timer = null, attempts = 0
    const read = () => cardForms(card).then(found => {
      if (!live) return
      pickedForms = found ? { code_point: card.code_point, ...found } : null
      if (found?.retry && attempts < 2) { attempts += 1; timer = setTimeout(read, 1500 * attempts) }
    }, () => { if (live) pickedForms = null })
    read()
    return () => { live = false; clearTimeout(timer) }
  })
  const pickedRead = $derived(pickedForms?.code_point === picked?.code_point ? pickedForms : null)
  // The character and the style are chosen for one selection. A save, or a selection emptied, lets go of them, so the
  // next crops are never given what the last ones were; the character stays one of the choices, to be chosen again.
  let bulkLast = $state('')
  function releaseChoice() {
    if (bulkTarget) bulkLast = bulkTarget
    bulkTarget = ''; bulkStyle = null; bulkBasis = ''
  }
  /** Run one of the bar's saves; the choice is released once it has saved something, and kept to try again otherwise. */
  async function saving(save) {
    const last = bulkDone
    await save()
    if (bulkDone && bulkDone !== last) releaseChoice()
  }
  const noneSelected = $derived(!selected.size && !bulkBusy)
  $effect(() => { if (noneSelected) untrack(releaseChoice) })
  const bulkChoices = $derived(withLastChoice(bulkForms ? bulkForms.targets : picked ? pickedRead?.targets ?? cardTargets(picked) : [], bulkLast))
  const bulkStructInfo = $derived(bulkForms ? bulkForms.structures : picked ? pickedRead?.structures ?? cardStructInfo : cardStructInfo)
  const bulkCardChar = $derived(bulkForms ? bulkForms.char : picked?.char ?? '')
  // Crops "Looks right" confirmed on this page: their tick says so, so they drop the empty select box until chosen again.
  let confirmedHere = $state(new Set())
  /** A corpus glyph whose image this site may not show cannot be judged from the grid. A pair or trigram
   * is chosen whole, as the crops of the place its tile shows; one whose place could not be read has none. */
  const selectable = item => item.origin === 'run' ? Boolean(item.crops?.length) : item.origin !== 'corpus' || Boolean(item.proxyable && item.image)
  const galleryRows = () => new Map([...display, ...runTiles].map(item => [item.id, item]))
  /** Choose `next`, keeping each chosen tile's row so a filter that hides it does not forget the choice. */
  function setSelection(next, rows = null) {
    selected = next instanceof Set ? next : new Set(next)
    selectedRecords = rememberedRows(selected, selectedRecords, rows ?? (selected.size ? galleryRows() : new Map()))
  }
  // A row that stays selected and is read again takes the newer record; hidden rows keep the one they had.
  $effect(() => {
    if (!selected.size) return
    const rows = galleryRows()
    untrack(() => {
      if ([...selected].every(id => !rows.has(id) || selectedRecords.get(id) === rows.get(id))) return
      selectedRecords = rememberedRows(selected, selectedRecords, rows)
    })
  })
  /** Whether every crop of a run's place is confirmed. */
  const runChecked = run => Boolean(run.crops?.length) && run.crops.every(crop => crop.state === 'checked')
  const runsChosen = $derived(selecting && selected.size ? [...selectedRecords.values()].filter(item => item.origin === 'run' && selected.has(item.id) && selectable(item)) : [])
  const selectedItems = $derived(selecting && selected.size ? [...selectedRecords.values()].filter(item => item.origin !== 'run' && selected.has(item.id) && selectable(item)) : [])
  const confirmable = $derived(selecting && selected.size ? confirmationPlan(chosenCrops(selectedItems, runsChosen, selected)).crops.length : 0)
  let selectAnchor = $state(null), toggleHidden = $state(false)
  $effect(() => {
    if (!selectAnchor) { toggleHidden = false; return }
    const observer = new IntersectionObserver(entries => { toggleHidden = !entries.at(-1).isIntersecting })
    observer.observe(selectAnchor)
    return () => observer.disconnect()
  })
  function startSelecting() { selecting = true; bulkError = '' }
  function stopSelecting() { selecting = false; clearSelection() }
  /** Toggle the tile at `index`, or with `range` take every tile from the last one toggled to it. */
  function choose(item, index, range = false) {
    if (!selectable(item)) return
    if (!selecting) startSelecting()
    // A run stands outside the tiles' order, so it is taken alone and leaves the range's start where it was.
    if (item.origin === 'run') { setSelection(toggled(selected, item.id)); bulkError = ''; return }
    // The range's start is kept by id: a reviewed crop leaving the gallery moves the tiles after it.
    const from = range && anchor != null ? tiles.findIndex(tile => tile.id === anchor) : -1
    setSelection(from >= 0 ? withRange(selected, tiles, from, index, selectable) : toggled(selected, item.id))
    anchor = item.id; bulkError = ''
  }
  // A long press, or a key the selection handled, can be followed by a click the tile must not act on
  // again: any click after a long press, a click with no pointer (`detail` 0) after a key.
  let swallow = null
  function tileClick(event, item, index, open) {
    const after = swallow
    swallow = null
    if (after && (after.press ? after.at == null || event.timeStamp - after.at < 800 : event.timeStamp - after.at < 800 && event.detail === 0)) { event.preventDefault(); return }
    const toggling = reviewer && (selecting || event.target.closest?.('.tile-select') || event.ctrlKey || event.metaKey || event.shiftKey)
    if (!toggling || !selectable(item)) { open(); return }
    event.preventDefault()
    choose(item, index, event.shiftKey)
  }
  // A long press on a touch screen starts select mode with the tile pressed; moving the finger is a scroll.
  let press = null
  function pressStart(event, item, index) {
    // A new gesture: a long press whose finger never lifted here holds no click back any more.
    if (swallow?.press && swallow.at == null) swallow = null
    if (event.pointerType !== 'touch' || !reviewer || !selectable(item)) return
    clearTimeout(press?.timer)
    press = { x: event.clientX, y: event.clientY, timer: setTimeout(() => {
      // The click comes when the finger lifts, however long it is held: the lift starts the wait.
      press = null; swallow = { at: null, press: true }
      choose(item, index)
      navigator.vibrate?.(10)
    }, 450) }
  }
  function pressMove(event) { if (press && Math.hypot(event.clientX - press.x, event.clientY - press.y) > 10) pressEnd() }
  function pressEnd() { clearTimeout(press?.timer); press = null }
  function pressLift(event) { pressEnd(); if (swallow?.press && swallow.at == null) swallow.at = event.timeStamp }
  // While tiles are being selected a click chooses one, so the context menu (a right click, or the menu key) opens it to review instead.
  // Otherwise the browser's own menu stays, to open a crop in a new tab.
  const pressing = (item, index, open) => ({ onpointerdown: event => pressStart(event, item, index), onpointermove: pressMove, onpointerup: pressLift, onpointercancel: pressLift,
    oncontextmenu: event => {
      if (swallow || press) { event.preventDefault(); return }
      if (selecting && open) { event.preventDefault(); open(event) }
    } })
  function clearSelection() { setSelection(new Set()); anchor = null; bulkError = '' }
  function selectShown() { setSelection(new Set([...selected, ...[...tiles, ...runTiles.filter(run => run.at < tiles.length)].filter(selectable).map(tile => tile.id)])); bulkError = '' }
  // Grouped by book, a heading's box takes the crops under it that nobody has reviewed, of those on the page.
  const sectionTiles = section => section.tiles.filter(([, i]) => i < reach).map(([item]) => item)
  const sectionOffered = tiles => tiles.filter(item => selectable(item) && !reviewed(item) && !lostImages.has(item.image))
  // A crop whose image did not arrive cannot be judged: no heading's box takes it, and it is no longer chosen.
  let lostImages = $state(new Set())
  function lose(item) {
    lostImages = new Set(lostImages).add(item.image)
    if (selected.has(item.id)) setSelection(new Set([...selected].filter(id => id !== item.id)))
  }
  function chooseSection(tiles, offered) {
    if (!offered.length && sectionChosen(selected, tiles, offered) === 'none') return
    if (!selecting) startSelecting()
    setSelection(withSection(selected, tiles, offered)); anchor = null; bulkError = ''
  }
  const tileId = tile => tile?.dataset.unit ?? tile?.dataset.corpus
  /** Focus the tile at `index` of the tiles shown, scrolled into view. */
  function focusTile(index) {
    const id = tiles[index]?.id
    const tile = id && [...grid.querySelectorAll('.glyph-tile')].find(node => tileId(node) === id)
    tile?.focus(); tile?.scrollIntoView({ block: 'nearest' })
  }
  function selectionKeys(event) {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || page.state.inspect || event.target.closest?.('input, textarea, select, dialog, [contenteditable], .ids-composer')) return
    if ((event.key === 's' || event.key === 'S') && reviewer && !event.repeat) { event.preventDefault(); if (selecting) stopSelecting(); else startSelecting(); return }
    if (!selecting) return
    if (event.key === 'Escape') { event.preventDefault(); stopSelecting(); return }
    const tile = event.target.closest?.('.glyph-grid .glyph-tile')
    const index = tile ? tiles.findIndex(item => item.id === tileId(tile)) : -1
    if (event.key.startsWith('Arrow')) {
      const nodes = [...grid.querySelectorAll('.glyph-tile')], byId = new Map(nodes.map(node => [tileId(node), node]))
      // Without a tile in focus the first arrow goes to the first tile, of the section whose box has the focus.
      const under = event.target.closest?.('.section-heading')?.nextElementSibling?.querySelector('.glyph-tile')
      const to = index < 0 ? Math.max(0, under ? tiles.findIndex(item => item.id === tileId(under)) : 0) : arrowTarget(tiles.map(item => byId.get(item.id)?.getBoundingClientRect() ?? { left: 0, top: 0, width: 0, height: 0 }), index, event.key)
      if (to != null) { event.preventDefault(); focusTile(to) }
      return
    }
    const run = tile?.dataset.run && runTiles.find(item => item.id === tile.dataset.run)
    if (run && (event.key === ' ' || event.key === 'Enter')) { event.preventDefault(); swallow = { at: event.timeStamp, press: false }; choose(run, run.at); return }
    if (index >= 0 && (event.key === ' ' || event.key === 'Enter')) {
      event.preventDefault(); swallow = { at: event.timeStamp, press: false }
      choose(tiles[index], index, event.shiftKey)
    }
  }
  const writtenAs = item => item.written_character || item.label
  /** A tile after a correction, as it now stands. */
  function correctedRecord(item, result, target) {
    return { ...item, label: target, char: target, written_character: target, identity_status: 'assigned',
      state: result?.state ?? 'checked', revision: result?.revision ?? item.revision + 1 }
  }
  /** Tiles changed (`null` takes one out of the gallery); `now` is each crop as it is, which a run's crops take. */
  function patch(change, now = change) {
    const removed = byBook ? Object.entries(change).filter(([, next]) => next == null).map(([id]) => tileById(id)).filter(Boolean) : []
    for (const [id, next] of Object.entries(now)) tabEdited(id, next)
    for (const [id, next] of Object.entries(now)) moved(next ? countsMoved(tileById(id), next) : 'totals')
    const apply = list => list.flatMap(item => (item.id in change ? (change[item.id] ? [change[item.id]] : []) : [item]))
    items = apply(items); local = apply(local); corpus = apply(corpus); sample = apply(sample)
    if (removed.length) galleryBooks = removeFromBooks(galleryBooks, removed)
    runCrops(now)
  }
  /** A run's crops take what a save or a read says of them, and keep their box on the page, which only a
   *  run's own read gives; they stay in the run whatever the gallery shows, as it is still where they were written. */
  function runCrops(now) {
    if (scattered.some(run => run?.crops?.some(crop => now[crop.id])))
      scattered = scattered.map(run => run?.crops ? { ...run, crops: run.crops.map(crop => now[crop.id] ? mergeCropPatch(crop, now[crop.id]) : crop) } : run)
  }
  async function runCropUpdated(id, delta) {
    const before = tileById(id)
    tabEdited(id, mergeCropPatch(before ?? {}, delta ?? {}))
    moved(countsMoved(before, mergeCropPatch(before ?? {}, delta ?? {})))
    const merge = list => list.map(item => item.id === id ? mergeCropPatch(item, delta) : item)
    items = merge(items); local = merge(local); corpus = merge(corpus); sample = merge(sample)
    if (delta?.state === 'checked') confirmedHere = new Set([...confirmedHere, id])
    runCrops({ [id]: delta })
    readGroupStats()
    const target = [...items, ...local, ...dealtRuns.flatMap(run => run.crops ?? [])].find(crop => crop.id === id)
    if (target?.origin !== 'corpus') {
      runsChanged()
      const summary = await catalogue({ grapheme, ids, document: work, q: query, group: filter, style: style || null, state: data?.listed_state ?? listState(),
        reported: flagged ? (showReported ? 'show' : 'hide') : null, withheld: withheldParam(), order: orderedRows, limit: 1 }).catch(() => null)
      if (summary && !closed) data = withSummary(data, summary, picked)
    }
  }
  /** Tiles the site refused, read again so the grid shows what they are now. */
  async function refresh(ids) {
    const change = {}, current = {}
    await Promise.all(ids.map(async id => {
      const tile = tileById(id)
      try {
        // A crop's own record names neither its book's key nor its list, which place the tile.
        const now = { document: tile?.document, origin: tile?.origin, ...await character(id) }
        current[id] = now
        change[id] = (flagged && !waiting(now.state)) || !fitsGallery(now) ? null : now
      } catch { change[id] = null }
    }))
    patch(change, current)
  }
  // A tile as the gallery shows it now, or null where it no longer belongs there.
  const shownAs = next => (flagged && !waiting(next.state)) || !fitsGallery(next) ? null : next
  /**
   * Give `crops` the style chosen in the bar, after the character or form the same Apply gave them (`done`, then
   * held with the style for Undo). A crop just corrected is named with no revision and styled as it stands.
   */
  /** Drop refused or removed tiles; tiles a filter hides from the gallery stay chosen. */
  function pruneSelection(drop = []) {
    const dropped = new Set(drop)
    if ([...selected].some(id => dropped.has(id))) setSelection(new Set([...selected].filter(id => !dropped.has(id))))
    anchor = null
  }
  async function styleBulk(crops, style, done = null) {
    if (!style || !crops.length) return
    let styled = [], refused = [], kept = []
    bulkBusy = true
    try { ({ styled, refused, kept } = await styleCrops(crops, style)) }
    catch (e) { styled = e.styled ?? []; refused = e.refused ?? []; kept = e.kept ?? []; bulkError = failure(e) }
    finally { bulkBusy = false }
    if (refused.length && !bulkError) bulkError = t('bulk.refused', { count: refused.length })
    if (kept.length && !bulkError) bulkError = t('client.pausedKept')
    if (styled.length) {
      restyle(styled)
      bulkDone = done ? { ...done, styled, style } : { kind: 'style', styled, style, count: styled.length }
    } else if (done) bulkDone = done
    pruneSelection(refused.map(entry => entry.id))
    if (refused.length) await refresh(refused.map(entry => entry.id))
  }
  /** Tiles take the style a save gave their crops, over what they show now (a character corrected in the same
   *  Apply included). */
  function restyle(styled) {
    const now = Object.fromEntries(styled.map(({ after }) => [after.id, { ...tileById(after.id) ?? after, ...styleOf(after) }]))
    patch(Object.fromEntries(Object.entries(now).map(([id, next]) => [id, shownAs(next)])), now)
  }
  async function applyBulk(confirmForm = false) {
    const target = bulkTarget, style = bulkStyle
    if ((!target && !style) || bulkBusy) return
    if (!target) { bulkError = ''; bulkReport = []; return styleBulk(selectedItems, style) }
    if (isDescription(target) || isFigure(target)) return describeBulk(target, style, { confirm: confirmForm })
    const chosen = selectedItems
    // A tile a person already checked as the character has nothing to change; every other one is sent,
    // and one already written as the character is confirmed.
    const crops = chosen.filter(item => !(writtenAs(item) === target && item.state === 'checked'))
    let kept = chosen.length - crops.length
    bulkBusy = true; bulkError = ''; bulkReport = []
    const saved = [], before = {}, after = {}
    let refused = [], answered = [], waiting = []
    try {
      ({ answered, kept: waiting } = await sendBatches(correctionBatches(target, crops, ROUND_MAX), ({ id, crops: part }) =>
        request('/atlas/corrections', { id, character: target,
          crops: part.map(item => ({ id: item.id, revision: item.revision,
            ...cropPixels(item) })) })))
    } catch (e) {
      answered = e.answered ?? []; waiting = e.kept ?? []
      refused = (e.targets ?? []).map(target => target.id)
      bulkError = refused.length ? t('bulk.refused', { count: refused.length }) : failure(e)
    } finally {
      bulkBusy = false
    }
    const now = {}
    for (const { item: { id, crops: part }, result } of answered) {
      saved.push(id)
      const byId = Object.fromEntries((result.results ?? []).map(r => [r.target_id, r]))
      kept += (result.unchanged ?? []).length
      for (const item of part) if (byId[item.id]) {
        before[item.id] = item
        const next = now[item.id] = correctedRecord(item, byId[item.id], target)
        after[item.id] = (flagged && !waiting(next.state)) || !fitsGallery(next) ? null : next
      }
    }
    // Batches kept while writes are paused go once they resume; their tiles change then.
    if (waiting.length && !bulkError) bulkError = t('client.pausedKept')
    // Crops in a saved or kept batch, tiles with nothing to change, and refused crops are done with.
    const handled = new Set([...answered.map(({ item }) => item), ...waiting].flatMap(batch => batch.crops)
      .concat(chosen.filter(item => !crops.includes(item))).map(item => item.id).concat(refused))
    if (saved.length) {
      patch(after, now)
      bulkDone = { kind: 'correct', batches: saved, count: Object.keys(after).length, char: target, before, kept }
      runsChanged()
      readGroupStats()
    }
    // The style goes to the crops corrected and to those that were already the character.
    const styling = chosen.filter(item => item.id in before || !crops.includes(item)).map(item => item.id in before ? { ...item, revision: null } : item)
    // Keep tiles that remain visible in the gallery selected until the user clears manually; drop refused or hidden ones.
    pruneSelection([...refused, ...Object.keys(after).filter(id => after[id] == null)])
    if (refused.length) await refresh(refused)
    if (style && !bulkError) await styleBulk(styling, style, bulkDone)
  }
  /** What a batch save that stopped says: the site's own reasons for a rate limit or a crop that changed. */
  const failure = e => e.status === 429 ? t('bulk.tooMany') : e.status === 409 ? t('bulk.changed') : e.message
  // "Looks right": every selected crop confirmed as the character it is labelled with, through the same
  // correction batches (`lib/corrections.js`). The crops it could not confirm are reported by reason and
  // read again, so their tiles show what they are now; what a stopped run never sent stays selected.
  function formatReport(entries, chosen) {
    // Each reported crop keeps its label and origin, so it opens even when reading it again takes its tile away.
    const tileOf = id => chosen.find(tile => tile.id === id)
    // A crop with no character to show is named by its image, and by its id to a screen reader.
    return entries.map(entry => {
      const tile = tileOf(entry.id), label = tile ? shownLabel(tile).trim() : '', named = Boolean(label) && !isUnassigned(tile)
      const origin = tile?.origin === 'corpus' ? 'corpus' : 'collection', shown = named ? label : [label, entry.id].filter(Boolean).join(' ')
      return { ...entry, label, named, origin, thumb: tile?.image && selectable(tile) ? tile : null,
        name: origin === 'corpus' ? t('explore.tile.inspectCorpus', { label: shown }) : t('explore.tile.inspect', { label: shown }) }
    })
  }
  async function confirmSelected() {
    if (bulkBusy || !selected.size) return
    const runs = runsChosen, chosen = chosenCrops(selectedItems, runs, selected)
    const plan = confirmationPlan(chosen)
    bulkBusy = true; bulkError = ''; bulkReport = []
    let answered = [], kept = []
    try {
      ({ answered, kept } = await sendBatches(confirmationBatches(plan.crops, ROUND_MAX), batch => request('/atlas/corrections', confirmationBody(batch))))
    } catch (e) {
      answered = e.answered ?? []; kept = e.kept ?? []
      bulkError = failure(e)
    } finally {
      bulkBusy = false
    }
    if (kept.length && !bulkError) bulkError = t('client.pausedKept')
    const outcome = confirmationOutcome(answered), before = {}, after = {}, now = {}
    for (const item of chosen) {
      const saved = outcome.saved.get(item.id)
      if (!saved) continue
      before[item.id] = item
      const next = now[item.id] = { ...item, state: saved.state, revision: saved.revision }
      after[item.id] = (flagged && !waiting(next.state)) || !fitsGallery(next) ? null : next
    }
    bulkReport = formatReport([...plan.report, ...outcome.report], chosen)
    if (outcome.saved.size) {
      patch(after, now)
      confirmedHere = new Set([...confirmedHere, ...outcome.saved.keys()])
      bulkDone = { kind: 'confirm', batches: answered.map(({ item }) => item.id), count: outcome.saved.size, before }
      runsChanged()
      readGroupStats()
    }
    // What was sent, kept or reported (except unlabelled crops, which stay selected to be assigned) leaves the selection.
    const handled = new Set([...answered.map(({ item }) => item), ...kept].flatMap(batch => batch.crops).map(item => item.id)
      .concat(plan.report.filter(entry => entry.reason !== 'unlabelled').map(entry => entry.id)))
    for (const run of runs) if (run.crops.every(crop => handled.has(crop.id))) handled.add(run.id)
    // A run chosen whose place is gone, or could not be read, has nothing left to send.
    const gone = id => id.startsWith('run:') && !runs.some(run => run.id === id)
    setSelection(new Set([...selected].filter(id => !handled.has(id) && !gone(id)))); anchor = null
    const stale = outcome.report.filter(entry => entry.reason !== 'flagged').map(entry => entry.id)
    if (stale.length) await refresh(stale)
    if (bulkStyle && outcome.saved.size && !bulkError) await styleBulk(Object.values(now), bulkStyle, bulkDone)
  }
  // "Not a character": every selected crop marked as no character, through the same line corrections as
  // "Looks right". Crops it could not mark are reported by reason; a pair or trigram is never sent.
  async function blankSelected() {
    if (bulkBusy || !selected.size || runsChosen.length) return
    const chosen = selectedItems
    const plan = blankPlan(chosen)
    bulkBusy = true; bulkError = ''; bulkReport = []
    let answered = [], kept = []
    try {
      ({ answered, kept } = await sendBatches(blankBatches(plan.crops, ROUND_MAX), batch => request('/atlas/corrections', blankBody(batch))))
    } catch (e) {
      answered = e.answered ?? []; kept = e.kept ?? []
      bulkError = failure(e)
    } finally {
      bulkBusy = false
    }
    if (kept.length && !bulkError) bulkError = t('client.pausedKept')
    // Every crop marked is reported (flagged) by the site, which is what was asked; only the rest are reported here.
    const outcome = confirmationOutcome(answered), before = {}, after = {}, now = {}
    for (const item of chosen) {
      const saved = outcome.saved.get(item.id)
      if (!saved) continue
      before[item.id] = item
      const next = now[item.id] = { ...item, state: saved.state, revision: saved.revision }
      after[item.id] = (flagged && !waiting(next.state)) || !fitsGallery(next) ? null : next
    }
    bulkReport = formatReport([...plan.report, ...outcome.report.filter(entry => entry.reason !== 'flagged')], chosen)
    if (outcome.saved.size) {
      patch(after, now)
      bulkDone = { kind: 'blank', batches: answered.map(({ item }) => item.id), count: outcome.saved.size, before }
      runsChanged()
      readGroupStats()
    }
    const handled = new Set([...answered.map(({ item }) => item), ...kept].flatMap(batch => batch.crops).map(item => item.id)
      .concat(plan.report.map(entry => entry.id)))
    setSelection(new Set([...selected].filter(id => !handled.has(id)))); anchor = null
    const stale = outcome.report.filter(entry => entry.reason !== 'flagged').map(entry => entry.id)
    if (stale.length) await refresh(stale)
  }
  // A form written as an IDS or figure is claimed on each selected crop; when `confirm` is true, each
  // unreviewed crop is also confirmed as its own character, matching single-crop review and Quick Review.
  const withForms = marked => Object.fromEntries(marked.flatMap(({ crop }) => { const tile = tileById(crop.id); return tile ? [[crop.id, { ...tile, form: crop.form }]] : [] }))
  async function describeBulk(target, style = null, { confirm = false } = {}) {
    const chosen = selectedItems
    if (!chosen.length) return
    let marked = [], kept = [], answered = [], confirmKept = [], reconciled = null, stillMarked = [], created = null
    const before = {}, after = {}, now = {}
    bulkBusy = true; bulkError = ''; bulkReport = []
    try {
      try { ({ marked, kept } = await markForms(chosen, target)) }
      catch (e) { marked = e.marked ?? []; kept = e.kept ?? []; bulkError = failure(e) }
      if (confirm) {
        // Plan confirmation for both saved and outbox-paused form claims so queued writes replay in order.
        const plan = confirmationPlan([...marked.map(({ crop }) => crop), ...kept])
        if (plan.crops.length) {
          try {
            ({ answered, kept: confirmKept } = await sendBatches(confirmationBatches(plan.crops, ROUND_MAX),
              batch => request('/atlas/corrections', confirmationBody(batch))))
          } catch (e) {
            answered = e.answered ?? []; confirmKept = e.kept ?? []
            if (!bulkError) bulkError = failure(e)
          }
        }
        const outcome = confirmationOutcome(answered)
        reconciled = describedOutcome(marked, plan, outcome, confirmKept)
        if (reconciled.lost.length) {
          let back = [], pausedBack = []
          try { ({ marked: back, kept: pausedBack } = await unmarkForms(reconciled.lost)) }
          catch (e) {
            back = e.marked ?? []; pausedBack = e.kept ?? []
            if (!bulkError) bulkError = failure(e)
          }
          const rolledBack = new Set([...back.map(({ crop }) => crop.id), ...pausedBack.map(crop => crop.id)])
          stillMarked = reconciled.lost.filter(({ crop }) => !rolledBack.has(crop.id))
        }
      } else {
        reconciled = { kept: marked, lost: [], confirmed: new Map(), alreadyChecked: new Set(), report: [], stale: [] }
      }
      if ((kept.length || confirmKept.length) && !bulkError) bulkError = t('client.pausedKept')
      bulkReport = formatReport(reconciled.report, chosen)
      const persisted = [...reconciled.kept, ...stillMarked]
      const queuedConfirmIds = new Set(confirmKept.flatMap(batch => batch.crops).map(crop => crop.id))
      for (const { crop } of persisted) {
        const tile = tileById(crop.id) ?? chosen.find(item => item.id === crop.id)
        if (!tile) continue
        const saved = reconciled.confirmed.get(crop.id)
        if (saved || queuedConfirmIds.has(crop.id)) before[crop.id] = tile
        const next = now[crop.id] = saved
          ? { ...tile, form: crop.form, state: saved.state, revision: saved.revision }
          : reconciled.alreadyChecked.has(crop.id)
            ? { ...tile, form: crop.form, state: 'checked' }
            : { ...tile, form: crop.form }
        after[crop.id] = (flagged && !waiting(next.state)) || !fitsGallery(next) ? null : next
      }
      if (persisted.length) {
        patch(after, now)
        if (reconciled.confirmed.size) confirmedHere = new Set([...confirmedHere, ...reconciled.confirmed.keys()])
        // Track both answered and outbox-paused confirmation batches with their crop IDs so Undo cannot
        // leave a queued confirmation behind.
        const batches = [
          ...answered.map(({ item }) => ({ id: item.id, ids: item.crops.map(crop => crop.id) })),
          ...confirmKept.map(batch => ({ id: batch.id, ids: batch.crops.map(crop => crop.id) })),
        ]
        created = bulkDone = {
          kind: 'form',
          described: persisted,
          batches,
          before,
          count: persisted.length,
          char: target,
          kept: 0,
        }
        moved('totals')
        if (confirm) {
          runsChanged()
          readGroupStats()
        }
      }
      // Keep tiles that remain visible selected so the user can clear manually or take a follow-up action.
      pruneSelection(reconciled.stale)
      if (reconciled.stale.length) await refresh(reconciled.stale)
    } finally {
      bulkBusy = false
    }
    if (style && !bulkError && reconciled.kept.length && bulkDone === created) {
      await styleBulk(reconciled.kept.map(({ crop }) => now[crop.id] ?? crop), style, bulkDone)
    }
  }
  async function undoDescribed(done) {
    bulkBusy = true; bulkError = ''
    try {
      const batches = done.batches ?? [], before = done.before ?? {}
      if (batches.length) {
        let answered = [], waiting = []
        try { ({ answered, kept: waiting } = await sendEach([...batches].reverse(), batch => request(`/atlas/corrections/${batch.id}/undo`, {}))) }
        catch (e) {
          answered = e.answered ?? []; waiting = e.kept ?? []
          bulkError = failure(e)
        }
        const undone = new Set([...answered.map(({ item }) => item.id), ...waiting.map(batch => batch.id)])
        const leftBatches = batches.filter(batch => !undone.has(batch.id))
        if (answered.length) {
          const restoredResults = answered.flatMap(({ result }) => (result?.results ?? []).filter(r => r.revision != null))
          const restoredIds = new Set(restoredResults.map(r => r.target_id))
          confirmedHere = new Set([...confirmedHere].filter(id => !restoredIds.has(id)))
          const batchCropIds = new Set(answered.flatMap(({ item }) => item.ids ?? []))
          const batchBefore = Object.fromEntries(Object.entries(before).filter(([id]) => batchCropIds.has(id)))
          const shown = new Set([...items, ...local, ...corpus, ...sample, ...scattered.flatMap(run => run?.crops ?? [])].map(item => item.id))
          const restored = waiting.length || !Object.keys(batchBefore).length ? null : restoredCrops(batchBefore, answered)
          if (restored && Object.keys(restored).every(id => shown.has(id))) {
            // Preserve the current form until unmarkForms succeeds below.
            patch(Object.fromEntries(Object.entries(restored).map(([id, tile]) => {
              const current = tileById(id)
              return [id, current ? { ...tile, form: current.form } : tile]
            })))
          } else { moved('totals'); await load() }
          runsChanged()
          readGroupStats()
        }
        if (waiting.length && !bulkError) bulkError = t('client.pausedKept')
        if (leftBatches.length) {
          bulkDone = { ...done, batches: leftBatches }
          return
        }
        done = bulkDone = { ...done, batches: [] }
      }
      let marked = [], paused = []
      try { ({ marked, kept: paused } = await unmarkForms(done.described)) }
      catch (e) { marked = e.marked ?? []; paused = e.kept ?? []; bulkError = failure(e) }
      if (marked.length) {
        patch(withForms(marked))
        moved('totals')
      }
      if (paused.length && !bulkError) bulkError = t('client.pausedKept')
      const back = new Set([...marked.map(({ crop }) => crop.id), ...paused.map(crop => crop.id)])
      const left = done.described.filter(({ crop }) => !back.has(crop.id))
      bulkDone = left.length ? { ...done, described: left, count: left.length } : null
      if (!left.length) bulkReport = []
    } finally {
      bulkBusy = false
    }
  }
  async function markStructureUnknownBulk() {
    if (bulkBusy) return
    const chosen = selectedItems
    if (!chosen.length) return
    bulkBusy = true; bulkError = ''; bulkReport = []
    const entries = [], after = {}, now = {}, label = t('form.structureUnknown')
    let paused = false
    try {
      for (const item of chosen) {
        try {
          const target = item.crop_version ? item : { ...item, ...await character(item.id) }
          const res = await setForm(target, { target: { state: UNRESOLVED } })
          const tile = tileById(item.id) ?? item
          const next = now[item.id] = { ...tile, structure: res.crop.structure, form: res.crop.form }
          after[item.id] = shownAs(next)
          entries.push({ item: res.crop, replaced: res.replaced ?? null, replacedForm: res.replaced_form ?? null })
        } catch (e) {
          if (e?.kept) { paused = true; continue }
          if (!bulkError) bulkError = failure(e)
        }
      }
      if (paused && !bulkError) bulkError = t('client.pausedKept')
      if (entries.length) {
        patch(after, now)
        bulkDone = { kind: 'structures', entries, char: label, count: entries.length }
        moved('totals')
      }
      pruneSelection(Object.keys(after).filter(id => after[id] == null))
    } finally {
      bulkBusy = false
    }
  }
  async function undoStructures(done) {
    bulkBusy = true; bulkError = ''
    const leftEntries = [], after = {}, now = {}
    let paused = false
    try {
      for (const entry of done.entries ?? []) {
        // Keep the original crop_version recorded by the bulk action so a recut crop is rejected (409)
        // rather than silently overwriting newer edits.
        const targetCrop = entry.item
        let structureDone = Boolean(entry.structureRestored)
        let latest = targetCrop
        if (!structureDone) {
          const restore = entry.replaced === UNRESOLVED ? { target: { state: UNRESOLVED } }
            : entry.replaced ? { target: { structure: entry.replaced } } : { target: null }
          try {
            const res = await setForm(targetCrop, restore)
            latest = res.crop
            structureDone = true
            const tile = tileById(targetCrop.id)
            if (tile) {
              const next = now[tile.id] = { ...tile, structure: res.crop.structure, form: res.crop.form }
              after[tile.id] = shownAs(next)
            }
          } catch (e) {
            if (e?.kept) {
              paused = true
              structureDone = true
            } else {
              leftEntries.push(entry)
              if (!bulkError) bulkError = failure(e)
              continue
            }
          }
        }
        if (entry.replacedForm) {
          try {
            const res = await setForm(latest, entry.replacedForm)
            const tile = tileById(targetCrop.id)
            if (tile) {
              const next = now[tile.id] = { ...(now[tile.id] ?? tile), structure: res.crop.structure, form: res.crop.form }
              after[tile.id] = shownAs(next)
            }
          } catch (e) {
            if (e?.kept) { paused = true }
            else {
              leftEntries.push({ ...entry, structureRestored: structureDone })
              if (!bulkError) bulkError = failure(e)
            }
          }
        }
      }
      if (Object.keys(now).length) {
        patch(after, now)
        moved('totals')
      }
      if (paused && !bulkError) bulkError = t('client.pausedKept')
      bulkDone = leftEntries.length ? { ...done, entries: leftEntries, count: leftEntries.length } : null
    } finally {
      bulkBusy = false
    }
  }
  async function undoBulk() {
    let done = bulkDone
    if (!done || bulkBusy) return
    // The style given last goes first, each crop back to its own style or the one it inherits.
    if (done.styled?.length) {
      bulkBusy = true; bulkError = ''
      let back, failed = null
      try { back = await unstyleCrops(done.styled) }
      catch (e) { back = { styled: e.styled ?? [], refused: e.refused ?? [], kept: e.kept ?? [] }; failed = e }
      finally { bulkBusy = false }
      if (back.styled.length) {
        const missing = back.styled.some(({ after }) => shownAs(after) && !tileById(after.id))
        restyle(back.styled)
        if (missing) { moved('facets'); await load() }
      }
      const left = done.styled.filter(({ after }) => !back.styled.some(each => each.after.id === after.id))
      if (left.length) { bulkDone = { ...done, styled: left }; bulkError = failed ? failure(failed) : back.kept.length ? t('client.pausedKept') : t('bulk.refused', { count: left.length }); return }
      if (done.kind === 'style') { bulkDone = null; return }
      done = bulkDone = { ...done, styled: [] }
    }
    if (done.kind === 'form') return undoDescribed(done)
    if (done.kind === 'structures') return undoStructures(done)
    bulkBusy = true; bulkError = ''
    try {
      const { answered, kept: waiting } = await sendEach([...done.batches].reverse(), id => request(`/atlas/corrections/${id}/undo`, {}))
      if (done.kind === 'confirm') confirmedHere = new Set([...confirmedHere].filter(id => !(id in done.before)))
      bulkDone = null; bulkReport = []
      // Undos kept while writes are paused go once they resume; until then the site still shows those
      // batches' crops corrected, so the view is read again.
      if (waiting.length) bulkError = t('client.pausedKept')
      if (!answered.length) return
      // Tiles go back at the revision each undo answered, so correcting them again is not refused.
      const shown = new Set([...items, ...local, ...corpus, ...sample, ...scattered.flatMap(run => run?.crops ?? [])].map(item => item.id))
      const restored = waiting.length ? null : restoredCrops(done.before, answered)
      if (restored && Object.keys(restored).every(id => shown.has(id))) patch(restored)
      else { moved('totals'); await load() }
      runsChanged()
      readGroupStats()
    } catch (e) { bulkError = e.message }
    finally { bulkBusy = false }
  }
  /** Open a crop the last batch save reported, stepping through the reported ones. */
  function openReported(id) {
    const queue = bulkReport.map(entry => display.find(tile => tile.id === entry.id) ?? { id: entry.id, origin: entry.origin })
    const entry = bulkReport.find(reported => reported.id === id)
    if (entry) inspect(id, queue, updateItem)
  }
  function select(value) { split = null; grapheme = value; clearLayerFilters(); load() }
  function openGrapheme(key) {
    if (work) { query = ''; select(key); return }
    const group = graphemeByKey.get(key), { gallery, of } = group ? tileOpens(group, countsCorpus) : {}
    if (gallery) pick({ code_point: gallery, char: charOf(gallery) }, of)
    else select(key)
  }
  // An address that narrows the collection to a grapheme it holds no crop of (one held only as corpus
  // glyphs) opens the grapheme's gallery, or the member's own, instead of an empty listing; under a script group, only when
  // the corpus holds the grapheme in that script.
  function openEmptyGrapheme(result) {
    if (!grapheme || work || flagged || query || !foundNone(result)) return false
    if (filter !== 'all' && !graphemes.some(group => [group.key, group.grapheme].includes(grapheme) && group.corpus > 0)) return false
    const key = grapheme
    pick({ code_point: key, char: charOf(key) }, card => card.grapheme && card.grapheme.code_point !== key ? 'character' : 'grapheme')
    return true
  }
  // A run with no crop opens its first character, and the others stay a tab away.
  function openSplit(result) {
    const term = run && runText(query)
    if (!term || grapheme || work || filter !== 'all' || !foundNone(result)) return false
    const parts = [...new Set([...new Intl.Segmenter('ja', { granularity: 'grapheme' }).segment(term)].map(part => part.segment))]
    split = { term, parts, active: '' }
    openPart(parts[0])
    return true
  }
  function openPart(part) {
    if (split.active === part) return
    split.active = part; splitting = true
    pick({ code_point: codesOf(part), char: part }, 'grapheme')
  }
  // The graphemes the browser lists, by key: a query's candidate shows in its grapheme's card when the
  // collection holds that very character, as the browser's card lists it. Needs fixing lists only reported
  // crops, so its box reads the site's.
  const graphemeByKey = $derived(new Map(graphemes.map(group => [group.key, group])))
  const searchGroups = untrack(() => flagged) ? new SearchGroups() : null
  // A character's crops start in their own order, which seed 0 deals too.
  function shuffle() {
    let next; do next = shuffleSeed(); while (next === seed || picked && !next)
    seed = next
    if (picked) load(false, { shuffled: true }); else listIn('random')
  }
  // A character's crops by year, by book or by structure, and those of one structure or form, have an order of their own.
  const shuffleable = $derived(picked ? !(structure || form || byBook || byStructure || byYear) : !ids || flagged)
  /** Deals the collection from the seed, or lists it character by character in one of `LISTING_ORDERS`. */
  function listIn(value) {
    if (hasLayerFilter) return
    const moved = value !== deal
    deal = value
    if (moved) showInAddress()
    load()
  }
  // The gallery as one image: every crop it holds so far, in the columns it shows them in, over a
  // credit of the page and the holders (`lib/collageImage.js`). Runs and crops with no image the site
  // may show are left out. `sheeting` counts the images in while it is painted.
  let sheeting = $state(null), sheetFailed = $state(false), sheetJob = null, sheetFault = null
  const pictured = item => item.origin !== 'run' && Boolean(item.image) && (item.origin !== 'corpus' || item.proxyable)
  const sheetable = $derived(sections.some(section => section.tiles.some(([item]) => pictured(item))))
  // Whose image a crop is and on what terms: its holder, or its work where the record names no holder.
  const creditOf = item => [holderName(item.attribution || (typeof item.source === 'string' ? item.holder : item.source?.holder ?? item.holder)) || workTitle(item), licenceName(item.licence)].filter(Boolean).join(', ')
  async function saveSheet() {
    const blocks = sections.map(section => ({ heading: section.heading, items: section.tiles.map(([item]) => item).filter(pictured) })).filter(block => block.items.length)
    const crops = blocks.flatMap(block => block.items)
    if (!crops.length || sheeting || !grid) return
    const square = document.documentElement.dataset.gallery === 'grid'
    const collageBlock = square ? null : grid.querySelector('.collage-block')
    const count = square ? getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length
      : collageBlock ? Number(getComputedStyle(collageBlock).getPropertyValue('--collage-cols')) : 1
    const holders = [...new Set(crops.map(creditOf).filter(Boolean))]
    // The page as the reader has it now: the gallery may show another character before the image is done.
    const char = picked && galleryName(subject ?? picked), file = (picked?.char ?? 'collection').replace(/[\\/:*?"<>|]/g, '_'), site = t('app.name'), day = new Date().toLocaleDateString('sv')
    let address = location.href
    try { address = decodeURI(address) } catch { /* An address that does not decode is written as it stands. */ }
    // The page's own paper, ink and quiet text, read as the colours the theme resolves them to.
    const probe = Object.assign(document.createElement('i'), { hidden: true }), tones = {}
    grid.append(probe)
    for (const [name, value] of [['paper', '--paper'], ['ink', '--ink'], ['quiet', '--muted']]) { probe.style.color = `var(${value})`; tones[name] = getComputedStyle(probe).color }
    probe.remove()
    // Reuse already-decoded same-origin tile images so visible crops paint without extra network round-trips.
    const loaded = new Map()
    for (const img of grid.querySelectorAll('img')) {
      const attr = img.getAttribute('src')
      if (!attr || !img.complete || !img.naturalWidth || !img.naturalHeight) continue
      try { if (new URL(img.currentSrc || img.src, location.href).origin === location.origin) loaded.set(attr, img) } catch {}
    }
    sheetJob = new AbortController(); sheeting = { done: 0, total: crops.length }; sheetFailed = false; clearTimeout(sheetFault)
    try {
      const { paint } = await import('../lib/collageImage.js')
      const { blob, total, missing } = await paint(blocks, { count: Math.max(1, count || 1), square, ...tones, font: getComputedStyle(document.body).fontFamily,
        filter: ink === 'bw' ? 'grayscale(1) contrast(1.05)' : '', loaded, signal: sheetJob.signal,
        credit: drawn => [[site, char, t('explore.meta.glyphs', { count: drawn }), address, day].filter(Boolean), holders],
        onprogress: (done, total) => { sheeting = { done, total } } })
      saveFile(blob, `glyph-atlas-${file}-${total - missing}.jpg`)
    } catch (fault) {
      // The button says so for a while, then offers the image again.
      if (!sheetJob.signal.aborted) { sheetFailed = true; sheetFault = setTimeout(() => { sheetFailed = false }, 6000) }
    } finally { sheeting = null }
  }
  onDestroy(() => { sheetJob?.abort(); clearTimeout(sheetFault) })
  /**
   * Back or Forward to an address this view rewrote loads the page as it was first loaded, while the
   * address bar keeps what the view had moved on to; a link to the address the page was first loaded at
   * keeps that page, and with it this view. The view follows the address bar.
   */
  function followAddress(hideUnlessNamed = false) {
    const { path } = delocalize(location.pathname)
    if (path + location.search === shownAddress() && !picking()) return
    const named = galleryPage(path), wanted = new URLSearchParams(location.search)
    const asked = name => wanted.get(name) ?? '', scope = wanted.get('scope')
    const askedDisplay = readDisplayParams(wanted)
    const onCollection = !named && (path === '/' || path === '/flagged')
    const parsed = onCollection ? readCollectionParams(wanted, { defaultFlagged: path === '/flagged' }) : null
    const nextFlagged = parsed ? parsed.flagged : flagged
    const nextBook = onCollection && Boolean(parsed.work)
    if (!nextFlagged) {
      const nextRoles = readRoles(asked('roles'), nextBook)
      if (nextRoles.join() !== roles.join()) {
        roles = nextRoles
        roleLoads = 0
      }
    }
    let withheldChanged = false, reviewedChanged = false, reportedChanged = false
    // An address opened without the option keeps the reader's choice; an entry gone Back to without it showed them all.
    const nextReviewed = askedDisplay.reviewed ? askedDisplay.reviewed === 'hide' : hideUnlessNamed
    if (nextReviewed !== hideReviewed) { hideReviewed = nextReviewed; reviewedChanged = true }
    const nextReported = askedDisplay.reported === 'show'
    if (nextReported !== showReported) { showReported = nextReported; reportedChanged = true }
    const nextWithheld = askedDisplay.withheld === 'show'
    if (nextWithheld !== showWithheld) { showWithheld = nextWithheld; withheldChanged = true }
    if (askedDisplay.layout && askedDisplay.layout !== layout) {
      layout = askedDisplay.layout
      document.documentElement.dataset.gallery = layout
    }
    if (askedDisplay.ink && askedDisplay.ink !== ink) onink(askedDisplay.ink)
    if (named) {
      const nextSort = bookSortParam(asked('sort'))
      const nextPer = bookPerParam(asked('per'))
      const nextWork = asked('work')
      const nextReadAs = readAsParam(asked('grapheme'))
      const perChanged = nextPer !== null && nextPer !== bookPer
      if (perChanged) bookPer = nextPer
      const widened = expandFor(named.of, scope), narrowed = withheldChanged || reviewedChanged || perChanged || style !== asked('style') || dateOrder !== asked('order') || bookSort !== nextSort || yearRange !== asked('years') || galleryWork !== nextWork || visual !== asked('visual') || (widened === 'none' && readAs !== nextReadAs)
      style = asked('style'); dateOrder = asked('order'); bookSort = nextSort
      if (named.codePoint !== picked?.code_point) { suppressNextHistory = true; return pick({ code_point: named.codePoint }, named.of, scope, asked('years'), { keepRoles: true, work: nextWork, grapheme: nextReadAs }) }
      yearRange = asked('years'); galleryWork = nextWork; readAs = widened === 'none' ? nextReadAs : ''
      // A grapheme, its head and the head's variants are one character widened; the widening reads the gallery.
      if (widened !== expand) { suppressNextHistory = true; expand = widened }
      else if (narrowed) { visual = asked('visual'); load(false, { history: 'none' }) }
    } else if (parsed) {
      const { q, grapheme: g, work: w, group, style: st, order: o, g: lg, st: lst, fm: lfm, ids: li, flagged: fl } = parsed
      if (!withheldChanged && !reviewedChanged && !reportedChanged && !picking() && !picked && q === query.trim() && g === grapheme && w === work && group === filter && st === style && o === deal && lg === layerG && lst === layerSt && lfm === layerFm && li === ids && fl === flagged) return
      clearTimeout(searchTimer); pickId += 1; choosing = false
      if ((picked && q !== (picked.char ?? '')) || (!picked && q !== query.trim())) clearSelection()
      visual = ''; analysis = null; familyTotal = null; unassignedCount = null; galleryWork = ''
      picked = null; expand = 'none'; structure = null; form = null; local = []; corpus = []; corpusTotal = 0; corpusAfter = null; localAfter = null; localAnswered = false
      split = null; query = q; grapheme = g; work = w; filter = group; style = st; deal = o; flagged = fl; layerG = lg; layerSt = lst; layerFm = lfm; ids = li; matched = null; load(false, { history: 'none' })
    }
  }
  onMount(() => {
    layout = urlDisplay.layout ?? storedLayout()
    document.documentElement.dataset.gallery = layout
    if (urlDisplay.ink && urlDisplay.ink !== ink) onink(urlDisplay.ink)
    zoom = storedZoom()
    tick().then(() => { routed = true; showInAddress('replace') })
    const onPop = () => {
      if (!routed || (!addressed && !flagged)) return
      tick().then(() => {
        if (!closed && !page.state.inspect) followAddress()
      })
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  })
  // Leaving, the view keeps what it shows (`lib/keptViews.js`); coming Back to that history entry, it
  // shows the same crops in the same places, and reads again only what had not arrived when it was left.
  // It is kept under the entry the view opened on, and the one a crop open over it took; one kept with
  // the withheld crops shown otherwise is not used. A view left before its first page was in keeps its
  // shuffle alone, and deals the same crops again; a read on its way is kept as not asked, and asked again.
  const HOME_PREVIEW_KEY = 'atlas.homePreview'
  let previewing = $state(false)
  let growing = $state(false), current = entry()
  const capture = () => ({ data, items, error, refused, grapheme, work, layerG, layerSt, layerFm, ids, matched, flagged, showReported, seed, deal, orderedRows, query, filter, picked, expand, structure, form, local, corpus, visual, readAs, attributions, analysis,
    familyTotal, unassignedCount, corpusTotal, corpusFault, localAfter, corpusAfter, localAnswered, style, styled, dateOrder, bookSort, bookPer, galleryWork, galleryBooks, booksAfter,
    yearRange, decadeCounts, decadesFor: decadeCounts ? decadesFor : '', localStyles, corpusStyles, localStylesReviewed, corpusStylesReviewed, localStylesFlagged, corpusStylesFlagged, corpusAnswered, split, sample, sampleFault,
    collection, groupStats, localWithheld, cropCounts, countsAsked: Boolean(cropCounts), runs, runsFailed, runsFor: runs || runsFailed ? runsFor : null,
    runKind, homeRuns, scattered, scatteredFor: scattered.length ? scatteredFor : null, charRuns,
    charRunsFor: charRuns?.char === charRunsFor ? charRunsFor : '', confirmedHere, showWithheld, hideReviewed, roles,
    selecting, selected: [...selected], selectedRecords: [...selectedRecords], scrollY })
  beforeNavigate(navigation => {
    if (!addressed) return
    const state = picking() ? null : display.length && (!loading && !previewing || growing) ? capture() : picked ? null : { seed, showWithheld, partial: true }
    keepView([current, navigation.type === 'popstate' ? null : entry()], state)
  })
  function restore(back) {
    data = back.data; items = back.items; error = back.error; refused = back.refused ?? false; grapheme = back.grapheme; work = back.work; layerG = back.layerG ?? ''; layerSt = back.layerSt ?? ''; layerFm = back.layerFm ?? ''; ids = back.ids ?? ''; matched = back.matched ?? null;
    if (back.flagged !== undefined) flagged = back.flagged;
    if (back.showReported !== undefined) showReported = back.showReported;
    seed = back.seed; deal = back.deal ?? 'random'; orderedRows = back.orderedRows ?? null; query = back.query; filter = back.filter; picked = back.picked; expand = back.expand;
    structure = back.structure ?? null; form = back.form ?? null;
    local = back.local; corpus = back.corpus; visual = back.visual; readAs = back.readAs ?? ''; attributions = back.attributions ?? []; analysis = back.analysis;
    familyTotal = back.familyTotal; unassignedCount = back.unassignedCount; corpusTotal = back.corpusTotal; corpusFault = back.corpusFault; localAfter = back.localAfter;
    corpusAfter = back.corpusAfter; localAnswered = back.localAnswered; style = back.style; styled = back.styled;
    dateOrder = back.dateOrder; bookSort = back.bookSort ?? ''; if (back.bookPer) bookPer = back.bookPer; galleryWork = back.galleryWork ?? ''; galleryBooks = back.galleryBooks; booksAfter = back.booksAfter; failedBook = ''; bookAutoLoads = new Map(); booksRead += 1; yearRange = back.yearRange; decadeCounts = back.decadeCounts;
    decadesFor = back.decadesFor; localStyles = back.localStyles; corpusStyles = back.corpusStyles; localStylesReviewed = back.localStylesReviewed ?? null; corpusStylesReviewed = back.corpusStylesReviewed ?? null; localStylesFlagged = back.localStylesFlagged ?? null; corpusStylesFlagged = back.corpusStylesFlagged ?? null;
    corpusAnswered = back.corpusAnswered; split = back.split; sample = back.sample; sampleFault = back.sampleFault;
    collection = back.collection; groupStats = back.groupStats ?? groupStats; localWithheld = back.localWithheld; cropCounts = back.cropCounts;
    countsAsked = back.countsAsked; runs = back.runs; runsFailed = back.runsFailed; runsFor = back.runsFor;
    runKind = back.runKind; homeRuns = back.homeRuns; scattered = back.scattered; scatteredFor = back.scatteredFor;
    charRuns = back.charRuns; charRunsFor = back.charRunsFor; confirmedHere = back.confirmedHere; if (back.roles) roles = back.roles; if (back.hideReviewed !== undefined) hideReviewed = back.hideReviewed;
    selecting = back.selecting ?? false; releaseChoice()
    if (back.selected) setSelection(new Set(back.selected), new Map(back.selectedRecords ?? []))
    else clearSelection()
    loading = false; reach = untrack(() => display.length)
    // Reconcile any crops edited while this view was unmounted or hidden behind a standalone crop page.
    for (const editedId of consumeEditedCrops()) {
      if (tileById(editedId)) updateItem(editedId, { id: editedId }, 'saved')
    }
  }
  const kept = untrack(() => addressed) ? keptView() : null
  const back = kept?.showWithheld === untrack(() => showWithheld) ? kept : null, restored = back?.partial ? null : back
  if (back?.partial) seed = back.seed
  else if (restored) restore(restored)
  // Back or Forward between two entries of the same page keeps this view, so it takes the one kept for
  // the entry it lands on, and its scroll position, itself. A link keeps it where the page was first loaded
  // at the address it names, whatever the view has shown since.
  let arrived = false
  afterNavigate(navigation => {
    if (!arrived) { arrived = true; return }
    current = entry()
    if (!addressed) return
    const view = navigation.type === 'popstate' ? keptView() : null
    if (!view || view.partial || view.showWithheld !== showWithheld) {
      const linked = navigation.type !== 'popstate'
      followAddress(linked && stored(REVIEWED_COOKIE, hideReviewed))
      // The entry of a link then says what is shown, as the one the view opened on does.
      if (linked && shownAddress().split('?')[0] === delocalize(location.pathname).path) showInAddress('replace')
      return
    }
    // Reads the view had on their way answer for what it showed before.
    requestId += 1; pickId += 1; runsRequest += 1; catalogueRequest?.abort()
    clearTimeout(searchTimer); choosing = false
    restore(view); shownExpand = expand
    if (!flagged && data && !summarized(data)) readSummary()
    tick().then(() => scrollTo(0, view.scrollY))
  })
  // Closing a shallow-pushed crop (`history.back()`) changes `location` back to the list URL
  // without firing `afterNavigate`; if the view remounted behind the crop after a `/pages/...`
  // detour with stale initial data, resync filters to the restored address bar.
  let wasInspecting = untrack(() => Boolean(page.state.inspect))
  $effect(() => {
    const inspecting = Boolean(page.state.inspect)
    if (wasInspecting && !inspecting && addressed) followAddress(untrack(() => hideReviewed))
    wasInspecting = inspecting
  })
  // A character's page, and the collection's when no search or filter narrows it, come without the
  // collection's counts by character and by work, which run to hundreds of kilobytes: they are read
  // once the page shows, for the work menu, the grapheme list and the tiles' ranks, and a failed read
  // leaves those empty. Counts a save or a listing brought in the meantime are newer, and stay. A
  // summary asked for again (the withheld crops shown or hidden meanwhile) replaces the one on its way.
  // The works and the characters are two reads side by side: the works, a short list, fill the work menu
  // without waiting for the characters, which run to megabytes. `summaryReading` holds while either is on
  // its way, and `summaryFailed` once the works failed.
  // `worksFor` names the withheld crops the works on hand were counted with.
  let summaryRequest = null, summaryReading = $state(false), summaryFailed = $state(false), worksFor = first?.result.documents?.length ? (first.withheldShown ? 'show' : null) : undefined
  async function readSummary() {
    summaryRequest?.abort()
    const reading = summaryRequest = new AbortController(), withheld = withheldParam()
    const current = () => !closed && summaryRequest === reading
    const part = facets => catalogue({ group: filter, withheld, limit: 0, facets }, { priority: 'low', signal: reading.signal })
    summaryReading = true; summaryFailed = false
    const held = data?.documents?.length && worksFor === withheld
    const works = held ? null : part('documents').then(found => { if (current() && (!data?.documents?.length || worksFor !== withheld)) { data = { ...data, counts: found.counts, documents: found.documents }; worksFor = withheld } },
      () => { if (current()) summaryFailed = true })
    const chars = data?.categories?.length ? null : part('categories').then(found => { if (current() && !data?.categories?.length) data = { ...data, counts: found.counts, categories: found.categories } })
    await Promise.allSettled([works, chars])
    if (summaryRequest === reading) summaryReading = false
  }
  // A view kept with only one of the two parts reads the other.
  const summarized = view => Boolean(view?.categories?.length && view?.documents?.length)
  onMount(() => { if (restored ? summarized(restored.data) : !opened && !(first && !first.result.categories?.length)) return; readSummary(); return () => summaryRequest?.abort() })
  // The crop count is read again every half minute while the tab is in view; a hidden tab waits.
  onMount(() => {
    // A choice kept in this browser before the server could read it is sent along from now on.
    const keptChoice = stored(REVIEWED_COOKIE, null)
    if (keptChoice !== null) sendReviewedChoice(keptChoice)
    const redirected = !back && first ? openEmptyGrapheme(first.result) || openSplit(first.result) : false
    if (!collection) readCollection()
    if (!groupStats) readGroupStats()
    if (!flagged) loadUnknownCounts(true)
    const ssrWithheld = Boolean(opened?.withheldShown ?? first?.withheldShown)
    const needsLoad = back?.partial || !restored && (!first && !opened || showWithheld !== ssrWithheld && !flagged
      || Boolean(first) && !flagged && (first.result.listed_state ?? 'all') !== listState())
    // Show the last homepage shuffle on frame 1 for returning visitors while the fresh shuffle loads.
    if (needsLoad && !back?.partial && bare && !showWithheld && !items.length && !sample.length) {
      const cached = stored(HOME_PREVIEW_KEY, null)
      if (cached?.v === 1 && (cached.items?.length || cached.sample?.length)) {
        items = cached.items ?? []; sample = cached.sample ?? []; previewing = true
        reach = Math.max(reach, items.length + sample.length)
      }
    }
    if (needsLoad) load()
    if (addressed && !redirected) followAddress(hideReviewed)
    const timer = setInterval(() => { if (!document.hidden) { readCollection(); readGroupStats() } }, 30000)
    return () => { closed = true; clearInterval(timer); clearTimeout(searchTimer); catalogueRequest?.abort() }
  })
  // Widening is the reader's choice and only it reloads the gallery; picking a character resets the
  // widening itself and loads once through `pick`.
  // The first run is the widening the page opened with, already loaded.
  let shownExpand = untrack(() => expand)
  $effect(() => { const value = expand; if (value === shownExpand) return; shownExpand = value; untrack(() => { visual = ''; if (value !== 'none') readAs = ''; if (picked && !closed) load() }) })

  // Character tabs (ygsf-style): let readers on a character page add more characters via `+` and switch between them.
  let charTabs = $state([])
  let lastCharTab = $state(null)
  let pendingTabCode = $state('')
  let addTabMode = $state(false)
  let searchBox = $state(null)

  const currentCharTab = () => picked?.code_point
    ? { codePoint: picked.code_point, char: picked.char || charOf(picked.code_point), of: expand === 'grapheme' ? 'grapheme' : 'character' }
    : lastCharTab

  let tabsTop = $state(null), leavePlace = () => {}
  const TABS_HEIGHT = 52
  onDestroy(() => leavePlace())
  function keepTab() {
    const code = picked?.code_point
    if (!code) return
    if (!picking() && localAnswered && (!loading || growing)) tabViews.set(code, { view: capture(), edited: new Set(tabOwed), place: scrollPlace(TABS_HEIGHT) })
    else tabViews.delete(code)
  }
  function showTab(tab) {
    pendingTabCode = tab.codePoint; tabOwed = new Set(); leavePlace()
    const kept = tabViews.get(tab.codePoint)
    if (!kept || savesReading || kept.view.showWithheld !== showWithheld || kept.edited.size > TAB_REREADS) {
      pick({ code_point: tab.codePoint, char: tab.char }, tab.of)
      // A gallery not seen yet starts at its top, under the tabs.
      const top = tabsTop ? tabsTop.getBoundingClientRect().top + scrollY : 0
      if (scrollY > top) scrollTo(0, top)
      return
    }
    // Reads the tab left had on their way answer for what it showed.
    requestId += 1; pickId += 1; readingPick = 0; runsRequest += 1; catalogueRequest?.abort()
    clearTimeout(searchTimer); choosing = false
    // The collection's own figures and the reader's display switches are the page's, whichever tab shows.
    restore({ ...kept.view, collection, groupStats, cropCounts, countsAsked, roles, hideReviewed, showReported,
      selecting: false, selected: null })
    shownExpand = expand
    showInAddress()
    tabOwed = new Set(kept.edited)
    tabOwed.forEach(rereadTile)
    const at = pickId
    tick().then(() => { if (!closed && at === pickId) leavePlace = returnTo(kept.place) })
  }

  function openInNewTab(item, of = 'grapheme') {
    const current = currentCharTab()
    const codePoint = item?.code_point || (item?.char ? codesOf(item.char) : '')
    const char = item?.char || (codePoint ? charOf(codePoint) : '')
    if (!codePoint || !char) return
    const res = addCharacterTab(charTabs, current, { codePoint, char, of })
    charTabs = res.tabs
    writeStoredTabs(charTabs)
    addTabMode = false
    if (res.active && res.active.codePoint !== picked?.code_point) {
      keepTab()
      showTab(res.active)
    }
  }

  function switchCharacterTab(tab) {
    if (!tab?.codePoint) return
    if (picked?.code_point === tab.codePoint) return
    keepTab()
    showTab(tab)
  }

  function closeCharacterTab(tab) {
    const res = removeCharacterTab(charTabs, tab.codePoint, picked?.code_point ?? pendingTabCode)
    charTabs = res.tabs
    writeStoredTabs(charTabs)
    tabViews.delete(tab.codePoint)
    if (res.nextActive && res.nextActive.codePoint !== picked?.code_point) showTab(res.nextActive)
  }

  function startAddTab() {
    addTabMode = true
    query = ''
    searchBox?.focus()
  }

  $effect(() => {
    const code = picked?.code_point ?? ''
    if (!code) {
      if (readingPick || query.trim()) return
      addTabMode = false
      pendingTabCode = ''
      lastCharTab = null
      tabViews.clear()
      if (charTabs.length) { charTabs = []; writeStoredTabs([]) }
      return
    }
    lastCharTab = { codePoint: code, char: picked.char || charOf(code), of: expand === 'grapheme' ? 'grapheme' : 'character' }
    pendingTabCode = ''
    if (!charTabs.length) {
      const storedTabs = readStoredTabs()
      if (storedTabs.length > 1 && storedTabs.some(tab => tab.codePoint === code)) {
        charTabs = storedTabs
      }
    }
  })
</script>

<svelte:window onkeydown={selectionKeys} />
<svelte:head>{@html collageRules}</svelte:head>

<!-- Display switches for optional crop groups (withheld, reviewed, and already reported on Flagged). -->
{#snippet displaySwitch(checked, label, count, onclick, title = undefined)}
  <Switch class="display-switch" size="sm" {checked} {title} {onclick}>
    <span class="switch-label">{label}</span>{#if count > 0}<small class="switch-count">{formatNumber(count)}</small>{/if}
  </Switch>
{/snippet}
<!-- Every example of the form, from a page narrowed to those read as one grapheme. -->
{#snippet showAll()}<button type="button" class="quiet-link" onclick={() => chooseReadAs('')}>{t('readAs.showAll', { char: picked.char })} <small>{formatNumber(formCount)}</small></button>{/snippet}

<!-- A crop's label in its script's colour; an unassigned crop says so instead. -->
{#snippet tileLabel(item)}{#if isUnassigned(item)}{shownLabel(item)}{:else}<ScriptText text={item.label} />{/if}{/snippet}
<!-- The collage puts the label and date on the first row, the source on the second. Counts stay in the
     hover details. The square grid positions the label and footer at its top and bottom through display:contents. -->
{#snippet tileCaption(item)}
  {#if tagged}<span class="role-frame" class:auxiliary={isAuxiliary(item)}></span>{/if}
  <span class="tile-caption">
    <span class="tile-label">{#if orderedRows === 'page' && item.page_index != null}<span class="tile-page-num" aria-hidden="true">{item.page_index}</span>{/if}<span class="tile-glyph" class:unassigned={isUnassigned(item)}>{@render tileLabel(item)}</span>{#if damageCause(item)}<span class="damage" title={damageLabel(damageCause(item))}>{damageLabel(damageCause(item))}</span>{/if}{#if shownGrapheme(item)}<span class="tile-grapheme" title={t('chips.grapheme')}><ScriptText {...isUnassigned(item) ? labelParts(tileGrapheme(item)) : { text: shownGrapheme(item) }} titled={false} /></span>{/if}{#if tileState(item) === 'checked' || !flagged && waiting(tileState(item))}<span class="tile-verdict" aria-hidden="true">{tileState(item) === 'checked' ? '✓' : '!'}</span>{/if}</span>
    <span class="tile-footer">{#if tileCount(item)}{@const count = tileCount(item)}<span class="tile-count" title={[...count.lines, t('tile.countScope')].join('\n')}>{count.text}</span>{/if}{#if tileState(item) === 'withheld'}<span class="tile-withheld">{t('repair.withheld')}</span>{/if}{#if tileDate(item)}<span class="tile-year">{tileDate(item)}</span>{/if}{#if workTitle(item)}<span class="tile-work">{workTitle(item)}</span>{/if}<span class="tile-arrow">↗</span></span>
  </span>
{/snippet}
<!-- One crop of the gallery, placed in the collage by `style` (`lib/collage.js`). -->
<!-- A run's select box, drawn inside its tile (`RunTile`), which ticks its own caption. -->
{#snippet runMarks(item)}{#if selected.has(item.id) || !runChecked(item)}<span class="tile-select" aria-hidden="true" title={t('bulk.select')}>{selected.has(item.id) ? '✓' : ''}</span>{/if}{/snippet}
{#snippet tile(item, i, style)}{#if item.origin === 'run'}<RunTile run={item} {style} title={runTitle(item)} selected={selected.has(item.id)} checked={runChecked(item)} marks={reviewer && selectable(item) ? runMarks : undefined} {...pressing(item, i, item.crops?.length ? event => showRun(item, event.currentTarget) : null)} onclick={event => { if (selecting && !selectable(item)) event.preventDefault(); else tileClick(event, item, i, () => showRun(item, event.currentTarget)) }} />{:else if item.origin === 'corpus'}<button class="glyph-tile corpus collage-cell" data-role={tagged ? cropRole(item) : undefined} {style} onpointerenter={event => markCut(event.currentTarget)} onfocus={event => markCut(event.currentTarget)} data-corpus={item.id} title={tileTitle(item)} class:decided-checked={tileState(item) === 'checked'} class:decided-flagged={!flagged && waiting(tileState(item))} class:selected={selected.has(item.id)} use:showsCropContext={{ item }} {...pressing(item, i, () => inspect(item.id, display, updateItem, null, following))} onclick={event => tileClick(event, item, i, () => inspect(item.id, display, updateItem, null, following))} aria-label={t('explore.tile.inspectCorpus', { label: tileName(item) }) + (tagged ? ' · ' + roleLabel(item) : '') + (selected.has(item.id) ? t('bulk.tileSelected') : '')}>{#if reviewer && selectable(item) && (selected.has(item.id) || !confirmedHere.has(item.id))}<span class="tile-select" aria-hidden="true" title={t('bulk.select')}>{selected.has(item.id) ? '✓' : ''}</span>{/if}<span class="tile-details">{#if tagged}<span>{roleLabel(item)}</span>{/if}{#if tileCount(item)}{@const count = tileCount(item)}<span>{count.text}</span>{#each count.ranks as line}<span>{line}</span>{/each}{/if}{#each panelDetails(item) as line}{#if line.cut}<span class="panel-whole" data-part={line.cut}><ScriptLine line={line.whole} /></span>{#if line.short}<span class="panel-short" data-part={line.cut}>{line.short}</span>{/if}{:else}<span><ScriptLine {line} /></span>{/if}{/each}<span class="tile-id">{item.id}</span></span>{#if item.proxyable && item.image}<Glyph {item} alt={t('explore.tile.located', { label: shownLabel(item) })} eager={i < 24} onerror={() => lose(item)} />{:else}<span class="corpus-open"><b>{@render tileLabel(item)}</b><small>{t('character.image.unavailable')}</small></span>{/if}{@render tileCaption(item)}</button>{:else}<button class="glyph-tile collage-cell" data-role={tagged ? cropRole(item) : undefined} {style} onpointerenter={event => markCut(event.currentTarget)} onfocus={event => markCut(event.currentTarget)} data-unit={item.id} title={tileTitle(item)} class:decided-checked={tileState(item) === 'checked'} class:decided-flagged={!flagged && waiting(tileState(item))} class:selected={selected.has(item.id)} use:showsCropContext={{ item }} {...pressing(item, i, () => inspect(item.id, display, updateItem, null, following))} onclick={event => tileClick(event, item, i, () => inspect(item.id, display, updateItem, null, following))} aria-label={t('explore.tile.inspect', { label: tileName(item) }) + (tagged ? ' · ' + roleLabel(item) : '') + (selected.has(item.id) ? t('bulk.tileSelected') : '')}>{#if reviewer && (selected.has(item.id) || !confirmedHere.has(item.id))}<span class="tile-select" aria-hidden="true" title={t('bulk.select')}>{selected.has(item.id) ? '✓' : ''}</span>{/if}<span class="tile-details">{#if tagged}<span>{roleLabel(item)}</span>{/if}{#if tileCount(item)}{@const count = tileCount(item)}<span>{count.text}</span>{#each count.ranks as line}<span>{line}</span>{/each}{/if}{#each panelDetails(item) as line}{#if line.cut}<span class="panel-whole" data-part={line.cut}><ScriptLine line={line.whole} /></span>{#if line.short}<span class="panel-short" data-part={line.cut}>{line.short}</span>{/if}{:else}<span><ScriptLine {line} /></span>{/if}{/each}<span class="tile-id">{item.id}</span></span><Glyph {item} eager={i < 24} onerror={() => lose(item)} />{@render tileCaption(item)}</button>{/if}{/snippet}
<!-- The search term in its scripts' colours, and the code points `readable` adds to it. -->
{#snippet term()}<ScriptText text={query} />{readable.slice(query.length)}{/snippet}

<!-- A section's heading. Grouped by book, it has the box that takes its unreviewed crops and says how many of its
     crops on the page are chosen. Only a book the collection cut crops from has a page. -->
{#snippet sectionHeading(section)}
  {@const head = section.head}{@const tiles = sectionTiles(section)}{@const offered = sectionOffered(tiles)}{@const state = sectionChosen(selected, tiles, offered)}
  {#if head?.strokeStart}
    <div class="structure-group-heading"><span class="structure-group-label">{head.strokes === null ? t('explore.order.noStrokes') : t('explore.order.strokeCount', { count: head.strokes })}</span></div>
  {/if}
  {#if head?.structureGroup && head.structureStart}
    <div class="structure-group-heading">
      {#if head.structure?.unresolved}<span class="structure-group-label none">{t('form.structureUnknown')}</span>{:else if head.structure}<span class="structure-group-label"><IdsLabel text={head.structure.label} /></span>{:else}<span class="structure-group-label none">{t('explore.structure.none')}</span>{/if}
      <span class="structure-group-count">{t('explore.meta.glyphs', { count: head.structureCount })}</span>
    </div>
  {/if}
  <div class="visual-grid-heading section-heading" class:book-heading={head.book} class:code-heading={head?.code || head?.ranked || head?.each} class:form-sub-heading={head?.structureGroup}>
    {#if reviewer && tiles.length}<button class="section-select" role="checkbox" aria-disabled={!offered.length && state === 'none'} aria-checked={state === 'some' ? 'mixed' : state === 'all'} aria-label={`${t('bulk.selectUnreviewed')} · ${section.heading}`} title={t('bulk.selectUnreviewed')} onclick={() => chooseSection(tiles, offered)}><span aria-hidden="true">{state === 'all' ? '✓' : state === 'some' ? '–' : ''}</span></button>{/if}
    {#if head?.structureGroup}
      {#if head.layout}<span class="sub-layout"><IdsLabel text={head.layout.label} caption /></span>{/if}
      {#if head.form}<span class="sub-form"><FormText text={head.form} /></span>{:else if head.structure?.unresolved}<span class="sub-form unassigned">{t('form.structureUnknown')}</span>{:else}<span class="sub-form unassigned">{t('corpus.unassigned')}</span>{/if}
      <span>{t('explore.meta.glyphs', { count: head.count })}</span>
    {:else if head.book}<span class="book-title" lang={head.book.document === 'unrecorded' ? undefined : 'ja'}>{head.text}</span>
    {:else if head.pageId}<span class="book-title">{head.text}</span>
    {:else if head.ranked}<span class="code-char"><ScriptText text={head.text} /></span><span class="code-point">{t('explore.meta.glyphs', { count: head.count })}</span>
    {:else if head.code}<span class="code-char"><ScriptText text={head.first} />{#if head.last !== head.first}–<ScriptText text={head.last} />{/if}</span><span class="code-point">{codesOf(head.first)}{#if head.last !== head.first}–{codesOf(head.last)}{/if}</span>{:else}<span>{section.heading}</span>{/if}
    {#if head.date}<span>{head.date}</span>{/if}{#if head.book}<span>{t('explore.meta.glyphs', { count: head.count })}</span>{/if}
    {#if head.book?.page}<a class="book-page-link" href={localize('/books/' + encodeURIComponent(head.book.page))} aria-label={`${head.text} — ${t('nav.books')}`} title={`${head.text} — ${t('nav.books')}`}><span aria-hidden="true">↗</span></a>{/if}
    {#if head.pageId}<a class="book-page-link" href={localize('/pages/' + encodeURIComponent(head.pageId))} aria-label={`${head.text} — ${t('explore.order.page')}`} title={`${head.text} — ${t('explore.order.page')}`}><span aria-hidden="true">↗</span></a>{/if}
    {#if state !== 'none'}<span class="section-count">{formatNumber(tiles.filter(item => selected.has(item.id)).length)} / {formatNumber(tiles.length)}</span>{/if}
  </div>
{/snippet}
{#snippet bookMore(head)}
  {@const busy = growingBook === head.book.document}
  {@const remaining = bookRemaining(head.book, bookLoaded.get(head.book.document) ?? 0)}
  {@const text = failedBook === head.book.document ? t('common.retry') : remaining > 0 ? t('forms.showMore', { count: remaining }) : t('explore.runs.more')}
  <div class="book-more"><button class="quiet-link" aria-label={`${text} · ${head.text}`} aria-disabled={busy} aria-busy={busy} onclick={() => { const next = new Map(bookAutoLoads); next.delete(head.book.document); bookAutoLoads = next; moreOfBook(head.book) }}>{text}{#if busy}<span class="find-pending" aria-hidden="true"> …</span>{/if}</button></div>
{/snippet}
<section class="explore">
  <div class="page-status">
    <h1 class="visually-hidden">{flagged ? t('explore.heading.flagged') : subject ? galleryTitle(subject) : t('explore.heading.atlas')}</h1>
    <SiteLinks />
    {#if picked}
      <div class="collection-meta"><span class="live-dot"></span><span>{t('explore.meta.glyphs', { count: pageCount })}</span><span class="meta-divider">/</span><span>{expand === "grapheme" ? t('explore.meta.characters', { count: picked.grapheme?.character_count ?? 1 }) : expand === "variants" ? t('explore.meta.characters', { count: 1 + (picked.variants?.items?.length ?? 0) }) : t('explore.meta.characters', { count: 1 })}</span>{#if picked.char}<span class="meta-divider">/</span><a class="quiet-link" href={localize('/history') + '?label=' + encodeURIComponent(picked.char)}>{t('nav.history')} ↗</a>{/if}</div>
    {:else}
      <button type="button" class="collection-meta meta-button" onclick={event => session.showProgress(event.currentTarget)} title={t('explore.collectionProgress')}>
        <span class="live-dot"></span>
        {#if !flagged && activeGroup && !hasLayerFilter && !ids}
          <span>{t('explore.meta.crops', { count: activeGroup.total })}</span><span class="meta-divider">/</span><span>{t('explore.meta.reviewedCrops', { count: activeGroup.reviewed })}</span>
        {:else if !flagged && !hasLayerFilter && !ids && collection?.archive}
          <span>{t('explore.meta.indexedCrops', { count: collection.archive.character_crops })}</span>{#if data?.counts?.checked != null}<span class="meta-divider">/</span><span>{t('explore.meta.reviewedCrops', { count: (data.counts.checked ?? 0) + (data.counts.flagged ?? 0) })}</span>{/if}
        {:else if !data && !error}
          <span class="pending-figure shimmer" aria-hidden="true"></span><span class="visually-hidden">{t('common.loading')}</span>
        {:else if data && !refused}
          <span>{t('explore.meta.glyphsTotal', { count: flagged ? (data.total ?? 0) + sample.length : (ids ? matched?.reduce((n, item) => n + item.count, 0) : null) ?? data.available })}</span>{#if !hasLayerFilter && !ids && wholeCategories.length}<span class="meta-divider">/</span><span>{t('explore.meta.graphemes', { count: graphemes.filter(group => group.local > 0).length })}</span>{/if}
        {/if}
        <span class="visually-hidden"> — {t('explore.collectionProgress')}</span>
      </button>
    {/if}
  </div>
  {#if !flagged && !subject && !picked && !hasLayerFilter && !ids}<RankingStrip />{/if}
  <div class="collection-toolbar" onfocusin={e => { if (e.target.closest('.character-search') && e.target.matches('input')) { loadCounts(); searchGroups?.read(); loadGraphemeGrid(); if (counting) loadNgramGrid() } }}>
    <!-- The box, empty and focused, lists the collection's graphemes; one chosen narrows the grid, and a
         form in a tile's popover opens that form's own gallery. -->
    {#snippet browse(close)}
      {#if flagged}<p class="candidate-status">{t('explore.graphemes')}</p>
      {:else}<div class="browse-unit" role="group" aria-label={t('explore.browseUnit')}>
        {#each [['grapheme', () => t('explore.graphemes')], ['pair', () => t('explore.pairs')], ['trigram', () => t('explore.trigrams')]] as [value, text]}<button type="button" aria-pressed={unit === value} onclick={() => countBy(value)}>{text()}</button>{/each}
      </div>{/if}
      {#if !counting}<div class="browse-unit" role="group" aria-label={t('explore.browseOrder')}>
        {#each [['most', () => t('explore.order.most')], ['fewest', () => t('explore.order.fewest')], ['code', () => t('explore.order.code')]] as [value, text]}<button type="button" aria-pressed={order === value} onclick={() => orderBy(value)}>{text()}</button>{/each}
      </div>{/if}
      <!-- A grid draws a slice at a time; another order or kind starts it again from the first. -->
      {#if counting}{#if NgramGridComponent}{#key unit + '|' + work}<NgramGridComponent kind={unit} {runs} failed={runsFailed} onretry={loadRuns} {work} />{/key}{/if}
      {:else if GraphemeGridComponent && !graphemesLoading}{#key order}<GraphemeGridComponent groups={graphemes} value={grapheme} onchoose={key => { close(); openGrapheme(key) }}
                    onform={form => { close(); work ? searchInWork({ char: form }) : pick({ code_point: codesOf(form), char: form }) }} />{/key}
      {:else}<div class="category-options browse-skeleton" aria-busy="true"><span class="visually-hidden" role="status">{t('common.loading')}</span>{#each { length: 30 } as _, i (i)}<span class="shimmer" aria-hidden="true"></span>{/each}</div>{/if}
    {/snippet}
    {#snippet runLead()}{#key run}<RunCandidate text={run} />{/key}{/snippet}
    <!-- What to look through: a character, a work, a fresh deal, and the script. A row too narrow for
         them all puts the scripts on a line of their own. -->
    <div class="toolbar-query">
      <CharacterSearch bind:this={searchBox} bind:value={query} oninput={seek} onselect={item => work ? searchInWork(item) : pick(item, 'grapheme')} {browse} groupOf={searchGroups?.groupOf ?? (item => groupOf(graphemeByKey, item))} countOf={searchGroups?.countOf ?? (char => tileCounts ? tileCounts.forms.get(char) ?? 0 : undefined)} lead={run ? runLead : null}
                       onform={form => work ? searchInWork({ char: form }) : ((picked || lastCharTab) && addTabMode ? openInNewTab({ code_point: codesOf(form), char: form }, 'character') : pick({ code_point: codesOf(form), char: form }))}
                       onaddtab={(picked || lastCharTab) && !work && !flagged ? item => openInNewTab(item, 'grapheme') : null}
                       bind:addTabMode
                       token={grapheme ? charOf(grapheme) : ''} tokenLabel={t('explore.clearGrapheme', { grapheme: graphemeLabel(charOf(grapheme)) })} ontokenclear={() => select('')}
                       onsubmit={() => {
                         clearTimeout(searchTimer)
                         if ((picked || lastCharTab) && addTabMode && !work && !flagged) {
                           const trimmed = query.trim()
                           const chars = Array.from(trimmed)
                           if (chars.length === 1) { openInNewTab({ code_point: codesOf(chars[0]), char: chars[0] }, 'grapheme'); return }
                         }
                         submitQuery()
                       }}
                       onimage={flagged ? null : openImageSearch} />
      <!-- A work narrows the collection's listing, or filters the active character/grapheme gallery by book. -->
      <WorkFilter
        works={canFilterGalleryBook ? galleryWorkList : works}
        value={canFilterGalleryBook ? galleryWork : work}
        loading={canFilterGalleryBook ? galleryWorksLoading : worksLoading}
        failed={canFilterGalleryBook ? galleryWorksFailed : (summaryFailed || Boolean(error) && !loading)}
        onprepare={canFilterGalleryBook ? () => loadGalleryWorks() : null}
        onretry={canFilterGalleryBook ? () => loadGalleryWorks(true) : (data ? readSummary : () => load())}
        onchange={chooseWork}
      />
      <div class="mobile-fold-actions">
        <button type="button" class="mobile-fold-toggle" class:has-active={mobileFilterCount > 0} aria-expanded={mobileFiltersOpen}
                aria-controls={!picked ? `${mobileFiltersId} ${mobileFilterStripId}` : mobileFiltersId}
                onclick={() => mobileFiltersOpen = !mobileFiltersOpen}>
          <svg class="fold-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 5h14M5.5 10h9M8 15h4"/></svg>
          <span>{t('explore.mobile.filters')}</span>
          {#if mobileFilterCount > 0}<small class="fold-badge">{mobileFilterCount}</small>{/if}
          <svg class="fold-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>
        </button>
      </div>
      <!-- How the collection is listed: dealt from a seed, or character by character in an order. -->
      <div id={mobileFiltersId} class="toolbar-filters" class:mobile-folded={!mobileFiltersOpen}>
        <div class="deal-unit" role="group" aria-label={t('explore.browseOrder')}>
          {#if pageOrderable}<button type="button" class="shuffle list-order" aria-pressed={deal === 'page' && !unordered} title={t('explore.pageOrder.about')} onclick={() => deal !== 'page' && listIn('page')}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M16 7v10M12 7v10M8 7v6"/></svg>{t('explore.order.page')}</button>{/if}
          <button class="shuffle" onclick={shuffle} disabled={loading && !growing || !shuffleable} aria-pressed={orderable || pageOrderable ? deal === 'random' || unordered : undefined} aria-label={t('explore.shuffle.aria')}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M3 6h3c4 0 8 12 12 12h3M17 14l4 4-4 4M3 18h3c1.7 0 3.5-2.3 5-5M14 8c1.5-1.4 2.6-2 4-2h3M17 2l4 4-4 4"/></svg>{t('explore.shuffle')}</button>
          {#if orderable}{#each CHARACTER_ORDERS as value}<button type="button" class="shuffle list-order" aria-pressed={deal === value && !unordered} title={t(`explore.${value}Order.about`)} onclick={() => deal !== value && listIn(value)}>{#if value === 'code'}<span class="code-mark" aria-hidden="true">U+</span>{:else if value === 'strokes'}<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M5 6h14M12 6v12.5c0 1-.8 1.6-2.4.6"/></svg>{:else}<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d={value === 'most' ? 'M4 6h16M4 12h11M4 18h6' : 'M4 6h6M4 12h11M4 18h16'}/></svg>{/if}{t(`explore.order.${value}`)}</button>{/each}{/if}
        </div>
        <div class="filter-tabs" role="group" aria-label={t('explore.filter.label')}>
          {#each filterGroups as value (value)}
            {@const text = t(`explore.filter.${value}`)}
            {@const entry = groupMap.get(value)}
            {@const tabCount = entry ? (flagged ? entry.need_fixing : entry.total) : null}
            {@const tabActive = value === 'all' ? filter === 'all' : activeGroups.includes(value)}
            <button type="button" class:active={tabActive} aria-pressed={tabActive} data-group={value}
                    aria-label={tabCount != null ? `${text}, ${formatNumber(tabCount)}` : undefined}
                    title={entry ? t('explore.filter.summary', { label: text, crops: t('explore.meta.crops', { count: entry.total }), reviewed: t('explore.meta.reviewedCrops', { count: entry.reviewed }), fixing: t('explore.bottom.flagged', { count: entry.need_fixing }) }) : undefined}
                    onclick={() => { filter = toggleGroupParam(filter, value); load() }}><span class="filter-label">{text}</span>{#if tabCount != null}<small class="filter-count" aria-hidden="true">{formatCompactNumber(tabCount)}</small>{/if}</button>
          {/each}
        </div>
      </div>
    </div>
  </div>
  {#if !picked}
    <div id={mobileFilterStripId} class="filter-strip" class:mobile-folded={!mobileFiltersOpen}>
      <div class="filter-strip-row">
        <StyleFilter inline counts={browseStyles} reviewed={browseStylesReviewed} flagged={browseStylesFlagged} value={style} onchange={value => { style = value; load() }} />
        <button type="button" class="flagged-filter" class:active={flagged} aria-pressed={flagged} onclick={toggleFlagged}><span>{t('nav.flagged')}</span>{#if bottomFlagged != null}<small>{formatNumber(bottomFlagged)}</small>{/if}</button>
        <a class="flagged-filter compare-shortcut" href={localize(compareAddress(null, null, { style }))}><span aria-hidden="true">⇄</span><span>{t('nav.compare')}</span></a>
      </div>
      <div class="filter-strip-row">
        <LayerFilter g={layerG} st={layerSt} fm={layerFm} counts={flagged ? null : unknownTotals} onchange={setLayerFilter} />
        <IdsFilter value={ids} onchange={setIds} />
      </div>
    </div>
  {/if}
  {#if !picked && ids && matched?.length}<MatchedCharacters items={matched} onchoose={item => work ? searchInWork(item) : pick({ code_point: codesOf(item.char), char: item.char })} />{/if}
  {#if imaging && ImageSearchComponent}<ImageSearchComponent given={imaging} onclose={() => imaging = null} {inspect} onpick={item => { imaging = null; pick(item, 'grapheme') }} />{/if}
  {#if error}<div class="error-message" role="alert">{error}{#if !refused}<button onclick={() => load()}>{t('common.retry')}</button>{/if}</div>{/if}
  {#if split}<div class="split-term"><span>{around('explore.empty.noOccurrenceOfTerm', 'term')[0]}<ScriptText text={split.term} />{around('explore.empty.noOccurrenceOfTerm', 'term')[1]}</span>
    <div class="split-tabs" role="group" aria-label={t('explore.byCharacter')}>{#each split.parts as part}<button type="button" aria-pressed={split.active === part} onclick={() => openPart(part)}><ScriptText text={part} /></button>{/each}</div></div>{/if}
  {#if (picked || readingPick) && charTabs.length > 1}
    <div bind:this={tabsTop}></div>
    <CharacterTabs tabs={charTabs} activeCodePoint={picked?.code_point || pendingTabCode} onselect={switchCharacterTab} onclose={closeCharacterTab} onadd={startAddTab} />
  {/if}
  {#if picked}
    <CharacterChips card={picked} bind:expand {structure} {form} onstructure={chooseStructure} onstructures={info => cardStructInfo = info} narrowed={{ style, ...(expand === 'variants' ? {} : { order: dateOrder === 'structure' ? '' : dateOrder, sort: byBook ? bookSort : '', per: byBook && bookPer !== BOOK_PER_DEFAULT ? bookPer : '', years: yearRange, work: galleryWork }), ...displayOptions() }} />
    {#if charRuns?.char === picked.char && charRuns.items.length}<RunStrip runs={charRuns.items} heading={t('explore.runs.with', { char: picked.char })} />{/if}
    {#if !structure && !form && expand === 'none'}<ReadAs char={picked.char} {attributions} value={readAs} onchange={chooseReadAs} />{/if}
    {#if !structure && !form && (styled || style)}<StyleFilter counts={styles} reviewed={stylesReviewed} flagged={stylesFlagged} value={style} onchange={value => { style = value; load() }} />{/if}
    {#if !structure && !form && picked && expand !== 'variants'}<PeriodFilter counts={decadeCounts} value={yearRange} order={dateOrder} sort={bookSort} byStructure={expand === 'grapheme'} jiboOrder={kanaGrapheme} onchange={value => { yearRange = value; load() }} onorder={value => { const wasBook = byBook; dateOrder = value; if (value === 'book' || value === 'structure') visual = ''; if (wasBook || value === 'book' || value === 'year' || !value) load() }} onsort={value => { bookSort = value; load() }} />{/if}
    {#if !structure && !form && expand === 'grapheme' && !byBook && !byStructure && VisualGroupsComponent}<VisualGroupsComponent {analysis} count={familyTotal} unassigned={unassignedCount} value={visual} onchange={value => { visual = value; load() }} />{/if}
  {/if}
  {#if bare}{#if runKind === 'grapheme'}<RunStrip runs={frequentGraphemes} heading={t('explore.runs.heading')} failed={countsFailed ? t('explore.graphemes.failed') : ''} onretry={() => loadCounts(true)}
      address={group => graphemeAddress(group.key, group.char)} tabs={{ value: runKind, options: Object.entries(runWords), onchange: value => { runKind = value } }} />
    {:else}<RunStrip runs={homeRuns?.kind === runKind ? homeRuns.items : null} heading={t('explore.runs.heading')} failed={homeRunsFailed ? runFailed(runKind) : ''} onretry={() => loadHomeRuns(runKind)}
      tabs={{ value: runKind, options: Object.entries(runWords), onchange: value => { runKind = value; homeRunsFailed = false } }} />{/if}{/if}
  <!-- On a phone the display options fold into a button on the count line, next to the tiles they change. -->
  <div class="count-line">
    {#if picked}
      <p class="find-count" role="status">
        {#if loading && !localAnswered && !corpusAnswered && !corpusFault}<span class="find-pending">{t('common.loading')}</span>{:else if shareShown && listedLocal + corpusTotal === readAsCount}<b>{t('readAs.share', { count: readAsCount, total: formCount })}</b>{:else}{t('explore.meta.glyphs', { count: listedLocal + corpusTotal })}{/if}
        {#if listedLocal}<span class="separator">·</span> {t('explore.count.here', { count: listedLocal })}{/if}
        {#if corpusTotal}<span class="separator">·</span> {t('explore.count.fromCorpus', { count: corpusTotal })}{/if}
        {#if corpusFault}<span class="separator">·</span> <span class="corpus-fault" role="status">{t('explore.samplesUnavailable')}</span> <button class="quiet-link" onclick={() => load()}>{t('common.retry')}</button>{/if}
        {#if loading && (localAnswered || corpusAnswered)}<span class="find-pending"> …</span>{/if}
        {#if shareShown && (localAnswered || corpusAnswered || corpusFault || !loading)}<span class="separator">·</span> {#if listedLocal + corpusTotal !== readAsCount}{t('readAs.share', { count: readAsCount, total: formCount })} <span class="separator">·</span>{' '}{/if}{@render showAll()}{/if}
      </p>
    {:else if !query && (items.length || homeCorpus.length || sampleFault)}
      <p class="find-count" role="status">{#if shownItems}{t('explore.count.here', { count: shownItems })}{/if}{#if shownHomeCorpus}{#if shownItems}<span class="separator">·</span> {/if}{t('explore.count.fromCorpus', { count: shownHomeCorpus })}{/if}{#if sampleFault}{#if shownItems || shownHomeCorpus}<span class="separator">·</span> {/if}<span class="corpus-fault" role="status">{sampleFault === 'error' ? t('explore.corpus.error') : t('explore.corpus.notLoaded')}</span>{/if}{#if loading}<span class="find-pending"> …</span>{/if}</p>
    {:else if query && settled}
      <p class="find-count" role="status">{around('explore.occurrencesOf', 'character', { count: settled.total })[0]}<b>{@render term()}</b>{around('explore.occurrencesOf', 'character', { count: settled.total })[1]}{#if loading}<span class="find-pending"> …</span>{/if}</p>
    {:else if !query && loading}
      <!-- The line the counts take once the rows are in, held so the collage does not move down then. -->
      <p class="find-count" aria-hidden="true">&#8203;</p>
    {/if}
    <button type="button" class="mobile-fold-toggle view-fold-toggle" class:has-active={mobileViewCount > 0} aria-expanded={mobileViewOpen}
            aria-controls={mobileViewId}
            onclick={() => mobileViewOpen = !mobileViewOpen}>
      <svg class="fold-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h12M4 14h12"/><circle cx="8" cy="6" r="2" fill="var(--surface)"/><circle cx="13" cy="14" r="2" fill="var(--surface)"/></svg>
      <span>{t('explore.mobile.display')}</span>
      {#if mobileViewCount > 0}<small class="fold-badge">{mobileViewCount}</small>{/if}
      <svg class="fold-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6l4 4 4-4"/></svg>
    </button>
  </div>
  <!-- Display options and gallery-level actions sit directly above the tiles they control. -->
  <div id={mobileViewId} class="toolbar-view" class:mobile-folded={!mobileViewOpen}>
    <div class="view-settings">
      <ImageStyleToggle {ink} onchange={setInk} />
      <div class="layout-toggle" role="group" aria-label={t('explore.layout.label')}>
        {#each [['collage', () => t('explore.layout.collage')], ['grid', () => t('explore.layout.grid')]] as [value, text]}<button class:active={layout === value} aria-pressed={layout === value} onclick={() => layOut(value)}>{text()}</button>{/each}
      </div>
      <TileSizeSlider min={0} max={ZOOMS.length - 1} value={ZOOMS.indexOf(zoom)} label={t('explore.zoom.label')} valuetext={`${zoom}px`} oninput={i => zoomTo(ZOOMS[i])} />
      {#if picked && byBook}
        <div class="layout-toggle book-per-toggle" role="group" aria-label={t('explore.book.per')}>
          {#each BOOK_PER_OPTIONS as n (n)}<button type="button" class:active={bookPer === n} aria-pressed={bookPer === n} onclick={() => setBookPer(n)}>{n}</button>{/each}
        </div>
      {/if}
      {#if (!flagged && (showWithheld || withheldCount || (!unknown && (reviewedCount || hideReviewed)))) || (flagged && data?.reported_count)}
        <div class="view-toggles">
          {#if !flagged && (showWithheld || withheldCount)}{@render displaySwitch(showWithheld, t('explore.withheld.label'), withheldCount ?? 0, toggleWithheld, t('explore.withheld.about'))}{/if}
          {#if !flagged && !unknown && (reviewedCount || hideReviewed)}{@render displaySwitch(!hideReviewed, t('explore.reviewed.label'), reviewedCount, toggleReviewed, t('explore.reviewed.about'))}{/if}
          {#if flagged && data?.reported_count}{@render displaySwitch(showReported, t('explore.flagged.reported'), data.reported_count, toggleReported)}{/if}
        </div>
      {/if}
    </div>
    <div class="view-actions">
      <!-- A round asks about one written character, so it is offered only for a grapheme of one form. -->
      {#if chosenGrapheme && !flagged}<a class="quiet-link" href={localize(roundAddress(chosenGrapheme.key, '', false, isSeal(chosenGrapheme.char)))}><ScriptLine line={{ ...withText('explore.reviewGrapheme', 'grapheme', { grapheme: chosenGrapheme.char }), ...labelParts(chosenGrapheme.char) }} /></a>{/if}
      {#if currentCompareTarget}<a class="shuffle compare-action" href={localize(compareAddress(currentCompareTarget, null, { style }))}><span aria-hidden="true">⇄</span>{t('nav.compare')}</a>{/if}
      {#if reviewer}<span class="select-anchor" bind:this={selectAnchor}>{@render selectToggle(false)}</span>{/if}
      <button class="shuffle sheet-save" onclick={saveSheet} disabled={!sheetable} aria-disabled={Boolean(sheeting)} aria-busy={Boolean(sheeting)} title={t('explore.sheet.save')}><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M12 3v12M7 10l5 5 5-5M4 20h16"/></svg>{#if sheeting}<span class="sheet-count">{sheeting.done} / {sheeting.total}</span>{:else if sheetFailed}<span role="alert">{t('explore.sheet.failed')}</span>{:else}{t('explore.sheet.save')}{/if}</button>
    </div>
  </div>
  {#if showRoles}
    <div class="gallery-roles"><CropRoles {roles} offered={offeredRoles(counts)} fallback={defaultRolesFor(bookFiltered)} onchange={changeRoles} /></div>
  {/if}
  <div class="glyph-grid collage" class:selecting bind:this={grid} aria-label={flagged ? t('explore.heading.flagged') : t('explore.grid.collection')} aria-busy={loading && mounted} use:dragSelect={() => ({
    canMarquee: () => reviewer && !choosing && !(loading && !growing) && !bulkBusy,
    canPaint: () => reviewer && selecting && !choosing && !(loading && !growing) && !bulkBusy,
    tileSelector: '.glyph-tile, .run-tile',
    idOf: el => el.dataset.unit ?? el.dataset.corpus ?? el.dataset.run ?? null,
    canSelect: id => { const item = display.find(t => t.id === id) ?? runTiles.find(r => r.id === id); return Boolean(item && selectable(item)) },
    getSelected: () => selected,
    onStart: () => { if (!selecting) startSelecting(); bulkError = '' },
    onApply: next => { setSelection(next); bulkError = '' },
  })}>
    {#if loading && !display.length}<noscript><p class="noscript-note">{t('explore.noscript')}</p></noscript><div class="collage-block" style={skeleton.block}>{#each skeleton.tiles as style}<div class="glyph-skeleton collage-cell" {style}></div>{/each}</div>
    {:else}{#each sections as section (section.key)}{#if section.heading}{@render sectionHeading(section)}{/if}<div class="collage-block" style={section.block}>{#each section.tiles.filter(([, i]) => i < reach) as [item, i, style] (item.id)}{@render tile(item, i, style)}{/each}</div>{#if section.head?.book?.next}{@render bookMore(section.head)}{/if}{/each}{/if}
  </div>
  {#if !loading && !display.length && roleHidden}
    <div class="empty"><button class="primary" onclick={() => changeRoles(roleGroups)}>{t('cropRole.showAll')}</button></div>
  {:else if !choosing && !loading && !refused && !sections.length && !(!picked && ids && matched?.length) && !(byBook && !error && (hasMore || growingBook))}<div class="empty"><span class="empty-mark">{picked || (settled && foundNone(settled)) ? '∅' : flagged ? '✓' : '∅'}</span><h2>{#if shareShown && readAsChar}<ScriptLine line={withText('readAs.none', 'char', { char: picked.char, grapheme: readAsChar })} />{:else if picked}<ScriptLine line={withText(corpusFault ? 'explore.empty.samplesFailed' : 'explore.empty.noOccurrenceOf', 'char', { char: form ? form.form : galleryName(subject ?? picked) })} />{:else if settled && foundNone(settled)}{around('explore.empty.noOccurrenceOfTerm', 'term')[0]}{@render term()}{around('explore.empty.noOccurrenceOfTerm', 'term')[1]}{:else}{flagged ? t('explore.empty.nothingFlagged') : t('explore.empty.noCharacters')}{/if}</h2>{#if shareShown}{@render showAll()}{:else if query}<button class="primary" onclick={() => clearQuery()}>{t('explore.clearSearch')}</button>{:else}<a href={localize('/review')} class="primary">{t('explore.startRound')}</a>{/if}</div>{/if}
  {#snippet selectToggle(floating)}<button type="button" class="select-toggle" class:select-float={floating} tabindex={floating ? -1 : undefined} aria-pressed={selecting} aria-keyshortcuts="S" title={t('bulk.mode.about')} onclick={() => selecting ? stopSelecting() : startSelecting()}><svg class="select-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="11" height="11" rx="2.5"/><path class="select-check" d="M6.2 8.6l1.9 1.9 3.2-3.4"/><path class="select-stack" d="M8 17h7.5A1.5 1.5 0 0 0 17 15.5V8"/></svg><span>{t('bulk.select')}</span>{#if selecting && selected.size}<small class="select-count">{formatNumber(selected.size)}</small>{/if}</button>{/snippet}
  <!-- The toolbar's select switch scrolls away with the toolbar; a copy waits at the foot of the screen while it is out of sight. -->
  {#if reviewer && !selecting && !bulkDone && !bulkError && !bulkReport.length && toggleHidden && display.length}<div class="select-dock">{@render selectToggle(true)}</div>{/if}
  {#if selecting || bulkDone || bulkError || bulkReport.length}<BulkBar {selecting} count={selected.size} {confirmable} runs={runsChosen.length} items={selectedItems} choices={bulkChoices} structures={bulkStructInfo.items} twins={bulkStructInfo.twins} cardChar={bulkCardChar} onfind={char => bulkBasis = char} bind:target={bulkTarget} bind:style={bulkStyle} busy={bulkBusy} error={bulkError} done={bulkDone} report={bulkReport}
    onconfirm={() => saving(confirmSelected)} onblank={() => saving(blankSelected)} onapply={() => saving(() => applyBulk(false))} onapplyconfirm={() => saving(() => applyBulk(true))} onunknown={() => saving(markStructureUnknownBulk)} onselectall={selectShown} onclear={clearSelection} onleave={stopSelecting} onundo={undoBulk} onopen={openReported}
    ondismiss={() => { bulkDone = null; bulkError = ''; bulkReport = [] }} />{/if}
  {#if hasMore && !loading && !error && moreByHand}
    <div class="book-more"><button class="quiet-link" onclick={() => { roleLoads = 0; more() }}>{t('nav.more')}</button></div>
  {/if}
  <div class="scroll-sentinel" bind:this={sentinel} aria-hidden="true">{#if hasMore && loading && display.length}…{/if}</div>
  <div class="collection-bottom">{#if localName()}<span lang={locale()}>{localName()}</span>{:else}<span lang="en">GLYPH ATLAS</span>{/if}{#if bottomChecked != null && !unknown}<span>{t('explore.bottom.checked', { count: bottomChecked })} <span class="separator">·</span> {t('explore.bottom.flagged', { count: bottomFlagged })}</span>{/if}</div>
  {#if openRun}<RunOccurrence occurrence={openRun} text={openRun.text} count={openRun.n} more={localize(runAddress(openRun.text))} close={closeRun}
    onupdated={runCropUpdated} inspect={id => inspect(id, openRun.crops, updateItem)} />{/if}
</section>

<style>
  .gallery-roles{padding-bottom:10px}
  .role-frame{position:absolute;inset:var(--edge,0px);pointer-events:none;border:2px solid var(--role-color);border-radius:inherit;z-index:2}
  :global(:root:not([data-gallery="grid"])) .role-frame{bottom:var(--collage-caption)}
  .glyph-tile:is(.decided-checked,.decided-flagged,.selected) .role-frame{--edge:4px}
  .role-frame.auxiliary{border-style:dotted}
  .damage{min-width:0;overflow:hidden;text-overflow:ellipsis;padding:2px 5px;border-radius:4px;background:light-dark(#fff0d8,#432c1c);color:light-dark(#8c420a,#ffc689);font-size:11px;font-weight:600;line-height:1.3}
  .glyph-tile[data-role="unclassified"] .role-frame{border-width:1px;border-style:dashed}
  .noscript-note{margin:0 0 12px;color:var(--muted);font-size:14px}
  .split-term{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:4px 0 10px;font-size:13px;color:var(--muted)}
  .split-tabs{display:flex;gap:2px;border-bottom:1px solid var(--line)}
  .split-tabs button{border:0;border-bottom:2px solid transparent;margin-bottom:-1px;background:transparent;padding:4px 14px 6px;font-size:22px;line-height:1.2;color:var(--muted)}
  .split-tabs button[aria-pressed="true"]{border-bottom-color:var(--ink);color:var(--ink)}
  .browse-unit{display:flex;gap:2px;padding:8px 8px 6px}
  .browse-unit button{border:0;border-radius:5px;background:transparent;padding:5px 10px;font-size:12px;color:var(--muted)}
  .browse-unit button[aria-pressed="true"]{background:var(--surface-selected);color:var(--ink)}
  .sheet-count{font-variant-numeric:tabular-nums}
  /* While the image is painted the button keeps the focus and takes no second press. */
  .sheet-save[aria-disabled="true"]{cursor:default;opacity:.45}
  /* A short search, the works and the deal start the first row and the scripts end it; under a hairline the
     second row holds how the gallery is shown at its start and what to do with it at its end. */
  .explore > .collection-toolbar{flex-direction:column;flex-wrap:nowrap;align-items:stretch;gap:0;padding:16px 0 0}
  .toolbar-query{display:flex;align-items:center;flex-wrap:wrap;gap:12px 16px;padding-bottom:12px;border-bottom:1px solid var(--line)}
  .collection-toolbar .toolbar-query :global(.character-search){flex:0 0 240px;min-width:0;max-width:none}
  /* A chosen character sits in the box as a chip, so the box widens to keep room for typing beside it. */
  .collection-toolbar .toolbar-query :global(.character-search:has(.find-token)){flex-basis:320px}
  .toolbar-query :global(.work-control){flex:0 1 auto;min-width:96px;max-width:260px;border-left:0;padding-left:0}
  .toolbar-query :global(.work-control:has(.work-step)){max-width:320px}
  .toolbar-query :global(.work-toggle){max-width:100%}
  .toolbar-view .quiet-link{white-space:nowrap}
  .mobile-fold-actions,.view-fold-toggle{display:none}
  .toolbar-filters{display:contents}
  .collection-toolbar .toolbar-query .filter-tabs{flex-wrap:nowrap;gap:4px;margin-left:auto}
  .count-line > .find-count{padding:12px 0 2px}
  .pending-figure{display:inline-block;inline-size:9em;block-size:.9em;border-radius:999px;vertical-align:middle}
  .browse-skeleton>span{min-block-size:54px}
  .toolbar-view{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px 14px;padding:8px 0 12px}
  .view-settings,.view-actions,.view-toggles{display:flex;align-items:center;flex-wrap:wrap;gap:10px 12px}
  .view-toggles{padding-left:12px;border-left:1px solid var(--line)}
  .view-actions{margin-left:auto}
  .switch-count{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  /* Where the first row is short of room, only the chosen order keeps its name; the others show as icons. */
  @media(min-width:1241px) and (max-width:1600px){
    .deal-unit{gap:4px}
    .deal-unit > .shuffle:not([aria-pressed="true"]){font-size:0;gap:0;padding:8px}
    .deal-unit > .shuffle:not([aria-pressed="true"]) svg{width:18px;height:18px}
  }
  /* A narrower screen stacks each script's count under its name and shows the deal as an icon, so the
     scripts keep the first row. */
  @media(max-width:1240px){
    .toolbar-query{gap:10px}
    .collection-toolbar .toolbar-query :global(.character-search){flex-basis:200px}
    .deal-unit{gap:2px}
    .deal-unit > .shuffle{font-size:0;gap:0;padding:8px}
    .deal-unit > .shuffle svg{width:18px;height:18px}
    .collection-toolbar .toolbar-query .filter-tabs button{flex-direction:column;align-items:center;gap:2px;padding:4px 9px}
  }
  /* A narrow screen gives the search a row of its own: sharing one with the works and the deal left it
     too narrow to type in. */
  @media(max-width:1000px){
    .collection-toolbar .toolbar-query :global(.character-search),
    .collection-toolbar .toolbar-query :global(.character-search:has(.find-token)){flex:1 1 100%;min-width:0}
  }
  /* A phone folds secondary filters and display options behind compact disclosure toggles on the second row
     so the search box and gallery tiles appear immediately; when expanded, scripts sit in a grid of three and
     display options stack neatly above the tiles. */
  @media(max-width:700px){
    .explore > .collection-toolbar{padding-top:12px}
    .toolbar-query{flex-wrap:wrap;gap:8px}
    .mobile-fold-actions{display:flex;align-items:center;gap:6px;margin-left:auto}
    .mobile-fold-toggle{display:inline-flex;align-items:center;gap:5px;min-block-size:34px;padding:5px 10px;border:1px solid var(--line);border-radius:7px;background:var(--surface);color:var(--ink);font-size:12px;line-height:1.2}
    .mobile-fold-toggle.has-active,.mobile-fold-toggle[aria-expanded="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}
    .fold-icon{width:14px;height:14px;flex-shrink:0}
    .fold-chevron{width:13px;height:13px;flex-shrink:0;opacity:.7;transition:transform .15s ease}
    .mobile-fold-toggle[aria-expanded="true"] .fold-chevron{transform:rotate(180deg)}
    .fold-badge{display:inline-flex;align-items:center;justify-content:center;min-width:16px;height:16px;padding:0 4px;border-radius:999px;background:var(--accent);color:var(--on-color);font-size:10px;font-weight:600;font-variant-numeric:tabular-nums}
    .toolbar-filters{display:flex;flex-wrap:wrap;align-items:center;gap:8px;flex:1 1 100%;padding-top:6px;border-top:1px solid var(--line)}
    .toolbar-query .deal-unit{margin-left:0}
    .toolbar-filters.mobile-folded,.filter-strip.mobile-folded,.toolbar-view.mobile-folded{display:none}
    .collection-toolbar .toolbar-query .filter-tabs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:2px 4px;flex-basis:100%;margin-left:0}
    .collection-toolbar .toolbar-query .filter-tabs button{flex-direction:row;justify-content:space-between;align-items:baseline;padding:6px 10px}
    .count-line{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 0}
    .count-line > .find-count{min-width:0;padding:0}
    .view-fold-toggle{flex:none;margin-left:auto}
    .toolbar-view{gap:10px 8px;padding-top:0}
    .view-settings{display:contents}
    .toolbar-view :global(.ink-toggle),.toolbar-view .layout-toggle{flex:1 1 calc(50% - 4px)}
    .toolbar-view :global(.ink-toggle button),.toolbar-view .layout-toggle button{flex:1}
    .view-toggles{order:2;flex-basis:100%;padding-left:0;border-left:0;gap:6px 14px}
    .sheet-save span{margin-left:6px;font-size:11px}
  }
  @media(max-width:700px) and (pointer:coarse){
    .mobile-fold-toggle{min-block-size:38px}
  }
  .select-toggle{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);border-radius:6px;background:var(--surface);font-size:12px;padding:6px 11px;color:var(--ink);white-space:nowrap}
  .select-toggle:hover{border-color:var(--line-strong)}
  .select-toggle[aria-pressed="true"]{background:var(--accent-solid);border-color:var(--accent-solid);color:var(--on-color)}
  .select-icon{width:15px;height:15px;flex-shrink:0}
  .select-check{opacity:.4}
  .select-stack{opacity:.5}
  .select-toggle:hover .select-check,.select-toggle[aria-pressed="true"] .select-check{opacity:1}
  .select-toggle[aria-pressed="true"] .select-stack{opacity:.85}
  .select-anchor{display:inline-flex}
  .select-dock{position:sticky;bottom:max(12px,calc(env(safe-area-inset-bottom) + 8px));z-index:6;height:0;display:flex;justify-content:flex-end;pointer-events:none}
  .select-float{pointer-events:auto;transform:translateY(-100%);box-shadow:0 2px 10px rgb(0 0 0 / .14);padding:8px 13px;font-size:13px}
  .select-count{font-size:11px;font-variant-numeric:tabular-nums;opacity:.9}
  /* The box that selects a tile shows on hover or focus, and on every tile in select mode or on a touch screen.
     A class on the gallery says the mode is on: a `:has()` there restyled every tile each time tiles were added.
     It sits off the image, so it never hides a stroke or a 濁点: in the collage at the end of the caption's
     second line, with the source keeping clear of it, and
     in the square grid in the margin above the image. A bare tile has neither place and no box (`lib/collage.js`). */
  .tile-select{position:absolute;z-index:4;display:flex;align-items:center;justify-content:center;width:18px;height:18px;border:2px solid var(--muted);border-radius:5px;background:var(--surface);color:var(--on-color);font:700 11px/1 var(--ga-font-ui);opacity:0;transition:opacity .12s}
  :global(:root:not([data-gallery="grid"])) .tile-select{right:1px;bottom:1px;width:16px;height:16px;font-size:10px}
  :global(:root[data-gallery="grid"]) .tile-select{top:5px;right:6px}
  /* Wherever the box shows, the source keeps clear of it, and a long label gives way before the tick after it. */
  :global(:root[data-gallery="grid"]) .selecting :global(.collage-cell .tile-label),:global(:root[data-gallery="grid"] .collage-cell:has(> .tile-select):is(:hover,:focus-visible) .tile-label){right:28px;overflow:hidden;white-space:nowrap}
  :global(:root[data-gallery="grid"]) .selecting :global(.collage-cell .tile-glyph),:global(:root[data-gallery="grid"] .collage-cell:has(> .tile-select):is(:hover,:focus-visible) .tile-glyph){min-width:0;overflow:hidden;text-overflow:ellipsis}
  @media(hover:none){:global(:root[data-gallery="grid"] .glyph-tile.collage-cell:has(> .tile-select) .tile-label){right:28px;overflow:hidden;white-space:nowrap}:global(:root[data-gallery="grid"] .glyph-tile.collage-cell:has(> .tile-select) .tile-glyph){min-width:0;overflow:hidden;text-overflow:ellipsis}}
  :global(.glyph-tile):hover .tile-select,:global(.glyph-tile):focus-visible .tile-select,.selecting .tile-select{opacity:1}
  @media(hover:none){.tile-select{opacity:.85}}
  /* A selected tile is ringed and washed over its image, and its box is filled and ticked, so the state
     does not rest on colour alone. The focus ring stays outside the tile, so a focused tile shows both. */
  .glyph-grid :global(:is(.glyph-tile, .run-tile)){user-select:none}
  .selecting :global(.glyph-tile){-webkit-touch-callout:none}
  :global(.glyph-tile.selected){background:var(--accent-light)}
  :global(.glyph-tile.selected)::before{content:'';position:absolute;inset:0;z-index:4;pointer-events:none;border:3px solid var(--accent-solid);
    box-shadow:inset 0 0 0 1px var(--surface);background:var(--accent-wash)}
  :global(.glyph-tile.selected) .tile-select{opacity:1;z-index:5;background:var(--accent-solid);border-color:var(--accent-solid)}
  .selecting :global(.glyph-tile:focus-visible){z-index:2}
  .visual-grid-heading{grid-column:1/-1;font-size:14px;padding:20px 2px 12px;color:var(--muted);background:var(--paper)}
  .section-heading{display:flex;align-items:baseline;gap:10px}
  .book-heading{font-size:13px}
  .book-title{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:15px;color:var(--ink)}
  .book-page-link{flex:none;align-self:center;display:inline-flex;align-items:center;justify-content:center;padding:1px 6px;border:1px solid var(--line);border-radius:5px;font-size:12px;line-height:1.3;color:var(--muted);text-decoration:none;transition:background .12s,border-color .12s,color .12s}
  .book-page-link:hover,.book-page-link:focus-visible{background:var(--accent-light);border-color:var(--accent-solid);color:var(--accent-solid)}
  .book-page-link:focus-visible{outline:3px solid var(--focus-ring);outline-offset:2px}
  .section-heading > span:not(.book-title){font-variant-numeric:tabular-nums}
  .book-heading > span:not(.book-title),.section-count{flex:none}
  .section-select{position:relative;flex:none;align-self:center;display:flex;align-items:center;justify-content:center;width:18px;height:18px;border:2px solid var(--muted);border-radius:5px;background:var(--surface);color:var(--on-color);font:700 11px/1 var(--ga-font-ui);padding:0;cursor:pointer;transition:background .12s,border-color .12s}
  .section-select::after{content:'';position:absolute;inset:-11px -8px}
  .section-select:hover:not([aria-disabled="true"]){border-color:var(--accent-solid);background:var(--accent-light)}
  .section-select[aria-disabled="true"]{border-color:var(--line);cursor:default}
  .section-select:not([aria-checked="false"]){background:var(--accent-solid);border-color:var(--accent-solid)}
  .section-count{color:var(--ink)}
  .code-heading{padding:10px 2px 6px;align-items:center}
  .code-char{font-size:20px;line-height:1.2;color:var(--ink)}
  .code-point{font:12px/1 var(--ga-font-mono,ui-monospace,monospace)}
  .deal-unit{display:flex;align-items:center;gap:14px}
  .list-order .code-mark{font:600 11px/1 var(--ga-font-mono,ui-monospace,monospace);padding:2px 4px;border:1px solid currentColor;border-radius:4px}
  .deal-unit [aria-pressed="true"]{color:var(--accent-solid)}
  .book-more{grid-column:1/-1;padding:8px 2px;background:var(--paper)}
  .book-more button[aria-disabled="true"]{cursor:default;opacity:.55}
  .structure-group-heading{grid-column:1/-1;display:flex;align-items:baseline;gap:10px;padding:18px 2px 6px;border-bottom:1px solid var(--line);background:var(--paper)}
  .structure-group-heading:first-child{padding-top:6px}
  .structure-group-label{font-size:16px;color:var(--ink);font-weight:500}
  .structure-group-label.none{font-size:13px;color:var(--muted);font-weight:400}
  .structure-group-count{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
  .form-sub-heading{padding-top:10px}
  .sub-layout{font-size:12px;color:var(--muted);padding-right:6px;border-right:1px solid var(--line)}
  .sub-form{font-size:18px;line-height:1.2;color:var(--ink)}
  .sub-form.unassigned{font-size:12px;color:var(--muted)}
  /* The copy's year, the tile's one date: in the footer's small type, its digits all one width. */
  .tile-page-num{flex:none;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:10px;font-weight:500;line-height:1;color:var(--muted);font-variant-numeric:tabular-nums;opacity:.85}
  .tile-year{flex-shrink:0;font-size:10px;color:var(--muted);font-variant-numeric:tabular-nums;white-space:nowrap}
  /* Long source titles shorten in the caption and remain complete in the hover details;
     on a phone a wide range does too, and a square tile there keeps its room for the years. */
  .tile-withheld,.tile-count{flex-shrink:0;white-space:nowrap}
  .glyph-tile:not([data-cut-work]) .panel-whole[data-part="work"],:global(.glyph-tile[data-cut-work]) .panel-short[data-part="work"],
  .glyph-tile:not([data-cut-year]) .panel-whole[data-part="year"],:global(.glyph-tile[data-cut-year]) .panel-short[data-part="year"]{display:none}
  .tile-work{flex:0 1000 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  @media(max-width:700px){.tile-year{flex-shrink:1;min-width:0;overflow:hidden;text-overflow:ellipsis}:global(:root[data-gallery="grid"]) .tile-footer:has(.tile-year) .tile-work{display:none}}
  .glyph-tile.decided-checked{background:var(--good-light)}
  .glyph-tile.decided-flagged{background:var(--wrong-light)}
  .glyph-tile.decided-checked:hover{background:light-dark(#e0ece4, rgb(130 205 163 / 18%))}
  .glyph-tile.decided-flagged:hover{background:light-dark(#fbe3e6, rgb(255 146 159 / 18%))}
  /* Drawn above the hover panel, so the outline stays whole while the details show. */
  .decided-checked::after,.decided-flagged::after{content:'';position:absolute;inset:0;z-index:3;border:2px solid var(--good);pointer-events:none}
  .decided-flagged::after{border-color:var(--wrong)}
  /* Clickable summary pill in .page-status that opens the collection progress dialog. */
  .page-status .meta-button{border:1px solid transparent;border-radius:999px;background:transparent;padding:4px 10px;margin:-4px 0 -4px auto;transition:background .15s,border-color .15s,color .15s}
  .page-status .meta-button:not(:disabled):hover{background:var(--surface);border-color:var(--line);color:var(--ink)}
  .collection-toolbar .filter-tabs{flex-wrap:wrap}
  .collection-toolbar .filter-tabs button{display:inline-flex;align-items:baseline;gap:6px}
  .collection-toolbar .filter-tabs button:not(:disabled):hover{color:var(--ink)}
  .filter-count{font-size:10px;line-height:1;color:var(--muted);font-variant-numeric:tabular-nums;font-weight:500}
  .filter-tabs button.active .filter-count{color:var(--ink);opacity:.72}
  .filter-strip{display:flex;flex-direction:column;align-items:flex-start;gap:8px;padding:12px 0 2px}
  .filter-strip-row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .flagged-filter{display:flex;align-items:center;gap:8px;border:1px solid var(--line);background:transparent;border-radius:8px;padding:7px 12px;font-size:12px;white-space:nowrap;flex-shrink:0}
  .flagged-filter small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .flagged-filter.active{border-color:var(--wrong);background:var(--wrong-light);color:var(--wrong)}
  .flagged-filter.active small{color:inherit;opacity:.85}
  @media(max-width:700px){
    .page-status .meta-button{padding:3px 8px;margin:-3px 0 -3px auto}
    .collection-toolbar .filter-tabs button{gap:4px;padding:6px 10px}
    .filter-count{font-size:9px}
  }
</style>
