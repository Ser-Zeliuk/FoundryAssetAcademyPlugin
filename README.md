# Foundry Training Builder (v0)

A Claude plugin that builds client-specific Palantir Foundry training decks from
the indexed master slide library. Claude plans; Python scripts execute. All Drive
and Slides access goes through the built-in Google connectors: no OAuth, no
service account, no network calls from scripts.

Design: `CLAUDE.md` and "Foundry Training Builder: build plan and design review".

## Skills

| Skill | Who | Does |
| --- | --- | --- |
| `/verify` | everyone, first | Connectors, master reachable, master revision, index snapshot age and canary |
| `/extract` | maintainer | Master deck → draft index workbook (uploaded as the index Sheet) + cleanup list for the master |
| `/plan` | trainer | Curriculum → spec YAML → slide selection → flags → `plan.json` → approval. Dry run, touches no deck |
| `/build` | trainer | Approved plan → one copied deck per day, pruned, ordered, agendas/dividers generated, tokens filled → QA → manifest + report |
| `/setup` | maintainer, once | Creates the `Foundry Training Assets/` folder tree, records folder IDs |
| `/ingest`, `/feedback` | — | Stubs: planned for Phases 4 and 5 |

## Setup

1. Connect the **Google Drive** and **Google Slides** connectors (`/mcp` in Claude Code).
2. Install from this repository's marketplace:
   `/plugin marketplace add <path or git URL of this repo>`, then `/plugin install foundry-training-builder`.
3. Python 3.9+ with PyYAML (`pip install pyyaml`). Everything else is stdlib.
4. Maintainer: run `/setup`, then `/extract`, and record the index Sheet's ID in `config/index_sheet_id.txt`.

## Repository

```
.claude-plugin/       plugin.json, marketplace.json
config/               master_deck_id.txt, index_sheet_id.txt, drive_folders.json
data/                 index_snapshot.json (committed by the maintainer at each sync, for diffs)
references/           connectors.md: the connector protocol every skill follows
skills/               verify, extract, plan, build, setup, ingest (stub), feedback (stub)
scripts/              the executor (below)
templates/            curriculum_spec.yaml, build_report.md
tests/                python3 -m unittest discover tests
```

Runtime files go to `./.ftb/` in the current directory (`FTB_WORK` overrides it).

## Scripts

| Script | In → out |
| --- | --- |
| `index_sync.py` | xlsx export of the index Sheet → `index_snapshot.json` (canary checked) |
| `verify_env.py` | master metadata + Slides header + snapshot → `verify.json` |
| `slides_extract.py` | `read_presentation` results → `extract.json` + cleanup list |
| `index_draft.py` | extract + drafted fields → index workbook (all tabs, canary last) |
| `spec_check.py` | curriculum YAML → normalised spec with timetable and `spec_hash` |
| `candidates.py` | spec + snapshot → candidates per agenda item (stage 1; counts only, no ranking) |
| `plan_check.py` | `check`: draft plan → `plan.json` with flags; `approve`: stamps approval + `plan_hash` |
| `build_requests.py` | `precheck`, `record-copy`, `requests`: approved plan → guarded batchUpdate per day |
| `qa_scan.py` | built deck → QA findings (client terms, leftover placeholders, order) |
| `manifest.py` | plan + QA → manifest xlsx + build report |
| `ftb_common.py`, `xlsx_io.py`, `slides_json.py` | shared helpers (stdlib xlsx, Slides JSON walker) |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | ok |
| 1 | a check failed: blocking flag, stale or truncated snapshot, QA not deliverable (report files are still written) |
| 2 | bad input: missing or malformed file |
| 3 | a guard refused: master ID, an ID that copy_file did not return, unapproved or edited plan, plan drift |

## Safety rules enforced in code

- **D-1, never edit the master.** `build_requests.py` refuses the master's ID and any presentation that
  `copy_file` didn't return in this build (`build_state.json`).
- **Guarded writes.** Every batch carries `writeControl.requiredRevisionId` from a fresh read of the copy.
- **Plan is the contract.** `/build` runs only an approved plan whose `plan_hash` still matches. It stops on drift
  (master `modifiedTime` or index content changed since the plan).
- **I-4.** Drafted rows are always `draft`; review fields are never filled by the scripts.
- **Client references are marked, not rewritten.** `/extract` marks `client_refs=yes` with the `client_terms` found
  (registry scan, plus Claude reading text, notes and screenshots; new terms are proposed for the registry).
  `/plan` blocks a slide carrying another client's terms and lists neutral alternatives. An example from another
  domain gets an adaptation proposal or a swap, which the trainer approves and the manifest records.
- **Blank means unchecked.** An empty `client_refs_checked` or `screenshots_checked` raises a warning.
- **Nothing written on failure.** Outputs go through temp file + rename.

## Generated slides

Agenda and divider slides are built from hidden template slides in the master,
indexed with `generated=yes` and a `template_kind`:

| template_kind | Tokens |
| --- | --- |
| `daily_agenda` | `{{agenda}}` (one line per slot), `{{day.title}}`, `{{day.number}}`, `{{day.date}}`, `{{client}}` |
| `weekly_agenda` | `{{week}}` (one line per day) + the day tokens; Day 1 deck only, multi-day trainings |
| `divider` | `{{session.title}}`, `{{session.time}}`, `{{session.trainer}}`, `{{session.block}}` + the day tokens |

Until the master has these templates, `/plan` warns `missing_template` and `/build` skips those slides.

## Known v0 limits

- Google Slides connector tool signatures were not available when v0 was written; the scripts use the standard
  Slides REST JSON. Check `references/connectors.md` against the live tools on first use.
- The Sheets connector isn't used: index uploads are new Sheets via Drive, and the Build log row is printed for manual paste.
- Chart labels (linked Sheets) and text inside pictures can't be scanned; pictures need a visual check.
- `/ingest` and `/feedback` are stubs.
