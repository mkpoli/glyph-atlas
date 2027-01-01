`glyph_cutter.js` and `glyph_cutter_bg.wasm` are built from [`rust/web`](https://github.com/mkpoli/glyph-cutter/tree/main/rust/web) of glyph-cutter (MIT) as its README says. Copy the two files from `pkg/` after a change there.

The detector and the classifier are glyph-cutter's, converted to half precision; `frame.json` is unchanged. They are under CC BY-SA 4.0 and name their training data, as `CREDITS` in `models.js` does on the page. `models.js` holds their version, sizes and digests. The files lie in the media bucket under `reverse/cutter/<version>/`. In development, `CUTTER_MODELS_DIR` names a folder that holds the two `.onnx` files.

The models run on several threads, which a browser allows only on a page isolated from other sites. `hooks.server.js` isolates `/cutter` alone, and `_headers` lets its worker files start there. A link to the page needs `data-sveltekit-reload`: reached without a full load it is not isolated, and the models then run on one thread.
