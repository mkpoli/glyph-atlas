<script>
  // A written form typed or built as an ideographic description sequence. It starts from what the
  // reader typed, or else from the description of the crop's character (`char`), and hands the
  // sequence to `onuse` once it is whole.
  //
  // The sequence is held twice, kept in step: as text in the field, which also takes the ASCII
  // operator names (LR or lr for ⿰), and as a tree of boxes laid out as the operators place their
  // parts, where an empty slot shows (and is written) as ⬚. Selecting text in the sequence field
  // selects that part in the tree so clicking an operator or component acts on it. Parts can be
  // reordered within a node, swapped across branches or dropped on the node that holds them to take
  // its place, by dragging (mouse or touch), lifting with Space, or pressing Alt+Arrow, and a part
  // of a picker, or a choice offered for the chosen part, can be dragged onto any box; a double click, Enter or F2 edits a part in its box; right-click, Menu or Shift+F10 opens a part's context menu. A
  // component with drawn variation sequences shows a corner toggle button opening a variant menu
  // directly on its box, and a selected grass radical offers its Connected, Split and Inward forms.
  // Every change can be undone, a hundred steps back.
  import { tick, untrack } from 'svelte'
  import { isFigure } from '../lib/mjFigures.js'
  import { idsCard } from '../lib/idsCard.js'
  import { loadUcvIndex, partChoices, ucvComponentForms } from '../lib/idsUcv.js'
  import { coveredEntries, chooseVariation, hasReviewedForms, namedCharacter, placeAt, variationFamiliesOfPart, variationOutline } from '../lib/idsVariations.js'
  import { ownFamily } from '../lib/idsForms.js'
  import { addedFormsOf, loadAddedForms } from '../lib/addedForms.svelte.js'
  import { signedInUser } from '../lib/session.svelte.js'
  import AddForm from './AddForm.svelte'
  import CombinedForm from './CombinedForm.svelte'
  import { NESTED_DEPTH, foldParts, formBases, matchBigForm, nestedFamilies, replaceNested, withCombinedForm } from '../lib/idsNested.js'
  import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
  import 'ids-input/fonts.css'
  import { IdsPicker, createLookup, translator } from 'ids-input/svelte'
  import { cachedIdsMessages, getIdsAdapter, idsLocale, loadIdsMessages } from '../lib/idsAdapter.js'
  import CharacterSearch from './CharacterSearch.svelte'
  import IdsPreview from './IdsPreview.svelte'
  import IdsInlineEdit from './IdsInlineEdit.svelte'
  import FigureText from './FigureText.svelte'
  import ScriptText from './ScriptText.svelte'
  import OperatorIcon from './OperatorIcon.svelte'
  import { CODES, KEYS, OPERATORS, OP_NAMES, arity, isDescription, isNode, isPart, isTianComponent, isSequence, neighbor, nextEmpty, parse, partAt, paths,
    dropAction, promote, rangeToken, reorderSiblings, replaceAt, samePath, slotAt, swapOp, swapParts, tokenize, within, unalias, unwrap, clear, wrap, write,
    namingOperator, isComponent, leaves, EMPTY } from '../lib/ids.js'
  import { historyShortcut, recordSnapshot, redoStep, undoStep } from '../lib/idsComposerHistory.js'
  import { boxLayout, boxSize } from '../lib/idsView.js'
  import { lookupChar, pickOwnIds, regionNames, startCharacter, tokens, variants } from '../lib/decompose.js'
  import { ids } from '../lib/layers.js'
  import { drawnFigures, componentVariantForms, figuresFor, variationSequenceMap } from '../lib/partFigures.js'
  import { base, locale, t } from '../lib/i18n.svelte.js'
  let { start = '', char = '', disabled = false, useLabel = '', onuse, onedit = null } = $props()

  // The key that puts each operator, and its name.
  const KEY = Object.fromEntries(Object.entries(KEYS).map(([key, op]) => [op, key]))
  const name = op => t(`form.ids.op.${OP_NAMES[op]}`)
  const PART_DRAG = 'application/x-ids-part'
  // Where the preview's drawings come from and the terms they carry.
  const SOURCES = 'https://github.com/mkpoli/glyph-atlas/blob/main/docs/licensing.md#composer-drawings'

  let tree = $state(null), chosen = $state(null), lone = $state(false), draft = $state(''), piece = $state(''), note = $state('')
  // Per-path big-form anchors when small-form edits yield a combination matching no existing big form,
  // kept in undo/redo history so each branch keeps its own big-form row and synthesized option.
  let synced = $state.raw({})
  function syncBaseFor(part, path) {
    if (!path || !isNode(part)) return null
    const entry = synced[pathKey(path)]
    return entry && write(part) === entry.written ? entry.base : null
  }
  function withSync(path, entry, from = synced) {
    const key = pathKey(path)
    if (!entry) {
      if (!(key in from)) return from
      const next = { ...from }
      delete next[key]
      return next
    }
    return { ...from, [key]: entry }
  }
  let field = $state(null), slot = $state(null), root = $state(null), treeEl = $state(null), undoBtn = $state(null), redoBtn = $state(null)
  let past = $state.raw([]), future = $state.raw([]), typing = false, run = false
  // What the IDS route answered for each character met so far (its descriptions and regional
  // shapes, or that it is loading or failed), and what the variant table says of each component in
  // them. Each character is asked once, again only after a failure.
  let swaps = $state({}), known = $state({})
  const asking = new Map()
  function read(c, { again = false } = {}) {
    if (!c) return Promise.resolve(null)
    if (asking.has(c) && !(again && known[c]?.status === 'failed')) return asking.get(c)
    known = { ...known, [c]: { status: 'loading' } }
    const asked = ids(c).then(found => {
      const normalizedSwaps = Object.fromEntries(Object.entries(found.substitutes ?? {}).map(([part, list]) => [
        normaliseParts(part),
        list.map(item => ({ ...item, char: normaliseParts(item.char) })),
      ]))
      swaps = { ...swaps, ...normalizedSwaps }
      known = { ...known, [c]: { status: 'ready', sequences: (found.sequences ?? []).map(normaliseParts),
        shapes: (found.shapes ?? []).map(shape => ({ ...shape, text: normaliseParts(shape.text) })) } }
      return known[c]
    }, () => { known = { ...known, [c]: { status: 'failed' } }; return known[c] })
    asking.set(c, asked)
    return asked
  }
  const sequencesOf = c => known[c]?.sequences ?? []
  // Preload the export's variation-sequence index once so every component box in the tree knows
  // immediately whether it has selectable IVS forms; retry twice on transient failure.
  let variantMap = $state.raw(new Map())
  let ucvIndex = $state.raw(null)
  $effect(() => {
    let live = true, timer
    const load = waits => variationSequenceMap().then(found => { if (live) variantMap = found },
      () => { if (live && waits.length) timer = setTimeout(() => load(waits.slice(1)), waits[0]) })
    load([2000, 8000])
    loadUcvIndex().then(found => { if (live) ucvIndex = found }, () => {})
    return () => { live = false; clearTimeout(timer) }
  })
  $effect(() => { signedInUser()?.id; untrack(loadAddedForms) })
  // The registered MJ figures of each component met, asked with its descriptions; a failed read is asked again.
  let figures = $state({})
  const figuring = new Map()
  function readFigures(c) {
    if (!isComponent(c)) return null
    if (!figuring.has(c)) figuring.set(c, figuresFor(c).then(found => { figures = { ...figures, [c]: found } }, () => { figuring.delete(c) }))
    return figuring.get(c)
  }
  const characterOf = part => namedCharacter(part) || lookupChar(part)
  function formsFor(part) {
    if (typeof part !== 'string') return []
    const c = lookupChar(part)
    const sequences = variantMap.get(c)
    return componentVariantForms(c, sequences, figures[c] ?? [])
  }
  // The UCV and NUCV forms of a part, without those its families offer or a variation sequence drawn as its plain character.
  function ucvFormsFor(part, families) {
    if (!ucvIndex) return []
    const covered = coveredEntries(families)
    return ucvComponentForms(part, ucvIndex).filter(item => !(item.unifiable && covered.has(item.entry))
      && (!isFigure(item.char) || drawnFigures(lookupChar(item.char), variantMap.get(lookupChar(item.char))).some(figure => figure.char === item.char)))
  }
  // Every form the part at `path` can take, in the groups its dropdown and the list under the tree
  // both show: its own forms, its families, then those of each component inside it.
  function formGroups(part, path) {
    if (part == null) return []
    const place = path ? placeAt(tree, path) : null
    const families = variationFamiliesOfPart(part, { place })
    // `would` is what a form makes of the whole description (`settled`), null where it changes nothing.
    const group = (family, trail, current, would) => ({ key: family.id, family, trail, current, would, pick: id => pickForm(would, id) })
    const groups = families.map(family => group(family, [], text(part), id => withFamily(family, id, path)))
    if (!path) return groups
    const syncBase = syncBaseFor(part, path)
    if (syncBase) {
      const bigFamilies = variationFamiliesOfPart(syncBase, { place })
      const bigOwn = withCombinedForm(ownForms(syncBase, bigFamilies, path), text(part))
      if (bigOwn) groups.unshift(group(bigOwn, [], text(part), form => withOwn(form, path)))
    } else {
      const own = ownForms(part, families, path)
      if (own) groups.unshift(group(own, [], text(part), form => withOwn(form, path)))
    }
    for (const item of nestedFamilies(part, describe, componentFamilies)) {
      for (const family of item.families) {
        groups.push({ ...group(family, item.trail, item.text, id => withInside(item, family, id, path)), key: [...item.path, family.id].join('.') })
      }
    }
    return groups
  }
  function ownForms(part, families, path = null) {
    // A named form (&VR-544A-02;) lists its character's forms (告); a UCV shape has its entry's.
    const written = text(part)
    part = namedCharacter(part) || part
    const single = typeof part === 'string' && !/^[&#]./.test(part), bare = single && !isPart(part) ? lookupChar(part) || part : text(part)
    const own = ownFamily(bare, { written, families, sequences: formsFor(part), figures: single && path ? figures[bare] ?? [] : [],
      entries: ucvFormsFor(part, families).filter(item => path || item.unifiable),
      frame: path?.length ? partChoices(tree, path, source || char || null) : [], added: written === bare ? addedFormsOf(bare) : [...addedFormsOf(bare), ...addedFormsOf(written)] })
    // The plain character alone is left to a family that resets to it.
    if (own && written !== text(part) && own.forms.every(form => form.text === bare) && families.some(family => familyResetForm(family) === bare)) return null
    return own && isPart(bare) ? { ...own, label: own.forms.find(form => [...form.text].length === 1)?.text ?? bare } : own
  }
  const isVaried = part => typeof part === 'string' && (part !== lookupChar(part) || Boolean(variationOutline(part)))

  // Each crop starts again: from a description or single character the reader had typed into the
  // search, or else from the character's own. What is typed into the search afterwards leaves the
  // draft alone. Any existing character can also be loaded as the starting draft, with its regional
  // or variant decompositions offered to pick from.
  let source = $state(''), startQuery = $state(''), startPicked = $state(false), startSearch = $state(null), startSeq = 0, draftRev = 0
  $effect(() => {
    const of = char
    untrack(() => {
      const typed = isSequence(start) || isFigure(start) || hasReviewedForms(start) ? start
        : !start && hasReviewedForms(of) ? of : ''
      const initial = !typed ? (startCharacter(start) || startCharacter(of)) : ''
      past = []; future = []; note = ''
      source = initial; startQuery = ''; startPicked = false
      const seq = ++startSeq
      reset(typed)
      const rev = draftRev
      if (!typed && initial) {
        read(initial).then(found => {
          if (seq !== startSeq || rev !== draftRev || draft) return
          const picked = pickOwnIds(found, { char: initial })
          const first = picked ? parse(picked, { open: true }) : null
          const next = first && !first.problem && first.tree ? picked : variants(found).find(v => v.tree)?.text
          if (next) reset(next)
        })
      }
    })
  })
  const startCandidate = $derived(startCharacter(startQuery))
  const startEntry = $derived(source ? known[source] : undefined)
  const startVariants = $derived(variants(startEntry).filter(v => v.tree))
  const startStatus = $derived(source ? startEntry?.status ?? null : null)
  async function loadChar(raw, { again = false } = {}) {
    if (disabled) return
    const c = startCharacter(raw)
    if (!c) return
    startSearch?.close()
    source = c
    startQuery = c
    startPicked = true
    const seq = ++startSeq
    const token = raw.trim()
    const reviewed = hasReviewedForms(token)
    if (!again && reviewed && (whole !== token || chosen !== null)) change(parse(token, { open: true }).tree, null)
    const rev = draftRev
    const found = await read(c, { again })
    if (seq !== startSeq || rev !== draftRev || disabled || reviewed) return
    const list = variants(found).filter(v => v.tree)
    if (list.length && (whole !== list[0].text || chosen !== null)) change(list[0].tree, null)
  }
  function reset(text) {
    draftRev += 1
    noTrial()
    draft = text; chosen = null; lone = false; piece = ''; synced = {}
    tree = parse(text, { open: true }).tree ?? null
  }

  const whole = $derived(write(tree))
  // What is wrong with the text as typed, once there is some; a name half typed (the L of LR) is
  // asked to be finished.
  const typed = $derived(parse(draft, { open: true }))
  const problem = $derived(note || (!draft || !typed.problem ? '' : namingOperator(draft) ? t('form.ids.problem.naming')
    : t(`form.ids.problem.${typed.problem}`)))
  // The first slot still empty, named by its place: a sequence is whole only once there is none.
  const gap = $derived(isNode(tree) ? nextEmpty(tree) : null)
  // A whole draft holding a letter (⿸广⿰KO) is drawn but cannot be saved as a form.
  const pending = $derived(gap ? t('form.ids.problem.empty', { n: gap.at(-1) + 1, name: name(partAt(tree, gap.slice(0, -1)).op) })
    : leaves(tree).some(leaf => !isComponent(leaf.char)) ? t('form.ids.problem.component') : '')
  // Tells the caller of a sequence changed here and not used yet: `{ ids }` once it is whole, else
  // `{ ids: null, problem }`; null while it stands as it opened, and once the editor closes.
  $effect(() => {
    if (!onedit) return
    const edited = past.length > 0 || Boolean(draft && typed.problem)
    onedit(!edited || (!whole && !draft) ? null : usable ? { ids: whole } : { ids: null, problem: problem || pending })
  })
  $effect(() => () => onedit?.(null))
  const usable = $derived(!gap && !typed.problem && (isDescription(whole) || whole === '幺' || (isFigure(whole) && isComponent(whole))))
  const picked = $derived(chosen ? partAt(tree, chosen) : undefined)
  const text = part => part === null || part === undefined ? '' : write(part)

  // A change to the tree (or sequence draft), kept for undoing, a run of typing in the field as one;
  // the field shows it unless the reader is typing there.
  const snapshot = () => ({ tree: $state.snapshot(tree), chosen, draft, synced })
  function change(next, select, { draft: nextDraft, synced: nextSynced = synced } = {}) {
    past = recordSnapshot(past, snapshot(), { merge: typing && run })
    run = typing
    future = []
    commit(next, select, { draft: nextDraft, synced: nextSynced })
  }
  function commit(next, select, { draft: nextDraft, synced: nextSynced = synced } = {}) {
    draftRev += 1
    noTrial()
    tree = next; chosen = select; synced = nextSynced ?? {}; lone = false; note = ''
    if (nextDraft !== undefined) draft = nextDraft
    else if (!typing) draft = write(next)
    const part = select ? partAt(next, select) : undefined
    piece = text(part)
    if (typeof part === 'string') { read(characterOf(part)); readFigures(characterOf(part)) }
  }
  function undo({ fromButton = false } = {}) {
    run = false
    const stepped = undoStep(past, future, snapshot())
    if (!stepped) return false
    past = stepped.past
    future = stepped.future
    commit(stepped.state.tree, stepped.state.chosen, { draft: stepped.state.draft ?? write(stepped.state.tree), synced: stepped.state.synced })
    if (fromButton && !past.length) tick().then(() => redoBtn?.focus())
    return true
  }
  function redo({ fromButton = false } = {}) {
    run = false
    const stepped = redoStep(past, future, snapshot())
    if (!stepped) return false
    past = stepped.past
    future = stepped.future
    commit(stepped.state.tree, stepped.state.chosen, { draft: stepped.state.draft ?? write(stepped.state.tree), synced: stepped.state.synced })
    if (fromButton && !future.length) tick().then(() => undoBtn?.focus())
    return true
  }

  // The field, read as it is typed: ASCII operator names become operators where the caret is.
  function edit(event) {
    if (event?.isComposing) return
    const typedText = field.value, caret = field.selectionStart ?? typedText.length
    const written = unalias(typedText)
    if (written !== typedText) {
      const at = [...unalias(typedText.slice(0, caret))].length
      field.value = written
      const offset = [...written].slice(0, at).join('').length
      field.setSelectionRange(offset, offset)
    }
    noTrial()
    if (written === draft) return
    const found = parse(written, { open: true })
    if (found.problem) {
      past = recordSnapshot(past, snapshot(), { merge: run })
      run = true
      future = []
      draftRev += 1
      draft = written
      note = ''
      return
    }
    typing = true
    change(found.tree, null, { draft: written })
    typing = false
  }
  // Sync a non-empty text selection in the sequence field with the tree's chosen part so clicking an
  // operator, component, swap, Clear or Unwrap acts on what was selected in the field.
  function selectField() {
    if (!field || typed.problem || tree === null) return
    const start = field.selectionStart ?? 0, end = field.selectionEnd ?? 0
    if (start === end) return
    const token = rangeToken(tokenize(draft), start, end)
    if (!token) return
    const node = partAt(tree, token.path)
    if (node === undefined) return
    chosen = token.path
    lone = isNode(node) && token.start === start && (end === token.tokenEnd || end === start + node.op.length)
    note = ''
    piece = text(node)
    if (typeof node === 'string') { read(characterOf(node)); readFigures(characterOf(node)) }
  }

  // Where an operator or a part goes when nothing is chosen: the first empty slot.
  const target = () => chosen ?? (tree === null ? [] : nextEmpty(tree))
  const draftBlocked = () => { if (typed.problem && draft) { note = t('form.ids.problem.draft'); return true } return false }
  function operator(op, explicitAt = undefined) {
    if (disabled || draftBlocked()) return
    const replace = explicitAt === undefined && lone
    const at = explicitAt === undefined ? target() : explicitAt
    // Every slot filled and none chosen: the whole sequence becomes the operator's first part.
    if (!at) { change(wrap(op, tree), arity(op) > 1 ? [1] : []); return }
    const part = partAt(tree, at)
    if (isNode(part)) {
      const swapped = swapOp(tree, at, op, { drop: replace })
      if (swapped.problem) note = t(`form.ids.problem.${swapped.problem}`, { name: name(op) })
      else { change(swapped.tree, at); if (replace) lone = true }
      return
    }
    // The slot's part stays first; the slot to fill next is the new one beside it, or the operator's
    // only one when it was empty.
    const select = part === null ? [...at, 0] : arity(op) === 1 ? at : [...at, 1]
    change(replaceAt(tree, at, wrap(op, part)), select)
  }
  function place(part, explicitAt = undefined) {
    if (draftBlocked()) return
    const at = explicitAt === undefined ? target() : explicitAt
    if (!at) { note = t('form.ids.chooseFirst'); return }
    const next = replaceAt(tree, at, part)
    change(next, nextEmpty(next, at) ?? at)
  }
  function swap(item) { const value = normaliseParts(item.char); place(parse(value).tree ?? value) }
  function split(sequence) { const found = parse(normaliseParts(sequence), { open: true }); if (!found.problem) place(found.tree) }
  // A part or a node taken from the parts palette, "Take parts from", templates, or a text drop.
  function take(written, explicitAt = undefined) {
    if (disabled || draftBlocked()) return
    const found = parse(unalias(normaliseParts(written)), { open: true })
    if (!found.problem && found.tree !== null) place(found.tree, explicitAt)
    else if (found.problem) note = t(`form.ids.problem.${found.problem}`)
  }
  function putLayout(node, at = undefined) {
    if (disabled || draftBlocked() || node == null) return
    const found = parse(normaliseParts(write(node)), { open: true })
    if (!found.problem && found.tree !== null) place(found.tree, at === null ? [] : at)
    else if (found.problem) note = t(`form.ids.problem.${found.problem}`)
  }
  /** What makes a choice offered for the chosen part draggable, as `written`, onto any part. */
  const dragAs = written => ({ draggable: !disabled, ondragstart: event => event.dataTransfer?.setData('text/plain', written) })
  // The descriptions a component can be split into, those the editor can read; an IVS figure splits by its own IDS.
  const figureIds = part => typeof part === 'string' && isFigure(part) ? normaliseParts(figures[lookupChar(part)]?.find(figure => figure.char === part)?.ids ?? '') : ''
  /** Whether a part is one character with a variation selector, registered or standardized (神 with U+FE00). */
  const isVariation = part => typeof part === 'string' && (isFigure(part) || /^.[\uFE00-\uFE0F]$/u.test(part))
  const pickedFigureIds = $derived(figureIds(picked))
  const splits = $derived(typeof picked === 'string'
    ? (pickedFigureIds && !parse(pickedFigureIds, { open: true }).problem ? [pickedFigureIds] : sequencesOf(lookupChar(picked)).filter(sequence => !parse(sequence, { open: true }).problem))
    : [])
  const pickedSwaps = $derived(typeof picked === 'string' ? swaps[lookupChar(picked) || picked] ?? [] : [])
  const activePart = $derived(chosen === null ? tree : picked)
  // The components inside the chosen part, at every depth: each character is opened by its own
  // description, asked for as it is met.
  function describe(part) {
    // A variation sequence is opened by the description of its own figure, or by its character's where it has none,
    // as it is split (`splits`).
    if (isVariation(part)) {
      const drawn = figureIds(part) ? parse(figureIds(part), { open: true }) : null
      return drawn && !drawn.problem ? folded(drawn.tree, known[lookupChar(part)]) : describe(lookupChar(part))
    }
    if (typeof part !== 'string' || part !== lookupChar(part)) return null
    const found = known[part]
    const own = found?.status === 'ready' ? pickOwnIds(found, { char: part }) : ''
    const read = own ? parse(own, { open: true }) : null
    return read && !read.problem ? folded(read.tree, found) : null
  }
  const folded = (tree, found) => foldParts(tree, variants(found).map(shape => shape.tree), spellingsOf)
  const spellingsOf = char => variants(known[char]).map(shape => shape.text)
  async function readInside(part, depth = 0) {
    if (part == null || depth > NESTED_DEPTH) return
    if (isNode(part)) { await Promise.all(part.parts.map(child => readInside(child, depth))); return }
    if (namedCharacter(part)) { await read(namedCharacter(part), { again: true }); return }
    if (isVariation(part)) {
      await Promise.all([readFigures(lookupChar(part)), readInside(lookupChar(part), depth)])
      if (figureIds(part)) await readInside(describe(part), depth + 1)
      return
    }
    if (part !== lookupChar(part) || !isComponent(part)) return
    const others = variants(await read(part, { again: true })).flatMap(shape => isNode(shape.tree) ? shape.tree.parts : [])
    await Promise.all(others.map(other => typeof other === 'string' && other === lookupChar(other) && isComponent(other) ? read(other, { again: true }) : null))
    await readInside(describe(part), depth + 1)
  }
  $effect(() => { const part = picked; if (part) untrack(() => readInside(part)) })
  function componentFamilies(part, place) {
    const families = variationFamiliesOfPart(part, { place })
    const own = typeof part === 'string' ? ownForms(part, families) : null
    return own ? [own, ...families] : families
  }
  function withInside(item, family, formId, path) {
    if (family.own && item.text === formId) return null
    const form = family.own ? readForm(formId) : chooseVariation(item.part, family, formId)
    const part = partAt(tree, path)
    const next = form === null ? null : replaceNested(part, item.path, form, describe)
    return next === null ? null : settled(next, path, syncBaseFor(part, path) ?? (typeof part === 'string' ? part : null))
  }
  /**
   * The description with `next` at `path`: `{ tree, select, synced }`. Where it changes the inside of a composite
   * part, `base` or the nearest one around it that an earlier pick took apart, the result is written as the form of
   * that part it equals, or kept as a combination of its own beside those forms.
   */
  function settled(next, path, base = null, from = synced) {
    let at = path, part = next
    for (let n = path.length - 1; !base && n >= 0; n--) {
      base = syncBaseFor(partAt(tree, path.slice(0, n)), path.slice(0, n))
      if (base) { at = path.slice(0, n); part = partAt(replaceAt(tree, path, next), at) }
    }
    if (!base) return { tree: replaceAt(tree, path, next), select: path, synced: from }
    const own = ownForms(base, variationFamiliesOfPart(base, { place: placeAt(tree, at) }), at)
    const landed = matchBigForm(part, [...own?.forms ?? [], { id: base, text: base }], describe)
    return { tree: replaceAt(tree, at, landed ? readForm(landed.text) : part), select: landed ? at : path,
      synced: withSync(at, landed ? null : { base: lookupChar(base) || base, written: write(part) }, from) }
  }
  /** A form's text as the part it writes. */
  function readForm(form) {
    const parsed = parse(normaliseParts(form), { open: true })
    return !parsed.problem && parsed.tree != null ? parsed.tree : form
  }
  const withOwn = (form, path) => text(partAt(tree, path)) === form ? null : settled(readForm(form), path, null, withSync(path, null))
  function pickForm(would, id) {
    if (disabled || draftBlocked()) return
    const next = would(id)
    if (next) change(next.tree, next.select, { synced: next.synced })
  }
  // The description with the form pointed at, or reached from the keyboard, in place: drawn in the preview until
  // the pointer leaves, and written nowhere. So for a part or a description offered in the chosen one's place.
  // What the form under the pointer and the one the keyboard is on would do; asked again whenever a description
  // they read arrives, so the drawing is always what a click would write.
  let underPointer = $state.raw(null), underKeys = $state.raw(null)
  const trial = $derived(disabled || dragging || typed.problem && draft ? null : (underPointer ?? underKeys)?.() ?? null)
  const noTrial = () => { underPointer = null; underKeys = null }
  // They were offered for the part chosen then.
  $effect(() => { void chosen; untrack(noTrial) })
  // A form is always left before the next one is entered, so leaving needs no check of whose trial it ends.
  const tries = would => {
    return { onpointerenter: event => { if (event.pointerType !== 'touch') underPointer = would }, onpointerleave: () => { underPointer = null },
      onfocus: event => { if (event.currentTarget.matches(':focus-visible')) underKeys = would }, onblur: () => { underKeys = null } }
  }
  const pickedGroups = $derived(formGroups(activePart, chosen))
  // The components readers can add a form to: the chosen part, without a selector, then those inside it.
  const addBases = $derived(picked == null ? [] : formBases(picked, describe,
    part => typeof part !== 'string' || !isComponent(part) ? '' : isPart(part) ? part : namedCharacter(part) || (/^[&#]./.test(part) ? '' : lookupChar(part) || part)))
  // The one add control follows the last list of the chosen part's own level.
  const addAfter = $derived(pickedGroups.findLast(group => group.family.own && !group.trail.length)?.key)
  // The characters the variant table gives in its place, but those already among its forms.
  const otherSwaps = $derived.by(() => {
    const shown = new Set(pickedGroups.filter(group => !group.trail.length).flatMap(group => group.family.forms.map(form => form.text)))
    return pickedSwaps.filter(item => !shown.has(item.char))
  })
  $effect(() => {
    const candidates = [...pickedGroups, ...variantGroups]
      .filter(group => group.family.own && !group.trail.length)
      .flatMap(group => group.family.forms)
      .filter(form => !form.combined)
    untrack(() => {
      for (const form of candidates) {
        const c = characterOf(form.text)
        if (c && isComponent(c)) { read(c); readFigures(c) }
      }
    })
  })
  let rateDrawing = $state(null)
  $effect(() => {
    if ([...pickedGroups, ...variantGroups].some(group => group.family.kind === 'rate') && !rateDrawing) {
      import('han-compose/rate-drawing').then(module => { rateDrawing = module.rateDrawing }, () => {})
    }
  })
  function withFamily(family, formId, targetPath) {
    const path = targetPath ?? []
    const current = path.length ? partAt(tree, path) : tree
    const next = chooseVariation(current, family, formId)
    if (next === null) return null
    return targetPath ? settled(next, path, syncBaseFor(current, path)) : { tree: replaceAt(tree, path, next), select: targetPath, synced }
  }
  const grassLabel = id => id === 'connected' ? t('form.ids.grass.connected') : id === 'split' ? t('form.ids.grass.split') : t('form.ids.grass.inward')
  const familyLabel = family => family.occurrence?.kind === 'grass' ? `${t('form.ids.grass.head')} · UCV ${family.ucv}` : family.label ?? family.subjects?.[0] ?? ''
  const spelled = text => isDescription(text) ? text : text.replace(/[\u{E0100}-\u{E01EF}]/gu, selector => ' ' + point(selector) + ' ').trim()
  const formLabel = (family, form) => [family.occurrence?.kind === 'grass' ? grassLabel(form.id) : '', spelled(form.text), form.mj, form.added ? t('form.ids.added.tag') : form.tag ?? (form.ucv ? `UCV ${form.ucv}` : '')].filter(Boolean).join(' · ')
  function isFamilyFormActive(family, form, currentText) {
    if (family.occurrence) return family.occurrence.form === form.id
    return currentText === form.text
  }
  function familyResetForm(family) {
    if (!family.occurrence?.form) return null
    if (family.occurrence.kind === 'yao') return '幺'
    if (family.occurrence.kind === 'shi') return family.subjects[0]
    return null
  }
  const point = text => [...text].map(c => `U+${c.codePointAt(0).toString(16).toUpperCase()}`).join(' ')
  function choose(path, { toggle = true } = {}) {
    chosen = path && toggle && samePath(chosen, path) ? null : path
    lone = false
    note = ''
    const part = chosen ? partAt(tree, chosen) : undefined
    piece = text(part)
    if (typeof part === 'string') { read(characterOf(part)); readFigures(characterOf(part)) }
  }
  function remove(path) { if (!disabled && !draftBlocked() && path && isNode(partAt(tree, path))) change(unwrap(tree, path), path) }
  function empty(path) { if (!disabled && !draftBlocked() && path && partAt(tree, path) !== null) change(clear(tree, path), path) }

  // Floating variant-select menu opened from a component box's corner toggle button.
  // Uses native popover="auto" (top-layer above <dialog>) with CSS Anchor Positioning when supported
  // and a viewport-clamped fallback otherwise.
  let variantMenu = $state(null), variantMenuEl = $state(null)
  const variantPart = $derived(variantMenu ? partAt(tree, variantMenu.path) : undefined)
  const variantGroups = $derived(variantMenu ? formGroups(variantPart, variantMenu.path) : [])
  async function openVariants(path, anchor, { keyboard = false } = {}) {
    if (disabled) return
    const part = partAt(tree, path)
    if (part == null) return
    if (typeof part === 'string') readFigures(characterOf(part))
    const groups = formGroups(part, path)
    if (!groups.length) return
    const r = anchor.getBoundingClientRect()
    const counts = groups.map(group => group.family.forms.length)
    const cols = Math.min(Math.max(...counts, 3), 6)
    const W = Math.max(cols * 42 + 16, 180), H = Math.min(12 + counts.reduce((height, n) => height + 24 + Math.ceil(n / 6) * 54, 0), 420)
    const x = Math.max(8, Math.min(r.right - W, innerWidth - W - 8))
    const y = r.bottom + 4 + H > innerHeight - 8 ? Math.max(8, r.top - H - 4) : r.bottom + 4
    noTrial()
    variantMenu = { path, x, y }
    choose(path, { toggle: false })
    await tick()
    if (variantMenuEl) {
      if (variantMenuEl.matches(':popover-open')) variantMenuEl.hidePopover()
      try { variantMenuEl.showPopover({ source: anchor }) } catch { variantMenuEl.showPopover() }
      if (keyboard) (variantMenuEl.querySelector('[aria-checked="true"]') ?? variantMenuEl.querySelector('[role="menuitemradio"]'))?.focus()
      else variantMenuEl.focus({ preventScroll: true })
    }
  }
  function closeVariants({ refocus = true } = {}) {
    const path = variantMenu?.path ?? null
    if (variantMenuEl?.matches(':popover-open')) variantMenuEl.hidePopover()
    variantMenu = null; noTrial()
    // The form picked may have replaced the part's own button, so the focus waits for the new one.
    if (refocus && path) tick().then(() => {
      const key = CSS.escape(pathKey(path))
      ;(root?.querySelector(`.ids-forms-toggle[data-toggle-path="${key}"]`) ?? root?.querySelector(`[data-path="${key}"]`))?.focus()
    })
  }
  function pickVariant(group, formId) {
    if (!variantMenu || draftBlocked()) return
    group.pick(formId)
    closeVariants()
  }
  function variantMenuKey(event) {
    const items = [...(variantMenuEl?.querySelectorAll('[role="menuitemradio"]:not([disabled])') ?? [])]
    const at = items.indexOf(document.activeElement)
    const dir = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key]
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeVariants() }
    else if (event.key === 'Tab') closeVariants({ refocus: false })
    else if (dir) { event.preventDefault(); items[(at + dir + items.length) % items.length]?.focus() }
    else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); items[event.key === 'Home' ? 0 : items.length - 1]?.focus() }
  }

  // The part field: Apply or Enter puts what it holds in the chosen slot and moves on to the next empty one.
  const pieceDirty = $derived(Boolean(piece.trim()) && (chosen === null || unalias(piece.trim()) !== text(picked)))
  function enter() {
    if (disabled) return
    const typedText = unalias(piece.trim())
    if (!typedText) return
    const found = parse(typedText, { open: true })
    if (found.problem) { note = t(`form.ids.problem.${found.problem}`); return }
    place(found.tree)
    queueMicrotask(() => slot?.select())
  }

  const pathKey = path => path.join('.')
  const parsePath = written => written === '' ? [] : written.split('.').map(Number)
  async function focusChosen() {
    await tick()
    if (chosen) root?.querySelector(`[data-path="${pathKey(chosen)}"]`)?.focus()
  }

  // The part edited in its own box, with the tree it belongs to: any other change or choice ends it.
  let editing = $state.raw(null)
  const isEditing = path => editing !== null && samePath(editing.path, path)
  function editPart(path) {
    if (disabled || draftBlocked()) return
    choose(path, { toggle: false })
    editing = { path, tree }
  }
  $effect(() => { if (editing && (editing.tree !== tree || !samePath(editing.path, chosen))) editing = null })
  function applyEdit(typedText) {
    const { path } = editing
    // Letters that read as parts stay parts (⿰LR); only text that does not read is tried for operator names.
    const literal = parse(typedText, { open: true })
    const found = literal.problem ? parse(unalias(typedText), { open: true }) : literal
    if (found.problem) return t(`form.ids.problem.${found.problem}`)
    const next = replaceAt(tree, path, found.tree)
    const whole = parse(write(next), { open: true }).problem
    if (whole) return t(`form.ids.problem.${whole}`)
    if (write(next) !== write(tree)) change(next, found.tree === null ? path : nextEmpty(next, path) ?? path)
  }
  function closeEdit({ refocus }) { editing = null; if (refocus) focusChosen() }
  // A double click edits the box its first click was on, which choosing it can have moved.
  let clicked = null
  function treeClick(event) {
    if (event.detail !== 1) return
    const target = event.target
    clicked = target.closest('.ids-unwrap, .ids-forms-toggle, .ids-inline') ? null : target.closest('[data-hover-path]')?.dataset.hoverPath ?? null
    if (!disabled && (target === event.currentTarget || target.classList.contains('ids-tree-root'))) choose(null)
  }
  function treeDoubleClick(event) {
    if (clicked === null) return
    event.preventDefault()
    editPart(parsePath(clicked))
  }

  // Dropping a part on a box does what `dropAction` says of the two: a move beside a sibling, a switch
  // with a part of another branch, or the part taking the place of a node that holds it. A part dragged
  // from a picker is put where it lands. Touch drags and Space carries follow the same rule.
  let overPath = $state(null), overAction = $state(null)
  let dragging = $state.raw(null), carry = $state.raw(null)
  const overKind = path => overPath === pathKey(path) ? overAction : undefined
  const over = (path = null, action = null) => { overPath = path && pathKey(path); overAction = action }
  const PERFORM = { reorder: reorderSiblings, swap: swapParts, promote }
  function move(from, to, action) {
    if (disabled || draftBlocked()) return
    const next = PERFORM[action](tree, from, to)
    if (next !== tree) change(next, to)
  }
  $effect(() => {
    const current = tree
    untrack(() => { if (carry && carry.tree !== current) carry = null })
  })
  function startDrag(event, path) {
    if (disabled || !path.length || !event.dataTransfer) return
    dragging = { path, tree }
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData(PART_DRAG, '1')
    event.stopPropagation()
  }
  function endDrag() { dragging = null; over() }
  function dragover(event, path) {
    if (disabled || !event.dataTransfer) return
    if (event.dataTransfer.types.includes(PART_DRAG)) {
      if (!dragging || dragging.tree !== tree) return
      // A part over itself or a part inside it has nowhere to go, nor does the node round it answer for it.
      if (within(path, dragging.path)) { event.stopPropagation(); over(); return }
      const action = dropAction(tree, dragging.path, path)
      if (!action) return
      event.preventDefault(); event.stopPropagation()
      event.dataTransfer.dropEffect = 'move'
      over(path, action)
      return
    }
    if (!event.dataTransfer.types.includes('text/plain')) return
    event.preventDefault(); event.stopPropagation()
    event.dataTransfer.dropEffect = 'copy'
    over(path, 'copy')
  }
  function drop(event, path) {
    over()
    if (event.dataTransfer?.types.includes(PART_DRAG)) {
      if (!dragging || dragging.tree !== tree) return
      const from = dragging.path
      if (within(path, from)) { event.stopPropagation(); dragging = null; return }
      const action = dropAction(tree, from, path)
      if (!action) return
      dragging = null
      event.preventDefault(); event.stopPropagation()
      move(from, path, action)
      return
    }
    const given = event.dataTransfer?.getData('text/plain')?.trim()
    if (!given) return
    event.preventDefault(); event.stopPropagation()
    take(given, path)
  }
  // A lifted part stays lifted over a box it cannot be put on.
  function placeCarry(to) {
    const held = carry
    if (!held || held.tree !== tree) { carry = null; return }
    const action = dropAction(tree, held.path, to)
    if (!action) return
    carry = null
    move(held.path, to, action)
    focusChosen()
  }

  // The part under a mouse or pen, else the one the keyboard is on, coloured in the preview. The whole description is
  // no part of it.
  let hovered = $state(null), focused = $state(null)
  const pointed = $derived(disabled || dragging ? null : hovered ?? focused)
  function focusAt(event) {
    const written = event.target.matches(':focus-visible') ? event.target.closest('[data-path], [data-toggle-path]') : null
    const path = written?.dataset.path ?? written?.dataset.togglePath
    focused = path ? parsePath(path) : null
  }
  function pointAt(event) {
    const box = event.pointerType === 'touch' ? null : event.target.closest('[data-hover-path], [data-toggle-path]')
    const written = box?.dataset.hoverPath ?? box?.dataset.togglePath
    hovered = written ? parsePath(written) : null
  }

  let touch = null, ghost = $state(null), swallowed = false
  function touchDown(event) {
    if (event.pointerType !== 'touch' || disabled) return
    if (event.target.closest?.('.ids-forms-toggle')) return
    const box = event.target.closest?.('[data-hover-path]')
    if (!box || !treeEl?.contains(box)) return
    const path = parsePath(box.getAttribute('data-hover-path') ?? '')
    if (!path.length) return
    touch = { path, tree, pointer: event.pointerId, x: event.clientX, y: event.clientY, moved: false }
  }
  function touchMove(event) {
    if (!touch || event.pointerId !== touch.pointer) return
    if (!touch.moved) {
      if (Math.hypot(event.clientX - touch.x, event.clientY - touch.y) < 8) return
      if (touch.tree !== tree) { touch = null; return }
      touch.moved = true; swallowed = true
      dragging = { path: touch.path, tree }
      ghost = { text: text(partAt(tree, touch.path)) || EMPTY, x: event.clientX, y: event.clientY }
    } else if (ghost) ghost = { ...ghost, x: event.clientX, y: event.clientY }
    const under = document.elementFromPoint(event.clientX, event.clientY)?.closest?.('[data-hover-path]')
    const written = under && treeEl?.contains(under) ? under.getAttribute('data-hover-path') : null
    const path = written == null ? null : parsePath(written)
    const action = path && dropAction(tree, touch.path, path)
    if (action) over(path, action); else over()
  }
  function touchUp(event) {
    if (!touch || event.pointerId !== touch.pointer) return
    const from = touch.path, source = touch.tree, moved = touch.moved, landed = overPath
    touch = null
    if (!moved) return
    endDrag(); ghost = null
    if (landed != null && source === tree) {
      const to = parsePath(landed), action = dropAction(tree, from, to)
      if (action) move(from, to, action)
    }
    setTimeout(() => { swallowed = false }, 400)
  }
  function touchCancel() {
    if (!touch) return
    touch = null; endDrag(); ghost = null
    setTimeout(() => { swallowed = false }, 400)
  }

  // Part context menu (right click, ContextMenu or Shift+F10), promoted to the top layer via
  // popover="auto" so it clears the enclosing <dialog> without clipping.
  let menu = $state(null), menuEl = $state(null)
  const menuPart = $derived(menu ? partAt(tree, menu.path) : undefined)
  async function openMenu(path, x, y, { keyboard = false } = {}) {
    if (disabled) return
    const W = 240, H = 260
    menu = { path, x: Math.max(8, Math.min(x, innerWidth - W - 8)), y: Math.max(8, Math.min(y, innerHeight - H - 8)) }
    choose(path, { toggle: false })
    await tick()
    if (menuEl && !menuEl.matches(':popover-open')) menuEl.showPopover()
    if (keyboard) menuEl?.querySelector('[role="menuitem"]:not([disabled])')?.focus()
    else menuEl?.focus({ preventScroll: true })
  }
  function closeMenu({ refocus = true } = {}) {
    if (!menu) return
    if (menuEl?.matches(':popover-open')) menuEl.hidePopover()
    menu = null
    if (refocus) focusChosen()
  }
  function runMenu(act) { act(); closeMenu() }
  function menuKey(event) {
    const items = [...(menuEl?.querySelectorAll('[role="menuitem"]:not([disabled])') ?? [])]
    const at = items.indexOf(document.activeElement)
    const dir = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key]
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeMenu() }
    else if (event.key === 'Tab') closeMenu({ refocus: false })
    else if (dir) { event.preventDefault(); items[(at + dir + items.length) % items.length]?.focus() }
    else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); items[event.key === 'Home' ? 0 : items.length - 1]?.focus() }
  }
  function partKey(event, path) {
    if (event.key === ' ' && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      if (event.repeat || disabled) return
      if (carry && samePath(carry.path, path)) { carry = null; return }
      if (carry) { placeCarry(path); return }
      if (!path.length) return
      carry = { path, tree }
      choose(path, { toggle: false })
      return
    }
    if (event.key === 'Escape' && carry) { event.preventDefault(); event.stopPropagation(); carry = null; return }
    if (event.key === 'Escape' && !event.isComposing && !disabled && chosen !== null) { event.preventDefault(); event.stopPropagation(); choose(null); return }
    if ((event.key === 'F2' || event.key === 'Enter') && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      editPart(path)
      return
    }
    if (event.altKey && !event.ctrlKey && !event.metaKey && !event.isComposing && ['ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown'].includes(event.key)) {
      const next = neighbor(tree, path, ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 1)
      if (path.length && !disabled) { event.preventDefault(); if (next) { move(path, next, 'reorder'); focusChosen() } }
      return
    }
    if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
      event.preventDefault()
      const r = event.currentTarget.getBoundingClientRect()
      openMenu(path, r.left + 8, r.bottom, { keyboard: true })
    }
  }
  function frameClick(event, path) {
    if (disabled) return
    const parts = event.currentTarget.querySelector(':scope > .ids-parts')
    if (event.target.closest('button, .ids-inline') || parts?.contains(event.target)) return
    choose(path)
  }

  // Keys while the editor has the focus outside a text field: an operator for each key of the number
  // row and the row under it, by where it sits so any layout has them, Tab through the parts,
  // Backspace to empty one, Ctrl+Z to undo. A key the editor takes is its own: it is marked taken, so
  // the page's own shortcuts (a crop's review letters, the forms page's undo) leave it alone.
  function keydown(event) {
    if (event.isComposing || event.key === 'Process' || disabled) return
    const inSequenceField = event.target === field
    if (!inSequenceField && event.target.closest?.('input, textarea, select, [contenteditable="true"], .ids-context-menu, .ids-forms-menu')) return
    // Undo and redo work from anywhere in the editor (including the IDS sequence field); focus stays
    // in the sequence field, picker, or start-from-character search when it is there.
    const inPicker = Boolean(event.target.closest?.('.ids-pick-tabs, .ids-pick-panel, .ids-start'))
    const hist = historyShortcut(event)
    if (hist) {
      event.preventDefault()
      const stepped = hist === 'redo' ? redo() : undo()
      if (inSequenceField) {
        tick().then(() => {
          if (field) {
            const end = field.value.length
            field.setSelectionRange(end, end)
          }
        })
      } else if (stepped && !inPicker) {
        if (chosen !== null) focusChosen()
        else if (event.target === undoBtn && !past.length) tick().then(() => redoBtn?.focus())
        else if (event.target === redoBtn && !future.length) tick().then(() => undoBtn?.focus())
        else tick().then(() => {
          if (!root?.contains(document.activeElement)) (root?.querySelector('.ids-tree [data-path]') ?? root)?.focus({ preventScroll: true })
        })
      }
      return
    }
    if (inSequenceField) return
    const command = event.ctrlKey || event.metaKey
    // Any other key a picker handles, or pressed inside one (its tabs, its grid, its tree), is the picker's own.
    if (event.defaultPrevented || inPicker) return
    if (command || event.altKey) return
    const op = event.shiftKey ? null : CODES[event.code] ?? KEYS[event.key]
    if (op) { event.preventDefault(); operator(op); focusChosen(); return }
    if (event.key === 'Tab' && event.target.closest('.ids-tree') && tree !== null) {
      // Step through tree parts and corner variant toggles in DOM order.
      const stops = [...(root?.querySelectorAll('.ids-tree [data-path], .ids-tree .ids-forms-toggle') ?? [])]
        .filter(el => !el.disabled)
      const at = stops.indexOf(event.target.closest('[data-path], .ids-forms-toggle'))
      const next = at + (event.shiftKey ? -1 : 1)
      if (at < 0 || next < 0 || next >= stops.length) return
      event.preventDefault()
      const dest = stops[next]
      if (dest.dataset.path !== undefined) {
        const path = dest.dataset.path === '' ? [] : dest.dataset.path.split('.').map(Number)
        choose(path, { toggle: false })
      }
      dest.focus()
      return
    }
    if (event.key === 'Backspace' || event.key === 'Delete') { event.preventDefault(); empty(target()); focusChosen(); return }
    // Any other character typed goes to the part field.
    if (event.key.length === 1 && event.key !== ' ') { event.preventDefault(); slot?.focus(); piece = event.key; tick().then(() => slot?.setSelectionRange(piece.length, piece.length)) }
  }
  function use() { if (usable && !disabled) onuse(whole) }

  // Embedded ids-input picker bridge: exposes IdsComposer's live tree/selection/actions to
  // ids-input/svelte's IdsPicker (Find + stroke filter + Sketch, full Parts palette, Take parts from,
  // and Templates).
  const uid = $props.id()
  const pickerAdapter = getIdsAdapter()
  const pickerLookup = createLookup(() => pickerAdapter)
  const pickerLocale = $derived(idsLocale(locale()))
  let pickerMessages = $state.raw(cachedIdsMessages(locale()))
  const pickerTranslate = $derived(translator(pickerMessages, pickerLocale))
  $effect(() => {
    const tag = pickerLocale
    pickerMessages = cachedIdsMessages(tag)
    let live = true
    loadIdsMessages(tag).then(loaded => { if (live) pickerMessages = loaded })
    return () => { live = false }
  })
  const pickerEditor = {
    get adapter() { return pickerAdapter },
    get lookup() { return pickerLookup },
    get locale() { return pickerLocale },
    get messages() { return pickerMessages },
    get t() { return pickerTranslate },
    get disabled() { return disabled },
    get tree() { return tree },
    get chosen() { return chosen },
    get picked() { return picked },
    text,
    take(part, path = undefined) { take(part, path) },
    put(node, at = undefined) { putLayout(node, at) },
  }
