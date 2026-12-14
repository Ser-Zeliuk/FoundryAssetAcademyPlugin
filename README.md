# Foundry Training Builder (v0)

A Claude plugin that builds client-specific Palantir Foundry training decks from
the indexed master slide library. Claude plans; Python scripts execute. Drive and
Slides access goes through the built-in Google connectors (no OAuth, no service
account). The slide index lives on Google Drive as numbered, locked versions; this
repository holds only the plugin's code.

Design: `CLAUDE.md` and "Foundry Training Builder: build plan and design review".

## How the pieces fit

```
Master deck (live, maintainers edit)
   │  /reindex: copy → read → diff → review → publish
   ▼
00_Master Templates/Index/index_v003.json   + "Slide index v003" Doc   (locked)
00_Master Templates/Releases/Foundry Master v003                       (locked, frozen copy)
   │
Trainer: curriculum --/plan--> plan.json (pinned to v003, approved) --/build--> day decks copied from the v003 release
```

- **Every change is a new version.** `/reindex` freezes a copy of the master, re-indexes only added and edited
  slides (per-slide fingerprints), retires removed ones and updates the order. The maintainer reviews the changes
  twice: first the list of changed slides, then the index fields. On approval it publishes `index_vNNN.json`, a
  readable Doc and the frozen deck, and locks all three. Field fixes and rollbacks are new versions too.
  Nothing is ever edited in place.
- **Builds are exact.** A plan is pinned to one index version. `/build` copies that version's frozen release deck,
  so unpublished edits in the master never reach a client deck, and a plan made on an older version still builds
  the same way.
- **No index changes in this repository.** Index changes never need a plugin release; only logic changes do.

## Skills

| Skill | Who | Does |
| --- | --- | --- |
| `/verify` | everyone, first | Loads the latest index version from Drive, validates it, checks connectors, master and release deck |
| `/reindex` | maintainer | After editing the master: changed slides only → review → new version. Also field edits and revert |
| `/plan` | trainer | Curriculum → spec YAML → slide selection → flags → `plan.json` → approval. Dry run, touches no deck |
| `/build` | trainer | Approved plan → one copy of the release deck per day, pruned, ordered, agendas/dividers generated, tokens filled → QA → manifest + report |
| `/setup` | maintainer, once | Creates the Drive folder tree and the empty index version 0 |
| `/ingest`, `/feedback` | — | Stubs: planned for Phases 4 and 5 |

## Setup

1. Connect the **Google Drive** and **Google Slides** connectors (`/mcp` in Claude Code, Settings → Connectors in
   Claude Desktop).
2. Install the plugin from this repository's marketplace:
   `/plugin marketplace add unit8co/foundry-academy-assets`, then `/plugin install foundry-training-builder`.
3. Python 3.9+ with PyYAML (`pip install pyyaml`). Everything else is the standard library.
4. Maintainer, once: `/setup`, put the Index folder ID into `config/drive.json`, release the plugin, then
   `/reindex` for the baseline.

## This repository

```
.claude-plugin/       plugin.json, marketplace.json
config/drive.json     the Index folder ID (the only Drive ID the plugin carries)
references/           connectors.md: the connector protocol every skill follows
skills/               verify, reindex, plan, build, setup, ingest (stub), feedback (stub)
scripts/              the executor (below)
templates/            curriculum_spec.yaml, build_report.md
tests/                python3 -m unittest discover tests
```

Runtime files go to `./.ftb/` in the current directory (`FTB_WORK` overrides it), including the cached index
versions in `.ftb/index/`.

## The index file

One JSON document per version (compact, about 1 KB per slide):

| Key | What |
| --- | --- |
| `version`, `kind`, `created_at`, `created_by`, `parent_version`, `parent_hash` | History: reindex, edit, revert or init |
| `master_deck_id`, `master_modified`, `master_revision` | The live master and the state that was indexed |
| `release`, `releases` | The frozen deck this version describes, and every earlier one (all protected from writes) |
| `drive` | Folder IDs: index, releases, trainings, … |
| `slides`, `order` | One entry per slide (empty fields left out), deck order of the live ones |
| `modules`, `topics`, `client_registry`, `thresholds` | Vocabulary and settings |
| `hash` | Over everything else; a truncated download or hand edit fails to load |

## Scripts

