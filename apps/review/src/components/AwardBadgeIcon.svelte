<script>
  let { badge, size = 28 } = $props()

  // Editorial emblems: tool silhouettes and abstract printing furniture, without invented script.
  // Object references: Smithsonian, Four Treasures of a Scholar's Studio (undated),
  // https://asia-archive.si.edu/learn/chinas-calligraphic-arts/four-treasures/
  // The Metropolitan Museum of Art, The Printed Image in China (2012),
  // https://www.metmuseum.org/exhibitions/listings/2012/printed-image-in-china
  const META = {
    founding_contributor: { family: 'founding', tier: 3 },
    decisions_1:          { family: 'decisions', tier: 1 },
    decisions_10:         { family: 'decisions', tier: 2 },
    decisions_50:         { family: 'decisions', tier: 3 },
    decisions_250:        { family: 'decisions', tier: 4 },
    decisions_1000:       { family: 'decisions', tier: 5 },
    decisions_5000:       { family: 'decisions', tier: 6 },
    reviews_10:           { family: 'reviews', tier: 1 },
    reviews_100:          { family: 'reviews', tier: 2 },
    reviews_1000:         { family: 'reviews', tier: 3 },
    forms_1:              { family: 'forms', tier: 1 },
    forms_10:             { family: 'forms', tier: 2 },
    forms_50:             { family: 'forms', tier: 3 },
    form_decisions_1:     { family: 'composition', tier: 1 },
    form_decisions_25:    { family: 'composition', tier: 2 },
    form_decisions_100:   { family: 'composition', tier: 3 },
    claims_1:             { family: 'claims', tier: 1 },
    claims_25:            { family: 'claims', tier: 2 },
    claims_100:           { family: 'claims', tier: 3 },
    rulings_1:            { family: 'rulings', tier: 1 },
    rulings_25:           { family: 'rulings', tier: 2 },
    rulings_100:          { family: 'rulings', tier: 3 },
    documents_1:          { family: 'decisions', tier: 3 },
    documents_5:          { family: 'decisions', tier: 4 },
    documents_15:         { family: 'decisions', tier: 6 },
    podium_gold:          { family: 'podium', tier: 3 },
    podium_top3:          { family: 'podium', tier: 2 },
    podium_top10:         { family: 'podium', tier: 1 },
    well_rounded:         { family: 'polymath', tier: 1 },
    polymath:             { family: 'polymath', tier: 2 },
    badge_collector_5:    { family: 'collector', tier: 1 },
    badge_collector_15:   { family: 'collector', tier: 2 },
    night_owl:            { family: 'scribe', tier: 1 },
    early_bird:           { family: 'scribe', tier: 2 },
    weekend_scholar:      { family: 'scribe', tier: 3 },
    steady_week:          { family: 'cadence', tier: 1 },
    monthly_devotee:      { family: 'cadence', tier: 2 },
  }

  const info = $derived(Object.hasOwn(META, badge) ? META[badge] : META.decisions_1)
</script>

<svg
  class="award-icon"
  class:compact={size <= 18}
  data-family={info.family}
  data-tier={info.tier}
  width={size}
  height={size}
  viewBox="0 0 32 32"
  fill="none"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
  focusable="false"
