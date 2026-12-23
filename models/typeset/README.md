# Movable-type (`printed/type`) character detector

Typeset Detector v2 is a ResNet-18 stride-4 RGB feature-pyramid detector trained on movable-type (`活字體`) spreads with native role classification (`main`, `warichu`, `ruby`, `header`, `mark`), page-level `[p1, p95]` contrast normalization for show-through suppression, per-half-page deskewing, and a learned 4-feature outer-margin layout head for running titles (`柱`) and page numbers (ノンブル).

## Inference

```python
from PIL import Image
from models.typeset.predict import load, predict

model, header_head = load()
with Image.open("spread.jpg") as page:
    cuts = predict(model, page, header_head=header_head)
```

Default local weights live in `~/.local/share/glyph-atlas/models/typeset/` (`typeset-v2.safetensors` and `header-head.json`).

## Training

```sh
uv run --extra detector python -m models.typeset.train manifest.json typeset-v2.safetensors \
  --warm-start box100.safetensors \
  --header-head-out header-head.json \
  --steps 2000
```

## Roles

| Role | Content |
| --- | --- |
| `main` | Primary vertical or horizontal body text |
| `warichu` | Double-column inline annotations (`割注`) |
| `ruby` | Furigana (`振仮名`) |
| `header` | Outer-margin running titles (`柱`) and page numbers (ノンブル) |
| `mark` | Emphasis dots, separators, and standalone marks |
