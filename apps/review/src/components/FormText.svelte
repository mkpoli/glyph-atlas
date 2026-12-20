<script>
  // A form as the picker and the form bar show it: a character in its script's colour, or a shape
  // Unicode lacks, named by its ideographic description sequence and marked as one, which `ScriptText`
  // draws in the colour of Han. Pointing at it opens its card (`IdsCard`); the empty title keeps
  // the title of what it stands in from showing over that. `stacked` sets the tag under the form, as a
  // card's label; `lang` the language whose fonts draw it (a regional shape); `inline` a form that is one
  // part of a larger control, which opens no card for it.
  import ScriptText from './ScriptText.svelte'
  import { isDescription } from '../lib/ids.js'
  import { isFigure } from '../lib/mjFigures.js'
  import { decomposable } from '../lib/decompose.js'
  import { idsCard } from '../lib/idsCard.js'
  import { t } from '../lib/i18n.svelte.js'
  let { text = '', ids = '', script = '', lang = '', stacked = false, inline = false, card = true, tag = true } = $props()
  const described = $derived(isDescription(text))
  const figured = $derived(!described && isFigure(text))
  const decomposableChar = $derived(!described && !figured && card && decomposable(text))
</script>

{#if described}
  <span class="ids-form" class:stacked title="" {@attach idsCard(card ? text : '', { lang, inline })}><ScriptText {text} script="han" {lang} titled={false} />{#if tag}<small class="ids-tag">{t('form.ids.tag')}</small>{/if}</span>
{:else if figured}
  <span class="figure-form" title="" {@attach card ? idsCard(ids, { char: text, script: script || 'han', lang, inline }) : idsCard('')}><ScriptText {text} {script} {lang} titled={false} /></span>
{:else if decomposableChar}
  <span class="char-form" title="" {@attach idsCard(ids, { char: text, script: script || 'han', lang, inline })}><ScriptText {text} {script} {lang} titled={false} /></span>
{:else}
  <ScriptText {text} {script} {lang} />
{/if}

<style>
  .ids-form{display:inline-flex;align-items:baseline;gap:4px}
  .ids-form:global([role=button]),.figure-form:global([role=button]),.char-form:global([role=button]){cursor:help;border-radius:3px}
  .ids-form:focus-visible,.figure-form:focus-visible,.char-form:focus-visible{outline:2px solid var(--focus-ring);outline-offset:2px}
  .ids-form.stacked{flex-direction:column;align-items:center;gap:2px}
  .stacked :global(.ids-drawing){width:1.9rem;height:1.9rem}
  .ids-form :global(.ids-text){font-size:0.8em;letter-spacing:-0.02em}
  .ids-tag{font-family:ui-monospace,monospace;font-size:9px;letter-spacing:0.04em;color:var(--muted);border:1px solid var(--line);border-radius:3px;padding:0 3px}
</style>