</script>

{#snippet named(key, part)}
  {@const [before, after] = t(key, { part: '\u0000' }).split('\u0000')}{before}{#if isPart(part) || isTianComponent(part)}<ScriptText text={part} script="han" titled={false} />{:else}<FigureText text={part} />{/if}{after}
{/snippet}

{#snippet badge(tag)}{#if tag}<span class="ids-form-badge" aria-hidden="true">{tag.split(' ')[0]}</span>{/if}{/snippet}

{#snippet sequenceInline(sequence)}
  {#each tokens(normaliseParts(sequence)) as token, i (i)}{#if isPart(token) || isTianComponent(token)}<ScriptText text={token} script="han" titled={false} />{:else}{token}{/if}{/each}
{/snippet}

{#snippet box(part, path, parent)}
  {@const selected = samePath(chosen, path)}
  {@const dragged = dragging !== null && samePath(dragging.path, path)}
  {@const carried = carry !== null && samePath(carry.path, path)}
  {#if isNode(part)}
    {@const what = parent ? t('form.ids.part', { part: name(part.op), n: parent.n, name: name(parent.op) }) : name(part.op)}
    {@const mode = boxLayout(part)}
    <!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
    <div class="ids-node {mode}" class:chosen={selected} class:hovered={samePath(pointed, path)} class:dragged class:carried
      data-drop={overKind(path)} data-op={part.op} data-hover-path={pathKey(path)} draggable={!disabled && path.length > 0 && !isEditing(path)}
      title={path.length ? `${name(part.op)} · ${t('form.ids.dragSibling')}` : undefined}
      onclick={event => frameClick(event, path)} ondragstart={event => startDrag(event, path)} ondragend={endDrag}
      ondragover={event => dragover(event, path)} ondragleave={() => over()} ondrop={event => drop(event, path)}>
      <div class="ids-head">
        <button type="button" class="ids-op" data-path={pathKey(path)} aria-pressed={selected} aria-keyshortcuts="Space" {disabled}
          class:dragged class:carried draggable={!disabled && path.length > 0}
          aria-label={t('form.ids.node', { name: name(part.op), sequence: write(part) })}
          title={`${part.op} ${name(part.op)}${path.length ? ` · ${t('form.ids.dragSibling')}` : ''}`}
          onclick={() => choose(path)} oncontextmenu={event => { event.preventDefault(); openMenu(path, event.clientX, event.clientY) }}
          onkeydown={event => partKey(event, path)} ondragstart={event => startDrag(event, path)} ondragend={endDrag}
          ondragover={event => dragover(event, path)} ondragleave={() => over()} ondrop={event => drop(event, path)}><OperatorIcon op={part.op} size={14} /></button>
        {#if isEditing(path)}<IdsInlineEdit text={write(part)} onapply={applyEdit} onclose={closeEdit} />
        {:else}<span class="ids-subsequence" lang="ja" title={write(part)}>{@render sequenceInline(write(part))}</span>{/if}
        {#if syncBaseFor(part, path) && formGroups(part, path).length}
          {@const isOpen = variantMenu !== null && samePath(variantMenu.path, path)}
          <button type="button" class="ids-forms-toggle ids-node-forms-toggle varied" {disabled}
            data-toggle-path={pathKey(path)} aria-haspopup="menu" aria-expanded={isOpen}
            style:anchor-name={isOpen ? `--ids-forms-${uid.replace(/[^a-zA-Z0-9_-]/g, '_')}` : undefined}
            aria-label={t('form.ids.variants.label', { part: syncBaseFor(part, path) })}
            title={t('form.ids.variants.label', { part: syncBaseFor(part, path) })}
            onkeydown={event => {
              if (event.key === 'Backspace' || event.key === 'Delete') event.stopPropagation()
              if (event.key === 'ArrowDown' && !isOpen) { event.preventDefault(); openVariants(path, event.currentTarget, { keyboard: true }) }
            }}
            onclick={event => { if (isOpen) closeVariants(); else openVariants(path, event.currentTarget, { keyboard: event.detail === 0 }) }}>
            <svg viewBox="0 0 12 12" aria-hidden="true" focusable="false"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg>
          </button>
        {/if}
        <button type="button" class="ids-unwrap" tabindex="-1" {disabled} aria-label={t('form.ids.unwrapNode', { what })} title={t('form.ids.unwrap')}
          onclick={() => remove(path)}>×</button>
      </div>
      <div class="ids-parts">
        {#each part.parts as inner, i (pathKey([...path, i]))}
          <div class="ids-cell" data-index={i} style:flex-grow={mode === 'enclosure' ? undefined : boxSize(inner)[mode === 'row' ? 'width' : 'height']}>{@render box(inner, [...path, i], { op: part.op, n: i + 1 })}</div>
        {/each}
      </div>
    </div>
  {:else if isEditing(path)}
    <IdsInlineEdit leaf at={slotAt(tree, path)} text={text(part)} onapply={applyEdit} onclose={closeEdit} />
  {:else}
    {@const label = part === null ? t('form.ids.empty') : part}
    {@const outline = variationOutline(part)}
    <button type="button" class="ids-part" class:empty={part === null} class:chosen={selected} class:dragged class:carried
      data-drop={overKind(path)} aria-pressed={selected} aria-keyshortcuts="Space"
      data-path={pathKey(path)} data-hover-path={pathKey(path)} draggable={!disabled && path.length > 0} {disabled}
      title={`${part === null ? label : t('form.ids.choose', { part })}${path.length ? ` · ${t('form.ids.dragSibling')}` : ''}`}
      aria-label={parent ? t('form.ids.part', { part: label, n: parent.n, name: name(parent.op) }) : label}
      onclick={() => choose(path)} oncontextmenu={event => { event.preventDefault(); openMenu(path, event.clientX, event.clientY) }}
      onkeydown={event => partKey(event, path)} ondragstart={event => startDrag(event, path)} ondragend={endDrag}
      ondragover={event => dragover(event, path)} ondragleave={() => over()} ondrop={event => drop(event, path)}>{#if part === null}{EMPTY}{:else if outline}<svg class="ids-yao-glyph" viewBox={outline.viewBox} aria-hidden="true"><path d={outline.d} /></svg>{:else if isPart(part) || isTianComponent(part)}<ScriptText text={part} script="han" titled={false} />{:else}<FigureText text={part} />{/if}</button>
    {#if formGroups(part, path).length}
      {@const isOpen = variantMenu !== null && samePath(variantMenu.path, path)}
      <button type="button" class="ids-forms-toggle" class:varied={isVaried(part)} {disabled}
        data-toggle-path={pathKey(path)} aria-haspopup="menu" aria-expanded={isOpen}
        style:anchor-name={isOpen ? `--ids-forms-${uid.replace(/[^a-zA-Z0-9_-]/g, '_')}` : undefined}
        aria-label={t('form.ids.variants.label', { part: typeof part === 'string' ? lookupChar(part) : write(part) })}
        title={t('form.ids.variants.label', { part: typeof part === 'string' ? lookupChar(part) : write(part) })}
        onkeydown={event => {
          if (event.key === 'Backspace' || event.key === 'Delete') event.stopPropagation()
          if (event.key === 'ArrowDown' && !isOpen) { event.preventDefault(); openVariants(path, event.currentTarget, { keyboard: true }) }
        }}
        onclick={event => { if (isOpen) closeVariants(); else openVariants(path, event.currentTarget, { keyboard: event.detail === 0 }) }}>
        <svg viewBox="0 0 12 12" aria-hidden="true" focusable="false"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" /></svg>
      </button>
    {/if}
  {/if}
{/snippet}

{#snippet groupTitle(group)}{@const { family, trail } = group}{t('chips.forms')} · {#each [...trail, familyLabel(family)] as step, i (i)}{i ? ' › ' : ''}{@render stepName(step)}{/each}{family.occurrence && family.occurrence.count > 1 ? ` [${family.occurrence.path.join(', ')}]` : ''}{/snippet}

{#snippet stepName(text)}{#if isPart(text) || isTianComponent(text)}<ScriptText {text} script="han" titled={false} />{:else}{text}{/if}{/snippet}

{#snippet formFace(family, form)}
  {#if family.kind === 'rate' && rateDrawing}
    <svg viewBox="0 0 1000 1000" aria-hidden="true">
      <path class="rate-sans" d={rateDrawing(form.text, 'sans')} />
      <path class="rate-serif" d={rateDrawing(form.text, 'serif')} />
    </svg>
  {:else if family.kind === 'rate'}<span>{formLabel(family, form)}</span>
  {:else if form.outline}<svg viewBox={form.outline.viewBox} aria-hidden="true"><path d={form.outline.d} /></svg>
  {:else if form.combined}<CombinedForm text={form.text} />
  {:else if isPart(form.text) || isTianComponent(form.text) || isDescription(form.text)}<span class="ids-family-glyph"><ScriptText text={form.glyph ?? form.text} script="han" titled={false} /></span>
  {:else}<span class="ids-family-glyph" lang="ja"><FigureText text={form.glyph ?? form.text} /></span>{/if}
  {#if form.added}<span class="ids-form-badge" aria-hidden="true">{t('form.ids.added.tag')}</span>{:else}{@render badge(form.tag ?? (form.ucv && 'UCV'))}{/if}
{/snippet}

{#snippet familyForms(group)}
    {@const { family, trail, current, pick } = group}
    {@const resetGlyph = familyResetForm(family)}
    {@const cols = Math.min(Math.max(family.forms.length + (resetGlyph ? 1 : 0), 2), 5)}
    <fieldset class="ids-rate-forms" class:ids-yao-forms={family.occurrence?.kind === 'yao'} class:ids-you-forms={family.occurrence?.kind === 'you'} data-family={family.id} data-inside={trail.length ? trail.join('') : undefined}>
      <legend class="ids-title">{@render groupTitle(group)}</legend>
      <div class="ids-rate-options" style:--cols={cols}>
        {#each family.forms as form (form.id)}
          {@const spelling = formLabel(family, form)}
          <button class="ids-rate-option" class:combined={form.combined} type="button" {disabled}
            data-yao={family.occurrence?.kind === 'yao' ? form.id : undefined}
            data-you={family.occurrence?.kind === 'you' ? form.id : undefined}
            data-shi={family.occurrence?.kind === 'shi' ? form.id : undefined}
            data-variant-form={form.id} data-combined={form.combined ? 'true' : undefined} {...family.own && !trail.length ? dragAs(form.text) : {}}
            aria-pressed={isFamilyFormActive(family, form, current)} title={spelling} aria-label={spelling}
            {@attach family.own && isFigure(form.text) ? idsCard('', { char: form.text, meta: form.mj ?? '' }) : idsCard('')}
            {...tries(() => group.would(form.id)?.tree ?? null)} onclick={() => pick(form.id)}>{@render formFace(family, form)}</button>
        {/each}
        {#if resetGlyph}
          <button class="ids-rate-option" type="button" {disabled} aria-label={t('form.ids.clear')} title={resetGlyph}
            {...tries(() => group.would(null)?.tree ?? null)} onclick={() => pick(null)}><span class="ids-family-glyph" lang="ja">{resetGlyph}</span></button>
        {/if}
      </div>
    </fieldset>
{/snippet}

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="ids-composer" tabindex="-1" bind:this={root} onkeydown={keydown}>
  <div class="ids-start">
    <span class="ids-title">{t('form.ids.start')}</span>
    <div class="ids-start-row">
      <CharacterSearch bind:this={startSearch} compact codePoints bind:value={startQuery} label={t('form.ids.start')} placeholder={t('search.placeholder')}
        onselect={item => loadChar(item.char)} onsubmit={text => loadChar(text)} />
      <button type="button" class="ids-start-load" disabled={disabled || !startCandidate} onclick={() => loadChar(startQuery)}>{t('form.ids.start.load')}</button>
    </div>
    {#if startStatus === 'loading' && startPicked}
      <p class="ids-start-note">{t('form.ids.from.loading', { char: source })}</p>
    {:else if startStatus === 'failed' && startPicked}
      <p class="ids-start-note fault" role="status">
        {t('form.ids.from.failed', { char: source })}
        <button type="button" class="ids-start-retry" {disabled} onclick={() => loadChar(source, { again: true })}>{t('form.ids.from.retry')}</button>
      </p>
    {:else if startStatus === 'ready' && !startVariants.length && startPicked}
      <p class="ids-start-note" role="status">{source}: {t('form.ids.from.atomic')}</p>
    {:else if startVariants.length > 1}
      <div class="ids-start-shapes" role="group" aria-label={t('form.ids.start.shapes', { char: source })}>
        {#each startVariants as shape (shape.text)}
          <button type="button" class="ids-shape" class:active={whole === shape.text} aria-pressed={whole === shape.text} {disabled}
            title={shape.regions ? t('form.ids.from.regions', { regions: regionNames(shape.regions, base()) }) : shape.text}
            {...tries(() => whole === shape.text ? null : shape.tree)} onclick={() => { if (whole !== shape.text || chosen !== null) change(shape.tree, null) }}>
            <span class="ids-shape-text" lang="ja">{@render sequenceInline(shape.text)}</span>{#if shape.regions}<span class="ids-shape-regions">{shape.regions}</span>{/if}
          </button>
        {/each}
      </div>
    {/if}
  </div>
  <div class="ids-field">
    <label class="ids-title" for={`${uid}-field`}>{t('form.ids.label')}</label>
    <div class="ids-field-row">
      <input id={`${uid}-field`} bind:this={field} value={draft} {disabled} lang="ja" spellcheck="false" autocomplete="off" enterkeyhint="done"
        placeholder="⿰⿱匕失⿱コ疋" aria-invalid={Boolean(problem)} oninput={edit} oncompositionend={() => edit()}
        onselect={selectField} onkeyup={selectField} onclick={selectField}
        onblur={() => { run = false; if (!typed.problem && tree !== null) draft = write(tree) }}
        onkeydown={event => { if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); use() } }} />
      <button type="button" class="ids-use" disabled={disabled || !usable} onclick={use}>{useLabel || t('form.ids.use')}</button>
    </div>
  </div>
  <div class="ids-operators" role="group" aria-label={t('form.ids.operators')}>
    {#each OPERATORS as [op] (op)}
      <button type="button" class="ids-key" data-op={op} {disabled} aria-label={name(op)}
        title={t('form.ids.operatorTitle', { op, name: name(op), key: KEY[op] })} onclick={() => operator(op)}><OperatorIcon {op} /></button>
    {/each}
  </div>
  <div class="ids-view">
    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <div class="ids-tree" role="group" aria-label={t('form.ids.structure')} bind:this={treeEl}
      onpointerdown={touchDown} onpointermove={touchMove} onpointerup={touchUp} onpointercancel={touchCancel}
      onclickcapture={event => { if (swallowed) { swallowed = false; event.stopImmediatePropagation(); event.preventDefault() } else treeClick(event) }}
      ondblclick={treeDoubleClick} onpointerover={pointAt} onpointerleave={() => hovered = null} onfocusin={focusAt} onfocusout={() => focused = null}>
      <div class="ids-tree-root">{@render box(tree, [], null)}</div>
      {#if ghost}<div class="ids-touch-ghost" aria-hidden="true" style:left="{ghost.x}px" style:top="{ghost.y}px">{ghost.text}</div>{/if}
    </div>
    <IdsPreview tree={trial ?? tree} sequence={trial ? write(trial) : whole} {chosen} hovered={trial ? null : pointed} caption={trial ? sequenceInline : null} />
  </div>
  <!-- svelte-ignore a11y_interactive_supports_focus -->
  <div class="ids-forms-menu" popover="auto" role="menu" tabindex="-1" bind:this={variantMenuEl}
    aria-label={variantPart != null ? t('form.ids.variants.label', { part: typeof variantPart === 'string' ? lookupChar(variantPart) : write(variantPart) }) : ''}
    style:position-anchor={variantMenu ? `--ids-forms-${uid.replace(/[^a-zA-Z0-9_-]/g, '_')}` : undefined}
    style:--menu-x={variantMenu ? `${variantMenu.x}px` : undefined}
    style:--menu-y={variantMenu ? `${variantMenu.y}px` : undefined}
    ontoggle={event => { if (event.newState === 'closed' && variantMenu) { variantMenu = null; noTrial() } }}
    onkeydown={variantMenuKey}>
    {#each variantGroups as group (group.key)}
      {@const { family, trail, current } = group}
      {@const resetGlyph = familyResetForm(family)}
      <p class="ids-forms-title">{@render groupTitle(group)}</p>
      <div class="ids-forms-grid" role="group" aria-label={[...trail, familyLabel(family)].join(' › ')}>
        {#each family.forms as form (form.id)}
          {@const spelling = formLabel(family, form)}
          <button type="button" role="menuitemradio" class="ids-forms-item" class:combined={form.combined} data-form={form.text} data-combined={form.combined ? 'true' : undefined}
            aria-checked={isFamilyFormActive(family, form, current)} title={spelling} aria-label={spelling}
            {@attach family.own && isFigure(form.text) ? idsCard('', { char: form.text, meta: form.mj ?? '' }) : idsCard('')}
            {...tries(() => group.would(form.id)?.tree ?? null)} onclick={() => pickVariant(group, form.id)}>{@render formFace(family, form)}</button>
        {/each}
        {#if resetGlyph}
          <button type="button" role="menuitemradio" class="ids-forms-item" aria-checked="false" aria-label={t('form.ids.clear')} title={resetGlyph}
            {...tries(() => group.would(null)?.tree ?? null)} onclick={() => pickVariant(group, null)}><span class="ids-family-glyph" lang="ja">{resetGlyph}</span></button>
        {/if}
      </div>
    {/each}
  </div>
  <!-- svelte-ignore a11y_interactive_supports_focus -->
  <div class="ids-context-menu" popover="auto" role="menu" tabindex="-1" bind:this={menuEl}
    aria-label={menu ? t('form.ids.menu.label', { part: text(menuPart) || EMPTY }) : ''}
    style:left={menu ? `${menu.x}px` : undefined} style:top={menu ? `${menu.y}px` : undefined}
    ontoggle={event => { if (event.newState === 'closed' && menu) menu = null }} onkeydown={menuKey}>
    {#if menu}
      {@const filled = menuPart !== null && menuPart !== undefined}
      <p class="ids-menu-title">{isNode(menuPart) ? t('form.ids.menu.swap') : t('form.ids.menu.split')}</p>
      <div class="ids-menu-ops">
        {#each OPERATORS as [op] (op)}
          <button type="button" role="menuitem" class="ids-menu-op" title={name(op)} aria-label={name(op)}
            onclick={() => runMenu(() => operator(op, menu.path))}><OperatorIcon {op} size={18} /></button>
        {/each}
      </div>
      <hr class="ids-menu-sep" />
      <button type="button" role="menuitem" class="ids-menu-item" disabled={!filled} onclick={() => runMenu(() => empty(menu.path))}>
        <span>{t('form.ids.clear')}</span></button>
      <button type="button" role="menuitem" class="ids-menu-item" disabled={!isNode(menuPart)} onclick={() => runMenu(() => remove(menu.path))}>
        <span>{t('form.ids.unwrap')}</span></button>
      <button type="button" role="menuitem" class="ids-menu-item" disabled={!filled}
        onclick={() => { const seq = text(menuPart); runMenu(() => { navigator.clipboard?.writeText(seq).catch(() => {}) }) }}>
        <span>{t('form.ids.menu.copy')}</span><span class="ids-menu-seq" lang="ja">{text(menuPart)}</span></button>
    {/if}
  </div>
  <div class="ids-tools">
    <div class="ids-slot">
      <label class="ids-title" for={`${uid}-slot`}>{t('form.ids.slot')}</label>
      <div class="ids-slot-row">
        <input id={`${uid}-slot`} bind:this={slot} bind:value={piece} {disabled} lang="ja" spellcheck="false" autocomplete="off" enterkeyhint="done"
          placeholder={t('form.ids.slotHint')} onkeydown={event => { if (event.key === 'Enter' && !event.isComposing && event.keyCode !== 229) { event.preventDefault(); enter() } }} />
        <button type="button" class="ids-apply" disabled={disabled || !pieceDirty} onclick={enter}>{t('form.ids.apply')}</button>
      </div>
    </div>
    <button type="button" class="ids-clear" disabled={disabled || !chosen || picked === null} onclick={() => empty(chosen)}>{t('form.ids.clear')}</button>
    <button type="button" class="ids-remove" disabled={disabled || !isNode(picked)} onclick={() => remove(chosen)}>{t('form.ids.unwrap')}</button>
    <button type="button" class="ids-undo" bind:this={undoBtn} disabled={disabled || !past.length} title={t('forms.undo.title')} onclick={() => undo({ fromButton: true })}>{t('forms.undo')}</button>
    <button type="button" class="ids-redo" bind:this={redoBtn} disabled={disabled || !future.length} title={t('forms.redo.title')} onclick={() => redo({ fromButton: true })}>{t('forms.redo')}</button>
  </div>
  {#if problem}<p class="ids-problem" role="status">{problem}</p>
  {:else if pending}<p class="ids-pending" role="status">{pending}</p>{/if}
  {#each pickedGroups as group (group.key)}
    {@render familyForms(group)}
    {#if group.key === addAfter && addBases.length}{#key text(picked)}<AddForm bases={addBases} {disabled} />{/key}{/if}
  {/each}
  {#if addBases.length && addAfter === undefined}
    <div class="ids-add" role="group" aria-label={t('form.ids.variants.label', { part: text(picked) })}>
      <span class="ids-title">{t('chips.forms')} · {#if typeof picked === 'string'}{@render stepName(addBases[0])}{:else}{@render sequenceInline(text(picked))}{/if}</span>
      {#key text(picked)}<AddForm bases={addBases} {disabled} />{/key}
    </div>
  {/if}
  {#if otherSwaps.length || splits.length}
    <div class="ids-swaps" role="group" aria-label={t('form.ids.swaps', { part: text(picked) })}>
      <span class="ids-title">{@render named('form.ids.swaps', picked)}</span>
      <div class="ids-options">
        {#each otherSwaps as item (item.char)}
          <button type="button" class="ids-swap" {disabled} {...dragAs(item.char)} title={`${picked} → ${item.char} · ${item.count}`}
            {...tries(() => { const value = normaliseParts(item.char); return chosen && replaceAt(tree, chosen, parse(value).tree ?? value) })} onclick={() => swap(item)}>{#if isPart(item.char) || isTianComponent(item.char) || isDescription(item.char)}<ScriptText text={item.char} script="han" titled={false} />{:else}{item.char}{/if}</button>
        {/each}
        {#each splits as sequence (sequence)}
          <button type="button" class="ids-swap ids-split" {disabled} {...dragAs(sequence)} title={t('form.ids.split', { part: picked })}
            {...tries(() => { const found = parse(normaliseParts(sequence), { open: true }); return found.problem || !chosen ? null : replaceAt(tree, chosen, found.tree) })} onclick={() => split(sequence)}>{@render sequenceInline(sequence)}</button>
        {/each}
      </div>
    </div>
  {/if}
  <div class="ids-picker-host">
    <IdsPicker editor={pickerEditor} recentKey="atlas.ids.recentParts" />
  </div>
  <p class="ids-keys">{t('form.ids.keys')} <a class="ids-sources" href={SOURCES} rel="noopener" target="_blank">{t('form.ids.sources')}</a></p>
</div>

<style>
  .ids-composer{--ids-font:var(--char-font);display:flex;flex-direction:column;gap:10px}
  .ids-composer :global(.script-char[data-script]){color:inherit}
  .ids-start{display:flex;flex-direction:column;gap:4px}
  .ids-start-row{display:flex;align-items:stretch;gap:6px}
  .ids-start-row :global(.character-search){flex:1;min-width:0}
  .ids-start-load{flex:none;padding:5px 12px;font-size:13px;white-space:nowrap}
  .ids-start-note{margin:0;font-size:12px;color:var(--muted);display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .ids-start-note.fault{color:var(--fault)}
  .ids-start-retry{padding:2px 8px;font-size:12px}
  .ids-start-shapes{display:flex;flex-wrap:wrap;gap:6px}
  .ids-shape{display:inline-flex;align-items:center;gap:6px;padding:3px 8px;font-size:15px;line-height:1.3}
  .ids-shape-text{font-family:var(--ids-font)}
  .ids-shape-regions{font-size:10px;letter-spacing:.08em;padding:1px 4px;border-radius:4px;background:var(--surface-selected);color:var(--muted);font-variant-numeric:tabular-nums}
  .ids-shape:not(:disabled):hover,.ids-shape.active{border-color:var(--accent)}
  .ids-shape.active{background:var(--accent-light)}
  .ids-field,.ids-slot{display:flex;flex-direction:column;gap:4px}
  .ids-title{font-size:11px;color:var(--muted)}
  .ids-field-row{display:flex;align-items:stretch;gap:8px;flex-wrap:wrap}
  .ids-field-row input{flex:1 1 200px;min-width:0}
  .ids-field input{font-size:20px;padding:6px 8px;font-family:var(--ids-font)}
  .ids-field input[aria-invalid="true"]{border-color:var(--fault)}
  .ids-use{flex:none;min-height:40px;padding:6px 16px;font-size:13px;font-weight:500;white-space:nowrap;
    border-color:var(--accent-solid);background:var(--accent-solid);color:var(--on-color)}
  .ids-use:not(:disabled):hover{border-color:var(--accent-solid-hover);background:var(--accent-solid-hover)}
  .ids-operators{display:grid;grid-template-columns:repeat(9,minmax(0,1fr));gap:4px}
  @media (max-width:520px){.ids-operators{grid-template-columns:repeat(6,minmax(0,1fr))}}
  .ids-key{display:grid;place-items:center;padding:5px 0;min-width:0}
  .ids-key:not(:disabled):hover,.ids-key:focus-visible{border-color:var(--accent)}

  .ids-view{display:flex;align-items:flex-start;gap:12px}
  .ids-view > .ids-tree{flex:1;min-width:0}
  @media (max-width:520px){.ids-view{flex-direction:column-reverse;align-items:center}.ids-view > .ids-tree{align-self:stretch}}
  .ids-tree{display:grid;justify-items:center;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--surface-subtle);min-height:72px}
  .ids-tree-root{position:relative;display:grid;width:min(100%,360px)}
  .ids-tree [data-hover-path]{touch-action:none}
  .ids-node{position:relative;display:flex;flex-direction:column;min-width:0;padding:22px 6px 6px;
    border:1.5px dashed var(--line-strong);border-radius:8px;cursor:pointer}
  .ids-node[draggable="true"],.ids-op[draggable="true"],.ids-part[draggable="true"]{cursor:grab}
  .ids-node[draggable="true"]:active,.ids-op[draggable="true"]:active,.ids-part[draggable="true"]:active{cursor:grabbing}
  .ids-node.hovered{border-color:var(--accent)}
  .ids-node.chosen,.ids-node[data-drop="swap"]{border-style:solid;border-color:var(--accent);background:var(--accent-light)}
  .ids-node[data-drop="reorder"]{border-style:solid;border-color:var(--accent)}
  .ids-node[data-drop="copy"]{border-color:var(--accent);background:var(--accent-light)}
  .ids-node[data-drop="promote"]{border-style:solid;border-color:var(--good);background:var(--good-light)}
  .ids-node[data-drop="promote"] .ids-part.empty{opacity:.25}
  /* What a drop here would do: a move along the row or column, a switch, a part put in, or the dragged part taking the node's place. */
  :is(.ids-node,.ids-part)[data-drop]::after{position:absolute;top:3px;right:3px;z-index:4;display:grid;place-items:center;min-width:18px;height:18px;padding:0 4px;
    border-radius:999px;background:var(--accent-solid);color:var(--on-color);font:600 12px/1 system-ui,sans-serif;pointer-events:none}
  .ids-part[data-drop]{position:relative}
  [data-drop="reorder"]::after{content:"↔"}
  :is(.column,.stack) > .ids-parts > .ids-cell > [data-drop="reorder"]::after{content:"↕"}
  [data-drop="swap"]::after{content:"⇄"}
  [data-drop="copy"]::after{content:"+"}
  .ids-node[data-drop="promote"]::after{content:"↑";background:var(--good-solid)}
  .ids-node.dragged,.ids-op.dragged,.ids-part.dragged{opacity:.45}
  .ids-node.carried,.ids-part.carried{outline:2px dashed var(--accent);outline-offset:2px}
  .ids-head{position:absolute;top:2px;left:4px;right:4px;display:flex;justify-content:space-between;align-items:center;pointer-events:none}
  .ids-head button{pointer-events:auto}
  .ids-op{display:grid;place-items:center;padding:1px 3px;border-color:transparent;background:none}
  .ids-op:hover,.ids-op[aria-pressed="true"]{border-color:var(--accent)}
  .ids-subsequence{pointer-events:auto;flex:1;min-width:0;padding:0 5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;line-height:1.4;font-family:var(--ids-font);color:var(--muted)}
  .ids-unwrap{padding:0 5px;font-size:13px;line-height:1.2;color:var(--muted);border-color:transparent;background:none}
  .ids-unwrap:not(:disabled):hover{color:var(--wrong);border-color:var(--wrong)}
  .ids-parts{flex:1;display:flex;gap:6px;min-width:0}
  .ids-cell{position:relative;flex:1;display:grid;min-width:0}
  .row > .ids-parts{flex-direction:row}
  .column > .ids-parts,.stack > .ids-parts{flex-direction:column}
  /* An enclosure: the first part fills the box, its glyph on the closed side, and the second sits
     inside it where the operator puts it, leaving a band of the first open around it. */
  .enclosure > .ids-parts{display:grid;gap:0;grid-template-columns:42px minmax(min-content,1fr) 42px;grid-template-rows:42px minmax(min-content,1fr) 42px}
  .enclosure > .ids-parts > .ids-cell[data-index="0"]{grid-area:1/1/4/4}
  .enclosure > .ids-parts > .ids-cell[data-index="1"]{z-index:1;margin:4px}
  .enclosure > .ids-parts > .ids-cell[data-index="1"] > .ids-part{background:var(--surface)}
  .enclosure > .ids-parts > .ids-cell[data-index="0"] > .ids-part{font-size:24px;padding:2px 8px}
  .enclosure[data-op="⿴"] > .ids-parts > [data-index="1"]{grid-area:2/2/3/3}
  .enclosure[data-op="⿵"] > .ids-parts > [data-index="1"]{grid-area:2/2/4/3}
  .enclosure[data-op="⿶"] > .ids-parts > [data-index="1"]{grid-area:1/2/3/3}
  .enclosure[data-op="⿷"] > .ids-parts > [data-index="1"]{grid-area:2/2/3/4}
  .enclosure[data-op="⿸"] > .ids-parts > [data-index="1"]{grid-area:2/2/4/4}
  .enclosure[data-op="⿹"] > .ids-parts > [data-index="1"]{grid-area:2/1/4/3}
  .enclosure[data-op="⿺"] > .ids-parts > [data-index="1"]{grid-area:1/2/3/4}
  .enclosure[data-op="⿼"] > .ids-parts > [data-index="1"]{grid-area:2/1/3/3}
  .enclosure[data-op="⿽"] > .ids-parts > [data-index="1"]{grid-area:1/1/3/3}
  .enclosure[data-op="⿴"] > .ids-parts > [data-index="0"] > .ids-part,
  .enclosure[data-op="⿸"] > .ids-parts > [data-index="0"] > .ids-part{place-items:start start}
  .enclosure[data-op="⿵"] > .ids-parts > [data-index="0"] > .ids-part{place-items:start center}
  .enclosure[data-op="⿶"] > .ids-parts > [data-index="0"] > .ids-part{place-items:end center}
  .enclosure[data-op="⿷"] > .ids-parts > [data-index="0"] > .ids-part{place-items:center start}
  .enclosure[data-op="⿼"] > .ids-parts > [data-index="0"] > .ids-part{place-items:center end}
  .enclosure[data-op="⿹"] > .ids-parts > [data-index="0"] > .ids-part{place-items:start end}
  .enclosure[data-op="⿺"] > .ids-parts > [data-index="0"] > .ids-part{place-items:end start}
  .enclosure[data-op="⿽"] > .ids-parts > [data-index="0"] > .ids-part{place-items:end end}

  .ids-part{display:grid;place-items:center;min-width:44px;min-height:48px;padding:2px 6px;font-size:28px;line-height:1.1;
    font-family:var(--ids-font);color:var(--ink);background:var(--surface);border:1px solid var(--line);border-radius:6px}
  .ids-part:not(:disabled):hover{border-color:var(--accent)}
  .ids-part.empty{font-size:18px;color:var(--muted);border-style:dashed;border-color:var(--line-strong);background:transparent}
  .ids-part.chosen,.ids-part[data-drop="swap"]{border:2px solid var(--accent);padding:1px 5px;background:var(--accent-light)}
  .ids-part[data-drop="reorder"]{border:2px solid var(--accent);padding:1px 5px}
  .ids-part[data-drop="copy"]{border:2px dashed var(--accent);padding:1px 5px;background:var(--accent-light)}
  .ids-op:focus-visible,.ids-part:focus-visible,.ids-forms-toggle:focus-visible{outline:2px solid var(--focus-ring);outline-offset:1px}
  .ids-touch-ghost{position:fixed;z-index:60;max-width:12em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;pointer-events:none;
    padding:4px 10px;border:1px solid var(--accent);border-radius:10px;background:var(--surface);color:var(--ink);
    font-family:var(--ids-font);font-size:20px;line-height:1.3;box-shadow:0 8px 20px var(--shadow);transform:translate(-50%,-50%)}

  /* Corner variant-select toggle on each component box with drawn variation sequences. */
  .ids-forms-toggle{position:absolute;z-index:2;right:3px;bottom:3px;display:grid;place-items:center;width:18px;height:18px;padding:0;
    border-radius:5px;color:var(--muted);background:var(--surface)}
  .ids-node-forms-toggle{position:static;right:auto;bottom:auto;margin-right:2px}
  .ids-forms-toggle svg{width:12px;height:12px}
  .ids-forms-toggle:not(:disabled):hover,.ids-forms-toggle[aria-expanded="true"],.ids-forms-toggle.varied{color:var(--accent);border-color:var(--accent)}
  /* Keep an enclosing component's toggle inside its closed band, clear of the enclosed part. */
  .enclosure > .ids-parts > .ids-cell[data-index="0"] > .ids-forms-toggle{right:2px;bottom:2px;width:16px;height:16px}
  .enclosure > .ids-parts > .ids-cell[data-index="0"] > .ids-forms-toggle svg{width:10px;height:10px}
  .enclosure:is([data-op="⿸"],[data-op="⿵"]) > .ids-parts > .ids-cell[data-index="0"] > .ids-forms-toggle{bottom:auto;top:2px}
  .enclosure[data-op="⿹"] > .ids-parts > .ids-cell[data-index="0"] > .ids-forms-toggle{right:auto;bottom:auto;left:2px;top:2px}
  .enclosure:is([data-op="⿷"],[data-op="⿽"]) > .ids-parts > .ids-cell[data-index="0"] > .ids-forms-toggle{right:auto;left:2px}

  /* Variant menu popover: CSS Anchor Positioning when supported, viewport-clamped fallback otherwise. */
  .ids-forms-menu{padding:6px;width:max-content;max-width:min(280px,calc(100vw - 16px));
    border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--ink);box-shadow:0 10px 30px var(--shadow-menu)}
  .ids-forms-menu:focus{outline:none}
  .ids-forms-menu:popover-open{display:flex;flex-direction:column;gap:4px;max-height:min(420px,calc(100dvh - 16px));overflow-y:auto;scrollbar-width:thin}
  @supports (position-area: block-end){
    .ids-forms-menu{inset:auto;margin:4px 0 0;position-area:block-end span-inline-start;
      position-try-fallbacks:flip-block,flip-inline,flip-block flip-inline}
  }
  @supports not (position-area: block-end){
    .ids-forms-menu{position:fixed;inset:auto;margin:0;left:var(--menu-x,8px);top:var(--menu-y,8px)}
  }
  .ids-forms-title{margin:2px 4px;font-size:11px;color:var(--muted)}
  .ids-forms-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(38px,1fr));gap:4px;min-width:126px}
  .ids-forms-item{display:grid;place-items:center;min-width:38px;min-height:38px;padding:2px 6px;font-size:24px;line-height:1.1;
    font-family:var(--ids-font);border-radius:6px}
  .ids-rate-option.combined,.ids-forms-item.combined{border-style:dashed;width:auto}
  .ids-forms-item.combined{--form-size:24px}
  .ids-forms-item,.ids-rate-option{position:relative}
  .ids-forms-grid:has(.ids-form-badge),.ids-rate-options:has(.ids-form-badge){row-gap:16px;padding-top:12px}
  .ids-form-badge{position:absolute;top:-12px;right:-2px;padding:1px 4px;border:1px solid color-mix(in srgb,var(--accent) 55%,var(--line));border-radius:999px;
    background:var(--surface);color:var(--accent);font:600 9px/1.15 var(--ui-font,sans-serif);pointer-events:none}
  .ids-forms-item svg{width:26px;height:26px;fill:currentColor}
  .ids-forms-item .ids-family-glyph{font-size:inherit}
  .ids-forms-item:not(:disabled):hover,.ids-forms-item:focus-visible{border-color:var(--accent);background:var(--accent-hover)}
  .ids-forms-item[aria-checked="true"]{border-color:var(--accent);background:var(--accent-light);color:var(--accent)}

  .ids-context-menu{position:fixed;inset:auto;margin:0;padding:6px;width:max-content;max-width:260px;
    border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--ink);box-shadow:0 10px 30px var(--shadow-menu)}
  .ids-context-menu:focus{outline:none}
  .ids-context-menu:popover-open{display:flex;flex-direction:column;gap:2px}
  .ids-menu-title{margin:2px 6px 4px;font-size:11px;color:var(--muted)}
  .ids-menu-ops{display:grid;grid-template-columns:repeat(6,32px);gap:2px}
  .ids-menu-op{display:grid;place-items:center;height:30px;padding:0;border-color:transparent;background:none}
  .ids-menu-op:hover,.ids-menu-op:focus-visible{background:var(--accent-light);border-color:transparent}
  .ids-menu-sep{border:0;height:1px;margin:4px 2px;background:var(--line)}
  .ids-menu-item{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:6px 8px;font-size:13px;text-align:left;
    border-color:transparent;background:none}
  .ids-menu-item:not(:disabled):hover,.ids-menu-item:focus-visible{background:var(--surface-selected);border-color:transparent}
  .ids-menu-seq{font-family:var(--ids-font);font-size:14px;color:var(--muted)}

  .ids-tools{display:flex;flex-wrap:wrap;align-items:flex-end;gap:6px}
  .ids-slot{flex:1 1 160px;min-width:0}
  .ids-slot-row{display:flex;align-items:stretch;gap:6px}
  .ids-slot-row input{flex:1;min-width:0}
  .ids-slot input{font-size:14px;padding:7px 8px;min-height:38px}
  .ids-slot input:not(:placeholder-shown){font-size:18px;padding:5px 8px;font-family:var(--ids-font)}
  .ids-apply{flex:none;min-height:38px;padding:5px 11px;font-size:13px;white-space:nowrap}
  .ids-tools > button{min-height:38px;padding:5px 9px;font-size:13px}
  .ids-rate-forms{border:0;margin:0;padding:0;min-width:0}
  .ids-rate-options{display:grid;grid-template-columns:repeat(var(--cols,2),minmax(0,56px));gap:6px;margin-top:4px}
  .ids-rate-options:has(.combined){display:flex;flex-wrap:wrap}
  .ids-rate-options:has(.combined) > .ids-rate-option{min-width:56px}
  .ids-rate-option{display:grid;place-items:center;min-height:52px;padding:3px;font-size:14px;overflow-wrap:anywhere}
  .ids-family-glyph{font-family:var(--ids-font);font-size:28px;line-height:1.1}
  .ids-yao-glyph{width:1em;height:1em;fill:currentColor}
  .ids-rate-option svg{width:44px;height:44px;fill:currentColor}
  .rate-serif,:global(:root[data-typeface=serif]) .rate-sans{display:none}
  :global(:root[data-typeface=serif]) .rate-serif{display:inline}
  .ids-rate-option[aria-pressed=true]{border-color:var(--accent);background:var(--surface-selected)}
  .ids-swaps{display:flex;flex-direction:column;gap:4px}
  .ids-options{display:flex;flex-wrap:wrap;gap:6px}
  .ids-swap{min-width:40px;padding:3px 8px;font-size:20px;line-height:1.2;font-family:var(--ids-font)}
  .ids-split{font-size:16px;color:var(--muted)}
  .ids-swap:not(:disabled):hover{border-color:var(--accent)}
  .ids-swap[draggable="true"]:active{cursor:grabbing}
  .ids-problem{margin:0;font-size:12px;color:var(--fault)}
  .ids-pending{margin:0;font-size:12px;color:var(--muted)}
  .ids-picker-host{min-width:0;--ids-ink:var(--ink);--ids-ink-soft:var(--ink-soft,var(--ink));--ids-muted:var(--muted);
    --ids-line:var(--line);--ids-control-border:var(--line-strong);--ids-line-strong:var(--line-strong);
    --ids-surface:var(--surface);--ids-surface-subtle:var(--surface-subtle);--ids-surface-selected:var(--surface-selected);
    --ids-accent:var(--accent);--ids-accent-light:var(--accent-light);--ids-focus:var(--focus-ring);--ids-fault:var(--fault)}
  .ids-keys{margin:0;font-size:11px;line-height:1.5;color:var(--muted)}
  .ids-sources{color:var(--accent);text-decoration:underline;text-underline-offset:2px}
</style>
