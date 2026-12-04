<script>
  /**
   * Handcrafted philology-inspired SVG emblems for all 22 Glyph Atlas awards.
   * Scales cleanly from 14px (inline on Ranking) to 36px+ (Account award cards)
   * with theme-aware tier palettes (`light-dark`).
   */
  let { badge, size = 28 } = $props()

  const META = {
    decisions_1:          { family: 'total', tier: 1 },
    decisions_10:         { family: 'total', tier: 2 },
    decisions_50:         { family: 'total', tier: 3 },
    decisions_250:        { family: 'total', tier: 4 },
    decisions_1000:       { family: 'total', tier: 5 },
    decisions_5000:       { family: 'total', tier: 6 },
    reviews_10:           { family: 'reviews', tier: 2 },
    reviews_100:          { family: 'reviews', tier: 4 },
    reviews_1000:         { family: 'reviews', tier: 6 },
    forms_1:              { family: 'forms', tier: 1 },
    forms_10:             { family: 'forms', tier: 3 },
    forms_50:             { family: 'forms', tier: 5 },
    form_decisions_1:     { family: 'form_decisions', tier: 1 },
    form_decisions_25:    { family: 'form_decisions', tier: 3 },
    form_decisions_100:   { family: 'form_decisions', tier: 5 },
    claims_1:             { family: 'claims', tier: 1 },
    claims_25:            { family: 'claims', tier: 3 },
    claims_100:           { family: 'claims', tier: 5 },
    rulings_1:            { family: 'rulings', tier: 2 },
    rulings_25:           { family: 'rulings', tier: 4 },
    rulings_100:          { family: 'rulings', tier: 6 },
    founding_contributor: { family: 'founding', tier: 'special' },
  }

  const info = $derived(META[badge] ?? { family: 'total', tier: 1 })
</script>

<svg
  class="award-icon"
  data-tier={info.tier}
  width={size}
  height={size}
  viewBox="0 0 32 32"
  fill="none"
  aria-hidden="true"
