<script>
  // The crop's form: the forms of its grapheme and related characters as chips — its members, its
  // variants and its related characters — chosen with a click or a number key, and a picker that
  // adds another form to them: a derived character, a character found by search, or a shape written
  // as an ideographic description sequence. A choice is held until the dialog saves. Every chip toggles:
  // a click chooses it, the crop's own form too, which confirms that form, and a click on the chosen
  // chip drops the choice.
  // A described form or a registered figure a crop carries is one of its grapheme's forms, on every bar
  // of the family.
  // The forms stand under their 構形, on the bar: 説 and 說 under one, 峰 and 峯 under two, a figure
  // of the IVD with its character. A form with no structure, and a grapheme of another script, stand
  // last without a caption. A small seal character stands last in its 構形. A form's 構形 is read before
  // the form is shown, so the chips, and the number keys with them, keep their places.
  // A crop nobody has assigned a character takes the forms of its whole grapheme (`graphemeChips`), none of
  // them its own, and so does one read as another grapheme, by a claim (`readAs`) or as the character chosen
  // for a wrong one (`naming`); a bar of many folds the 構形 after the first away behind one chip. What choosing a form
  // assigns is known once they are read, so until then, and where they cannot be read, it offers none.
  // Where no form names the crop's shape, its 構形 alone can be given and the form left for later: the ？ at
  // the end of its character's own 構形, and any 構形 of the bar from the picker.
  // A signed-in reader opens the 構形 of the bar's forms to arrange them, where a form, typed, derived
  // or encoded, is filed under another 構形.
  import { tick, untrack } from 'svelte'
  import FormChips from './FormChips.svelte'
  import FormText from './FormText.svelte'
  import IdsLabel from './IdsLabel.svelte'
  import LazyIdsComposer from './LazyIdsComposer.svelte'
  import CopyValue from './CopyValue.svelte'
  import CharacterSearch from './CharacterSearch.svelte'
  import { baseOf, builtAs, hasSelectedForm, listDerivedForms, listForms, listGrapheme, listGrid, formOf } from '../lib/cropForms.js'
  import { similar } from '../lib/client.js'
  import { needsFormHint, preselectForm, similarForms } from '../lib/lookAlikes.js'
  import { composable, loadArrangeBoard, mergeStanding, proposed, standing, structureTarget } from '../lib/structures.js'
  import { loadLazyComponent } from '../lib/lazyComponent.js'
  import { isComponent, isDescription } from '../lib/ids.js'
  import { decomposable } from '../lib/decompose.js'
  import { isSeal } from '../lib/cardTiers.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { idsCard } from '../lib/idsCard.js'
  import { chipsOf, groupForms } from '../lib/formOffers.js'
  import { jiboStructureMap } from '../lib/kanaJibo.js'
  import { NO_FORMS, barKey, foldGroups, listedOf, measureRowFit } from '../lib/graphemeBar.js'
  import { graphemeChar, isUnassigned, readAs, UNRESOLVED } from '../lib/identity.js'
  import { partName } from '../lib/partFigures.js'
  import { signedInUser } from '../lib/session.svelte.js'
  import { ADD_FORM_KEY, isComposing } from '../lib/keyboard.js'
  import { t } from '../lib/i18n.svelte.js'
  // `others` leaves the crop's own form off the bar, where choosing a form marks the crop at once and
  // its own form would mark nothing. `onchoose` is given the form, and the character choosing it names.
  // `naming` is the character chosen for the crop in place of its own. `unformed` tells whether the crop is read as a
  // grapheme none of whose forms is its own, null until that is known. `drafted` is the sequence edited in the composer
  // and not used yet (IdsComposer's `onedit`), which `useDraft` chooses as the composer's own button does.
  // `outgrown` says the crop's box was redrawn onto something else than its published image, which the look-alikes are of.
  let { crop, chosen = null, naming = null, onchoose, disabled = false, others = false, outgrown = false, unformed = $bindable(false), drafted = $bindable(null) } = $props()
  let offered = $state({ key: null, ...NO_FORMS }), added = $state([]), attempt = $state(0)
  let picking = $state(false), query = $state(''), root = $state(null), failed = $state(false), addButton = $state(null), idsButton = $state(null)
  let pickerDerived = $state({ char: '', items: [] }), pickerGrid = $state({ char: '', grid: null })
  // A character holding 曾 or 會 is offered its UCV grid, read once the picker opens.
  $effect(() => {
    if (!picking || !asked || pickerGrid.char === asked) return
    const target = asked
    // A failed read (undefined) is not kept, so the picker opened again asks again.
    listGrid(target).then(grid => { if (asked === target && grid !== undefined) pickerGrid = { char: target, grid } })
  })
  const grid = $derived(pickerGrid.char === asked ? pickerGrid.grid : null)
  const cellOf = (row, col) => grid?.cells.find(cell => cell.row === row && cell.col === col)?.forms ?? []
  $effect(() => {
    if (!picking || whole || !asked || pickerDerived.char === asked) return
    const target = asked
    listDerivedForms(target).then(items => { if (asked === target) pickerDerived = { char: target, items } }, () => {})
  })
  let composing = $state(false), composeStart = $state(null), composeSeq = $state(0), templateChar = $state(null), composerEl = $state(null)
  let arranging = $state(false), expanded = $state(false), rowCap = $state(null), chipsWidth = $state(0)
  const MAX_COLLAPSED_ROWS = 3
  const MAX_INITIAL_GROUPS = 24
  let structureDialog = $state(null), arrangeBoard = $state(null), loadingArrange = $state(false), arrangeFailed = $state(false)
  async function openArrange() {
    if (disabled || loadingArrange) return
    if (arranging && structureDialog && arrangeBoard) return
    arrangeFailed = false
    loadingArrange = true
    try {
      // Every form the bar offers is on the board, its figures among them, beside the grapheme's.
      const extras = [current, chosen, ...formsIn(listed), ...added.map(f => f.char)].filter(Boolean)
      const [component, board] = await Promise.all([
        structureDialog ? Promise.resolve(structureDialog) : loadLazyComponent(() => import('./StructureDialog.svelte')),
        loadArrangeBoard(asked, extras, shapedIn(listed, asked), listed.apart ?? []),
      ])
      if (!component) return
      structureDialog = component
      arrangeBoard = board
    } catch {
      arrangeFailed = true
      return
    } finally {
      loadingArrange = false
    }
    arranging = true
  }
  const cropId = $derived(crop?.id ?? null)
  const unassigned = $derived(isUnassigned(crop))
  // Where choosing a form marks the crop at once, the crop keeps the bar of its character.
  const claimed = $derived(others ? null : readAs(crop))
  // The character chosen in place of the crop's own, where the bar before it offers none of its forms.
  let subject = $state(null)
  const whole = $derived(Boolean(unassigned || claimed || subject))
  // The character whose forms are asked for: the one chosen, the grapheme's the crop is read as, the crop's own, or
  // its grapheme's where it has none.
  const asked = $derived(subject ?? claimed?.char ?? (unassigned ? graphemeChar(crop) ?? '' : crop?.written_character ?? crop?.label ?? ''))
  const focal = $derived(subject ? [subject] : [crop?.source_label ?? null, crop?.label ?? null])
  const key = $derived(barKey(cropId, asked, whole, focal))
  // The 構形 each form stands under, by the form's text; a form the site knows no structure of has
  // none. The crop's character is named too, for its regional shapes.
  let structureOf = $state(new Map())
  const HAN = /^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u
  // The characters whose regional shapes are among a bar's forms.
  const shapedIn = (found, char) => found.shaped ? found.shaped.join('') : HAN.test(char) ? char : ''
  const graphemeOf = (found, char) => found?.head ?? found?.of ?? char ?? ''
  const stands = (names, known, of = shapedIn(listed, asked), grapheme = graphemeOf(listed, asked)) => standing(names, known, of, grapheme)
  const composed = (names, known = new Map(), of, grapheme) => stands(names, known, of, grapheme).catch(() => known)
  const formsIn = found => found.chips ?? [...found.members, ...found.variants, ...found.related]
  const { ready, listed } = $derived(listedOf(offered, key, asked, whole, subject))
  // The crop's own form: on a grapheme it is read as, the one of it the bar offers, or a form claimed on it that is none of
  // its character's.
  const own = $derived(formOf(crop))
  const character = $derived(crop?.written_character ?? crop?.label ?? '')
  const apart = $derived(!listed.bases?.has(own || character) && (!own || own === character || [...own][0] === character))
  const current = $derived(subject || claimed && apart ? '' : own)
  $effect(() => { if (!subject) unformed = !claimed ? false : ready ? apart : null })
  $effect(() => () => { unformed = false })
  // A character chosen among a whole grapheme's own leaves the bar as it stands. Another bar takes the place of the one it
  // follows, so what is under it does not move, and comes into view.
  const held = $state({ height: 0 })
  $effect(() => {
    if (subject) tick().then(() => root?.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }))
  })
  $effect(() => {
    const name = naming
    void cropId
    untrack(() => { if (!name) { subject = null; held.height = 0 } else if (!ready || listed.bases?.get(name) !== name) { held.height = Math.max(held.height, root?.offsetHeight ?? 0); subject = name } })
  })
  $effect(() => {
    const id = cropId, bar = key, char = asked, all = whole, focus = untrack(() => focal), own = untrack(() => current)
    attempt
    added = []; picking = false; pickerDerived = { char: '', items: [] }; pickerGrid = { char: '', grid: null }; query = ''; failed = false; composing = false; composeStart = null; templateChar = null; arranging = false; arrangeFailed = false; expanded = false; rowCap = null
    ;(all ? listGrapheme(char, focus) : listForms(char)).then(found => [found, false], () => [all ? null : { ...NO_FORMS, members: [{ char }] }, true])
      .then(async ([found, unread]) => {
        const read = found ? await composed([own, ...formsIn(found).map(form => form.char)], new Map(), shapedIn(found, char), graphemeOf(found, char)) : new Map()
        if (id !== cropId || bar !== key) return
        if (found) { structureOf = read; offered = { key: bar, ...found } }
        failed = unread
      })
  })
  // The character the forms stand around: the crop's own, or its grapheme's head.
  const written = $derived(listed.of ?? asked)
  // The grapheme's forms and related characters: its members, its variants, and its related characters, which
  // the picker holds for a whole grapheme.
  const forms = $derived(formsIn(listed).filter(form => !others || form.char !== current))
  // The bar: the grapheme's forms and related characters, the crop's own form when it is none of them
  // (a form drawn as the bare character keeps its regions), and what the picker added.
  const bar = $derived.by(() => {
    if (!ready && !subject) return []
    const chips = [...forms]
    const has = char => chips.some(chip => chip.char === char)
    if (current && !others && !has(current)) chips.push(listed.alike.find(form => form.char === current) ?? { char: current, script: '', lang: '' })
    for (const form of added) if (!has(form.char)) chips.push(form)
    for (const char of structureOf?.added ?? []) if ((!others || char !== current) && !has(char)) chips.push({ char, code_point: null, script: '', lang: '' })
    return chips
  })
  // The 構形 of the crop's own form, which Quick Review's bar leaves off.
  const ownStructure = $derived(structureOf.get(current) ?? null)
  const relatedChars = $derived(new Set(listed.chips ? [] : listed.related.map(form => form.char)))
  const me = $derived(signedInUser()?.id ?? null)
  // The 構形 the crop is said to be built as, and the one chosen here (`{ structure, label, target }`; with
  // no `target` the reader's own word is taken back).
  const built = $derived(builtAs(crop))
  const mineBuilt = $derived(me ? (crop?.structure?.values ?? []).find(value => value.by.includes(me)) : null)
  // The 構形 named under the bar: what the crop is built as, and the reader's own word while a form stands.
  const builtShown = $derived(built.length ? built : mineBuilt ? [mineBuilt] : [])
  const open = $derived(chosen && typeof chosen === 'object' ? chosen : null)
  // Whether the crop's current form or structure reflects an already-selected state (checked crop or explicit claim).
  const confirmed = $derived(!subject && !others && hasSelectedForm(crop) && Boolean(current || built.length))
  // Visually similar neighbours point to likely forms when the crop has no specific form of its grapheme yet.
  const graphemeHead = $derived(listed.head ?? listed.of ?? graphemeChar(crop))
  const hinted = $derived(Boolean(cropId && !outgrown && ready && bar.length > 1
    && needsFormHint(crop, graphemeHead, { unformed: Boolean(subject || (claimed && apart)) })))
  let alikeResult = $state({ id: null, result: null })
  let hoveredSimilar = $state(null)
  let preselectedFor = null, preselected = null
  $effect(() => {
    const id = cropId
    if (!hinted || !id || alikeResult.id === id) return
    similar(id).then(result => { if (cropId === id) alikeResult = { id, result } }, () => {})
  })
  const likely = $derived(hinted && alikeResult.id === cropId
    ? similarForms(alikeResult.result, bar.map(chip => chip.char), { alike: listed.alike }) : [])
  $effect(() => {
    const id = cropId
    if (others || disabled || subject || confirmed || !id || preselectedFor === id || chosen != null || built.length || !likely.length) return
    const pick = preselectForm(likely)
    preselectedFor = id
    if (pick) { preselected = pick; untrack(() => give(pick)) }
  })
  // A form chosen here for the reader from the old picture goes when the box moves off it.
  $effect(() => {
    if (outgrown && preselected && preselectedFor === cropId && chosen === preselected) { preselected = null; untrack(() => onchoose(null)) }
  })
  const barByChar = $derived(new Map(bar.map(chip => [chip.char, chip])))
  const barStructure = $derived(jiboStructureMap(bar, structureOf))
  const ownGroup = $derived((ownStructure?.part ?? ownStructure)?.id ?? barStructure.get(current)?.id ?? built[0]?.structure)
  const barGroups = $derived(groupForms(bar, { structureOf: barStructure, related: relatedChars, own: ownGroup, proposed }))
  // Default view shows attested structures only (always keeping selected/focal/similar forms) and caps
  // the collapsed Forms area to at most 3 visual rows without an inner scrollbar.
  const keepForms = $derived(new Set([...(listed.focal ?? []), current, typeof chosen === 'string' ? chosen : '', ...added.map(form => form.char), ...likely.map(item => item.char)].filter(Boolean)))
  const keepStructures = $derived(new Set([open?.structure, ...builtShown.map(value => value.structure)].filter(Boolean)))
  const keptGroupCount = $derived(barGroups.filter(group =>
    group.blocks.some(block => keepStructures.has(block.id) || block.forms.some(form => keepForms.has(form.char)))
  ).length)
  const folded = $derived(foldGroups(barGroups, {
    keep: keepForms,
    structures: keepStructures,
    attestedOnly: true,
    limit: 40,
    maxGroups: rowCap ?? MAX_INITIAL_GROUPS,
  }))
  const shownGroups = $derived(expanded ? barGroups : folded.shown)
  const hidden = $derived(chipsOf(folded.hidden).length)
  const hiddenStructures = $derived(folded.hidden.filter(group => group.label).length)
  // Reset row cap only when the underlying group list or container width changes (avoid flicker when toggling chips).
  $effect(() => {
    barGroups; chipsWidth
    rowCap = null
  })
  // Observe `.form-chips` width so resizing recalculates the 3-row cap cleanly.
  $effect(() => {
    const el = root?.querySelector('.form-chips')
    if (!el || typeof ResizeObserver === 'undefined') return
    let last = Math.round(el.getBoundingClientRect().width)
    const ro = new ResizeObserver(entries => {
      const next = Math.round(entries[0]?.contentRect?.width ?? 0)
      if (next > 0 && Math.abs(next - last) > 2) {
        last = next
        chipsWidth = next
      }
    })
    ro.observe(el)
    return () => ro.disconnect()
  })
  // Measure rendered rows when collapsed and shrink `rowCap` until `.form-chips` fits within 3 rows.
  $effect(() => {
    chipsWidth
    if (expanded) return
    const currentShown = folded.shown.length
    const minGroups = Math.max(1, keptGroupCount)
    if (currentShown <= minGroups) return
    const chipsEl = root?.querySelector('.form-chips')
    if (!chipsEl) return
    let cancelled = false
    tick().then(() => {
      if (cancelled || expanded) return
      const nodes = chipsEl.querySelectorAll('.form-chip, .copy-value')
      const items = []
      for (const node of nodes) {
        const rect = node.getBoundingClientRect()
        if (!rect.width && !rect.height) continue
        const groupEl = node.closest('.form-group[data-group-index]')
        const groupIndex = groupEl ? Number(groupEl.dataset.groupIndex) : null
        items.push({ top: rect.top, bottom: rect.bottom, groupIndex })
      }
      const { fitGroups } = measureRowFit(items, MAX_COLLAPSED_ROWS)
      if (fitGroups == null) return
      const nextCap = Math.max(minGroups, fitGroups)
      if (nextCap < currentShown && (rowCap == null || nextCap < rowCap)) rowCap = nextCap
    })
    return () => { cancelled = true }
  })
  const captioned = $derived(shownGroups.some(group => group.label))
  // The bar's forms in the order the number keys reach them.
  const ordered = $derived(chipsOf(shownGroups))
  const keyOf = $derived(new Map(ordered.slice(0, 10).map((form, i) => [form.char, '1234567890'[i]])))
  const q = $derived(query.trim().toUpperCase())
  const coveredIds = $derived(new Set(bar.map(chip => chip.ids).filter(Boolean)))
  const matches = item => (!q || item.char.toUpperCase().includes(q) || (item.code_point ?? '').includes(q)) && !bar.some(chip => chip.char === item.char) && !coveredIds.has(item.char)
  // A whole read lists its derived and UCV forms; otherwise the picker reads them once it opens.
  const derivedOptions = $derived(whole ? listed.derived : pickerDerived.char === asked ? pickerDerived.items : listed.derived)
  const sections = $derived([
    ...listed.chips ? [['related', t('chips.related'), listed.related]] : [],
    ['derived', t('chips.derived'), derivedOptions],
  ].map(([key, title, items]) => [key, title, items.filter(matches)]).filter(([, , items]) => items.length))
  const give = char => onchoose(char, baseOf(char, listed))
  function choose(char) { preselectedFor = crop?.id ?? null; preselected = null; if (char === chosen) onchoose(null); else give(char) }
  function leaveOpen(block) { preselectedFor = crop?.id ?? null; onchoose(open?.structure === block.id ? null : { structure: block.id, label: block.label, target: targets.get(block.id) }) }
  function chooseUnknownStructure() { preselectedFor = crop?.id ?? null; onchoose(open?.state === UNRESOLVED ? null : { structure: null, state: UNRESOLVED, label: null, target: { state: UNRESOLVED } }) }
  // The bar's 構形 a save can name, by id (kana 字母 groups are captions only, not editable 構形).
  const targets = $derived(new Map(barGroups.flatMap(group => group.blocks.filter(block => block.label && !block.id.startsWith('jibo:')).map(block => [block.id, structureTarget(group, block, structureOf, written)])).filter(([, target]) => target)))
  const blocks = $derived(barGroups.flatMap(group => group.blocks).filter(block => targets.has(block.id)))
  // Every 構形 of the grapheme offers a ？ chip for "this structure, exact form not recorded yet".
  const shapes = $derived(new Map(blocks.map(block => [block.id, { title: t('form.structureOnly.title', { structure: block.label }), chosen: open?.structure === block.id, current: !subject && !chosen && built.some(value => value.structure === block.id) }])))
  // Structure-level unknown ("grapheme known, structure and form unknown"): sits beside the 構形 blocks.
  const unknownStructure = $derived((ready || failed) ? {
    label: captioned ? t('form.structureUnknown.short') : '',
    title: t('form.structureUnknown.title'),
    chosen: open?.state === UNRESOLVED,
    current: !subject && !chosen && built.some(value => value.state === UNRESOLVED),
  } : null)
  // What the 構形 dialog lays out, and the bar reads again after it closes on a change.
  const arranged = $derived(bar)
  async function rearranged() {
    const id = crop?.id
    const found = await composed(arranged.map(form => form.char), structureOf)
    if (id === crop?.id) structureOf = found
  }
  async function add(item) {
    const id = crop?.id
    picking = false; query = ''; composing = false; composeStart = null; templateChar = null
    // Where choosing marks at once, the crop's own form, found by search, would mark nothing.
    if (others && item.char === current) return
    if (!bar.some(chip => chip.char === item.char)) {
      const read = await composed([item.char], structureOf)
      if (id !== crop?.id) return
      structureOf = read
      added = [...added, { char: item.char, code_point: item.code_point, script: item.script ?? '', lang: item.lang ?? '' }]
    }
    preselectedFor = id ?? null; preselected = null
    give(item.char)
  }
  export async function useDraft() { if (drafted?.ids) await add({ char: drafted.ids }) }
  const templates = $derived.by(() => {
    const seen = new Set()
    const out = []
    for (const form of bar) {
      if (!composable(form.char) || seen.has(form.char)) continue
      seen.add(form.char)
      const stands = structureOf.get(form.char)
      const useGroupLabel = !isFigure(form.char) && (isSeal(form.char) || !decomposable(form.char))
      const ids = isDescription(form.char) ? form.char : form.ids || (useGroupLabel ? (stands?.part ?? stands)?.label || '' : '')
      const start = isDescription(ids) ? ids : form.char
      // A description can start only from one, or from a character it may hold as a part.
      if (!isDescription(start) && !isComponent([...start][0])) continue
      out.push({ key: form.char, char: form.char, script: form.script ?? '', lang: form.lang ?? '', ids: isDescription(ids) ? ids : '', start, title: ids && ids !== form.char ? `${form.char} · ${ids}` : form.char })
    }
    return out
  })
  function openComposer(start = null) {
    if (disabled || !ready) return
    picking = false
    composing = true
    composeStart = start
    templateChar = null
    composeSeq += 1
    tick().then(() => composerEl?.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }))
  }
  function useTemplate(tpl) {
    templateChar = tpl.key
    composeStart = tpl.start
    composeSeq += 1
  }
  const composeFrom = start => openComposer(start)
  function chipCard(form) {
    const char = typeof form === 'string' ? form : form.char
    const lang = typeof form === 'string' ? '' : form.lang ?? ''
    const script = typeof form === 'string' ? '' : form.script ?? ''
    const oncompose = disabled || !ready ? null : composeFrom
    if (isDescription(char)) return { text: char, lang, oncompose }
    if (!composable(char)) return null
    const stands = structureOf.get(char)
    const text = form?.ids || (isFigure(char) ? '' : (stands?.part ?? stands)?.label || '')
    const meta = [form?.mj, form?.regions].filter(Boolean).join(' · ')
    return { text, char, script, lang, meta, oncompose }
  }
  // A derived option names how it was made: each substitution of its first route, as made, and a UCV
  // form its entry; a
  // registered figure names its sequence and its MJ figure; a regional shape names its regions.
  const optionTitle = item => item.routes?.length
    ? `${item.char}\n` + item.routes[0].map(sub => `${sub.was} → ${partName(sub.became)}`).join('\n') + (item.ucv ? `\nUCV ${item.ucv}` : '')
    : item.ucv ? `${item.char}\nUCV ${item.ucv}`
    : item.mj ? `${item.code_point}\n${item.mj}`
    : item.regions ? `${item.char}\n${item.regions}` : item.code_point ?? item.char
  // A registered figure on the bar names its MJ figure, and a regional shape its regions, since either
  // can look like the character itself.
  const chipTitle = char => { const form = bar.find(chip => chip.char === char); return form?.mj ? `${char} ${form.mj}` : form?.regions ? `${char} ${form.regions}`
    : proposed(char, structureOf.get(char)?.by) && structureOf.has(char) ? `${char} · ${t('chips.derived')}` : char }
  const similarTitle = item => {
    const structure = barStructure.get(item.char)
    const parts = [chipTitle(item.char)]
    if (structure?.label) parts.push((structure.part ?? structure).label)
    parts.push(`${t('similar.title')} ${item.count}/${item.total} (${item.topScore.toFixed(2)})`)
    return parts.join(' · ')
  }
  // 1–0 choose the bar's forms, as Quick Review's form bar does; / opens the form search.
  // A key typed into a field is the field's.
  function keydown(event) {
    if (disabled || event.defaultPrevented || isComposing(event) || event.metaKey || event.ctrlKey || event.altKey) return
    const dialog = [...document.querySelectorAll('dialog[open]')].at(-1)
    if (dialog ? !dialog.contains(root) : root.closest('dialog')) return
    // Escape closes the picker or composer, from its search too, before it can close the dialog.
    if (event.key === 'Escape' && picking) { event.preventDefault(); picking = false; query = ''; addButton?.focus(); return }
    if (event.key === 'Escape' && composing) { event.preventDefault(); composing = false; composeStart = null; templateChar = null; idsButton?.focus(); return }
    if (event.target.closest?.('input, textarea, select, [contenteditable="true"], .character-search, .ids-composer, .crop-viewport')) return
    if (event.key === ADD_FORM_KEY && ready && !picking) { event.preventDefault(); picking = true; return }
    const index = '1234567890'.indexOf(event.key)
    if (index >= 0 && ordered[index]) { event.preventDefault(); choose(ordered[index].char) }
  }
