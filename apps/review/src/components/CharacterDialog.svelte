<script>
  import ContributionTerms from './ContributionTerms.svelte'
  import ProductionBadge, { productionLabel } from './ProductionBadge.svelte'
  import { damageCause } from '../lib/sourceDamage.js'
  import SourceDamage from './SourceDamage.svelte'
  import SourceCredit from './SourceCredit.svelte'
  import CropChanges from './CropChanges.svelte'
  import { pageLink } from '../lib/licence.js'
  import StyleField from './StyleField.svelte'
  import { setStyle } from '../lib/cropStyle.js'
  import CropReading from './CropReading.svelte'
  import CropForm from './CropForm.svelte'
  import CropTitle from './CropTitle.svelte'
  import CropGrapheme from './CropGrapheme.svelte'
  import ReviewState from './ReviewState.svelte'
  import FieldLocks from './FieldLocks.svelte'
  import FieldProvenance from './FieldProvenance.svelte'
  import { formSaved, setForm } from '../lib/cropForms.js'
  import { characterNamed, namingReview } from '../lib/formChoice.js'
  import ScriptText from './ScriptText.svelte'
  import ZiLink from './ZiLink.svelte'
  import RareLink from './RareLink.svelte'
  import { isDescription } from '../lib/ids.js'
  import CopyId from './CopyId.svelte'
  import CopyValue from './CopyValue.svelte'
  import Cite from './Cite.svelte'
  import CitedCut from './CitedCut.svelte'
  import { cropEntry } from '$worker/citation.ts'
  import { labelParts } from '$worker/graphemeLabel.ts'
  import FavouriteButton from './FavouriteButton.svelte'
  import FeedbackButton from './FeedbackButton.svelte'
  import { onMount, untrack, tick } from 'svelte'
  import { outgrewCut, pendingCropWindow } from '../lib/cropPaint.js'
  import { cropPixels, mergeCrops, reopenCrop, request, suggestionsBoth, undoMerge } from '../lib/client.js'
  import { MERGE_MAX_CROPS, buildMergePayload, evaluateMergeSelection } from '../lib/cropMerge.js'
  import { forgetCrop, readCrop } from '../lib/cropCache.js'
  import { keepCurrentRecord } from '../lib/inspectQueue.js'
  import { decision, isSingle, offersSuggestions, flaggedChoices, flaggedIssues, flaggedText, greetSuggestions, toggleIssue } from '../lib/issues.js'
  import { t } from '../lib/i18n.svelte.js'
  import { cropAddress, useInspector } from '../lib/inspector.svelte.js'
  import CropContext from './CropContext.svelte'
  import CropNeighbors from './CropNeighbors.svelte'
  import { repairOf } from '../lib/cropDetails.js'
  import SimilarCrops from './SimilarCrops.svelte'
  import CropReview from './CropReview.svelte'
  import LineStrip from './LineStrip.svelte'
  import { fromEdit, redrawable, toSource as pageToSource } from '../lib/cropBox.js'
  import { graphemeOf, setGrapheme } from '../lib/cropGraphemes.js'
  import { arity } from '../lib/ids.js'
  import { claimedGrapheme, defaultFormForGraphemeClaim, graphemeChar, graphemeSuggestions, isGraphemeUnknown, isUnassigned, readAs } from '../lib/identity.js'
  import AdvanceSwitch from './AdvanceSwitch.svelte'
  import ShortcutsHelp from './ShortcutsHelp.svelte'
  import { signedInUser, useSession } from '../lib/session.svelte.js'
  import { isTopDialog, resolveInspectorKey, SAVE_KEY } from '../lib/keyboard.js'
  // `onskip` is supplied by the caller that owns the queue. The dialog never decides what "next"
  // means: it reports that the reader declined to judge this occurrence, and the caller advances,
  // closes, or does something else. Without the prop a skip goes where a save would: the next
  // occurrence when the reader goes through the list in a row and there is one, otherwise close.
  // `initial` is the record the server rendered the page with, so the first load needs no request.
  // `preview` is the list's own row for the crop, drawn while the record loads. `cited` is the cut the
  // page's address cites (`citedCut`), noted over the crop when it is not the one shown.
  // `opening` is a problem the crop was opened to fix, chosen once it has loaded.
  // `reviewed` hears of a crop a line correction decided, `skipped` of one the reader declined to judge,
  // `reopened` of a checked one that skip took back to unreviewed.
  let { id, close, saved, changed = null, reviewed = null, skipped = null, reopened = null, onskip = null, opening = null,
        previous = null, next = null, advanceNext = undefined, position = '', initial = null, preview = null, cited = null } = $props()
  const first = untrack(() => initial)
  const session = useSession(), inspector = useInspector()
  // Going on to the next crop disables the focused save button while it loads, which drops its focus;
  // once the crop is ready, focus returns to the button the reader was pressing. The save names the
  // crop it leaves, and the load of another crop arms the return.
  let saveButton = $state(null), refocus = $state(false), leaving = null
  let favouriteButton = $state(null), shortcutsHelp = $state(null)
  // The button is enabled on the render after the crop is ready, so focus waits for it.
  $effect(() => { if (refocus && loaded && fresh && !busy && saveButton) { refocus = false; tick().then(() => saveButton?.focus({ preventScroll: true })) } })
  // A crop opened on its own has nowhere to go on to.
  const targetNext = $derived(advanceNext === undefined ? next : advanceNext)
  const advancing = $derived(!onskip && session.state.advance && Boolean(targetNext))
  let dialog, data = $state(first), error = $state(''), busy = $state(false)
  // A crop flagged by a person opens with its problems chosen, from the server's render on.
  const held = untrack(() => flaggedChoices(first))
  let issues = $state(held?.issues ?? []), noneSelected = $state(false), correction = $state(held?.correction ?? null)
  // The main problem chosen; a bad crop can stand beside it.
  const issue = $derived(issues[0] ?? null)
  const badCrop = $derived(issues.includes('crop'))
  const charOf = r => r && !isUnassigned(r) ? (r.written_character ?? r.label ?? '') : ''
  const unassigned = $derived(isUnassigned(data))
  const unavailable = $derived(Boolean(data && (data.proxyable === false || !data.image)))
  const needsSplit = $derived(Boolean(data?.needs_segmentation))
  // A style given alone says nothing of the character: it is saved without a review.
  const styleAlone = $derived(style != null && form == null && !drafted && !box && (!issue || stands))
  const needsChoice = $derived(!drafted && !styleAlone && (((unassigned || needsSplit) && ((!issue && form == null) || (Boolean(box) && issue === 'crop')))
    || (unformed === true && !settled && form == null && (!issue || (Boolean(box) && issue === 'crop')))))
  const saveDisabled = $derived(busy || !data || !fresh || unavailable || !loaded || imageFailed || needsChoice || (unformed === null && !issue && !styleAlone))
  // The form the reviewer chose for the crop, held until the save; null keeps the one it has.
  let form = $state(null), base = $state(null)
  // A sequence edited in the form composer and not used yet, which the save takes as the crop's form.
  let formBarElement = $state(null), drafted = $state(null)
  // The style the reviewer chose, held until the save; 'unassessed' takes back the crop's own.
  let style = $state(null)
  // Whether the crop is read as a grapheme none of whose forms is its character, which then waits for one.
  let unformed = $state(false)
  // The character the form names, where it is another than the crop's: one review names it and claims the form.
  const named = $derived(characterNamed({ form, base, character: charOf(data), issue, unassigned, written }))
  // The character a reviewer chose for a wrong-character crop, and whether one was chosen: an
  // untouched crop writes no character.
  let written = $state(charOf(first)), writtenDirty = $state(false)
  // The character chosen in place of the crop's own, whose forms the bar then offers. `byForm` is one a form named.
  const naming = $derived(issue === 'character' && writtenDirty && written !== charOf(data) && isSingle(written) ? written : null)
  let byForm = false
  let editingBox = $state(false), box = $state(null)
  let merging = $state(false), mergeSelected = $state([]), mergeDialogOpen = $state(false), mergeError = $state(''), lastMerge = $state(null)
  const mergeSelectedIds = $derived(mergeSelected.map(entry => entry.id))
  const mergeUnits = $derived(data ? [data, ...mergeSelected] : [])
  const mergeCheck = $derived(evaluateMergeSelection(mergeUnits, { getBox: u => u?.box }))
  const mergeDisabledReason = $derived.by(() => {
    if (!merging || mergeSelected.length === 0 || mergeCheck.ok) return ''
    if (mergeCheck.reason === 'too_far') return t('pages.merge.tooFar')
    if (mergeCheck.reason === 'too_many') return t('pages.merge.tooMany', { max: MERGE_MAX_CROPS })
    return ''
  })
  const mergePage = $derived(data?.page_image && data?.page_box?.w > 0 && data?.page_box?.h > 0
    ? { image_url: data.page_image, width: data.page_box.w, height: data.page_box.h }
    : null)
  const mergeable = $derived(Boolean(data && fresh && !unavailable && redrawable(data) && (data.context_crops?.previous?.length || data.context_crops?.next?.length)))
  // The other crops of the run the reader is reading this one in, on the page.
  let runBoxes = $state.raw([])
  let suggestions = $state(null), suggesting = $state(false), loaded = $state(false), imageFailed = $state(false)
  // The decision the crop holds: this page's own, restored when the reader steps back to it, or the flag a
  // person left. While the choices on screen are still that decision, the save button shows it chosen and
  // only moves on.
  let kept = $state(held)
  const choicesNow = () => ({ issues, correction: issue ? correction : null, noneSelected, written: writtenDirty ? written : null })
  const stands = $derived(Boolean(kept) && JSON.stringify(choicesNow()) === JSON.stringify(kept))
  const settled = $derived(stands && box == null && form == null && !drafted && style == null)
  let contextSuggestions = $state(null), contextSuggesting = $state(false)
  let closed = false, generation = 0, submission = null, figure = $state(null), contextView = $state(null), suggestionsElement = $state(null)
  // The character and the strokes around it come from one source image at one revision, so the
  // outline is the crop's own rectangle as a fraction of the context rectangle, both reported by
  // the server from the bounds it cut. A client-side adjustment replaces the rectangle.
  // An edit is held in page pixels, because that is what the API stores and validates; the context
  // view measures source pixels, because that is what the crop was cut from. The two are the same
  // rectangle only when the cached image is the page's own size, so the scale converts between them.
  const toSource = b => pageToSource(data, b)
  // A box saved on the site waits for the next publication to cut it; until then it is drawn the same way.
  const drawn = $derived(box ?? (data?.box_pending ? data.box : null))
  const boxStyle = $derived(data?.context_box ? (() => {
    const c = data.context_box, b = drawn ? toSource(drawn) : data.crop_box
    if (!b) return ''
    return `left:${100 * (b.x - c.x) / c.w}%;top:${100 * (b.y - c.y) / c.h}%;width:${100 * b.w / c.w}%;height:${100 * b.h / c.h}%`
  })() : '')
  // NDL reads lines, so a confident reading longer than one character hints at a merged crop.
  // Results stored before votes were recorded carry NDL's reading only among the candidates.
  // What the readers made of the crop. They read the published image, so a box drawn well away from it
  // since, saved or not, leaves only what is known without the pixels.
  const outgrown = $derived(Boolean(data) && outgrewCut(data, box))
  const cropReadings = $derived(outgrown ? (suggestions ? { ...suggestions, candidates: [], votes: [] } : null)
    : suggestions?.candidates?.length || suggestions?.votes?.length ? suggestions : data?.suggestions?.length ? { candidates: data.suggestions } : suggestions)
  const lineReading = $derived(outgrown ? null : [...(suggestions?.votes || []), ...(suggestions?.candidates || [])].find(vote => vote.engine === 'NDLkotenOCR'))
  // A flag a publication set is a proposal until a person presses its card.
  const proposed = $derived(data?.flag?.proposed ? flaggedIssues(data) : [])
  const suggestedIssue = $derived(lineReading && lineReading.score >= .65 && !isSingle(lineReading.text) ? 'merged' : null)
  let replaced = $state(false), swapped = false
  async function load(target, preloaded = null) {
    const current = ++generation
    replaced = false; swapped = false
    dialog?.scrollTo({ top: 0 })
    // The list's row stands in until the record arrives; nothing can be saved from it.
    const samePreloaded = Boolean(preloaded && data === preloaded)
    data = preloaded ?? (preview?.id === target ? preview : null); fresh = Boolean(preloaded)
    if (!samePreloaded) { asked = false; suggestionsAsked = false }
    error = ''; form = null; base = null; style = null; issues = []; correction = null; noneSelected = false; box = null; editingBox = false
    merging = false; mergeSelected = []; mergeDialogOpen = false; mergeError = ''; lastMerge = null
    written = ''; writtenDirty = false; kept = null
    if (!samePreloaded) { contextSuggestions = null; contextSuggesting = false }
    // The server-rendered record's image is already mounted; its load may have come before this effect,
    // so keep what it reported. A record fetched now starts over.
    if (!preloaded) { loaded = false; imageFailed = false }
    if (!samePreloaded) { suggestions = null; suggesting = false }
    submission = null
    if (leaving && target !== leaving) { refocus = true; leaving = null }
    try {
      const result = preloaded ?? await readCrop(target)
      if (closed || current !== generation) return
      // A link by an old id, or to a retired crop, opens the crop it names now, and the address follows; a
      // retired crop's link says it was replaced.
      if (result.id !== target) {
        if (location.pathname === cropAddress(target)) inspector.replaced(result.id, result.source_id)
        swapped = true
        replaced = result.source_id !== target && result.id !== target.toLowerCase()
      }
      // A full record the dialog already moved past (a field saved meanwhile) is not put back;
      // a gallery preview is always replaced, even when its raw revision exceeds the settled one.
      if (keepCurrentRecord(data, result, fresh)) return
      if (result.image !== data?.image) loaded = false
      data = result; fresh = true
      const own = standing(result)
      kept = own ?? flaggedChoices(result)
      if (kept) { issues = kept.issues; correction = kept.correction; noneSelected = kept.noneSelected }
      written = kept?.written ?? charOf(result); writtenDirty = kept?.written != null
      // A round's own choices take the place of the crop's flag.
      if (opening && !own) { issues = []; correction = null; reopen(opening) }
    } catch (e) {
      if (closed || current !== generation) return
      replaced = false
      error = e.message
    }
  }
  // The suggestions are asked for once the crop is on screen and can be judged, so they never hold up
  // the crop's own images.
  // Until the reads start, `suggestionsAsked` keeps the list saying the suggestions are on their way.
  let fresh = $state(Boolean(first)), asked = false, suggestionsAsked = $state(false)
  $effect(() => {
    if (!loaded || !fresh || !data || asked) return
    asked = true; suggestionsAsked = true
    const result = data, current = generation
    contextSuggesting = true
    suggesting = true
    const both = suggestionsBoth(result)
    both.context.then(value => { if (!closed && current === generation) { contextSuggestions = value; contextSuggesting = false } })
    both.visual.then(value => { if (!closed && current === generation) { suggestions = value; suggesting = false } })
  })
  // Only the first load, of the crop the page was rendered for, starts from `initial`.
  let preloaded = first
  // An entry rewritten to the crop on screen (`swapped`) needs no second read.
  $effect(() => { const target = id; untrack(() => { if (swapped && target === data?.id) return; load(target, preloaded); preloaded = null }) })
  // The server renders the dialog open, so the page reads whole before any script runs; once it does,
  // the dialog is reopened as a modal.
  onMount(() => { if (dialog.open) dialog.close(); dialog.showModal(); return () => { closed = true; generation++ } })
  // Full keyboard control inside the inspector: V / Ctrl+Enter / Cmd+Enter (and bare Enter off other
  // controls) save, ←/→ step through the list, F stars, A toggles advance, and ? opens the key reference.
  function inspectorKey(event) {
    if (mergeDialogOpen) return
    if (!isTopDialog(dialog)) return
    const action = resolveInspectorKey(event, {
      busy,
      canSave: !saveDisabled,
      hasPrevious: Boolean(previous),
      hasNext: Boolean(next),
      hasFavourite: Boolean(data?.id),
    })
    if (!action) return
    event.preventDefault()
    if (action === 'save') save()
    else if (action === 'previous') previous?.()
    else if (action === 'next') next?.()
    else if (action === 'favourite') favouriteButton?.toggle()
    else if (action === 'advance') session.setAdvance(!session.state.advance)
    else if (action === 'help') shortcutsHelp?.toggle()
  }
  function chooseIssue(value) {
    const next = toggleIssue(issues, value), main = next[0] ?? null
    submission = null
    // What was chosen for the main problem goes with it; a bad crop beside it changes neither.
    if (main !== issue) {
      // A form chosen of another character, or as one, gives way to what is chosen now.
      if ((issue === 'character' || main === 'character')) { form = null; base = null }
      if (issue === 'character') { written = charOf(data); writtenDirty = false }
      correction = null; noneSelected = false
    }
    issues = next
    // A crop is redrawn only for a bad crop; taking that back drops the new box.
    if (!next.includes('crop')) { box = null; editingBox = false }
    // A bad crop is redrawn there and then, where the crop can be adjusted.
    else if (value === 'crop' && redrawable(data)) beginCrop()
    // The suggestion area appears with this choice, so the next action is the one focused. An issue
    // with no suggestions moves nothing, and no later arrival takes the focus back.
    if (!offersSuggestions(value) || !next.includes(value)) return
    queueMicrotask(() => greetSuggestions(suggestionsElement, { focus: true }))
  }
  /** A form chosen on the bar, and the character it names (`of`). A crop with no character, one read as another
   *  grapheme and one with the wrong character are given that character, as a correction the reader sees chosen; a form
   *  that names none is claimed alone, or as the form of the character already chosen. */
  function chooseForm(value, of = null) {
    if (!unassigned && issue !== 'character' && !readAs(data)) { form = value; base = of; return }
    const other = of != null && of !== charOf(data) ? of : null, apart = form != null && (!byForm || typeof form === 'object')
    submission = null; form = null; base = null
    // A form dropped leaves the character it was chosen for.
    if (naming && (value == null ? apart : of == null && !(unassigned && byForm))) {
      if (value != null) { form = value; base = typeof value === 'string' && arity([...value][0]) ? naming : null }
      return
    }
    if (other == null ? issue === 'character' : issue !== 'character') {
      issues = toggleIssue(issues, 'character')
      written = charOf(data); writtenDirty = false; correction = null; noneSelected = false
    }
    if (other != null && other !== naming) { chooseSuggestion(other); byForm = true }
    if (value !== of || other == null) { form = value; base = of }
  }
  /** Take up what a round chose for this crop when it sent the reader here to redraw it. */
  function reopen({ issues: chosen, character = null, correction: typed = null }) {
    for (const each of chosen) chooseIssue(each)
    if (character || typed) chooseSuggestion(character ?? typed)
  }
  /** A suggestion that is one character names the character, so it corrects the written identity. */
  function chooseSuggestion(value, none = false) {
    noneSelected = none
    submission = null; byForm = false
    if ((unassigned || issue === 'character') && issue !== 'merged' && (value == null || value !== base)) { form = null; base = null }
    if (!value && issue === 'character') {
      written = charOf(data); writtenDirty = false
    }
    if (value && isSingle(value) && issue !== 'merged') {
      // One character names the character: the chosen value is carried as the written identity, and
      // the suggestion list highlights it from `written` rather than from `correction`. A round
      // takes typed characters only for a joined crop, so nothing goes into `correction`.
      written = value; writtenDirty = true; correction = null; noneSelected = false
      if (issue !== 'character') issues = toggleIssue(issues, 'character')
      return
    }
    // Typed characters belong to a joined crop; on any other issue they name nothing, and a character
    // half-typed before them is not kept either.
    if (value && issue !== 'merged') { written = charOf(data); writtenDirty = false; correction = null; return }
    correction = value
  }

  /**
   * The decision this page saved for a crop, while the crop still holds it. The first read after the save
   * pins the revision it shows, and any later write (a round, a bulk correction, an undo) moves the crop
   * past it. A write between the save and that read is caught by the crop's state.
   */
  function standing(record) {
    const decided = inspector.decided(record.id)
    if (!decided) return null
    const { choices } = decided
    if (decided.revision == null) {
      // A character written into the crop shows as its label; any other decision as its state.
      const holds = choices.written != null ? choices.written === charOf(record) : record.state === (choices.issues.length ? 'flagged' : 'checked')
      if (!holds) return null
      inspector.remember(record.id, { choices, revision: record.revision })
      return choices
    }
    return decided.revision === record.revision ? choices : null
  }

  /** Drop every pending proposal: "It looks right" writes a review, not the corrections on screen. */
  function discardProposals() {
    issues = []; correction = null; noneSelected = false
    written = charOf(data); writtenDirty = false
    box = null; editingBox = false; form = null
  }

  /**
   * Leave this occurrence without judging it. One nobody has checked is left with nothing written; a
   * checked one goes back to unreviewed with its data kept, and the page says so.
   *
   * The proposals on screen are dropped rather than kept, because a queued write is still a write.
   * A reader who wants the change kept saves it; Skip is the way to say "not this one" and move on.
   */
  async function skip() {
    if (busy) return
    discardProposals()
    style = null
    if (onskip) { onskip(); return }
    const target = data?.id ?? id, current = generation
    if (reopens) {
      const was = data
      busy = true; error = ''
      try {
        const record = await reopenCrop(was)
        reopened?.(target, record, was)
      } catch (e) { if (!closed && current === generation) error = e.message; return }
      finally { busy = false }
      if (closed || current !== generation) return
    }
    skipped?.(target)
    if (advancing) { leaving = target; targetNext() } else close()
  }

  // Skip takes a checked crop back to unreviewed; a flagged one stays queued for its repair.
  const reopens = $derived(Boolean(!onskip && data && fresh && data.state === 'checked'))
  const insect = $derived(data && damageCause(data) === 'insect')
  async function toggleDamage() {
    if (busy || !fresh || unavailable || data?.damage_revision == null) return
    const current = generation, was = data
    busy = true
    error = ''
    try {
      const saved = await request(`/atlas/characters/${encodeURIComponent(was.id)}/insect-damage`, {
        id: crypto.randomUUID(), damage_revision: was.damage_revision, marked: !insect,
      })
      fieldSaved(saved, was)
    } catch (e) {
      if (!closed && current === generation) error = e.message
    } finally { busy = false }
  }

  async function save(matches = false) {
    if (busy || !data || !fresh || unavailable || !loaded || imageFailed || (!matches && needsChoice)) return
    // A replaced crop is saved as the crop on screen, not the retired one the link named.
    const target = data.id ?? id, current = generation
    if (drafted && !matches) {
      // One left unfinished stays on screen, with what it lacks.
      if (!drafted.ids) { error = drafted.problem; return }
      busy = true; error = ''
      try { await formBarElement?.useDraft() } finally { busy = false }
      if (closed || current !== generation) return
    }
    if (matches) { if (unassigned || unformed !== false) return; discardProposals() }
    // The decision already saved is not sent again.
    if (settled) { if (advancing) { leaving = target; targetNext() } else close(); return }
    // A bad crop redrawn here is fixed by the save: alone, the crop is reviewed with its new box, and
    // beside another problem the box is saved with that problem.
    const fixed = badCrop && box
    const value = matches || !issue || (fixed && issue === 'crop') ? { verdict: 'match' } : { ...decision(issue), correction }
    const decided = value.verdict === 'match' ? { issues: [], correction: null, noneSelected: false, written: null }
      : { ...choicesNow(), issues: fixed ? issues.filter(each => each !== 'crop') : issues }
    const beside = fixed ? { box } : value.verdict === 'wrong' && issues.length > 1 ? { bad_crop: true } : {}
    busy = true; error = ''
    const was = data, claimed = named == null ? null : form, apart = unformed === true, wanted = style
    if (styleAlone && !matches) {
      try { fieldSaved(await setStyle(data, style)) }
      catch (e) { if (!closed && current === generation) error = e.message; busy = false; return }
      if (!closed && current === generation) { style = null; if (advancing) { leaving = target; targetNext() } else close() }
      busy = false
      return
    }
    // A form that names no other character is claimed alone, then the crop is reviewed. A claim holds on the
    // box it was made on, so a crop redrawn here is reviewed with its new box first and takes the form after.
    const after = fixed && named == null ? form : null
    const decisionStands = stands
    if (form != null && named == null && after == null) {
      try {
        const formed = await setForm(data, form)
        changed?.(target, formed.crop, data)
        if (closed || current !== generation) {
          if (wanted != null) fieldSaved(await setStyle(formed.crop, wanted), was)
          busy = false
          return
        }
        data = { ...data, ...formed.crop }; form = null
        // A crop with no character, or read as a grapheme that has none of its own, has none to confirm.
        // Nor is a decision already saved sent again: the form was chosen after it, or could not be saved with it.
        if ((unassigned || apart) && !issue || decisionStands && !box) { await finish(target, formed.crop, was, { decided, wanted, current }); busy = false; return }
      } catch (e) { if (!closed && current === generation) error = e.message; busy = false; return }
    }
    const correctingCharacter = writtenDirty && Boolean(written) && (unassigned || written !== (data.written_character ?? data.label))
    // A match, and a crop fixed by its redrawn box, carry no issue.
    const resolvedIssue = value.verdict === 'match' ? null : issue
    const pixels = cropPixels(data)
    // Naming another character uses `/layers/units/:id`, which rejects extra fields; all other saves use `/atlas/characters/:id`.
    const route = claimed != null || correctingCharacter
      ? '/layers/units/' + encodeURIComponent(target)
      : '/atlas/characters/' + encodeURIComponent(target)
    const payload = claimed != null ? { ...namingReview(data, { character: named, form: claimed, issues, correction, box: fixed ? box : null }), ...pixels }
      : correctingCharacter
      ? { revision: data.revision, ...pixels,
          verdict: matches ? 'match' : decision(issue || 'character').verdict,
          issue: ['character', 'crop', 'merged', 'blank', 'other'].includes(issue)
            ? issue : 'character',
          character: written, ...beside }
      : { revision: data.revision, ...pixels,
          ...value, issue: resolvedIssue, ...beside,
          // A corpus glyph's match names the character shown, which the review keeps.
          ...(value.verdict === 'match' && data.origin === 'corpus' && data.written_character ? { shown: data.written_character } : {}) }
    const signature = JSON.stringify(payload)
    if (!submission || submission.signature !== signature) submission = { signature, id: crypto.randomUUID() }
    try {
      leaving = advancing ? target : null
      const { id } = submission
      await unread(data, named ?? naming, current)
      const result = await request(route, { id, ...payload })
      if (claimed != null) formSaved(was, claimed)
      await finish(target, result, was, { decided, wanted, formed: after, current })
    } catch (e) { if (!closed && current === generation) error = e.message }
    finally { busy = false }
  }
  /**
   * What a save that decided the crop leaves: the decision is kept, the form (`formed`) and the style chosen
   * beside it are given to the crop as the decision left it, and the dialog moves on. One that could not be
   * saved keeps the dialog on the crop, where it still stands chosen.
   */
  async function finish(target, result, was, { decided, wanted, formed = null, current }) {
    inspector.remember(target, { choices: decided })
    // A save that lands after the dialog closed or moved on still decided its crop.
    const here = () => !closed && current === generation
    let styled = null, claimed = null
    if (wanted != null || formed != null) {
      forgetCrop(target)
      try {
        let record = await readCrop(target)
        if (formed != null) {
          claimed = (await setForm(record, formed)).crop
          record = { ...record, ...claimed }
          changed?.(target, claimed, was)
        }
        if (wanted != null) styled = await setStyle(record, wanted)
      } catch (e) {
        reviewed?.(target, result, was)
        if (!here()) return
        error = e.message
        const record = await readCrop(target).catch(() => null)
        if (here() && record) {
          data = record; box = null; if (claimed || formed == null) form = null; kept = standing(record) ?? flaggedChoices(record)
          issues = decided.issues; correction = decided.correction; noneSelected = decided.noneSelected
          written = decided.written ?? charOf(record); writtenDirty = decided.written != null
        }
        return
      }
    }
    if (here()) { leaving = advancing ? target : null; saved(target, result, was) }
    else reviewed?.(target, result, was)
    if (styled) { if (here()) style = null; fieldSaved(styled, was) }
  }
  /** The reader's own grapheme for `crop` goes with the character a review names, when it is of another. */
  async function unread(crop, character, current) {
    const me = signedInUser()?.id, own = me && character ? crop.grapheme_claim?.values.find(value => value.by?.includes(me)) : null
    if (!own) return
    if (own.char) {
      const [named, read] = await Promise.all([graphemeOf({ char: character }), graphemeOf({ char: own.char })])
      if (named.code_point === read.code_point) return
    }
    const saved = await setGrapheme(crop, null, crop.own_grapheme)
    changed?.(crop.id, saved, crop)
    if (!closed && current === generation) data = saved
  }
  // A field saved for one crop may come back after the dialog has moved to another; the crop is
  // marked as changed either way, and the record on screen is replaced only when it is that crop.
  function fieldSaved(result, was = result.id === data?.id ? data : null, chosenChar = null) {
    changed?.(result.id, result, was)
    // Style, reading and grapheme claims leave the decision as it was.
    const decided = inspector.decided(result.id)
    if (decided?.revision != null && decided.revision === data?.revision && result.id === data.id) inspector.remember(result.id, { ...decided, revision: result.revision })
    if (closed || result.id !== data?.id) return
    // A form chosen among those of the grapheme the crop was read as goes with it; when a new
    // grapheme is claimed, preselect the character the reviewer picked (or fall back to the grapheme head).
    const graphemeChanged = claimedGrapheme(result) !== claimedGrapheme(data) || isGraphemeUnknown(result) !== isGraphemeUnknown(data)
    if (graphemeChanged) { form = null; base = null }
    data = result; fresh = true
    if (graphemeChanged || (chosenChar && readAs(result))) {
      const fallback = defaultFormForGraphemeClaim(chosenChar, readAs(result), charOf(result))
      if (fallback) chooseForm(fallback, fallback)
    }
  }
  const titleSuggestions = $derived(graphemeSuggestions({
    result: cropReadings,
    contextResult: contextSuggestions,
    label: data?.written_character ?? data?.label ?? '',
    script: data?.script && data.script !== 'unknown' ? data.script : (data?.category ?? ''),
  }))
  /** Drop any read-ahead copy and fetch the crop again. */
  function reload() {
    forgetCrop(id)
    if (data?.id && data.id !== id) forgetCrop(data.id)
    load(id)
  }
  /** A line correction decided the crops it wrote: the lists behind the dialog hear of each from its answer, and this crop is read again. */
  async function relined(result) {
    const target = data.id
    for (const entry of result.results) reviewed?.(entry.target_id, entry)
    const record = await readCrop(target)
    if (closed || data?.id !== target) return
    // A problem the line left open stands chosen again.
    data = record; kept = flaggedChoices(record); issues = kept?.issues ?? []; correction = kept?.correction ?? null
    noneSelected = false; form = null; submission = null
    written = charOf(record); writtenDirty = false
  }
  /** Leave the editing, keeping the box, with the focus on what follows it. */
  async function endCrop() {
    editingBox = false
    await tick()
    ;(dialog?.querySelector('.crop-change button') ?? saveButton)?.focus({ preventScroll: true })
  }
  // A bad crop is redrawn in the page view as it stands: nothing reframes or moves, and the view takes
  // the keyboard so the arrows adjust the box at once.
  async function beginCrop() {
    editingBox = true
    await tick()
    figure?.querySelector('.crop-viewport')?.focus({ preventScroll: true })
    figure?.scrollIntoView({ block: 'nearest', behavior: 'instant' })
  }
  /** A box the page view drew, in its source pixels. */
  function edited(source, mode = 'resize') {
    if (!editingBox || busy) return
    box = fromEdit(data, source, mode)
  }
  function toggleMerge() {
    if (busy || !data) return
    if (merging) { cancelMerge(); return }
    merging = true
    mergeSelected = []
    mergeDialogOpen = false
    mergeError = ''
    lastMerge = null
  }
  function cancelMerge() {
    merging = false
    mergeSelected = []
    mergeDialogOpen = false
    mergeError = ''
    box = null
    editingBox = false
    tick().then(() => contextView?.reset())
  }
  async function toggleMergeEntry(entry) {
    if (busy || !data || !entry?.id) return
    const exists = mergeSelected.some(item => item.id === entry.id)
    const nextSelected = exists ? mergeSelected.filter(item => item.id !== entry.id) : [...mergeSelected, entry]
    if (!exists) {
      const check = evaluateMergeSelection([data, ...nextSelected], { getBox: u => u?.box })
      if (!check.ok) return
    }
    mergeSelected = nextSelected
    if (!mergeSelected.length) {
      box = null
      editingBox = false
      tick().then(() => contextView?.reset())
      return
    }
    const check = evaluateMergeSelection([data, ...mergeSelected], { getBox: u => u?.box })
    if (check.ok && check.union) {
      box = check.union
      if (!editingBox) await beginCrop()
    }
  }
  function openMergePreview() {
    if (busy || !data || !mergeCheck.ok) return
    mergeError = ''
    mergeDialogOpen = true
  }
  async function confirmMerge({ character } = {}) {
    if (busy || !data || !mergeSelected.length || !mergeCheck.ok) return
    busy = true
    mergeError = ''
    error = ''
    const mergeId = crypto.randomUUID()
    const payload = buildMergePayload({
      id: mergeId,
      target: data,
      sources: mergeSelected,
      box: drawn ?? mergeCheck.union,
      character: character ?? '',
    })
    try {
      const result = await mergeCrops(payload)
      for (const absorbedId of result.merged ?? []) forgetCrop(absorbedId)
      forgetCrop(data.id)
      merging = false
      mergeSelected = []
      mergeDialogOpen = false
      mergeError = ''
      box = null
      editingBox = false
      if (result.crop) {
        data = result.crop
        fresh = true
      }
      lastMerge = { id: result.id ?? mergeId, merged: result.merged ?? payload.sources }
      changed?.(data.id, data)
      reviewed?.(data.id, data)
      tick().then(() => contextView?.reset())
    } catch (e) {
      mergeError = e.message
    } finally {
      busy = false
    }
  }
  async function undoLastMerge() {
    if (busy || !lastMerge?.id || !data) return
    busy = true
    error = ''
    const targetMerge = lastMerge
    try {
      const res = await undoMerge(targetMerge.id)
      const refused = res?.results?.find(item => item?.refused)
      if (refused) {
        error = refused.refused
        return
      }
      for (const restoredId of targetMerge.merged ?? []) forgetCrop(restoredId)
      forgetCrop(data.id)
      lastMerge = null
      await load(data.id)
      changed?.(data.id, data)
    } catch (e) {
      error = e.message
    } finally {
      busy = false
    }
  }