| Script | In → out |
| --- | --- |
| `index_store.py` | `init`: version 0; `latest`: Drive listing → newest version (`--expect` guards concurrent publishes); `load`: download → checked, cached index |
| `slides_extract.py` | `read_presentation` results → `extract.json` (fingerprints, text, client terms) + cleanup list |
| `reindex.py` | `diff`: extract vs. index; `write`: drafts → next version + report; `edit`: field fixes; `revert`: older content as a new version |
| `render_index.py` | index → readable markdown (also the body of each version's Doc) |
| `verify_env.py` | index + master and release metadata + Slides header → `verify.json` |
| `spec_check.py` | curriculum YAML → normalised spec with timetable and `spec_hash` |
| `candidates.py` | spec + index → candidates per agenda item (stage 1; counts only, no ranking) |
| `plan_check.py` | `check`: draft plan → `plan.json` with flags, fingerprints and the index version; `approve`: stamps approval + `plan_hash` |
| `build_requests.py` | `precheck`, `record-copy`, `requests`: approved plan → guarded batchUpdate per day |
| `qa_scan.py` | built deck → QA findings (client terms incl. layouts, leftover placeholders, order) |
| `manifest.py` | plan + QA → manifest xlsx + build report |
| `ftb_common.py`, `slides_json.py`, `xlsx_io.py` | shared helpers (index loading and validation, Slides JSON walker and fingerprint, stdlib xlsx) |

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | ok |
| 1 | a check failed: invalid index, duplicate versions, blocking flag, QA not deliverable (report files are still written) |
| 2 | bad input: missing or malformed file, index hash mismatch |
| 3 | a guard refused: master or release deck ID, an ID that copy_file did not return, unapproved or edited plan, wrong index version, a planned slide that differs from the index, a stale publish |

## Safety rules enforced in code

- **D-1, never edit the master.** `build_requests.py` refuses the master's ID, every release deck's ID, and any
  presentation that `copy_file` didn't return in this build (`build_state.json`).
- **Guarded writes.** Every batch carries `writeControl.requiredRevisionId` from a fresh read of the copy.
- **Plan is the contract.** `/build` runs only an approved plan whose `plan_hash` still matches, against exactly the
  index version (version and hash) it was made from, and only when every planned slide's fingerprint in the copy
  equals the indexed one.
- **Reviewed, append-only index.** A version is published only after the maintainer approves its report; it is
  never edited afterwards. `reindex.py` validates the whole new version and writes nothing when it is invalid;
  `index_store.py latest --expect` stops a publish when someone else published first.
- **Client references are marked, not rewritten.** `/reindex` sets `client_refs` from registry hits plus references
  Claude finds in text, notes and screenshots, and adds new registry terms. `/plan` blocks a slide carrying another
  client's terms and lists neutral alternatives; an example from another domain gets an adaptation proposal or a
  swap, which the trainer approves and the manifest records.
- **Nothing written on failure.** Outputs go through temp file + rename.

## Generated slides

Agenda and divider slides are built from hidden template slides in the master,
indexed with `generated: true` and a `template_kind`:

| template_kind | Tokens |
| --- | --- |
| `daily_agenda` | `{{agenda}}` (one line per slot), `{{day.title}}`, `{{day.number}}`, `{{day.date}}`, `{{client}}` |
| `weekly_agenda` | `{{week}}` (one line per day) + the day tokens; Day 1 deck only, multi-day trainings |
| `divider` | `{{session.title}}`, `{{session.time}}`, `{{session.trainer}}`, `{{session.block}}` + the day tokens |

Until the master has these templates, `/plan` warns `missing_template` and `/build` skips those slides.

## Known v0 limits

- Google Slides connector tool signatures were not available when v0 was written; the scripts use the standard
  Slides REST JSON. Check `references/connectors.md` against the live tools on first use.
- Publishing passes the index file through one `create_file` call: about 125 KB for 148 slides. Past roughly
  500 slides, split the file per module.
- Each version after a deck change adds a frozen deck copy (about 13 MB today); move old ones to `99_Archive` if
  space matters, but keep those that plans still point to.
- A picture replaced in place at the same size doesn't change a slide's fingerprint (the Slides API exposes no stable
  image fingerprint).
- Chart labels (linked Sheets) and text inside pictures can't be scanned by script; Claude checks thumbnails during
  `/reindex`, and the trainer looks at the pictures listed in the build report.
- `/ingest` and `/feedback` are stubs.