</script>

<svelte:window onkeydown={keydown} />

{#snippet formMore()}
      {#if hidden}
        <button type="button" class="form-more" aria-expanded={expanded} onclick={() => expanded = !expanded}>
          {#if expanded}
            <span aria-hidden="true">−</span> {t('graphemes.showLess')}
          {:else}
            <span>+{hidden} {t('chips.forms')}</span>{#if hiddenStructures}<small>· {t('chips.structure')} {hiddenStructures}</small>{/if}
          {/if}
        </button>
      {/if}
{/snippet}
{#snippet formActions()}
    <div class="form-actions">
      <button type="button" class="form-add" data-early bind:this={addButton} disabled={disabled || !ready} aria-expanded={picking} aria-keyshortcuts={ADD_FORM_KEY} aria-label={t('form.add')} title={`${t('form.add')} (${ADD_FORM_KEY})`} onclick={() => { picking = !picking; if (picking) composing = false }}><span>+⌕</span><kbd class="form-add-key" aria-hidden="true">{ADD_FORM_KEY}</kbd></button>
      <button type="button" class="form-add-ids" data-early bind:this={idsButton} disabled={disabled || !ready} aria-expanded={composing} aria-label={t('form.ids.compose')} title={t('form.ids.compose')} onclick={() => { if (composing) { composing = false; composeStart = null; templateChar = null } else openComposer(null) }}><span>+{t('form.ids.tag')}</span></button>
    </div>
{/snippet}

<div class="crop-form" bind:this={root} style:min-height={held.height ? held.height + 'px' : null}>
  {#if likely.length}
    <div class="form-similar" role="group" aria-label={t('similar.tab.similar')}>
      <span class="form-similar-label" aria-hidden="true">{t('similar.tab.similar')}</span>
      {#each likely as item (item.char)}
        {@const form = barByChar.get(item.char)}
        {@const shortcut = keyOf.get(item.char)}
        {@const cardInfo = chipCard(form ?? item.char)}
        <button type="button" class="form-similar-chip" class:chosen={chosen === item.char} class:confirmed={confirmed && current === item.char && chosen == null} class:current={current === item.char && chosen == null}
          {disabled} aria-pressed={chosen === item.char || (current === item.char && chosen == null)}
          aria-keyshortcuts={shortcut}
          title={similarTitle(item)} aria-label={similarTitle(item)}
          {@attach cardInfo ? idsCard(cardInfo.text, cardInfo) : idsCard('')}
          onclick={() => choose(item.char)}
          onpointerenter={() => hoveredSimilar = item.char} onpointerleave={() => { if (hoveredSimilar === item.char) hoveredSimilar = null }}
          onfocus={() => hoveredSimilar = item.char} onblur={() => { if (hoveredSimilar === item.char) hoveredSimilar = null }}>
          <FormText text={item.char} script={form?.script ?? ''} lang={form?.lang ?? ''} card={!cardInfo} /><small aria-hidden="true">{item.count}/{item.total}</small>{#if shortcut}<kbd aria-hidden="true">{shortcut}</kbd>{/if}
        </button>
      {/each}
    </div>
  {/if}
  <div class="form-row copyable" class:captioned class:tooled={!others}>
    <span class="form-label" aria-hidden="true">{t('chips.forms')}</span>
    {#if !ready && failed}<p class="form-unread" role="alert">{t('layers.readError')}<button type="button" class="quiet-link" onclick={() => attempt++}>{t('common.retry')}</button></p>{/if}
    {#if !others}
      <!-- The bar's controls share one line, so the forms under it take the whole width. -->
      <div class="form-tools">
        {@render formMore()}
      {#if me && bar.length}
        <button type="button" class="form-arrange" disabled={disabled || loadingArrange} aria-haspopup="dialog" aria-busy={loadingArrange || undefined} onclick={openArrange}>{t('structure.arrange')}</button>
        {#if arrangeFailed}<span class="form-arrange-error" role="alert">{t('layers.readError')}<button type="button" class="quiet-link" onclick={openArrange}>{t('common.retry')}</button></span>{/if}
      {/if}
        {@render formActions()}
      </div>
    {/if}
    <FormChips groups={shownGroups} open={shapes} onopen={leaveOpen} unknown={unknownStructure} onunknown={chooseUnknownStructure} {chosen} {current} {confirmed} linked={hoveredSimilar} {disabled} label={whole && !current ? t('corpus.assign.label') : t('quiz.forms.label', { char: written })} title={chipTitle} card={chipCard} oncompose={disabled || !ready ? null : composeFrom} onchoose={choose}>
      {#if !others}<CopyValue value={open ? open.label ?? written : chosen ?? (current || (unassigned ? '' : subject ?? written))} />{/if}
    </FormChips>
    {#if others}{@render formActions()}{/if}
  </div>
  {#if others && ownStructure}
    <div class="form-own"><span class="form-own-label">{t('chips.structure')}</span><span><IdsLabel text={(ownStructure.part ?? ownStructure).label} />{#if proposed(current, ownStructure.by)}<sup title={t('chips.derived')}>*</sup>{/if}</span></div>
  {/if}
  {#if builtShown.length && !others && !subject}
    <div class="form-built" class:dropped={open && !open.target}><span class="form-own-label">{t('chips.structure')}</span>
      {#each builtShown as value, i (value.structure ?? value.state)}{#if i} / {/if}{#if value.structure}<IdsLabel text={value.label} />{:else}<span class="form-built-state">{t('form.structureUnknown')}</span>{/if}{/each}
      {#if mineBuilt}<button type="button" class="form-drop" {disabled} aria-pressed={Boolean(open && !open.target)} onclick={() => onchoose(open && !open.target ? null : { structure: null, label: null, target: null })}
        aria-label={mineBuilt.structure ? t('form.structureOnly.remove', { structure: mineBuilt.label }) : t('form.structureUnknown.remove')} title={mineBuilt.structure ? t('form.structureOnly.remove', { structure: mineBuilt.label }) : t('form.structureUnknown.remove')}>×</button>{/if}
    </div>
  {/if}
  {#if others && hidden}<div class="form-arrange-row">{@render formMore()}</div>{/if}
  {#if arranging && structureDialog && arrangeBoard}
    {@const StructureDialog = structureDialog}
    <StructureDialog of={arrangeBoard.grapheme || written} grapheme={arrangeBoard.grapheme || asked} initialOrder={arrangeBoard.order}
      forms={arrangeBoard.forms} known={arrangeBoard.known}
      read={(names, known) => standing(names, known, shapedIn(listed, asked), arrangeBoard.grapheme || asked)}
      current={open ? current : chosen ?? current}
      close={() => { arranging = false; arrangeBoard = null }}
      onupdate={liveKnown => { if (liveKnown) structureOf = mergeStanding(structureOf, liveKnown) }}
      changed={rearranged} />
  {/if}
  {#if picking}
    <div class="form-picker" role="dialog" aria-label={t('form.add')}>
      <CharacterSearch compact codePoints autofocus bind:value={query} label={t('form.add')} placeholder={t('search.placeholder')} onselect={add} />
      {#if (grid && !q) || sections.length || (blocks.length && !q)}
        <div class="form-picker-body">
          {#if grid && !q}
            <div class="form-section">
              <span class="form-section-title">UCV {grid.ucv}</span>
              <div class="ucv-grid" role="group" aria-label={`UCV ${grid.ucv}`} style:--cols={grid.cols.length}>
                <span></span>
                {#each grid.cols as col (col)}<span class="ucv-col" lang="zh-Hant">{col}</span>{/each}
                {#each grid.rows as row (row)}
                  <span class="ucv-row" lang="zh-Hant">{row}</span>
                  {#each grid.cols as col (col)}
                    <div class="ucv-cell">
                      {#each cellOf(row, col) as form (form.text)}
                        {@const selected = typeof chosen === 'string' ? form.text === chosen : hasSelectedForm(crop) && form.text === own}
                        <button type="button" class="form-option" class:chosen={selected} aria-pressed={selected} {disabled} title={`${form.text}\nUCV ${grid.ucv} · ${row} · ${col}${form.mj ? ` · ${form.mj}` : ''}`}
                          onclick={() => form.text === chosen ? choose(form.text) : add({ char: form.text, code_point: null, script: 'han', lang: '' })}>
                          <FormText text={form.text} script="han" />{#if form.mj}<small>{form.mj}</small>{/if}
                        </button>
                      {/each}
                    </div>
                  {/each}
                {/each}
              </div>
            </div>
          {/if}
          {#each sections as [key, title, items] (key)}
            <div class="form-section">
              <span class="form-section-title">{title}</span>
              <div class="form-options">
                {#each items as item (item.char)}
                  <button type="button" class="form-option" {disabled} title={optionTitle(item)} onclick={() => add(item)}>
                    <FormText text={item.char} script={item.script} lang={item.lang} />{#if item.mj}<small>{item.mj}</small>{:else if item.encoded !== false && item.code_point}<small>{item.code_point}</small>{:else if item.regions}<small>{item.regions}</small>{:else if item.ucv}<small>UCV {item.ucv}</small>{/if}
                  </button>
                {/each}
              </div>
            </div>
          {/each}
          {#if blocks.length && !q}
            <div class="form-section">
              <span class="form-section-title">{t('form.structureOnly')}</span>
              <div class="form-options">
                {#each blocks as block (block.id)}
                  {@const structureSelected = open?.structure === block.id || shapes.get(block.id)?.current}
                  <button type="button" class="form-option form-structure" class:chosen={structureSelected} {disabled} aria-pressed={structureSelected}
                    title={t('form.structureOnly.title', { structure: block.label })} onclick={() => { picking = false; leaveOpen(block) }}><span lang="zh">{block.label}</span></button>
                {/each}
              </div>
            </div>
          {/if}
        </div>
      {/if}
      <button type="button" class="form-compose" {disabled} onclick={() => openComposer(query.trim() || null)}>{t('form.ids.compose')}</button>
      {#if failed}<p class="form-note" role="status">{t('layers.readError')}</p>{/if}
    </div>
  {/if}
  {#if composing}
    <div class="form-composer" role="dialog" aria-label={t('form.ids.compose')} bind:this={composerEl}>
      <div class="composer-head">
        <span class="form-section-title">{t('form.ids.compose')}</span>
        <button type="button" class="composer-close" aria-label={t('structure.close')} title={t('structure.close')} onclick={() => { composing = false; composeStart = null; templateChar = null; idsButton?.focus() }}>×</button>
      </div>
      {#if templates.length}
        <div class="composer-templates" role="group" aria-label={t('form.ids.templates')}>
          <span class="form-section-title">{t('form.ids.templates')}</span>
          <div class="composer-template-chips">
            {#each templates as tpl (tpl.key)}
              <button type="button" class="composer-template" class:active={templateChar === tpl.key} aria-pressed={templateChar === tpl.key} {disabled}
                title={tpl.title} onclick={() => useTemplate(tpl)}>
                <FormText text={tpl.char} script={tpl.script} lang={tpl.lang} />{#if tpl.ids && tpl.ids !== tpl.char}<small lang="zh">{tpl.ids}</small>{/if}
              </button>
            {/each}
          </div>
        </div>
      {/if}
      {#key composeSeq}
        <LazyIdsComposer {disabled} start={composeStart ?? (typeof chosen === 'string' ? chosen : current)} char={written} onuse={char => add({ char })} onedit={state => drafted = state} />
      {/key}
    </div>
  {/if}
</div>

<style>
  .crop-form{scroll-margin:180px 0 120px;display:flex;flex-direction:column;gap:10px;margin:0 0 16px}
  .form-similar{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}
  .form-similar-label{font-size:11px;color:var(--muted);margin-right:2px}
  .form-similar-chip{display:inline-flex;align-items:baseline;gap:5px;padding:3px 9px;font-size:19px;line-height:1.2;font-family:var(--char-font);background:var(--surface-subtle)}
  .form-similar-chip:not(:disabled):hover{border-color:var(--accent)}
  .form-similar-chip.current:not(.confirmed){border-color:var(--line-strong);background:var(--surface)}
  .form-similar-chip.confirmed,.form-similar-chip.chosen{border:2px solid var(--accent);padding:2px 8px;background:var(--accent-light)}
  .form-similar-chip small{font-family:ui-monospace,monospace;font-size:10px;color:var(--muted);font-variant-numeric:tabular-nums}
  .form-similar-chip kbd{font-family:ui-monospace,monospace;font-size:9px;color:var(--muted)}
  @media(max-width:700px){.form-similar-chip{font-size:17px;padding:5px 8px}.form-similar-chip.chosen,.form-similar-chip.confirmed{padding:4px 7px}.form-similar-chip kbd{display:none}}
  @media(hover:none) and (pointer:coarse){.form-similar-chip kbd{display:none}}
  .form-row{display:flex;gap:12px;align-items:flex-start}
  .form-label{flex:none;font-size:12px;line-height:1.4;color:var(--muted);padding-top:8px}
  .form-row.captioned .form-label{padding-top:26px}
  .form-row :global(.copy-value){align-self:center}
  /* A caption stands above each group's chips: the controls beside them keep to the chips' line. */
  .form-row.captioned .form-actions{margin-top:20px}
  .form-row.captioned :global(.copy-value){align-self:flex-end;margin-bottom:8px}
  .form-row.tooled{display:grid;grid-template-columns:auto minmax(0,1fr);gap:8px 12px}
  .form-row.tooled .form-label{padding-top:10px}
  .form-row.tooled .form-actions{margin:0 0 0 auto}
  .form-row.tooled > :global(.form-chips),.form-row.tooled > .form-unread{grid-column:2}
  .form-tools{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;min-width:0}
  .form-tools .form-arrange{align-self:center}
  .form-actions{flex:none;display:inline-flex;align-items:stretch;gap:6px}
  .form-own{display:flex;align-items:baseline;gap:8px;font-size:14px;line-height:22px}
  .form-own sup{font-size:11px;line-height:1;color:var(--muted);margin-left:2px}
  .form-own-label{font-size:11px;color:var(--muted)}
  .crop-form :global(.form-chips){flex:1 1 0}
  .form-unread{display:flex;flex-wrap:wrap;gap:2px 10px;align-items:baseline;align-self:center;margin:0;font-size:12px;color:var(--muted)}
  .form-more{display:inline-flex;align-items:baseline;gap:6px;padding:3px 10px;font-size:12px;line-height:1.4;border:1px dashed var(--line-strong);border-radius:6px;background:var(--surface-subtle);color:var(--ink-soft);font-variant-numeric:tabular-nums}
  .form-more:hover{border-color:var(--accent);border-style:solid;color:var(--accent);background:var(--accent-light)}
  .form-more small{font-size:11px;color:var(--muted)}
  .form-more:hover small{color:var(--accent)}
  .form-add{flex:none;display:inline-flex;align-items:baseline;gap:5px;min-width:40px;min-height:36px;padding:4px 10px;font-size:20px;line-height:1.2;color:var(--muted);border-style:dashed}
  .form-add-key{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:9px;color:var(--muted)}
  @media(hover:none) and (pointer:coarse){.form-add-key{display:none}}
  @media(max-width:700px){.form-add-key{display:none}}
  .form-add[aria-expanded="true"],.form-add-ids[aria-expanded="true"]{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .form-add-ids{flex:none;display:inline-flex;align-items:center;justify-content:center;min-height:36px;padding:4px 10px;
    font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:12px;font-weight:600;letter-spacing:.03em;line-height:1.2;
    color:var(--muted);border-style:dashed}
  .form-add-ids:not(:disabled):hover{color:var(--accent);border-color:var(--accent)}
  .form-picker,.form-composer{display:flex;flex-direction:column;gap:12px;padding:12px;border:1px solid var(--line);border-radius:10px;background:var(--surface)}
  .form-picker-body{display:flex;flex-direction:column;gap:12px;max-block-size:min(260px,34dvh);overflow-y:auto;overscroll-behavior:contain}
  .composer-head{display:flex;align-items:center;justify-content:space-between;gap:8px}
  .composer-close{border:0;background:transparent;color:var(--muted);padding:2px 6px;font-size:18px;line-height:1;border-radius:5px}
  .composer-close:hover{color:var(--ink);background:var(--surface-subtle)}
  .composer-templates{display:flex;flex-direction:column;gap:6px}
  .composer-template-chips{display:flex;flex-wrap:wrap;gap:6px;max-height:132px;overflow:auto}
  .composer-template{display:inline-flex;align-items:baseline;gap:5px;padding:3px 9px;font-size:18px;line-height:1.2;
    font-family:var(--char-font);background:var(--surface-subtle)}
  .composer-template small{font-size:12px;color:var(--muted)}
  .composer-template:not(:disabled):hover{border-color:var(--accent)}
  .composer-template.active{border-color:var(--accent);background:var(--accent-light)}
  .form-picker :global(.character-search){width:100%;min-width:0}
  .form-built{display:flex;align-items:baseline;gap:8px;font-size:14px;line-height:22px}
  .form-drop{border:0;background:transparent;color:var(--muted);padding:0 2px;font-size:15px;line-height:1}
  .form-drop:not(:disabled):hover{color:var(--wrong)}
  .form-built.dropped :global(.ids-label),.form-built.dropped .form-built-state{text-decoration:line-through;color:var(--muted)}
  .form-built-state{color:var(--muted)}
  .form-option.form-structure{font-family:var(--char-font);font-size:15px;border-style:dashed}
  .form-section{display:flex;flex-direction:column;gap:6px}
  .form-section-title{font-size:11px;color:var(--muted)}
  .ucv-grid{display:grid;grid-template-columns:auto repeat(var(--cols),minmax(0,1fr));gap:4px 6px;align-items:stretch}
  .ucv-col{font-family:var(--char-font);font-size:15px;color:var(--muted);text-align:center;padding-bottom:2px;border-bottom:1px solid var(--line)}
  .ucv-row{font-family:var(--char-font);font-size:13px;color:var(--muted);align-self:center;white-space:nowrap;padding-right:2px}
  .ucv-cell{display:flex;flex-wrap:wrap;gap:4px;align-content:flex-start;min-height:44px;padding:3px;border:1px dashed var(--line);border-radius:6px}
  .ucv-cell .form-option{font-size:19px;padding:3px 7px}
  .ucv-cell .form-option.chosen{border-color:var(--accent);background:var(--accent-light)}
  .form-options{display:flex;flex-wrap:wrap;gap:6px}
  .form-option{display:inline-flex;flex-direction:column;align-items:center;gap:2px;min-width:44px;padding:5px 9px;font-size:21px;line-height:1.2;
    font-family:var(--char-font)}
  .form-option small{font-family:ui-monospace,monospace;font-size:9px;color:var(--muted)}
  .form-option:not(:disabled):hover{border-color:var(--accent)}
  .form-compose{align-self:flex-start;font-size:13px;padding:4px 10px}
  .form-note{margin:0;font-size:11px;color:var(--muted)}
  .form-arrange-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px}
  .form-arrange{border:0;background:transparent;color:var(--accent);padding:0;font:inherit;font-size:12px;text-align:left;
    text-decoration:underline;text-underline-offset:3px;align-self:flex-start;line-height:1.4}
  .form-arrange:not(:disabled):hover{color:var(--ink)}
  .form-arrange[aria-busy="true"]{opacity:.6;cursor:wait}
  .form-arrange-error{display:inline-flex;align-items:baseline;gap:8px;font-size:12px;color:var(--wrong)}
</style>