</script>

<svelte:window onkeydown={inspectorKey} />
<dialog class="character-dialog" bind:this={dialog} open oncancel={close} onclick={e => { if (e.target === dialog) close() }} aria-label={t('character.dialog.label')}>
  <div class="inspector">
    <header class="inspector-header">{#if data}<CopyId id={data.id}>{#if fresh}<Cite entry={cropEntry(data)} />{/if}</CopyId>{/if}<div class="inspector-navigation"><ShortcutsHelp bind:this={shortcutsHelp} />{#if data}<FeedbackButton subject={`Crop ${data.id}${data.char ? ` (${data.char})` : ''}`} kind="data" compact /><FavouriteButton bind:this={favouriteButton} id={data.id} shortcut />{/if}<span>{position}</span><button type="button" class="icon-button previous-character" aria-label={t('common.previousCharacter')} aria-keyshortcuts="ArrowLeft" title={`${t('common.previousCharacter')} (←)`} disabled={busy || !previous} onclick={() => previous?.()}>←</button><button type="button" class="icon-button next-character" aria-label={t('common.nextCharacter')} aria-keyshortcuts="ArrowRight" title={`${t('common.nextCharacter')} (→)`} disabled={busy || !next} onclick={() => next?.()}>→</button><button type="button" class="icon-button close-inspector" aria-label={t('common.closeReviewer')} aria-keyshortcuts="Escape" title={`${t('common.closeReviewer')} (Esc)`} onclick={close}>×</button></div></header>
    <!-- What the page has to say before the crop: a replacement, a cited earlier cut, a failed load. -->
    <div class="inspector-notices">{#if replaced}<p class="replaced-note" role="status">{t('character.replaced')}</p>{/if}
      {#if lastMerge}<p class="merge-notice" role="status" aria-live="polite"><span>{t('character.merge.done', { count: lastMerge.merged.length + 1 })}</span><button type="button" class="merge-undo" disabled={busy} onclick={undoLastMerge}>{t('bulk.undo')}</button></p>{/if}
      {#if cited && !cited.current && cited.id === data?.id}<CitedCut {cited} />{/if}
      {#if error}<div class="error-message" role="alert">{error}<button disabled={busy} onclick={reload}>{t('character.reload')}</button></div>{/if}</div>
    {#if data}
      <!-- The crop alone, in a box of one size for every crop, then the page around it further down. -->
      <div class="inspector-page">
        <div class="inspector-figure" bind:this={figure}>
          {#if !unavailable}
            {#key data.id + ':' + data.revision}<CropContext bind:this={contextView} item={data} detail={data} page={pageLink(data)} run={runBoxes} cropBox={drawn ? toSource(drawn) : null} disabled={busy} editing={editingBox} onedit={edited} onexit={endCrop} describedby="crop-keys"
              onload={() => { loaded = true; imageFailed = false }} onerror={() => imageFailed = true} />{/key}
            {#if editingBox}<p class="crop-keys" id="crop-keys">{t('character.crop.keys')}<button type="button" disabled={busy} onclick={endCrop}>{t('character.crop.doneAdjusting')}</button></p>{/if}
          {:else}<div class="figure-note">{t('character.image.unavailable')}</div>{/if}
        </div>
        <CropNeighbors item={data} cropBox={drawn} disabled={busy} {mergeable} {merging}
          selectedIds={mergeSelectedIds}
          {mergeDisabledReason}
          canPreviewMerge={mergeCheck.ok}
          onvisit={targetId => inspector.visit(targetId)}
          ontogglemerge={toggleMerge} ontoggleselect={toggleMergeEntry}
          onpreviewmerge={openMergePreview} oncancelmerge={cancelMerge} />
        <div class="credit-beside"><SourceCredit item={data} /><FieldProvenance provenance={data?.field_provenance} status={data?.field_status} /><CropChanges changes={data?.changes} /></div>
      </div>
      <div class="inspector-right">
        <div class="inspector-production">{#if productionLabel(data)}<ProductionBadge item={data} />{/if}</div>
        <div class="inspector-title">{#if naming || !isUnassigned(data)}<CropTitle char={naming ?? data.written_character ?? data.label} script={data.script} />{#if !isGraphemeUnknown(data) || naming}<ZiLink character={naming ?? readAs(data)?.char ?? data.written_character ?? data.label} /><RareLink character={typeof form === 'string' && isDescription(form) ? form : (naming ?? data.written_character ?? data.label)} cropId={data.id} grapheme={readAs(data)?.char ?? ''} />{/if}{:else}<h2 class="unassigned-title copyable">{t('corpus.unassigned')}{#if graphemeChar(data) && !isGraphemeUnknown(data)}<span class="title-grapheme" title={t('chips.grapheme')}><ScriptText {...labelParts(graphemeChar(data))} titled={false} /></span><CopyValue value={graphemeChar(data)} /><ZiLink character={graphemeChar(data)} />{/if}</h2>{/if}{#if data.repair?.reason}<span class="repair-note" title={data.repair.reason}>{data.repair.withheld ? t('repair.withheld') : data.repair.verified ? t('repair.checked') : t('repair.machine')}</span>{:else if repairOf(data)?.label === 'no-class'}<span class="repair-note" title={t('repair.reason.noClass')}>{t('repair.noClass')}</span>{/if}{#if data.box_pending}<ReviewState tone="waiting" text={t('character.crop.pending')} />{/if}{#if naming}{:else if data.needs_segmentation}<ReviewState tone="waiting" text={t('corpus.state.needsSplitting')} />{:else if data.state === 'checked' || repairOf(data)?.kind === 'verified'}<ReviewState tone="checked" text={t('state.checked')} />{:else if data.state === 'flagged'}<ReviewState tone="flagged" text={flaggedText(data)} title={data.flag?.note ?? null} />{:else if data.state === 'hard'}<ReviewState tone="waiting" text={t('state.hard')} />{:else if data.state === 'stale'}<ReviewState tone="waiting" text={t('corpus.state.sourceChanged')} />{:else}<ReviewState text={t('state.unchecked')} />{/if}
          {#if data.damage_revision != null}
            <button type="button" class="damage-toggle" role="switch" aria-checked={insect}
              disabled={busy || !fresh || unavailable} onclick={toggleDamage}>
              {t('damage.insect')}<span aria-hidden="true"></span>
            </button>
          {/if}
        </div>
        <FieldLocks item={data} disabled={busy || !fresh || unavailable} working={value => busy = value} saved={fieldSaved} />
        {#if data.source_damage}<SourceDamage damage={data.source_damage} cause={damageCause(data)} />{/if}
        {#if !data.needs_segmentation}<CropGrapheme item={data} {naming} disabled={busy || !fresh || !Object.hasOwn(data, 'grapheme_claim')} working={value => busy = value} saved={fieldSaved} suggestions={titleSuggestions} />{/if}
        {#if data.source_label != null && (data.needs_segmentation || isUnassigned(data) || (data.written_character ?? data.label) !== data.source_label)}<p class="corpus-source-label">{#if data.needs_segmentation}<span>{t('corpus.characterCount', { count: data.character_count })} · </span>{/if}{t('corpus.sourceLabel', { source: data.source?.corpus === 'codh-full' ? 'CODH' : (data.source?.corpus || t('corpus.genericName')) })} <b lang="ja">{data.source_label}</b> <ZiLink character={data.source_label} compact />{#if !isUnassigned(data) && (data.written_character ?? data.label) !== data.source_label}<span> → <b lang="ja">{data.written_character ?? data.label}</b> · {t('corpus.atlasCorrection')}</span>{/if}</p>{/if}
        {#if !unassigned}<div class="inspector-words">
          {#key data.id + ':' + data.crop_version}<CropReading item={data} outlined={boxes => runBoxes = boxes} disabled={busy || !fresh || unavailable} working={value => busy = value} saved={fieldSaved} />{/key}
        </div>{/if}
        {#if data.origin !== 'corpus' && (issue === 'character' || badCrop)}<LineStrip id={data.id} ready={fresh && loaded} disabled={busy || !fresh} working={value => busy = value} saved={relined} />{/if}
        {#snippet formBar()}{#if !needsSplit && (!unassigned || graphemeChar(data) || naming) && (!isGraphemeUnknown(data) || naming)}<CropForm bind:this={formBarElement} bind:drafted crop={data} {outgrown} {naming} bind:unformed chosen={form ?? naming} onchoose={chooseForm} disabled={busy || !fresh || unavailable} />{/if}<StyleField item={data} chosen={style} onchoose={value => style = value} disabled={busy || !fresh || unavailable} />{/snippet}
        <CropReview forms={formBar} {issues} {proposed} onissue={chooseIssue} suggested={suggestedIssue} disabled={busy || !fresh} issuesDisabled={unavailable} onskip={skip}
          skipNote={reopens ? t('character.skip.reopens') : null} targetId={data.id} imageUrl={unavailable ? '' : data.image} cropWindow={pendingCropWindow(data, box)} {outgrown} bind:element={suggestionsElement} {noneSelected} result={cropReadings} loading={suggesting || !suggestionsAsked && !unavailable && !imageFailed && !error} contextResult={contextSuggestions} contextLoading={contextSuggesting} label={data.written_character ?? data.label} value={issue === 'character' ? (writtenDirty ? written : null) : correction} onchoose={chooseSuggestion} />
        {#if badCrop && redrawable(data) && (box || !editingBox)}<div class="crop-change">{#if box}{t('character.crop.adjusted')}<button type="button" disabled={busy} onclick={() => { box = null; tick().then(() => contextView?.reset()) }}>{t('common.reset')}</button>{:else}<button type="button" class="quiet-link adjust-crop" disabled={busy || editingBox} onclick={beginCrop}>{t('character.crop.adjust')}</button>{/if}</div>{/if}
        {#if !outgrown}<SimilarCrops id={data.id} label={data.written_character ?? data.label} ready={fresh && (loaded || unavailable)} />{/if}
      </div>
      <div class="credit-after"><SourceCredit item={data} /><FieldProvenance provenance={data?.field_provenance} status={data?.field_status} /><CropChanges changes={data?.changes} /></div>
    {:else if !error}<div class="inspector-page"><div class="inspector-figure shimmer"></div></div><div class="inspector-right"><div class="inspector-skeleton"></div></div>{/if}
  </div>
  <footer class="inspector-savebar">
    <!-- Always there, so the choice is visible before a list is opened. -->
    <AdvanceSwitch disabled={busy} shortcut />
    {#if imageFailed}<span role="alert">{t('character.image.unavailable')}</span>{/if}
    <button type="button" class="primary save-character" class:chosen={settled} bind:this={saveButton} disabled={saveDisabled} aria-keyshortcuts={`${SAVE_KEY} Control+Enter Meta+Enter Shift+Enter`} onclick={() => save()}>{busy ? t('common.saving') : needsSplit && !issue ? t('corpus.save.awaitingSegmentation') : needsChoice ? t('corpus.save.chooseCharacterOrIssue') : (issue === 'crop' && box) || (!issue && (form != null || drafted)) || styleAlone ? t(advancing ? 'character.save.changes.next' : 'character.save.changes.close') : issue ? t(advancing ? 'character.save.issue.next' : 'character.save.issue.close') : t(advancing ? 'character.save.looksRight.next' : 'character.save.looksRight.close')} <span class="save-tail">{#if !busy && !unavailable && !needsChoice}<kbd class="save-key" aria-hidden="true">{SAVE_KEY.toUpperCase()}</kbd>{/if}{#if advancing}<span aria-hidden="true">{settled ? '✓ →' : '→'}</span>{:else if !unavailable && !needsChoice && (!issue || settled)}<span aria-hidden="true">✓</span>{/if}</span></button>
    {#if issue && !unassigned && unformed === false && !needsSplit && !unavailable}<button type="button" class="quiet-link looks-right" disabled={busy || !loaded || imageFailed} onclick={() => { discardProposals(); save(true) }}>{t('character.save.itLooksRight')}</button>{/if}
    <ContributionTerms />
  </footer>
</dialog>
{#if mergeDialogOpen && mergeCheck.ok && data}
  {#await import('./PageMergeDialog.svelte') then { default: PageMergeDialog }}
    <PageMergeDialog
      units={mergeUnits}
      page={mergePage}
      unionBox={drawn ?? mergeCheck.union}
      getBox={u => u?.box}
      getChar={u => u?.written_character ?? u?.label ?? ''}
      lockTarget={true}
      {busy}
      error={mergeError}
      onconfirm={confirmMerge}
      onclose={() => { mergeDialogOpen = false; mergeError = '' }}
    />
  {/await}
{/if}

<style>
  .damage-toggle{display:inline-flex;align-items:center;gap:7px;margin-inline-start:auto;min-height:34px;padding:4px 6px;border:0;background:transparent;font-size:13px;color:var(--muted)}
  .damage-toggle span{display:flex;align-items:center;width:30px;height:18px;padding:3px;border-radius:12px;background:var(--muted)}
  .damage-toggle span::before{content:"";width:12px;height:12px;border-radius:50%;background:var(--surface)}
  .damage-toggle[aria-checked=true]{color:light-dark(#8c420a,#ffc689)}
  .damage-toggle[aria-checked=true] span{justify-content:flex-end;background:light-dark(#a85416,#ffc689)}

  .inspector-words{margin:4px 0 12px}
  .inspector-title+:global(.crop-review),.corpus-source-label+:global(.crop-review){margin-top:16px}
  .unassigned-title{font-size:28px}
  .title-grapheme{margin-left:12px;font-size:40px;color:var(--muted)}
  .unassigned-title :global(.copy-value){vertical-align:middle;margin-left:4px}
  .corpus-source-label{font-size:12px;color:var(--muted);margin:4px 0 0}.corpus-source-label b{font-size:17px;color:var(--ink);margin-left:6px}
  .crop-keys{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:8px 0 0;font-size:10px;color:var(--muted)}
  .crop-keys button{font-size:10px;padding:4px 8px}
  .merge-notice{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 8px;padding:8px 12px;border:1px solid var(--accent);border-radius:7px;background:var(--accent-light);color:var(--ink);font-size:13px}
  .merge-undo{min-block-size:26px;padding:3px 10px;border:1px solid var(--accent);border-radius:5px;background:var(--surface);color:var(--accent);font-size:12px;font-weight:600;cursor:pointer}
  .merge-undo:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
  .save-tail{display:inline-flex;align-items:center;gap:8px}
  .save-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:10px;line-height:1;padding:3px 6px;border-radius:4px;border:1px solid currentColor;opacity:.75}
  @media(hover:none) and (pointer:coarse){.save-key{display:none}}
</style>
