`glyph_cutter.js` and `glyph_cutter_bg.wasm` are built from [`rust/web`](https://github.com/mkpoli/glyph-cutter/tree/main/rust/web) of glyph-cutter (MIT) as its README says. Copy the two files from `pkg/` after a change there.

`store.js` keeps every book in IndexedDB with its files, boxes and reading direction, and writes a page after each change to it. Undo steps are not kept. A web lock holds a book for one tab. Where the store cannot be used, the page says so and asks before work is lost.

`find.js` finds the characters of a page with a small network: `small_net.bin` holds its weights (CC BY-SA 4.0) and `small_net.wasm` runs them. Both are built in [`small`](https://github.com/mkpoli/glyph-cutter/tree/main/small) of glyph-cutter, whose README names the training books and the counts. Put the two files here after a change there.
