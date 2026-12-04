# Glyph Atlas Project Instructions

## Absolute ingestion policy: keep every cut (寧濫毋缺)

When adding a book or corpus to Glyph Atlas, keep every cut—including low-confidence, doubtful, unencoded/IDS-only, or unlabelled crops.

- Never discard or filter out cuts solely because an automated alignment, similarity score, posterior probability, or secondary verifier (`han2ids`, font matching, radical check) flags them as uncertain or wrong.
- Leaving a doubtful crop unlabelled (blank) is always preferable to omitting the crop.
- Glyph Atlas has a dedicated on-site review system for correcting errors and supports batch relabelling and recuts as models and infrastructure improve; an omitted cut can never be reviewed or corrected.
- Automated checks (`han2ids`, visual similarity, posterior scores) belong in metadata, confidence scores, or review flags—never as a gate that deletes crops from a book's dataset.