>
  {#if info.family === 'founding'}
    <!-- A vermilion impression with four open printing compartments. -->
    <path class="metal" d="M8 1h16l7 7v16l-7 7H8l-7-7V8z" />
    <path class="body" d="M8 3h16l5 5v16l-5 5H8l-5-5V8z" />
    <path class="paper" d="M7 7h8v4h-4v4H7zm10 0h8v8h-4v-4h-4zM7 17h4v4h4v4H7zm14 0h4v8h-8v-4h4z" />
    <path class="metal" d="m16 12 4 4-4 4-4-4z" />
    <path class="detail engraving" d="M11 3h10M29 11v10M11 29h10M3 11v10" />

  {:else if info.family === 'decisions'}
    {#if info.tier === 1}
      <!-- A single raised printing block. -->
      <path class="edge" d="m5 7 18-4 4 3v20L9 30l-4-4z" />
      <path class="body" d="m5 6 18-4v22L5 27z" />
      <path class="paper" d="m9 9 10-2v4l-6 1v8l-4 1z" />
      <path class="detail engraving" d="m16 16 3-.6m-3 4 3-.6" />
      <path class="seam" d="m24 8 2-.5M9 28l14-3" />
    {:else if info.tier === 2}
      <!-- Paired blocks expose the depth of the printing surface. -->
      <path class="edge" d="m13 3 15 4v20l-15-4z" />
      <path class="metal" d="m17 8 7 2v4l-7-2zm0 9 7 2v4l-7-2z" />
      <path class="body outline" d="m3 7 15-4v22L3 29z" />
      <path class="paper" d="m7 10 7-2v4l-3 1v8l-4 1z" />
      <path class="detail engraving" d="m6 26 9-2" />
    {:else if info.tier === 3}
      <!-- A stitched volume, with exposed page edges. -->
      <path class="edge" d="M5 4h23v25H5z" />
      <path class="paper" d="M7 6h19v21H7z" />
      <path class="body" d="M3 2h22v24H3z" />
      <path class="metal" d="M17 6h5v12h-5z" />
      <path class="engraving" d="M8 3v22M5 7h5M5 13h5M5 19h5" />
      <path class="detail seam" d="M11 28h12" />
    {:else if info.tier === 4}
      <!-- An open collation volume. -->
      <path class="edge" d="M1 7q8-4 15 1 7-5 15-1v21q-8-4-15 1-7-5-15-1z" />
      <path class="body" d="M3 4q7-3 13 2 6-5 13-2v20q-7-3-13 2-6-5-13-2z" />
      <path class="engraving" d="M16 7v17" />
      <path class="paper" d="M6 8h4v11H6zm16 0h4v11h-4z" />
      <path class="detail engraving" d="M12 10v10m8-10v10" />
      <path class="metal" d="M13 24h6v7l-3-2-3 2z" />
    {:else}
      <!-- A rubbing tablet; the final tier expands into a mounted archive. -->
      {#if info.tier === 6}
        <path class="metal" d="m16 1 3 3h5l3 5v14h3v7H2v-7h3V9l3-5h5z" />
        <path class="edge" d="M1 10h3v11H1zm27 0h3v11h-3z" />
      {/if}
      <path class="body" d="M7 26V9a9 9 0 0 1 18 0v17z" />
      <path class="metal" d="M4 26h24v4H4z" />
      <path class="paper" d="M11 11h4v11h-4zm7 0h4v4h-4zm0 7h4v4h-4z" />
      <path class="detail engraving" d="M11 7q5-5 10 0M9 25h14" />
      {#if info.tier === 6}<path class="detail seam" d="M7 28h18M3 12v7m26-7v7" />{/if}
    {/if}

  {:else if info.family === 'reviews'}
    <!-- Collation lens: sheet, paired sheets, then a complete circular plate. -->
    {#if info.tier === 3}
      <circle class="metal" cx="16" cy="16" r="15" />
      <circle class="wash" cx="16" cy="16" r="12.5" />
      <path class="detail line" d="M16 3v2m11 11h2M3 16h2m11 11v2" />
    {:else}
      {#if info.tier === 2}<path class="metal" d="M10 1h17v24H10z" />{/if}
      <path class="wash outline" d="M3 4h18v24H3z" />
      <path class="detail line" d="M7 8h5M7 23h5" />
    {/if}
    <path class="body" d="m20 19 10 9-3 3-9-10z" />
    <circle class="body" cx="14" cy="14" r="9" />
    <circle class="paper" cx="14" cy="14" r="6" />
    <path class="line" d="M11 11v6h6" />
    <path class="detail line" d="M15 10h3v3" />
    {#if info.tier >= 2}<path class="metal" d="m22 22 3-3 3 3-3 3z" />{/if}

  {:else if info.family === 'forms'}
    <!-- The taper and bristle silhouette carry the brush at inline size. -->
    {#if info.tier >= 2}
      <path class:metal={info.tier === 3} class:edge={info.tier === 2} d="M4 2h16l5 5v22H2V7z" />
      <path class="body" d="M6 5h12l4 4v17H5V9z" />
      <ellipse class="well" cx="13.5" cy="12" rx="5.5" ry="4" />
      <path class="detail engraving" d="M8 22h9" />
    {:else}
      <path class="body" d="M2 27c5-5 13-5 19-3l-3 3c-6-1-11-1-16 2z" />
    {/if}
    <path class="body outline" d="m24 2 5 4-12 15-5-4z" />
    <path class="metal" d="m24 2 5 4-9 11-5-4z" />
    <path class="paper" d="m12 17 5 4c-1 5-5 8-11 9 3-4 1-9 6-13z" />
    <path class="body" d="M6 30c3-4 1-7 3-10l5 5c-2 3-5 4-8 5" />
    <path class="detail seam" d="m24 6-6 7" />
    {#if info.tier === 3}<path class="metal" d="M26 22h5v8h-5z" /><path class="detail seam" d="M28 24v4" />{/if}

  {:else if info.family === 'composition'}
    <!-- Fitted type furniture: two parts, three parts, then a locked forme. -->
    {#if info.tier === 3}
      <path class="metal" d="m8 1 16 0 7 7v16l-7 7H8l-7-7V8z" />
      <path class="body" d="M7 5h18l2 2v18l-2 2H7l-2-2V7z" />
      <path class="paper" d="M8 8h6v16H8zm10 0h6v6h-6zm0 10h6v6h-6z" />
      <path class="detail seam" d="M3 12v8m26-8v8M12 3h8m-8 26h8" />
    {:else}
      <path class="edge" d="M2 7h12v23H2zm16 0h12v23H18z" />
      <path class="body" d="M2 3h12v23H2z" />
      <path class="paper" d="M6 7h4v14H6z" />
      {#if info.tier === 1}
        <path class="wash outline" d="M18 3h12v23H18z" />
        <path class="line" d="M22 8v12" />
      {:else}
        <path class="body" d="M18 3h12v10H18z" />
        <path class="metal" d="M18 17h12v9H18z" />
        <path class="detail engraving" d="M22 8h4" />
      {/if}
    {/if}

  {:else if info.family === 'claims'}
    <!-- Rolled paper expands to a mounted source scroll. -->
    {#if info.tier === 1}
      <path class="body" d="M7 2h16v28H7z" />
      <path class="wash" d="M10 6h10v19H10z" />
      <path class="metal" d="M5 2h20v4H5zm0 24h20v5H5z" />
      <path class="line" d="M14 10v10" />
      <path class="detail line" d="M17 10v6" />
    {:else}
      {#if info.tier === 3}<path class="metal" d="M16 1 7 5h18zM14 26h4v5l-2-2-2 2z" />{/if}
      <path class="body" d="M4 5h24v22H4z" />
      <path class="wash" d="M8 8h16v16H8z" />
      <path class="edge" d="M2 3h5v26H2zm23 0h5v26h-5z" />
      <path class="metal" d="M2 3h5v4H2zm23 0h5v4h-5zM2 25h5v4H2zm23 0h5v4h-5z" />
      <path class="line" d="M12 11v9m5-9v6" />
      <path class="detail line" d="M21 11v6" />
      {#if info.tier === 3}<path class="vermilion" d="M18 19h5v5h-5z" />{/if}
    {/if}

  {:else if info.family === 'rulings'}
    <!-- Seal handles grow from a plain grip to a pierced arch. -->
    {#if info.tier === 1}
      <path class="body" d="M12 3h8l2 13H10z" />
      <path class="detail engraving" d="M15 6v6" />
    {:else if info.tier === 2}
      <path class="body" fill-rule="evenodd" d="M6 17V11a10 10 0 0 1 20 0v6h-6V11a4 4 0 0 0-8 0v6z" />
      <path class="detail engraving" d="M9 12a7 7 0 0 1 14 0" />
    {:else}
      <path class="metal" fill-rule="evenodd" d="m16 1 11 7v9h-7v-7l-4-3-4 3v7H5V8z" />
      <path class="detail seam" d="m8 13 0-3 8-5 8 5v3" />
    {/if}
    <path class="body" d="m7 14 18 0 5 5v8H2v-8z" />
    <path class="metal" d="M5 18h22v3H5z" />
    <path class="vermilion" d="M4 28h24v3H4z" />
    <path class="detail engraving" d="M8 24h16" />

  {:else if info.family === 'podium'}
    <!-- Exclusive standing medallion with ribbon tails and stepped crown. -->
    <path class="edge" d="M10 19l-3 11 5-3 2 3 2-11zm12 0 3 11-5-3-2 3-2-11z" />
    <circle class={info.tier === 3 ? 'metal' : 'body'} cx="16" cy="13" r="10" />
    <circle class="wash" cx="16" cy="13" r="7" />
    {#if info.tier === 3}
      <path class="vermilion" d="M16 7l1.8 4.2L22 13l-4.2 1.8L16 19l-1.8-4.2L10 13l4.2-1.8z" />
    {:else if info.tier === 2}
      <path class="body" d="M12 10h8v6h-8z" />
      <path class="paper" d="M14 12h4v2h-4z" />
    {:else}
      <path class="body" d="M16 8l4 5-4 5-4-5z" />
    {/if}

  {:else if info.family === 'polymath'}
    <!-- Five-petal plum-blossom seal (梅花印) for multi-craft & all-rounder scholars. -->
    <circle class={info.tier === 2 ? 'metal' : 'body'} cx="16" cy="8" r="5" />
    <circle class={info.tier === 2 ? 'metal' : 'body'} cx="23.5" cy="13.5" r="5" />
    <circle class={info.tier === 2 ? 'metal' : 'body'} cx="20.6" cy="22.5" r="5" />
    <circle class={info.tier === 2 ? 'metal' : 'body'} cx="11.4" cy="22.5" r="5" />
    <circle class={info.tier === 2 ? 'metal' : 'body'} cx="8.5" cy="13.5" r="5" />
    <circle class="paper" cx="16" cy="16" r="5.5" />
    <circle class={info.tier === 2 ? 'vermilion' : 'edge'} cx="16" cy="16" r="2.6" />

  {:else if info.family === 'collector'}
    <!-- Lacquer seal cabinet (印匣) with inlaid compartments. -->
    <rect class="edge" x="4" y="6" width="24" height="21" rx="3" />
    <rect class="body" x="5" y="7" width="22" height="19" rx="2" />
    <rect class="paper" x="8" y="10" width="7" height="5" rx="1" />
    <rect class="paper" x="17" y="10" width="7" height="5" rx="1" />
    <rect class={info.tier === 2 ? 'metal' : 'wash'} x="8" y="17" width="16" height="6" rx="1" />
    <path class="vermilion" d="M14 19h4v2h-4z" />
    {#if info.tier === 2}
      <path class="metal" d="M10 3h12l2 3H8z" />
    {/if}

  {:else if info.family === 'scribe'}
    {#if info.tier === 1}
      <!-- Midnight Scribe (秉燭夜讀): crescent moon and lantern flame. -->
      <circle class="body" cx="16" cy="16" r="13" />
      <path class="metal" d="M19.5 8.5a7.5 7.5 0 1 0 4.5 13 6 6 0 1 1-4.5-13z" />
      <path class="vermilion" d="M21 11l1.8 2.6a2.2 2.2 0 1 1-3.6 0z" />
    {:else if info.tier === 2}
      <!-- Dawn Scribe (聞雞起舞): rising sun over scroll horizon. -->
      <rect class="wash" x="3" y="4" width="26" height="24" rx="6" />
      <path class="metal" d="M8 20a8 8 0 0 1 16 0z" />
      <path class="vermilion" d="M12 20a4 4 0 0 1 8 0z" />
      <path class="body" d="M4 20h24v4a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4z" />
      <path class="detail engraving" d="M16 7v3M9 10l2 2M23 10l-2 2" />
    {:else}
      <!-- Weekend Archivist (假日校勘): twin bound folios. -->
      <rect class="body" x="4" y="6" width="11" height="20" rx="2" />
      <rect class="edge" x="17" y="6" width="11" height="20" rx="2" />
      <rect class="paper" x="6.5" y="9" width="6" height="14" rx="1" />
      <rect class="paper" x="19.5" y="9" width="6" height="14" rx="1" />
      <path class="vermilion" d="M13 13h6v6h-6z" />
    {/if}

  {:else if info.family === 'cadence'}
    <!-- Archival calendar tablet with active-day seals. -->
    <rect class="body" x="4" y="5" width="24" height="23" rx="4" />
    <rect class="paper" x="7" y="11" width="18" height="14" rx="1.5" />
    <path class="metal" d="M9 3h3v4H9zm11 0h3v4h-3z" />
    <path class={info.tier === 2 ? 'vermilion' : 'body'} d="M9.5 14h3v3h-3zm5 0h3v3h-3zm5 0h3v3h-3zM9.5 19h3v3h-3zm5 0h3v3h-3z" />
    {#if info.tier === 2}
      <rect class="metal" x="19.5" y="19" width="3" height="3" />
    {/if}
  {/if}
</svg>

<style>
  .award-icon {
    display: inline-block;
    flex-shrink: 0;
    vertical-align: middle;
    /* Solid material planes stay legible without filters, fonts, or shared SVG IDs. */
    --ink: light-dark(#4c6067, #a8c5ce);
    --edge: light-dark(#293b44, #5d8595);
    --wash: light-dark(#e5edf0, #273a46);
    --paper: light-dark(#fff8e7, #16232b);
    --metal: light-dark(#b17927, #e9bd65);
    --cut: light-dark(#f9dd9b, #47381f);
    --red: light-dark(#b64233, #f28b75);
  }
  .award-icon[data-family='founding'],
  .award-icon[data-family='rulings'],
  .award-icon[data-family='decisions'][data-tier='5'] {
    --ink: light-dark(#a6342c, #ef8978);
    --edge: light-dark(#692721, #b8584a);
    --wash: light-dark(#f7e5dc, #492d2a);
  }
  .award-icon[data-family='reviews'],
  .award-icon[data-family='decisions'][data-tier='4'] {
    --ink: light-dark(#1d7065, #81cebb);
    --edge: light-dark(#184b46, #4b9486);
    --wash: light-dark(#e0f1e9, #223d38);
  }
  .award-icon[data-family='forms'],
  .award-icon[data-family='decisions'][data-tier='3'] {
    --ink: light-dark(#374c88, #a0b7f2);
    --edge: light-dark(#25345b, #637fb9);
    --wash: light-dark(#e6eafa, #2a3553);
  }
  .award-icon[data-family='composition'] {
    --ink: light-dark(#75508d, #c9a6e5);
    --edge: light-dark(#493259, #9572b2);
    --wash: light-dark(#f0e7f5, #3b2d49);
  }
  .award-icon[data-family='claims'],
  .award-icon[data-family='decisions'][data-tier='2'] {
    --ink: light-dark(#86532c, #dcb58a);
    --edge: light-dark(#533b29, #a27b54);
    --wash: light-dark(#f8ecd6, #3e3226);
  }
  .award-icon[data-family='decisions'][data-tier='6'] {
    --ink: light-dark(#3e414a, #e8c16f);
    --edge: light-dark(#8b6329, #b18641);
  }
  .body { fill: var(--ink); }
  .edge { fill: var(--edge); }
  .wash { fill: var(--wash); }
  .paper { fill: var(--paper); }
  .metal { fill: var(--metal); }
  .vermilion { fill: var(--red); }
  .well { fill: var(--paper); }
  .outline { stroke: var(--ink); stroke-width: 1.5; }
  .line { stroke: var(--ink); stroke-width: 2.2; }
  .engraving { stroke: var(--paper); stroke-width: 1.5; }
  .seam { stroke: var(--cut); stroke-width: 1.2; }
  /* Optical sizing: keep the silhouette and deep cuts, omit fine surface engraving. */
  .compact .detail { display: none; }
  .compact .line, .compact .engraving { stroke-width: 2.5; }
</style>
