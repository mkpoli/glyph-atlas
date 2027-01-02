<script>
  import ScriptLegend from './ScriptLegend.svelte'
  import { chronologyAddress } from '../lib/chronology.js'
  import { compareAddress } from '../lib/compare.js'
  import ZiLink from './ZiLink.svelte'
  import RareLink from './RareLink.svelte'
  import IrgLink from './IrgLink.svelte'
  import Cite from './Cite.svelte'
  import { characterEntry } from '$worker/citation.ts'
  import { labelParts } from '$worker/graphemeLabel.ts'
  import ReferenceGlyph from './ReferenceGlyph.svelte'
  import ScriptLine from './ScriptLine.svelte'
  import ScriptText from './ScriptText.svelte'
  import FormText from './FormText.svelte'
  import IdsLabel from './IdsLabel.svelte'
  import OriginText from './OriginText.svelte'
  import { matchesLabel } from '../lib/layers.js'
  import { isDescription } from '../lib/ids.js'
  import { decomposable } from '../lib/decompose.js'
  import { idsCard } from '../lib/idsCard.js'
  import { longTian, shortTian, tianSelector } from '../lib/tian.js'
  import { arrangeable, arrangeFormsOfCard, cardStructures, groupsFromStanding, layouts, proposed, standing } from '../lib/structures.js'
  import { cardBarForms } from '../lib/cropForms.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { loadLazyComponent } from '../lib/lazyComponent.js'
  import { signedInUser } from '../lib/session.svelte.js'
  import { page } from '$app/state'
  import { t, withText, formatNumber, localize } from '../lib/i18n.svelte.js'
  import { characterAddress, formAddress, graphemeAddress, slug } from '../lib/addresses.js'
  import { roundAddress } from '../lib/reviewRounds.js'
  import { runAddress } from '../lib/ngrams.js'
  import { originTitle } from '../lib/origin.js'
  import { familyCodeSet } from '../lib/forms.js'
  import { cardTiers, inferred, isHan, isSeal, structureForms } from '../lib/cardTiers.js'
  import { partName } from '../lib/partFigures.js'
  import { buildIdsMap, buildStructureMap, idsKeyOf, sortFormList } from '../lib/formSort.js'
  import { formCountState } from '../lib/formCount.js'
  import { stored, remember } from '../lib/client.js'
  import { groupByJibo } from '../lib/kanaJibo.js'
  // `narrowed` is the style group, order and years the gallery is shown with, which the pages of the
  // grapheme and of its forms keep.
  let { card = null, expand = $bindable('none'), structure = null, form = null, narrowed = {}, onreview = null, onstructures = null, onstructure = null } = $props()
  // The page is the grapheme's or the one character's, and the chip of it is marked rather than linked.
  const whole = $derived(expand === 'grapheme')
  const { members, seals, variants, grapheme, writers, sharedWriters, writes, selfGrapheme, shared, written, related, figures, described } = $derived(cardTiers(card))
  const kanaGroups = $derived(groupByJibo(members))
  const hasHan = $derived(members.some(member => isHan(member.char)))
  // The forms the grapheme's bar offers beside the card's own, with the characters whose regional
  // shapes are among them: registered figures and shapes the card does not name.
  let barRead = $state.raw({ card: null, chips: [], shaped: [], owners: [] })
  $effect(() => {
    const current = card
    if (!current || !hasHan) { barRead = { card: null, chips: [], shaped: [], owners: [] }; return }
    let live = true, timer = null, attempts = 0
    const read = () => cardBarForms(current).then(found => {
      if (!live) return
      barRead = { card: current, chips: found.chips, shaped: found.shaped, owners: found.owners }
      if (found.retry && attempts < 2) { attempts += 1; timer = setTimeout(read, 1500 * attempts) }
    }, () => {
      if (live && attempts < 2) { attempts += 1; timer = setTimeout(read, 1500 * attempts) }
    })
    read()
    return () => { live = false; clearTimeout(timer) }
  })
  const barChips = $derived(barRead.card === card ? barRead.chips : [])
  const barShaped = $derived(barRead.card === card ? barRead.shaped : [])
  const barOwners = $derived(barRead.card === card ? barRead.owners : [])
  // What the gallery shows, cited: the grapheme, or the one form. A widening to variants has no address of
  // its own to cite.
  const compareTarget = $derived.by(() => {
    if (structure?.id) return { kind: 'structure', id: structure.id, grapheme: card.code_point || grapheme?.code_point || '' }
    if (form?.id) return { kind: 'described', id: form.id, grapheme: form.grapheme || card.code_point || '' }
    if (whole && (grapheme?.code_point || card.code_point)) return { kind: 'grapheme', codePoint: grapheme?.code_point || card.code_point }
    return card.code_point ? { kind: 'form', codePoint: card.code_point } : null
  })
  const entry = $derived(!structure && !form && card?.code_point && expand !== 'variants' ? characterEntry(whole ? 'grapheme' : 'form', card) : null)
  // The Forms family this character is clustered in, by its grapheme or its own code point; none, no link.
  let clustered = $state(null)
  $effect(() => { if (page.data.forms) familyCodeSet().then(codes => { clustered = codes }) })
  const formsFamily = $derived([card?.grapheme?.code_point, card?.code_point].find(code => code && clustered?.has(code)))
  // Every relation of kanji-variants.tsv in the reader's language; one the table gains later reads as its id.
  const RELATION_NAMES = {
    variant: () => t('chips.relation.variant'), equivalent: () => t('chips.relation.equivalent'),
    overlap: () => t('chips.relation.overlap'), semantic: () => t('chips.relation.semantic'),
    'specialized-semantic': () => t('chips.relation.specializedSemantic'), z: () => t('chips.relation.z'),
    simplified: () => t('chips.relation.simplified'), shinjitai: () => t('chips.relation.shinjitai'),
    regional: () => t('chips.relation.regional'), shuowen: () => t('chips.relation.shuowen'),
    reduction: () => t('chips.relation.reduction'), compatibility: () => t('chips.relation.compatibility'),
    borrowed: () => t('chips.relation.borrowed'), substitute: () => t('chips.relation.substitute'),
    'non-cognate': () => t('chips.relation.nonCognate'), spoofing: () => t('chips.relation.spoofing'),
  }
  // A small seal pair reads from the card's side: the seal character on a Han card, and on a seal
  // card the Han character Unicode gives as its modern equivalent.
  const relationName = (relation, v) => relation === 'small-seal'
    ? t(isSeal(v?.char) ? 'chips.relation.smallSeal' : 'chips.relation.sealEquivalent')
    : RELATION_NAMES[relation]?.() ?? relation
  // A pair's relations, each once, with the sources that state it.
  const relationsOf = v => {
    const by = new Map()
    for (const r of v.relations) by.set(r.relation, new Set([...(by.get(r.relation) ?? []), r.source]))
    return [...by].map(([relation, sources]) => ({ relation, name: relationName(relation, v), sources: [...sources] }))
  }
  const relationTitle = v => [`${v.char} ${v.code_point}`, ...(sharedWriters.has(v.code_point) ? [shareLabel(v)] : []),
    ...relationsOf(v).map(r => `${r.name}: ${r.sources.join(', ')}`),
    ...(inferred(v) ? [t('chips.derived'), ...v.relations.map(r => r.detail)] : [])].join('\n')
  // A chip names one relation, the most specific a pair has; its title lists them all with their sources.
  const RELATION_RANK = ['simplified', 'shinjitai', 'regional', 'shuowen', 'reduction', 'compatibility', 'small-seal', 'z',
    'variant', 'equivalent', 'specialized-semantic', 'overlap', 'semantic', 'borrowed', 'substitute', 'non-cognate', 'spoofing']
  const rank = relation => (RELATION_RANK.indexOf(relation) + RELATION_RANK.length + 1) % (RELATION_RANK.length + 1)
  const mainRelation = v => relationsOf(v).sort((a, b) => rank(a.relation) - rank(b.relation))[0]?.name ?? ''
  // A derived chip's evidence, after the word that marks it: each route it came by, each substitution
  // as made with its count of contexts and the pairs behind it with their sources; a part written as
  // a registered figure has neither.
  const derivedTitle = v => `${v.char} · ${t('chips.derived')}\n` + (v.routes ?? []).map(route => route.map(s =>
    [`${s.was} → ${partName(s.became)}${s.count ? ` · ${s.count}` : ''}`, ...s.pairs.map(p => `${p.a} ${p.b} ${p.sources.join(', ')}`)].join('\n')).join('\n+ ')).join('\n\n')
  // A small seal character of the grapheme names the Han character that makes it one and the source.
  const sealTitle = v => [`${v.char} ${v.code_point}`, ...(grapheme.evidence ?? []).flatMap(source => (source.edges ?? [])
    .filter(edge => edge.role === 'seal' && edge.b === v.char).map(edge => `${t('chips.relation.smallSeal')}: ${edge.a} · ${source.id}`)),
    ...(glyphCount(v) ? [glyphCount(v)] : [])].join('\n')
  const crops = v => formCountState(v).total
  // What a chip's number counts: the crops filed under it here and the corpus glyphs recorded for it,
  // with how many of them are checked and how many wait for a correction.
  const glyphCount = v => {
    const { total, checked, flagged } = formCountState(v)
    if (!total) return undefined
    return [checked > 0 ? t('chips.glyphsChecked', { count: total, checked }) : t('explore.meta.glyphs', { count: total }),
      ...flagged ? [`${t('state.flagged')} ${formatNumber(flagged)}`] : []].join(' · ')
  }
  const shareLabel = v => writers.has(v.code_point) ? t('chips.alsoOther') : t('chips.alsoWritten', { char: card.char })
  // The 構形 of the grapheme's 字体, each with the characters and described forms that share it (峰 and
  // 峯 are two, 說 and 説 one, and ⿰月兊 sits with 脫), its small seal characters last in theirs and
  // marked as proposed (𾲟 with 臭). A name with no structure, and a site that knows none yet, shows no row,
  // except to a signed-in reader, who can arrange any of the grapheme's forms.
  const composable = list => [...new Set(list.map(v => v.char).filter(arrangeable))]
  const extraDescribed = $derived(form && ![...described, ...figures].some(v => v.form === form.id)
    ? [{ char: form.form, code_point: null, form: form.id, scheme: form.scheme, count: 0, corpus_count: 0 }] : [])
  const extraForms = $derived.by(() => {
    const seen = new Set([...members, ...seals, ...written, ...described, ...figures, ...extraDescribed, ...related, ...writes].map(v => v.char))
    return barChips.filter(chip => chip?.char && !seen.has(chip.char) && seen.add(chip.char)).map(chip => {
      const count = { count: chip.count ?? 0, corpus_count: chip.corpus_count ?? 0, checked_count: chip.checked_count ?? 0, flagged_count: chip.flagged_count ?? 0 }
      if (isFigure(chip.char)) return { kind: 'figure', key: `f:${chip.char}`, item: { ...chip, ...count } }
      if (isDescription(chip.char)) return { kind: 'described', key: `d:${chip.char}`, item: { ...chip, ...count, form: chip.form ?? null } }
      return { kind: 'written', key: `w:${chip.code_point ?? chip.char}`, item: { ...chip, ...count, script: chip.script ?? '', relations: [], widens: false } }
    })
  })
  const extraItems = $derived(extraForms.map(entry => entry.item))
  const forms = $derived([...structureForms({ members, written, figures, described, seals, related }), ...extraItems])
  const composedList = $derived(composable(forms).slice(0, 48))
  const composedOf = $derived(composedList.join(''))
  // The forms shown when arranging 構形: the grapheme's 字体 and its related characters.
  const arrangeBoard = $derived(arrangeFormsOfCard(card, extraItems))
  // The row and its board read as a crop's form bar does: a regional shape of the card's character stands
  // under its 構形.
  const shapedOf = $derived(/^[\p{Script=Han}\u{323B0}-\u{3347F}]$/u.test(card?.char ?? '') ? card.char : '')
  const shapeOwners = $derived([...new Set([...shapedOf, ...barShaped, ...barOwners])].join(''))
  const arrangeRead = (names, known) => standing(names, known, shapeOwners, grapheme?.char || card?.char || '')
  const composedNames = $derived(composed.reduce((n, group) => n + group.chars.length, 0))
  function applyLiveStructures(liveKnown, liveOrder = null) {
    if (!liveKnown?.size) return
    const names = [...new Set([...composedList, ...(liveKnown.added ?? [])])]
    composed = groupsFromStanding(liveKnown, names, liveOrder)
  }
  // The last answer stays until the next one arrives, so the rows below do not jump while it loads.
  // A structure chip filters the gallery to that structure; choosing the active one again shows the
  // whole gallery. A signed-in reader opens the 構形 to arrange them, and the row is read again once they have.
  let composed = $state([]), twins = $state([]), arranging = $state(false), arrangedTimes = $state(0)
  let structureDialog = $state(null), loadingArrange = $state(false), arrangeFailed = $state(false)
  function selectStructure(choice) {
    onstructure?.(structure?.id === choice.id ? null : choice)
  }
  async function openArrange() {
    if (loadingArrange) return
    if (arranging && structureDialog) return
    arrangeFailed = false
    if (!structureDialog) {
      loadingArrange = true
      try {
        const component = await loadLazyComponent(() => import('./StructureDialog.svelte'))
        if (!component) return
        structureDialog = component
      } catch {
        arrangeFailed = true
        return
      } finally {
        loadingArrange = false
      }
    }
    arranging = true
  }
  // The derived forms are drawn once the list is open, since each drawing is a request.
  let derivedOpen = $state(false)
  const VALID_FORMS_SORTS = new Set(['crops', 'ids', 'structure'])
  const initialFormsSort = stored('atlas.formsSort', 'crops')
  let formsSort = $state(VALID_FORMS_SORTS.has(initialFormsSort) ? initialFormsSort : 'crops')
  function setFormsSort(mode) { formsSort = mode; remember('atlas.formsSort', mode) }
  const idsMap = $derived(buildIdsMap(composed, twins, cardChar))
  const idsTextOf = item => (idsKeyOf(item, idsMap) || '').split('\0').at(-1) || ''
  const structureMap = $derived(buildStructureMap(composed, twins, cardChar))
  const effectiveFormsSort = $derived(formsSort === 'structure' && !composed.length ? 'crops' : formsSort)
  const unifiedForms = $derived(sortFormList([
    ...members.flatMap(v => [
      { kind: 'member', key: `m:${v.code_point}`, item: v },
      ...(v.char === shortTian ? figures.map(f => ({ kind: 'figure', key: `f:${f.char}`, item: f })) : []),
    ]),
    ...extraForms,
    ...written.map(v => ({ kind: 'written', key: `w:${v.code_point}`, item: v })),
    ...[...described, ...extraDescribed].map(v => ({ kind: 'described', key: `d:${v.form ?? v.char}`, item: v })),
    ...seals.map(v => ({ kind: 'seal', key: `s:${v.code_point}`, item: v })),
  ], effectiveFormsSort, idsMap, entry => crops(entry.item), entry => entry.item, structureMap))
  const canSortForms = $derived(unifiedForms.length > 1 && (composed.length > 0 || described.length > 0 || extraForms.length > 0))
  const cardChar = $derived(card?.char)
  $effect(() => {
    cardChar
    arranging = false
    arrangeFailed = false
  })
  $effect(() => {
    onstructures?.({ items: composed, twins })
  })
  $effect(() => {
    const chars = composedOf, char = cardChar, headChar = grapheme?.char || cardChar, of = shapeOwners
    void arrangedTimes
    if (!chars) { composed = []; twins = []; return }
    let live = true
    cardStructures(char, chars, headChar, of).then(found => { if (live) { composed = found.items; twins = found.twins } }, () => { if (live) { composed = []; twins = [] } })
    return () => { live = false }
  })
  // The words this character is cited as writing (decision 0004), each with the other spellings cited
  // for it: characters that write the same word, kept out of the variant tiers and the widening. A card
  // cached before the word tables existed has no `words`; it reads as none.
  const words = $derived({ items: [], sources: {}, ...card?.words })
  const wordCrops = w => w.spellings.find(s => s.current)?.sources.find(s => s.source === 'atlas-ledger')
  // One line per source: a 振り仮名 row names the reading it counts, since 抔 is counted under など and なと.
  const spellingTitle = s => s.spelling + '\n' + s.sources.map(c => [c.ruby ? `${c.source} ${c.ruby}` : c.source,
    c.documents ? t('chips.documents', { count: c.documents }) : ''].filter(Boolean).join(' · ')).join('\n')
  // Outside the unified ideographs' main block a character may be missing from the reader's fonts or
  // look like another (a compatibility ideograph, a Kangxi radical), so it shows its code point too.
  const named = v => { const p = v.char.codePointAt(0); return !(p >= 0x4e00 && p <= 0x9fff) }
