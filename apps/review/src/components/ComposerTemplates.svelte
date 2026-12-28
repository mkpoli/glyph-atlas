<script>
  // The forms a description can start from (`composerTemplates`), over the composer: each writes its own
  // description into it.
  import FormText from './FormText.svelte'
  import { t } from '../lib/i18n.svelte.js'
  let { templates = [], active = null, disabled = false, onpick } = $props()
</script>

{#if templates.length}
  <div class="composer-templates" role="group" aria-label={t('form.ids.templates')}>
    <span class="composer-templates-title">{t('form.ids.templates')}</span>
    <div class="composer-template-chips">
      {#each templates as tpl (tpl.key)}
        <button type="button" class="composer-template" class:active={active === tpl.key} aria-pressed={active === tpl.key} {disabled}
          title={tpl.title} onclick={() => onpick(tpl)}>
          <FormText text={tpl.char} script={tpl.script} lang={tpl.lang} />{#if tpl.ids && tpl.ids !== tpl.char}<small lang="zh">{tpl.ids}</small>{/if}
        </button>
      {/each}
    </div>
  </div>
{/if}

<style>
  .composer-templates{display:flex;flex-direction:column;gap:6px}
  .composer-templates-title{font-size:11px;color:var(--muted)}
  .composer-template-chips{display:flex;flex-wrap:wrap;gap:6px;max-height:132px;overflow:auto}
  .composer-template{display:inline-flex;align-items:baseline;gap:5px;padding:3px 9px;font-size:18px;line-height:1.2;
    font-family:var(--char-font);background:var(--surface-subtle)}
  .composer-template small{font-size:12px;color:var(--muted)}
  .composer-template:not(:disabled):hover{border-color:var(--accent)}
  .composer-template.active{border-color:var(--accent);background:var(--accent-light)}
</style>
