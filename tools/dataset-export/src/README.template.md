---
license: cc-by-sa-4.0
task_categories:
  - image-classification
  - image-to-text
language:
{{languages}}
tags:
  - ocr
  - historical-documents
  - paleography
  - glyph-atlas
  - {{script}}
size_categories:
  - {{size}}
pretty_name: Glyph Atlas — {{title}} ({{version}})
---

# Glyph Atlas — {{title}} ({{version}})

{{description}}

- **Version:** `{{version}}`
- **Crops:** {{crops}} ({{checked}} human-checked, {{pending}} pending)
- **Distinct characters:** {{chars}}
- **Books:** {{books}}
- **Source:** [{{origin}}]({{origin}})

## Quick start

### Hugging Face `datasets`

```python
from datasets import load_dataset

ds = load_dataset("{{hf_repo}}", split="train")
sample = ds[0]
print(sample["char"], sample["codepoint"], sample["book_title"])
sample["image"].show()
```

### Direct download (`tar.gz`)

```bash
curl -LO {{archive_url}}
tar -xzf {{archive}}
```

The archive contains `images/<public_id>.webp`, `metadata.jsonl`, `metadata.tsv`, `ATTRIBUTION.md`, and `LICENSE-DATA`.

## Books included

| Book | ID | Crops | Distinct chars | Image licence |
| --- | --- | ---: | ---: | --- |
{{book_rows}}

## Fields

| Field | Type | Description |
| --- | --- | --- |
| `image` | Image (WebP) | Character crop image |
| `id` | string | Canonical Glyph Atlas unit ID |
| `public_id` | string | Short Crockford base32 ID (`{{origin}}/crop/<public_id>`) |
| `char` | string | Unicode character label |
| `codepoint` | string | Unicode code point(s), e.g. `U+1781C` |
| `script` | string | Script group (`{{script}}`) |
| `book_id`, `book_title` | string | Source document ID and title |
| `page_id`, `page_number` | string / int | Page ID and number |
| `box_x`, `box_y`, `box_w`, `box_h` | int | Bounding box on the source page image |
| `image_w`, `image_h` | int | Crop image dimensions in pixels |
| `production`, `year` | string / int | Production type and witness year (when known) |
| `state` | string | Review state (`checked`, `pending`, `seen`) |
| `licence`, `holder`, `holder_terms`, `attribution`, `rights_url` | string | Per-record image rights and credit |
| `image_sha256` | string | SHA-256 of the image the crop was cut from, or of the crop image itself |
| `url` | string | Canonical crop page URL on Glyph Atlas |

## Licensing

Annotations and dataset compilation are released under **CC BY-SA 4.0** (`LICENSE-DATA`).
Upstream image licences and holder terms are recorded per crop; see `ATTRIBUTION.md` for full credits.
