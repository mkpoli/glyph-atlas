<script>
  import Seo from '$components/Seo.svelte'
  import LinkMark from '$components/LinkMark.svelte'
  import { t, around, localize } from '$lib/i18n.svelte.js'
  const REPO = 'https://github.com/mkpoli/glyph-atlas'
  const dataLicence = $derived(around('footer.data', 'license'))
  const codeLicence = $derived(around('footer.code', 'license'))
</script>

<Seo title={t('about.title')} description={t('about.intro')} />

<article class="about">
  <h1>{t('about.title')}</h1>
  <p class="about-intro">{t('about.intro')}</p>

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
  .about h1 { font-size: 30px; font-weight: 500; letter-spacing: -.6px; }
  .about-intro { color: var(--muted); margin: 6px 0 12px; }
  .about h2 { font-size: 16px; font-weight: 600; margin: 28px 0 8px; }
  .about p + p { margin-top: 10px; }
  .about a { text-decoration: underline; text-underline-offset: 2px; }
  .about-links { list-style: none; padding: 0; margin: 12px 0 0; display: flex; flex-wrap: wrap; gap: 8px; }
  .about-links a { display: inline-flex; align-items: center; padding: 7px 13px; border: 1px solid var(--line); background: var(--surface); border-radius: 8px; text-decoration: none; font-weight: 500; }
  .about-links a:hover { border-color: var(--line-hover); }
</style>
