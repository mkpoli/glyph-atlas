// Written by scripts/build_drawn_forms.py from data/vocab/drawn-forms.yaml; edit neither here.
/** The namespace and version of the site's private-use mapping, and the fonts that draw it. */
export const DRAWN_NAMESPACE = 'glyph-atlas', DRAWN_VERSION = '1';
export const DRAWN_FAMILY = 'Glyph Atlas Drawn Forms', DRAWN_FAMILY_SERIF = 'Glyph Atlas Drawn Forms Serif';
/** Each drawn form's character, with the head of the grapheme it writes, its script and what it looks like. */
export const DRAWN: Record<string, { for: string; script: string; name: string }> = {
  '\u{F0000}': { for: '事', script: 'han', name: "事 in one cursive stroke, a hooked head over a loop that the stroke crosses on its way down to the left; like る" },
  '\u{F0001}': { for: '事', script: 'han', name: "事 as a bar across a long downstroke that ends in a point to the lower left, a narrow loop on its right below the bar; like 方 or 卞" },
  '\u{F0002}': { for: '事', script: 'han', name: "事 as a hooked downstroke with a short dash at its left, an upturned bar and a narrow loop on the right, the tail narrowing to a point at the lower left" },
  '\u{F0003}': { for: '時', script: 'han', name: "時 in cursive, a short left stroke and tilted loop for 日 bridging into a crossed top and sweeping る-like bottom loop for 寺" },
  '\u{F0004}': { for: '時', script: 'han', name: "时 in cursive, a short left stroke and tilted loop for 日 bridging into a horizontal bar and downstroke that loops back up-left for 寸" },
  '\u{F0005}': { for: '候', script: 'han', name: "候 abbreviated as a falling stroke with a rightward branch or arch; ん-like or λ-like" },
  '\u{F0006}': { for: '候', script: 'han', name: "候 abbreviated as a compact kinked zigzag stroke; like ゝ" },
  '\u{F0007}': { for: '候', script: 'han', name: "候 abbreviated as a tall elongated kinked zigzag stroke; tall ゝ" },
  '\u{F0008}': { for: '候', script: 'han', name: "候 reduced to a single short curved and hooked stroke" },
  '\u{F0009}': { for: '御', script: 'han', name: "御 in cursive, a left vertical stroke bridging across into a central vertical stem and double-arch right body sweeping down to the lower left" },
  '\u{F000A}': { for: '御', script: 'han', name: "御 in cursive, a two-part left 彳 beside a crossed upper-right bar flowing into a bold S-curved lower tail" },
  '\u{F000B}': { for: '御', script: 'han', name: "御 abbreviated as a balanced rounded two-hump m-arch sweeping down to the lower left" },
  '\u{F000C}': { for: '御', script: 'han', name: "御 reduced to a short left diagonal beat beside a curved horizontal-to-sweeping-down-left hook" },
  '\u{F000D}': { for: '御', script: 'han', name: "御 reduced to a single poised kinked zigzag stroke" },
  '\u{F000E}': { for: '申', script: 'han', name: "申 in cursive, a tall vertical stroke with a short leftward bar across its head and a narrow loop on the upper right" },
  '\u{F000F}': { for: '申', script: 'han', name: "申 in cursive, a tall vertical stroke with a closed loop at its head and no crossbar" },
  '\u{F0010}': { for: '被', script: 'han', name: "被 abbreviated as a single ら-like stroke, a short tick over a bent vertical that opens into a wide bowl sweeping down to the left" },
  '\u{F0011}': { for: '被', script: 'han', name: "被 in cursive, a left 衤 stroke bridging into a right 皮 whose lower stroke closes in a loop" },
  '\u{F0012}': { for: '被', script: 'han', name: "被 in cursive, a separate left 衤 beside a flowing 皮 that sweeps down to the lower left" },
  '\u{F0013}': { for: '様', script: 'han', name: "様 in cursive, a left 木 radical crossing into a continuous rising bridge to a two-tier wavy right side finishing on the lower right" },
  '\u{F0014}': { for: '様', script: 'han', name: "様 reduced to a compact cursive figure, a slanted top over a horizontal bar and a 女-like crossed lower loop" },
  '\u{F0015}': { for: '儀', script: 'han', name: "儀 in cursive, a left 亻 stroke beside a crossed 義 body that sweeps down to the lower left" },
  '\u{F0016}': { for: '儀', script: 'han', name: "儀 reduced to a tall left stroke hooking up to the right beneath a crossed X-shaped right side" },
  '\u{F0017}': { for: '儀', script: 'han', name: "儀 reduced to a tall curved left stroke beside an open looped right side" },
  '\u{F0018}': { for: '目', script: 'han', name: "目 in cursive, an arched 冂 outer frame with a gently curved left stem enclosing a continuous double-bend stroke that sweeps down to the bottom of the right stem" },
};
