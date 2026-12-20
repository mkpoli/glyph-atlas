<script>
  import Seo from '$components/Seo.svelte'
  import LinkMark from '$components/LinkMark.svelte'
  import ViewSwitch from '$components/ViewSwitch.svelte'
  import { t, around, locale, localize } from '$lib/i18n.svelte.js'
  const REPO = 'https://github.com/mkpoli/glyph-atlas'
  const dataLicence = $derived(around('footer.data', 'license'))
  const codeLicence = $derived(around('footer.code', 'license'))
</script>

<Seo title={t('about.title')} description={t('about.intro')} />

<article class="about">
  <div class="about-head">
    <h1>{t('about.title')}</h1>
    <ViewSwitch active="about" label={t('about.title')} items={[{ id: 'about', path: '/about', label: t('about.title') }, { id: 'timeline', path: '/timeline', label: t('timeline.title') }, { id: 'changelog', path: '/changelog', label: t('changelog.title') }]} />
  </div>
  <p class="about-intro">{t('about.intro')}</p>

  <blockquote class="about-epigraph">
    <div class="epigraph-source" lang="lzh">
      <p>夫文字之盛，自生民以來，倉頡造字，四海異俗，各有其書。或圓或方，或繁或簡，非一人所生，亦非一邦之物也。其形萬變，其用殊異，因時易制，古今遞襲，更替不斷，正俗互引，紛然莫可殫紀，何其宏富焉！</p>
      <p>欲格其實，窮其義，究其源，明其道者，必先遍覽其跡，博攷其體，參稽古今，互證異同，然後庶幾得察其幽微，尋其脈絡矣。今盍盡集天下萬世之所書，旁搜衆證，網羅古今，比勘校讎，以爲廣觀乎？</p>
    </div>
    {#if locale() !== 'lzh'}
      <div class="epigraph-translation">
        <p>{t('about.epigraph.p1')}</p>
        <p>{t('about.epigraph.p2')}</p>
      </div>
    {/if}
  </blockquote>

  <section>
    <h2>{t('about.records.title')}</h2>
    <p>{t('about.records.body')}</p>
  </section>

  <section>
    <h2>{t('about.licensing.title')}</h2>
    <p>{dataLicence[0]}<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="license noopener" target="_blank"><LinkMark name="cc" />CC BY-SA 4.0</a>{dataLicence[1]} · {t('footer.images')}</p>
    <p>{codeLicence[0]}<a href={`${REPO}/blob/main/LICENSE`} rel="noopener" target="_blank"><LinkMark name="code" />MIT</a>{codeLicence[1]}</p>
  </section>

  <section>
    <h2>{t('about.links.title')}</h2>
    <ul class="about-links">
      <li><a href={localize('/stemma')}>{t('stemma.title')}</a></li>
      <li><a href={localize('/hierarchy')}>{t('hierarchy.title')}</a></li>
      <li><a href={localize('/datasets')}>{t('datasets.title')}</a></li>
      <li><a href={`${localize('/datasets')}#api`}>{t('datasets.api.title')}</a></li>
      <li><a href={localize('/ranking')}>{t('ranking.title')}</a></li>
      <li><a href={localize('/timeline')}>{t('timeline.title')}</a></li>
      <li><a href={localize('/changelog')}>{t('changelog.title')}</a></li>
      <li><a href={localize('/blog')}>{t('blog.title')}</a></li>
      <li><a href={localize('/roadmap')}>{t('roadmap.title')}</a></li>
      <li><a href={localize('/design')}>{t('nav.design')}</a></li>
      <li><a href={localize('/privacy')}><LinkMark name="privacy" />{t('footer.privacy')}</a></li>
      <li><a href={localize('/contact')}>{t('contact.title')}</a></li>
      <li><a href={REPO} rel="noopener" target="_blank"><LinkMark name="github" />GitHub ↗</a></li>
    </ul>
  </section>
</article>

<style>
  .about { max-width: 720px; margin: auto; padding: 40px 20px 64px; font-size: 14px; line-height: 1.7; }
  .about-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px 20px; }
  .about h1 { font-size: 30px; font-weight: 500; letter-spacing: -.6px; }
  .about-intro { color: var(--muted); margin: 6px 0 12px; }
  .about-epigraph { margin: 20px 0 24px; padding: 18px 22px; border-inline-start: 3px solid var(--line-strong); background: var(--surface); border-radius: 0 10px 10px 0; }
  .epigraph-source { font-family: var(--char-font); font-size: 15.5px; line-height: 1.9; color: var(--ink); }
  .epigraph-translation { margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--line); font-size: 13.5px; line-height: 1.75; color: var(--muted); }
  .about-epigraph p { margin: 0; }
  .about-epigraph p + p { margin-top: 10px; }
  .about h2 { font-size: 16px; font-weight: 600; margin: 28px 0 8px; }
  .about p + p { margin-top: 10px; }
  .about a { text-decoration: underline; text-underline-offset: 2px; }
  .about-links { list-style: none; padding: 0; margin: 12px 0 0; display: flex; flex-wrap: wrap; gap: 8px; }
  .about-links a { display: inline-flex; align-items: center; padding: 7px 13px; border: 1px solid var(--line); background: var(--surface); border-radius: 8px; text-decoration: none; font-weight: 500; }
  .about-links a:hover { border-color: var(--line-hover); }
</style>