>
  {#if info.family === 'founding'}
    <!-- Cinnabar Founding Seal (朱文印) with notched inner frame and 4-point star -->
    <rect x="3" y="3" width="26" height="26" rx="5" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width="2" />
    <path d="M9 6.5h14M9 25.5h14M6.5 9v14M25.5 9v14" stroke="var(--badge-fg)" stroke-width="1.2" stroke-linecap="round" opacity=".55" />
    <path d="M16 8.5l2.1 5.4 5.4 2.1-5.4 2.1-2.1 5.4-2.1-5.4-5.4-2.1 5.4-2.1z" fill="var(--badge-fg)" />
    <circle cx="16" cy="16" r="1.8" fill="var(--badge-bg)" />

  {:else if info.family === 'total'}
    <!-- Glyph Grid Seal (田字格印), evolving across 6 tiers -->
    {#if info.tier === 6}
      <!-- Imperial 8-point rosette seal -->
      <path d="M16 1.8l3.2 3.3 4.6-.4 1.3 4.4 4.1 2.2-1.1 4.5 1.1 4.5-4.1 2.2-1.3 4.4-4.6-.4L16 30.2l-3.2-3.3-4.6.4-1.3-4.4-4.1-2.2 1.1-4.5-1.1-4.5 4.1-2.2 1.3-4.4 4.6.4z" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width="1.6" stroke-linejoin="round" />
      <rect x="9.5" y="9.5" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="17" y="9.5" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="9.5" y="17" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="17" y="17" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <path d="M16 12.2l1.4 3.8-1.4 3.8-1.4-3.8z" fill="var(--badge-bg)" />
    {:else if info.tier === 5}
      <!-- Octagonal double-framed seal -->
      <path d="M10.5 3h11L29 10.5v11L21.5 29h-11L3 21.5v-11z" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width="1.9" stroke-linejoin="round" />
      <path d="M12 6.2h8L25.8 12v8L20 25.8h-8L6.2 20v-8z" stroke="var(--badge-fg)" stroke-width="1" opacity=".45" />
      <rect x="9.5" y="9.5" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="17" y="9.5" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="9.5" y="17" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
      <rect x="17" y="17" width="5.5" height="5.5" rx="1" fill="var(--badge-fg)" />
    {:else}
      <!-- Square seal frame with progressive 2x2 glyph cells -->
      <rect x="3.5" y="3.5" width="25" height="25" rx="5.5" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 3 ? 1.8 : 1.5} />
      <rect x="8.5" y="8.5" width="6.2" height="6.2" rx="1.2" fill="var(--badge-fg)" />
      <rect x="17.3" y="8.5" width="6.2" height="6.2" rx="1.2" fill={info.tier >= 3 ? 'var(--badge-fg)' : 'none'} stroke="var(--badge-fg)" stroke-width="1.4" opacity={info.tier >= 3 ? 1 : .45} />
      <rect x="8.5" y="17.3" width="6.2" height="6.2" rx="1.2" fill={info.tier >= 3 ? 'var(--badge-fg)' : 'none'} stroke="var(--badge-fg)" stroke-width="1.4" opacity={info.tier >= 3 ? 1 : .45} />
      <rect x="17.3" y="17.3" width="6.2" height="6.2" rx="1.2" fill={info.tier === 2 || info.tier >= 4 ? 'var(--badge-fg)' : 'none'} stroke="var(--badge-fg)" stroke-width="1.4" opacity={info.tier === 2 || info.tier >= 4 ? 1 : .7} />
      {#if info.tier === 4}
        <circle cx="16" cy="16" r="2.2" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width="1.2" />
      {/if}
    {/if}

  {:else if info.family === 'reviews'}
    <!-- Scholar's Loupe (校勘鏡) -->
    <circle cx="16" cy="16" r="13" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 4 ? 1.8 : 1.5} />
    {#if info.tier >= 6}
      <circle cx="16" cy="16" r="10.2" stroke="var(--badge-fg)" stroke-width="1" stroke-dasharray="2.5 2.5" opacity=".6" />
    {/if}
    <circle cx="14.2" cy="14.2" r="5.6" stroke="var(--badge-fg)" stroke-width="2" />
    <path d="M18.4 18.4l5.1 5.1" stroke="var(--badge-fg)" stroke-width="2.4" stroke-linecap="round" />
    <path d="M12.2 14.2h4M14.2 12.2v4" stroke="var(--badge-fg)" stroke-width="1.4" stroke-linecap="round" opacity={info.tier >= 4 ? 1 : .6} />

  {:else if info.family === 'forms'}
    <!-- Calligraphy Brush Nib (毛筆) -->
    <rect x="3.5" y="3.5" width="25" height="25" rx="7" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 3 ? 1.8 : 1.5} />
    {#if info.tier >= 5}
      <rect x="6.2" y="6.2" width="19.6" height="19.6" rx="4.5" stroke="var(--badge-fg)" stroke-width="1" opacity=".45" />
    {/if}
    <!-- Diagonal brush shaft + ink-loaded tip + stroke -->
    <path d="M21.8 7.8l2.4 2.4-8.4 8.4-3.1.7.7-3.1z" fill="var(--badge-fg)" />
    <path d="M12.7 19.3c-1.8.4-3.4 1.6-3.7 3.5 1.9-.3 3.1-1.9 3.5-3.7" stroke="var(--badge-fg)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
    <path d="M9 23.2h14" stroke="var(--badge-fg)" stroke-width={info.tier >= 3 ? 1.8 : 1.3} stroke-linecap="round" opacity={info.tier >= 3 ? .9 : .5} />

  {:else if info.family === 'form_decisions'}
    <!-- IDS Structural Composition (構形 ⿰/⿱) -->
    <rect x="3.5" y="3.5" width="25" height="25" rx="5.5" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 3 ? 1.8 : 1.5} />
    {#if info.tier >= 5}
      <path d="M8 6.5h16M8 25.5h16" stroke="var(--badge-fg)" stroke-width="1" opacity=".45" />
    {/if}
    <!-- Left radical block + split right blocks -->
    <rect x="8" y="9" width="6.5" height="14" rx="1.4" fill="var(--badge-fg)" />
    <rect x="16.8" y="9" width="7.2" height="6" rx="1.4" fill={info.tier >= 3 ? 'var(--badge-fg)' : 'none'} stroke="var(--badge-fg)" stroke-width="1.5" />
    <rect x="16.8" y="17" width="7.2" height="6" rx="1.4" fill={info.tier >= 5 ? 'var(--badge-fg)' : 'none'} stroke="var(--badge-fg)" stroke-width="1.5" />

  {:else if info.family === 'claims'}
    <!-- Archival Woodblock Slip (簡牘) -->
    <rect x="3.5" y="3.5" width="25" height="25" rx="6" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 3 ? 1.8 : 1.5} />
    <!-- Slip body -->
    <rect x="10" y="7.2" width="12" height="17.6" rx="2" stroke="var(--badge-fg)" stroke-width="1.7" />
    <!-- Binding cords -->
    <path d="M8 11.5h16M8 20.5h16" stroke="var(--badge-fg)" stroke-width="1.2" opacity=".55" />
    <!-- Vertical inscription marks -->
    <path d="M16 10.2v11.6" stroke="var(--badge-fg)" stroke-width="1.8" stroke-linecap="round" />
    {#if info.tier >= 3}
      <path d="M13 13.5v5M19 13.5v5" stroke="var(--badge-fg)" stroke-width="1.4" stroke-linecap="round" opacity=".8" />
    {/if}

  {:else if info.family === 'rulings'}
    <!-- Adjudication Chop (定印) -->
    <path d="M16 2.8l10.8 4.4v7.6c0 6.5-4.5 11.8-10.8 14.4C9.7 26.6 5.2 21.3 5.2 14.8V7.2z" fill="var(--badge-bg)" stroke="var(--badge-fg)" stroke-width={info.tier >= 4 ? 1.9 : 1.6} stroke-linejoin="round" />
    {#if info.tier >= 6}
      <path d="M16 5.8l8 3.2v5.8c0 4.9-3.3 8.9-8 11-4.7-2.1-8-6.1-8-11V9z" stroke="var(--badge-fg)" stroke-width="1" opacity=".45" />
    {/if}
    <path d="M11.3 15.8l3.2 3.3 6.5-6.8" stroke="var(--badge-fg)" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" />
  {/if}
</svg>

<style>
  .award-icon {
    display: inline-block;
    flex-shrink: 0;
    --badge-fg: light-dark(#52525b, #a1a1aa);
    --badge-bg: light-dark(#f4f4f6, #27272c);
  }
  .award-icon[data-tier='2'] {
    --badge-fg: light-dark(#9a5b25, #dfa066);
    --badge-bg: light-dark(#fbf3ea, #2f2419);
  }
  .award-icon[data-tier='3'] {
    --badge-fg: light-dark(#5548d9, #9b92ff);
    --badge-bg: light-dark(#efeeff, #23203d);
  }
  .award-icon[data-tier='4'] {
    --badge-fg: light-dark(#1f7a5c, #5ed0a7);
    --badge-bg: light-dark(#eaf7f2, #182d26);
  }
  .award-icon[data-tier='5'] {
    --badge-fg: light-dark(#c23b2b, #f07466);
    --badge-bg: light-dark(#fdf0ee, #331d1b);
  }
  .award-icon[data-tier='6'] {
    --badge-fg: light-dark(#a87412, #f0c351);
    --badge-bg: light-dark(#fcf6e6, #302814);
  }
  .award-icon[data-tier='special'] {
    --badge-fg: light-dark(#b92d22, #f27063);
    --badge-bg: light-dark(#fdeceb, #361a18);
  }
</style>
