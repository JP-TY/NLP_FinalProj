# PH-VP-Impeach26 — Sentiment Labeling Guide

Labels describe **author tone**, not political stance for or against impeachment.

## Classes

| Label | Meaning |
|-------|---------|
| `positive` | Approval, hope, praise, happiness |
| `negative` | Anger, disgust, criticism, sadness |
| `neutral` | Factual, procedural, or no clear affective tone |

Stance (support/oppose impeachment) is **out of scope**. A comment can praise the trial process (`positive`) while opposing the VP, or criticize the trial (`negative`) while supporting the VP. Annotate **tone only**.

## Process (proposal)

1. Two independent fluent speakers fill `annotator_a` and `annotator_b` with `positive`, `neutral`, or `negative`.
2. Disagreements go to a third annotator in `adjudicated_label`.
3. Inter-annotator agreement: Cohen’s kappa on A vs B.

## About `label_suggestion`

The CSV may include an LLM **suggestion** (`label_suggestion`, `suggestion_confidence`). Treat it as a speed aid only — **never copy it as gold**. Your human labels are the dataset ground truth.

## Edge cases

- **Sarcasm / irony**: label the implied tone (usually `negative`).
- **Questions / logistics** (“What time does the trial start?”): usually `neutral`.
- **Mixed tone**: pick the dominant affect in the post.
- **Code-switched Taglish / Bisaya**: same three labels; do not skip for language.
- **Emojis** appear as `:angry_face:`-style tokens after cleaning; use them as tone cues.

## File / UI

Preferred: local annotation UI (writes the same CSV):

```bash
.venv/bin/python scripts/run_annotation_ui.py
# http://127.0.0.1:8765
```

Or edit [`reddit_for_annotation.csv`](reddit_for_annotation.csv) directly. Leave suggestion columns unchanged; fill only the human columns.
