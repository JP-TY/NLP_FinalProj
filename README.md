# PH-VP-Impeach26 — Reddit Data Collector

Collects public Reddit posts and comment trees about the Vice President Sara Duterte impeachment proceedings for the **PH-VP-Impeach26** sentiment dataset.

**Default mode:** [Arctic Shift](https://arctic-shift.photon-reddit.com/) public archive API (no Reddit OAuth). Usernames and URLs are redacted at write time. Each record keeps a `thread_id` for later thread-grouped train/test splits.

Also supported: `--mode json` (reddit.com `*.json`) and `--mode praw` (official API if you get credentials).

## Setup

```bash
cd /home/jpty/NLP_FinalProj
python -m venv .venv
# bash/zsh:
source .venv/bin/activate
# fish:
# source .venv/bin/activate.fish
pip install -r requirements.txt
cp .env.example .env
```

Or skip activation and call the venv Python directly:

```fish
.venv/bin/python scripts/collect_reddit.py --max-submissions 2
```

Edit `.env` and set a **unique, descriptive** User-Agent (required):

```
REDDIT_USER_AGENT=PH-VP-Impeach26/0.1 (academic CMSC176; contact you@school.edu)
```

## Configuration

Edit [`config/queries.yaml`](config/queries.yaml):

- `subreddits`, `arctic_shift.after`, `window_days`, `keywords`
- `arctic_shift.seed_submission_ids` — known megathread IDs (fast path)
- `collection.target_records`

## Usage

Dry-run:

```bash
.venv/bin/python scripts/collect_reddit.py --dry-run
```

Smoke test (Arctic Shift, default):

```bash
.venv/bin/python scripts/collect_reddit.py --max-submissions 2
```

Full collection:

```bash
.venv/bin/python scripts/collect_reddit.py
```

Other modes:

```bash
.venv/bin/python scripts/collect_reddit.py --mode json --max-submissions 2
.venv/bin/python scripts/collect_reddit.py --mode praw --max-submissions 2
```

### How Arctic mode works

1. Load optional seed thread IDs from config  
2. Scan subreddit posts in date windows (keyword search times out on huge subs)  
3. Keep posts whose title/body match impeachment keywords  
4. Fetch each thread’s comment tree from `/api/comments/tree`  
5. Write redacted JSONL

Be polite: default **12 requests/minute**, with retries on archive timeouts.

### Outputs

Written under `data/raw/reddit/` (gitignored):

| File | Contents |
|------|----------|
| `reddit_posts_comments.jsonl` | One redacted post/comment per line |
| `seen_ids.json` | Submission ids already processed (resume-friendly) |
| `run_manifest.json` | Run metadata and counts |

### Record fields

`id`, `platform`, `record_type` (`submission` \| `comment`), `thread_id`, `parent_id`, `created_utc`, `subreddit`, `score`, `text`, `permalink`, `query_matched`, `collected_at`, `author` (always `[REDACTED]`).

## Cleaning and pre-labeling

After collection, clean the raw JSONL (proposal steps 1–6), then optionally attach **LLM tone suggestions** for faster human review. Suggestions are **not** gold labels.

```bash
# 1. Clean + filter + near-dedupe → data/processed/reddit_cleaned.jsonl
.venv/bin/python scripts/clean_reddit.py

# 2. Local Ollama suggestions (resume-safe). Requires ollama serve + a pulled model.
ollama serve   # in another terminal if needed
ollama pull llama3.2:3b
.venv/bin/python scripts/prelabel_sentiment.py --model llama3.2:3b

# Smoke test a few rows first:
.venv/bin/python scripts/prelabel_sentiment.py --model llama3.2:3b --max-records 5

# 3. Export dual-annotator CSV
.venv/bin/python scripts/export_annotation.py
```

Outputs:

| Path | Contents |
|------|----------|
| `data/processed/reddit_cleaned.jsonl` | Usable records with `text_raw` / `text_clean` |
| `data/processed/clean_manifest.json` | Drop counts by reason |
| `data/processed/reddit_prelabeled.jsonl` | Same + `label_suggestion` (positive/neutral/negative) |
| `data/annotation/reddit_for_annotation.csv` | Sheet for annotators A/B + adjudication |
| `data/annotation/LABELING_GUIDE.md` | Tone definitions (not stance) |
| `data/processed/reddit_final.jsonl` | **Final Reddit export** — `label` = `annotator_a` (Claude Sonnet / agent pass; not waiting on B) |
| `data/annotation/reddit_final.csv` | Same finals as flat CSV |
| `data/annotation/reddit_final_laya.csv` | Laya-ready `text,label,thread_id,id` |

Rebuild finals from the filled A column (no re-labeling):

```bash
.venv/bin/python scripts/export_reddit_final.py
```

### Annotation UI

Local browser app (keyboard-first). Saves into the CSV on every label.

```bash
.venv/bin/python scripts/run_annotation_ui.py
# open http://127.0.0.1:8765
```

- Roles: Annotator A / B / Adjudicator
- Queues: unlabeled, disagreements, labeled, all
- Keys: `1` positive · `2` neutral · `3` negative · `←`/`→` navigate · `U` clear · `?` guide

### Mobile annotator (Vercel)

Phone-friendly Next.js app in [`web/`](web/) with the same CSV schema. Labels persist via **Vercel Blob** (falls back to `web/data/labels.json` locally). Export: `/api/export`.

```bash
cd web
npm install
npm run dev   # http://127.0.0.1:3000
```

Default role on phone: Annotator B (A is prefilled). Shows optional A reference while labeling B.

Cleaning / store tests: `PYTHONPATH=src .venv/bin/python -m pytest tests/test_clean.py tests/test_annotation_store.py -q`

## Notes

- Re-running collection skips submissions in `seen_ids.json`.
- Reddit.com public `*.json` is often HTTP 403 from some networks — prefer Arctic mode.
- Offline parse checks: `PYTHONPATH=src python tests/test_public_json_parse.py`
- This phase covers **Reddit only**. X collection and gold adjudication remain separate.
- Do not treat LLM `label_suggestion` as final labels; fill `annotator_a` / `annotator_b` per the proposal.