</script>

{#snippet arrangeControls()}
  {#if signedInUser()}<button type="button" class="arrange" aria-haspopup="dialog" aria-busy={loadingArrange || undefined} disabled={loadingArrange} onclick={() => openArrange()}>{t('structure.arrange')}</button>{/if}
  {#if arrangeFailed}<span class="arrange-error" role="alert">{t('layers.readError')}<button type="button" class="quiet-link" onclick={() => openArrange()}>{t('common.retry')}</button></span>{/if}
{/snippet}

{#snippet layoutNode(part, s)}
  <span class="layout" class:current={structure?.id === part.id}><button type="button" class="structure-select" aria-pressed={structure?.id === part.id} onclick={() => selectStructure({ id: part.id, label: part.label })}><IdsLabel text={part.label} /></button>{@render sharing(part.chars, s)}<ZiLink character={part.label} compact />{#each part.children ?? [] as child (child.id)}{@render layoutNode(child, s)}{/each}</span>
{/snippet}

{#snippet sharing(names, group)}
  {#if names.length}<span class="sharing">{#each names as name (name)}{#if composedNames > 1}{#if isDescription(name)}<FormText text={name} tag={false} />{:else}<ScriptText text={name} lang="zh" titled={false} />{/if}{/if}{#if proposed(name, group.claimed?.[name])}<sup class="derived-mark" title="{name} · {t('chips.derived')}">*</sup>{/if}{/each}</span>{/if}
{/snippet}

{#snippet formCount(v)}
  {@const state = formCountState(v)}
  {#if state.total}
    {#if state.done}<span class="checked">{formatNumber(state.total)}</span>{:else}{formatNumber(state.total)}{/if}
    <span class="count-tip" aria-hidden="true"><span class:checked={state.checked}>{formatNumber(state.checked)}</span>{#if state.flagged}<span class="count-sep">·</span><span class="flagged">{formatNumber(state.flagged)}</span>{/if}<span class="count-sep">/</span>{formatNumber(state.total)}</span>
  {/if}
{/snippet}

{#snippet memberGlyph(member)}
  <ReferenceGlyph char={member.char} code_point={member.code_point} script={member.script} size="md" showCodePoint={isSeal(member.char) || twins.includes(member.char)} />
  {#if crops(member)}<small class="use">{@render formCount(member)}</small>{/if}
{/snippet}

{#snippet head()}<ScriptText {...labelParts(grapheme.char)} titled={false} />{#if crops(grapheme)}<small>{@render formCount(grapheme)}</small>{/if}{/snippet}

{#snippet choice(member)}
  {@const title = isSeal(member.char) ? sealTitle(member) : glyphCount(member)}
  {@const cardAttach = decomposable(member.char) ? idsCard(idsTextOf(member), { char: member.char, script: member.script || 'han', lang: 'zh' }) : idsCard('')}
  <div class="member-choice">{#if !whole && !structure && !form && member.code_point === card.code_point}<span class="member" aria-current="page" tabindex={crops(member) ? 0 : undefined} {title} {@attach cardAttach}>{@render memberGlyph(member)}</span><ZiLink character={member.char} compact /><RareLink character={member.char} grapheme={grapheme?.char} compact /><IrgLink candidates={card.irg} compact />
    {:else}<a class="member" href={localize(characterAddress(member.code_point, narrowed))} {title}
      aria-label={glyphCount(member) ? `${t('chips.showCharacter', { char: member.char })} · ${glyphCount(member)}`
        : t('chips.showCharacter', { char: member.char })} {@attach cardAttach}>{@render memberGlyph(member)}</a>{/if}</div>
{/snippet}

{#if card}
  <div class="character-layers" aria-label={t('chips.layers.label')}>
    {#if (selfGrapheme || whole) && grapheme?.code_point || writes.length}
      <div class="layer-row">
        <span class="layer-label">{t('chips.grapheme')}</span>
        <div class="variant-chips">
          {#if (selfGrapheme || whole) && grapheme?.code_point}
            <div class="member-choice">{#if whole && !structure && !form}<span class="variant" aria-current="page" tabindex={crops(grapheme) ? 0 : undefined} title={glyphCount(grapheme)} aria-label={glyphCount(grapheme) ? `${grapheme.char} · ${glyphCount(grapheme)}` : undefined}>{@render head()}</span><ZiLink character={grapheme.char} compact /><RareLink character={grapheme.char} compact />
              {:else}<a class="variant" href={localize(graphemeAddress(grapheme.code_point, grapheme.char, narrowed))} title={glyphCount(grapheme)} aria-label={glyphCount(grapheme) ? `${grapheme.char} · ${glyphCount(grapheme)}` : undefined}>{@render head()}</a>{/if}</div>
          {/if}
          {#each writes as v (v.code_point)}
            <a class="variant" href={localize(graphemeAddress(v.code_point, v.char))} title={glyphCount(v) ? `${shareLabel(v)}\n${glyphCount(v)}` : shareLabel(v)}><ScriptText {...labelParts(v.char)} titled={false} />{#if shared}<small class="share">{t('chips.shared')}</small>{/if}{#if crops(v)}<small>{@render formCount(v)}</small>{/if}</a>
          {/each}
        </div>
      </div>
    {/if}
    {#if composed.length || (!kanaGroups && signedInUser() && composedList.length)}
      <div class="layer-row">
        <span class="layer-label">{t('chips.structure')}</span>
        <div class="variant-chips">
          {#each composed as s (s.id)}
            {@const { own, folded } = layouts(s)}
            <span class="variant structure" class:active={structure?.id === s.id}><button type="button" class="structure-select" aria-pressed={structure?.id === s.id} onclick={() => selectStructure({ id: s.id, label: s.label })}><IdsLabel text={s.label} /></button>{@render sharing(own, s)}<ZiLink character={s.label} compact />{#each folded as part (part.id)}{@render layoutNode(part, s)}{/each}</span>
          {/each}
          {@render arrangeControls()}
        </div>
      </div>
    {/if}
    {#if kanaGroups}
      <div class="layer-row">
        <span class="layer-label">{t('chips.jibo')}</span>
        <div class="variant-chips">
          {#each kanaGroups.filter(g => g.label) as group (group.id)}
            <span class="variant structure" class:active={structure?.id === group.id}><button type="button" class="structure-select" aria-pressed={structure?.id === group.id} onclick={() => selectStructure({ id: group.id, label: group.label })}><ScriptText text={group.label} script="han" lang="zh" titled={false} /></button><span class="sharing">{#each group.items as m (m.code_point)}<ScriptText text={m.char} script={m.script} titled={false} />{/each}</span></span>
          {/each}
          {#if !composed.length}{@render arrangeControls()}{/if}
        </div>
      </div>
    {/if}
    {#if arranging && structureDialog}
      {@const StructureDialog = structureDialog}
      <StructureDialog of={card.char} grapheme={arrangeBoard.grapheme || card.char} initialOrder={composed.map(s => s.id)} forms={arrangeBoard.forms} read={arrangeRead} current={card.char} close={() => { arranging = false }} onupdate={applyLiveStructures} changed={() => arrangedTimes++} />
    {/if}
    <div class="layer-row">
      <div class="layer-label forms-label">
        <span>{t('chips.forms')}</span>
        {#if canSortForms}
          <div class="forms-sort" role="group" aria-label={t('chips.formsSort.label')}>
            <button type="button" aria-pressed={effectiveFormsSort === 'crops'} onclick={() => setFormsSort('crops')}>{t('chips.formsSort.crops')}</button>
            <button type="button" aria-pressed={effectiveFormsSort === 'ids'} onclick={() => setFormsSort('ids')}>{t('chips.formsSort.ids')}</button>
            {#if composed.length}
              <button type="button" aria-pressed={effectiveFormsSort === 'structure'} onclick={() => setFormsSort('structure')}>{t('chips.formsSort.structure')}</button>
            {/if}
          </div>
        {/if}
      </div>
      <div class="character-members">
        {#each unifiedForms as entry (entry.key)}
          {#if entry.kind === 'member' || entry.kind === 'seal'}
            {@render choice(entry.item)}
          {:else if entry.kind === 'figure'}
            {@const v = entry.item}
            {@const current = Boolean(v.form && form?.id === v.form)}
            {@const label = v.char === longTian ? tianSelector : v.mj ?? ''}
            {@const figureTitle = [v.mj ? `${v.char} ${v.mj}` : '', glyphCount(v)].filter(Boolean).join(' · ') || undefined}
            {@const figureAria = glyphCount(v) ? `${v.char}${label ? ` ${label}` : ''} · ${glyphCount(v)}` : undefined}
            <svelte:element this={v.form && !current ? 'a' : 'span'} class="member figure-choice"
              aria-current={current ? 'page' : undefined}
              aria-label={figureAria}
              href={v.form && !current ? localize(formAddress(v.form, grapheme?.code_point, {}, v.char)) : undefined}
              title={figureTitle}
              {@attach idsCard(idsTextOf(v), { char: v.char })}>
              <ReferenceGlyph char={v.char} />{#if label}<small class="use">{label}</small>{/if}
              {#if crops(v)}<small class="use">{@render formCount(v)}</small>{/if}
            </svelte:element>
          {:else if entry.kind === 'written'}
            {@const v = entry.item}
            <a class="variant" href={localize(characterAddress(v.code_point))} title={glyphCount(v) ? `${relationTitle(v)}\n${glyphCount(v)}` : relationTitle(v)}
              {@attach decomposable(v.char) ? idsCard(idsTextOf(v), { char: v.char, script: v.script || 'han', lang: 'zh' }) : idsCard('')}><ScriptText text={v.char} script={v.script} lang="zh" titled={false} />{#if named(v)}<small class="code">{v.code_point}</small>{/if}{#if sharedWriters.has(v.code_point)}<small class="share">{t('chips.shared')}</small>{/if}<small>{#if !v.widens}{mainRelation(v)}{#if crops(v)}{' · '}{/if}{/if}{@render formCount(v)}</small></a>
          {:else if entry.kind === 'described'}
            {@const v = entry.item}
            {@const title = v.regions ? `${v.char} · ${v.regions}` : glyphCount(v) ?? v.char}
            {#if v.form && form?.id === v.form}
              <span class="variant" aria-current="page" tabindex={crops(v) ? 0 : undefined} {title}><FormText text={v.char} script={v.script} lang={v.lang} />{#if crops(v)}<small>{@render formCount(v)}</small>{/if}</span>
            {:else if v.form}
              <a class="variant" href={localize(formAddress(v.form, grapheme?.code_point, {}, v.char))} {title}><FormText text={v.char} script={v.script} lang={v.lang} />{#if crops(v)}<small>{@render formCount(v)}</small>{/if}</a>
            {:else}
              <span class="variant unencoded" {title}><FormText text={v.char} script={v.script} lang={v.lang} />{#if crops(v)}<small>{@render formCount(v)}</small>{/if}</span>
            {/if}
            <ZiLink character={v.char} compact />
          {/if}
        {/each}
        {#if variants.derived.length}
          <details class="derived" bind:open={derivedOpen}>
            <summary>{t('chips.derived')} <small>{formatNumber(variants.derived.length)}</small></summary>
            {#if derivedOpen}<div class="variant-chips">
              {#each variants.derived as v (v.code_point ?? v.char)}
                {#if v.code_point}
                  <a class="variant" href={localize(characterAddress(v.code_point))} title={glyphCount(v) ? `${derivedTitle(v)}\n${glyphCount(v)}` : derivedTitle(v)}><ScriptText text={v.char} script={v.script} lang="zh" titled={false} /><sup class="derived-mark" aria-hidden="true">*</sup>{#if named(v)}<small class="code">{v.code_point}</small>{/if}{#if crops(v)}<small>{@render formCount(v)}</small>{/if}</a>
                {:else}
                  <span class="variant unencoded" title={derivedTitle(v)}><span class="derived-form" title="" {@attach idsCard(v.char, { lang: 'zh' })}><ScriptText text={v.char} script={v.script} lang="zh" titled={false} /></span><sup class="derived-mark" aria-hidden="true">*</sup></span>
                {/if}
              {/each}
            </div>{/if}
          </details>
        {/if}
      </div>
    </div>
    {#if related.length}
      <div class="layer-row">
        <span class="layer-label">{t('chips.related')}</span>
        <div class="variant-chips">
          {#each related as v (v.code_point)}
            <a class="variant" href={localize(characterAddress(v.code_point))} title={glyphCount(v) ? `${relationTitle(v)}\n${glyphCount(v)}` : relationTitle(v)}><ScriptText text={v.char} script={v.script} lang="zh" titled={false} />{#if inferred(v)}<sup class="derived-mark" aria-hidden="true">*</sup>{/if}{#if named(v)}<small class="code">{v.code_point}</small>{/if}<small>{mainRelation(v)}{#if crops(v)}{' · '}{@render formCount(v)}{/if}</small></a>
          {/each}
        </div>
      </div>
    {/if}
    {#if variants.items.length || variants.related.length || variants.derived.length}
      {#if variants.items.length && !whole}<button class="chip chip-action include-variants" class:active={expand === 'variants'} aria-pressed={expand === 'variants'}
        onclick={() => expand = expand === 'variants' ? 'none' : 'variants'}>{t('chips.includeVariants')}{#if variants.items.some(crops)} <small>{formatNumber(variants.items.reduce((n, v) => n + crops(v), 0))}</small>{/if}</button>{/if}
      <details class="variant-sources">
        <summary>{t('chips.variantSources')}: {Object.keys(variants.sources).join(' · ')}</summary>
        <ul>{#each Object.entries(variants.sources) as [id, citation] (id)}<li><b>{id}</b> {citation}</li>{/each}</ul>
      </details>
    {/if}
    {#each words.items as w, i (w.id)}
      {@const crops = wordCrops(w)}
      <div class="layer-row">
        <span class="layer-label">{#if !i}{t('chips.words')}{/if}</span>
        <div class="variant-chips">
          <span class="word-reading" title={w.class}><ScriptText text={w.reading} titled={false} /></span>
          {#if crops}
            <span class="word-crops" title={t('chips.documents', { count: crops.documents })}>{t('chips.wordCrops', { count: crops.occurrences })}</span>
          {/if}
          {#each w.spellings.filter(s => !s.current) as s (s.spelling)}
            <a class="variant" href={localize(s.code_point ? characterAddress(s.code_point) : runAddress(s.spelling))} title={spellingTitle(s)}><ScriptText text={s.spelling} titled={false} /></a>
          {/each}
        </div>
      </div>
    {/each}
    {#if words.items.length}
      <details class="variant-sources">
        <summary>{t('chips.variantSources')}: {Object.keys(words.sources).join(' · ')}</summary>
        <ul>{#each Object.entries(words.sources) as [id, citation] (id)}<li><b>{id}</b> {citation}</li>{/each}</ul>
      </details>
    {/if}
    <div class="layer-legend"><ScriptLegend /></div>
    <div class="layer-row forms-row">
      <span class="layer-label">{t('chips.glyphs')}</span>
      <span>{#if form}<FormText text={form.form} />{:else if whole}<ScriptLine line={{ ...withText('cite.label.grapheme', 'char', { char: card.char, codePoint: card.code_point }), ...labelParts(card.char) }} />{:else}<ScriptText text={card.char} script={card.script} />{/if}</span>
      {#if !whole && !members.some(m => m.code_point === card.code_point) && !seals.some(m => m.code_point === card.code_point)}<ZiLink character={card.char} compact />{/if}
      {#if formsFamily}<a class="forms-link" href={localize('/forms/' + slug(formsFamily))}>{t('nav.forms')} →</a>{/if}
      {#if card.code_point}<a class="forms-link" href={localize(chronologyAddress(card.code_point, { scope: whole ? 'grapheme' : '' }))}>{t('nav.chronology')} →</a>{/if}
      {#if compareTarget}<a class="forms-link" href={localize(compareAddress(compareTarget))}>{t('nav.compare')} →</a>{/if}
      {#if grapheme?.code_point}<a class="forms-link" href={localize(roundAddress(grapheme.code_point))}>{t('nav.quickReview')} →</a>{/if}
      <a class="forms-link" href={localize('/hierarchy')}>{t('hierarchy.title')} →</a>
      {#if entry}<Cite {entry} class="cite-link" />{/if}
      {#if !whole && card.candidates?.known && matchesLabel(card.candidates)}<small>{matchesLabel(card.candidates)}</small>{/if}
    </div>
    <!-- What a character is made from is the character's own, so a grapheme's page leaves it to its forms'. -->
    {#if !whole && (card.ligature || card.jibo?.length || card.origin?.length || card.derived?.length || card.expansions?.some(o => o.key !== 'grapheme') || onreview)}
      <div class="layer-chips">
        {#if card.ligature}<span class="chip">{#each card.ligature.components as c, i (i)}{#if i}{' + '}{/if}<ScriptText text={c.char} script={c.script} />{/each}</span>{/if}
        {#if card.jibo?.length}<span class="chip">字母{#each card.jibo as j, i (i)}{' '}<ScriptText text={j.char} />{/each}</span>{/if}
        {#if card.origin?.length}<span class="chip chip-origin" title={originTitle(card.origin)}>{t('origin.label')} <OriginText origin={card.origin} titled={false} /></span>{/if}
        {#each (card.expansions ?? []).filter(o => o.key !== 'grapheme') as option (option.key)}
          <button class="chip chip-action" class:active={expand === option.key}
            onclick={() => expand = expand === option.key ? 'none' : option.key}>{option.label} <small>{formatNumber(option.count)}</small></button>
        {/each}
        {#if onreview}<button class="chip chip-action" onclick={() => onreview(card)}>{t('chips.review')}</button>{/if}
      </div>
    {/if}
  </div>
{/if}

<style>
  .character-layers{padding:20px 0;border-bottom:1px solid var(--line);display:grid;gap:12px}
  /* A label sits on the first line of chips, however many lines a row wraps to. */
  .layer-row{display:flex;align-items:flex-start;gap:16px;flex-wrap:wrap}
  .layer-label{font-size:11px;color:var(--muted);min-width:76px;line-height:43px}
  .forms-label{display:flex;flex-direction:column;align-items:flex-start;gap:4px;padding-top:4px;line-height:1.25;width:76px;flex-shrink:0}
  .forms-sort{display:inline-flex;flex-direction:column;width:100%;border:1px solid var(--line);border-radius:6px;overflow:hidden;background:var(--surface)}
  .forms-sort button{border:0;background:transparent;padding:2px 6px;font-size:10px;line-height:1.4;color:var(--muted);text-align:left;white-space:nowrap;cursor:pointer}
  .forms-sort button+button{border-top:1px solid var(--line)}
  .forms-sort button[aria-pressed='true']{background:var(--accent-light);color:var(--accent);font-weight:500}
  .forms-sort button:focus-visible{outline:2px solid var(--focus-ring);outline-offset:-2px}
  @media(max-width:600px){.forms-label{flex-direction:row;align-items:center;gap:8px;padding-top:0;width:100%}.forms-sort{flex-direction:row;width:auto}.forms-sort button+button{border-top:0;border-left:1px solid var(--line)}}
  .layer-legend{padding-left:92px}
  @media(max-width:600px){.layer-legend{padding-left:0}}
  .character-members{display:flex;flex-wrap:wrap;align-items:flex-start;gap:8px;flex:1}
  .variant-chips .variant, .character-members > .variant{min-height:43px;box-sizing:border-box;align-items:center}
  .member-choice{display:flex;flex-direction:column;align-items:center;gap:4px}
  .member{position:relative;display:flex;align-items:center;gap:10px;padding:8px 12px;border:1px solid var(--line);border-radius:7px;background:transparent}
  span.figure-choice{cursor:help}
  .figure-choice:focus-visible{outline:2px solid var(--focus-ring)}
  .figure-choice:hover,a.member:hover{border-color:var(--line-strong)}
  .member .use{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .checked{color:light-dark(#2e6b4c,var(--good));font-weight:500}.flagged{color:var(--wrong);font-weight:500}.count-sep{margin:0 2px}
  .count-tip{position:absolute;bottom:calc(100% + 5px);left:50%;transform:translateX(-50%) translateY(2px);opacity:0;pointer-events:none;white-space:nowrap;z-index:20;padding:2px 7px;border:1px solid var(--line-strong);border-radius:6px;background:var(--surface);color:light-dark(#52504a,var(--muted));font-size:11px;line-height:1.4;font-weight:400;font-variant-numeric:tabular-nums;box-shadow:0 2px 8px rgb(0 0 0 / 12%);transition:opacity 120ms ease,transform 120ms ease}
  :is(.member,.variant):is(:hover,:focus-visible,:global(:has(:focus-visible))) .count-tip{opacity:1;transform:translateX(-50%) translateY(0)}
  :is(.member,.variant):is(:global([data-card-above]),:global(:has([data-card-above]))) .count-tip{top:calc(100% + 5px);bottom:auto}
  @media(prefers-reduced-motion:reduce){.count-tip{transition:none}}
  .variant small{font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .active,.member[aria-current],.variant[aria-current]{color:var(--accent);border-color:var(--accent);background:var(--accent-light)}
  .forms-row{font-size:12px;color:var(--muted);align-items:center}
  .forms-row .layer-label{line-height:normal}
  .forms-row small{margin-left:auto}
  .forms-link{color:var(--accent);text-decoration:none}.forms-link:hover{text-decoration:underline}
  .forms-row :global(.cite-link){border:0;background:none;padding:0;font-size:inherit;color:var(--accent)}.forms-row :global(.cite-link:hover){text-decoration:underline}
  .layer-chips{margin:0}
  .variant-chips{display:flex;flex-wrap:wrap;gap:6px;flex:1}
  .variant-chips:has(> .arrange:first-child){min-height:43px}
  .variant{position:relative;display:inline-flex;align-items:baseline;gap:6px;padding:4px 10px;border:1px solid var(--line);border-radius:7px;color:var(--ink);text-decoration:none;font-size:22px;line-height:1.2}
  .variant:hover{border-color:var(--accent)}
  /* A derived chip is a prediction: a small mark after the character says so; a form no character
     has is set smaller, as its sequence is longer than a character. */
  .derived-form{cursor:help;border-radius:3px}.derived-form:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
  .derived-mark{font-size:11px;color:var(--muted);margin-left:-4px;align-self:flex-start}
  .sharing .derived-mark{margin-left:1px}
  .variant.unencoded :global(.script-text){font-size:15px}
  .variant.unencoded:hover{border-color:var(--accent)}
  .derived{flex-basis:100%}
  .derived summary{cursor:pointer;width:fit-content;font-size:12px;color:var(--muted)}
  .derived summary small{font-variant-numeric:tabular-nums}
  .derived[open] summary{margin-bottom:6px}
  .variant.structure{font-size:15px}
  .structure-select{border:0;background:transparent;color:inherit;padding:0;font:inherit;line-height:inherit;cursor:pointer;text-align:left;text-decoration:none}
  .variant.structure > .structure-select:focus-visible{outline:none}
  .variant.structure:has(> .structure-select:focus-visible){outline:3px solid var(--focus-ring);outline-offset:3px}
  .layout > .structure-select:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px;border-radius:3px}
  .layout{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:6px;padding-left:8px;border-left:1px solid var(--line)}
  .layout.current{color:var(--accent);font-weight:500}
  .variant.structure:hover{border-color:var(--line-strong)}
  .variant.structure.active:hover{border-color:var(--accent)}
  .arrange{align-self:center;border:0;background:transparent;color:var(--accent);padding:0 4px;font-size:12px;text-decoration:underline;text-underline-offset:3px}
  .arrange:not(:disabled):hover{color:var(--ink)}
  .arrange:disabled{opacity:.6;cursor:wait}
  .arrange-error{display:inline-flex;align-items:baseline;gap:8px;align-self:center;font-size:12px;color:var(--wrong)}
  .variant.structure .sharing :global(.ids-form){margin-inline:4px 0}
  .variant small.share{color:var(--accent)}
  .word-crops{font-size:12px;color:var(--muted);align-self:center}
  .word-reading{font-size:15px;align-self:center;margin-right:4px}
  .variant .code{font-family:"GenZui Sans",ui-monospace,monospace;font-size:10px}
  .include-variants{justify-self:start;margin-left:92px}
  @media(max-width:600px){.include-variants{margin-left:0}}
  .variant-sources{margin:0;padding-left:92px;font-size:11px;color:var(--muted)}
  .variant-sources summary{cursor:pointer;width:fit-content}
  .variant-sources ul{margin:6px 0 0;padding-left:16px;display:grid;gap:3px;overflow-wrap:anywhere}
  .variant-sources b{font-weight:500;color:var(--ink)}
  @media(max-width:600px){.variant-sources{padding-left:0}}
</style>
