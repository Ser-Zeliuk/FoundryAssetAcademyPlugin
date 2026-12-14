# Foundry Training Builder: project context

Context handed over from a claude.ai planning chat (Dec 10 to 11, 2026). The full plan and design review lives in the doc "Foundry Training Builder: build plan and design review" (https://claude.ai/artifact/9zYmbFavhHTwjcTMEUwZD6). This file holds the decisions, facts and IDs needed to build.

## What we are building

A Claude plugin that builds a client-specific Palantir Foundry training from an indexed slide library:

1. The trainer gives the client's curriculum (any form).
2. Claude turns it into a curriculum spec (YAML) and plans the decks as a dry run: slide selection per agenda item, time budget, level and gap flags.
3. The trainer approves the plan.
4. Scripts build one Google Slides deck per training day by copying the master deck and deleting the unselected slides. They then reorder, fill placeholders and generate agenda and divider slides.
5. QA checks the result. Output goes to a client folder: day decks, build manifest, gap report.

Spec: "Foundry Academy Training Builder Specification (Draft v0.1)", Google Doc `1jmxoGMtmZHvNG8plXPPpjIFCLKp6rAkYrNtJ8kNFcNg`. WP1 (theory builder) is in scope now. WP2 (exercises) waits for alignment with Sung-Lin. Spec rule numbers (I-1..I-8, D-1..D-6, A-1..A-6, F-1..F-4, E-1..E-11) are used below.

## Decisions (settled Dec 10, 2026)

| Topic | Decision |
| --- | --- |
| Index storage | **Changed Dec 11:** Google Drive, versioned. Each version is a locked JSON file `00_Master Templates/Index/index_vNNN.json` (slides, order, modules, topics, client registry, thresholds, folder IDs, self-hash) with a readable Doc "Slide index vNNN", and names a frozen, locked deck copy `Releases/Foundry Master vNNN`. Published files are never edited: re-index, field edits and reverts each publish a new version after one maintainer's review in chat. No index Sheet, no index in git |
| Plugin repo | **Changed Dec 11:** code only, in `unit8co/foundry-academy-assets` (org repo). It carries one Drive ID, the Index folder (`config/drive.json`); index changes never need a plugin release |
| Building decks | Drive `copy_file` the whole master per training day, then Slides `deleteObject` for unselected slides. A Drive copy keeps slide object IDs |
| Masters | One master deck for all modules. Revisit at about 800 to 1,000 slides (file size, editor speed) |
| Curriculum spec | YAML that Claude writes from the trainer's notes, shown back for confirmation, stored in the client's `00_Input` |
| Plugin home | This separate repository, with its own marketplace |
| Backup slides | Decided per training: if a topic (e.g. Automate, AIP) needs more depth than the main slides give, `/plan` asks whether to include that topic's backup slides |
| Exercises | Open: decide with Sung-Lin at the WP2 alignment. Option on the table: an Exercises tab in the same index, linked to the slides each exercise needs; Foundry resources stay on Foundry as Marketplace packages |

Open questions: who maintains content (TBD); whether slides from the advanced client trainings (CRe) may be reused for other clients; whether the org allows the Google Slides and Sheets connectors for all trainers; which trainings come next (picks the Phase 3 test curricula).

## Design rules

- **Claude proposes, scripts execute.** `/plan` writes `plan.json` (spec hash, the index version and release deck it is pinned to, ordered slides per day with their fingerprints, flags). `/build` executes only a saved, approved plan.
- **Never edit the master (D-1).** Trainers are viewers on the master folder; the build script refuses any Slides batch whose presentation ID is the master's or a release deck's; builds only touch the ID returned by `copy_file`.
- **Builds copy the release, not the live master.** Day decks are copies of the plan's frozen release deck, so unpublished master edits never reach a client and old plans stay buildable.
- **Guarded writes.** Every Slides batch carries `requiredRevisionId` from a fresh read, except batches of only `replaceAllText`.
- **Clean the master once.** Client references are removed at ingestion. Builds only fill placeholders and scan against the client term registry as a safety net.
- **The index is read at build time, not the deck.** Stage 1 filters in a script (module, level, persona, status); stage 2 Claude judges on summaries; stage 3 looks at thumbnails of borderline slides only.
- **No vector search.** About 100 to 130 tokens per index row; whole-index reads stay comfortable to about 500 slides, filtered reads to a few thousand.
- **Config lives in the index version, not in code:** master deck ID, Drive folders, modules, topics with synonyms, client registry, thresholds. Content changes never need a plugin release; only logic changes do.
- **Re-index only what changed, and review before publishing.** Each slide has a `content_hash` fingerprint. `/reindex` (a maintainer, after editing the master, triggered by hand) copies the master to a release deck, diffs it against the latest version, confirms the changed-slide list with the maintainer, drafts only added and edited slides, retires removed ones, shows the field-level report, and publishes only on a yes. `/build` refuses a planned slide whose fingerprint in the copy differs from the index.
- **Fail fast.** `/verify` runs first: index pulled and valid, connectors present, master reachable, master changed since the last re-index (note).

## Patterns copied from the team's plugins

From `ku-asset-search`:
- All Drive access through the built-in Google Drive connector. Scripts never touch the network; no OAuth, client library or service account.
- Never `read_file_content` for data that must be complete (in ku-asset-search it truncated 315 rows to 98 with no marker): the index is fetched with `download_file_content` and checked against its own hash.
- Scripts never rank or truncate; they print counts. Widen before rating anything "missing".
- Blank review fields mean unchecked, not clean.
- Exit codes as a contract; nothing written on failure; no script named after a stdlib module (`inspect.py` once broke every xlsx parse).
- A Drive shortcut returns nothing when read: follow it to the target.

From `unit8-slide-changer` 0.2.0 (`convert` skill):
- Used only at ingestion, for decks not in the Unit8 template. It works on local .pptx with python-pptx and has no Drive connection.
- Adopt its tokens library-wide: `[Client]`, `[Client claims system]`, `[Client sponsor]`, `[Project]`. The master also has an old `<client …>` style to remove.
- Reuse its `qa_check.py` X1 scan (slide text, notes, tables, chart labels, alt text, shape names, hyperlinks, metadata) on every built deck, against a cumulative client registry.
- Reuse its review-log template for the build report. Pictures need a visual check; text scans can't see names in screenshots.

## Platform facts (verified Dec 10, 2026)

- Slides REST API cannot copy a slide into another presentation (`duplicateObject` is same-deck only). Apps Script `insertSlide`/`appendSlide` can; not used in v1.
- A Drive copy of a whole presentation preserves object IDs (Google Slides API overview).
- Google Slides connector tools: `read_presentation`, `read_slide_page`, `read_slide_page_thumbnail`, `update_presentation` (batchUpdate: `deleteObject`, `updateSlidesPosition`, `duplicateObject`, `replaceAllText`, `createSlide`). Use field masks: an unmasked read of a few slides can exceed 150 KB.
- The Drive connector can usually only change files it created. It can read and copy the master but not edit it, and fully controls its own copies. `create_file` can disable inherited permissions on new folders and converts uploads to Google formats by default.
- Drive export cap: 10 MB per export. Sheets cap: 20 million cells. Slides: 100 MB documented ceiling for converted decks.
- Connector status on Dec 10: Google Drive connected; Google Slides and Google Sheets available in the org but not connected for the user.

## Key Drive files

| What | ID |
| --- | --- |
| Master deck v2 (Google Slides, 148 slides, 12.9 MB): keep as the permanent master | `15F2RKCrq2Iql3D8hi9UsaajC-8IfJB6e_woWrdxhutY` |
| Master deck v1 (archive) | `1JIgzlgAAl9vnuGfWzKcwXJiZtmt4jUpte3V8K2Rx1Xk` |
| Spec draft v0.1 | `1jmxoGMtmZHvNG8plXPPpjIFCLKp6rAkYrNtJ8kNFcNg` |
| Folder `22_Palantir Foundry Academy` (planned home of `Foundry Training Assets/`) | `1Y3s-opND3JC5vAnrFDPVUFLXSX94q7La` |
| Folder with BSCI Day PDFs, AI FDE PDF, Module 6/7/10 decks | `1OFg8wFy4nWmpgtmJ9KHz1qxhGAcwornv` |
| Folder with advanced (CRe) .pptx originals | `1Vq7hILx0bgmlJJOvaKqWmOH-9MAmjB3a` |
| Dec 9 Serhii/Marc call transcript | `1IEFuV6VEKzjb_m5aW4oWAmwr1DnKwewnxHCo71llG48` |

Source decks to ingest (prefer .pptx over PDF; the slide-changer gets notes and tables only from .pptx):
- Advanced (CRe): AIP and Automate (two versions: `17hSok0Mmp0p-ymPGPrwKqjnWCn7ONpjg` dated 032026, `1t6qLt0y8m9HkQ1JV-35gionbm5f87xnX` older; confirm which is current), Spark Optimization `1NLID82AqeF5nbtUkxbInFA5SDBJUdFxi`, Policy Management and Restricted Views `1-FYcqXS7WmBdOq2ipCLkcDhZj5UNJUwH`, Incremental `1y-us6gNlBBBTm7LQsETWrcJcxHvD7lq1`, Python Functions and Publishing `1BxaNoT4wNtPb8N_Uya7TubfiOJyUSdv5`, Machinery `18rEObTDrfqrSAmiiSmL8ldQP0cW_a8cT`, Data Engineering Training 2024 revised `1YnxWj_sXWT5Yfx_-htJ2Zb_PloJ6LDPy`.
- AI FDE / AIP: Module 6 Stargate Fundamentals `1OyErp2pR0khED7N0WchdHQGS1IQ9OVjv`, Module 7 Stargate AIP Theory `1BlKmDy7DvVpf9x8tGc8WNwwnjUDibZ70`, Module 10 Stargate AIP Hands-on `1wPkRUPV2w8Wm3lgjZFSI1U2iT5FDOqRh`, `ai_fde_trainings.pdf` `1QNUtFHGL5uKZmn4ifr_J6n0R68COfouj`.
- Day PDFs (exports of the advanced material, 63 + 74 + 41 pages): Day 1 `1Qven-Co1w6MRYzua4YRSHbTTkVM-YUOE`, Day 2 `1zgAGAsEP08uOoU7Ido0BaGdIRUNX0dLX`, Day 3 `1aj3XxiwezfbuNgY2e2hw39NcG4QApUCo`.
- Older Unit8 academies: EF Foundry Academy Jan/Feb 2025 (TypeScript, AIP, Ontology, Workshop, Overview Slide), Unit8 Foundry Academy_Feb2025.

## Master deck findings (from its text export)

- 33 slides carry a "used" marker; 132 on-slide "ID n"/"ID new-n" labels; 98 "Backup" labels; slide 1 is an internal work note. Move all of these into index fields.
- Client references: slide 7 titled with the BSCI client name (team slide → make it generated); slide 84 describes another client's access process (Stargate AI FDE app, ServiceNow/ContactOne request).
- Domain examples: medtech devices, MDR reportability and a named site on Ontology slides; BSCI container and shift story on the capstone slide 95.
- Dense/light variant pairs: 14/15, 30/31, 43/44, 45/46, 47/48, 54/55, 77/78, 91/93, 97/98; the AI capability progression appears 3 times (11, 33, 70).
- Agendas and dividers carry BSCI times and TH codes: replace with hidden template slides using `{{tokens}}`.
- Volatile content: model token prices on slide 92; both "AIP Chatbot Studio" and "Agent Studio" used for the agent builder.
- At least a dozen master slides reuse text from the advanced PDFs: track `source_deck`.

## Index fields to add to the spec's 17

`master_object_id` (primary key), `notes_tag` (`[[PIP-014]]` first line of speaker notes, fallback key), `variant_group` + `variant` (presenter/reference), `depth` (core/bonus/backup), `generated`, `placeholders`, `contains_screenshots` (+ check date), `client_refs_checked` (date + reviewer), `source_deck` (file ID + page), `used_in` (build IDs), `est_minutes` (required for content slides). Also `content_hash` (fingerprint) and `client_refs` (list of client terms; non-empty blocks the slide for other clients). Stored in the index version file (empty fields left out); the maintainer's review at /reindex replaces per-row review fields.

## Drive layout (planned)

```
Foundry Training Assets/              (under 22_Palantir Foundry Academy)
  00_Master Templates/                Master deck, spec template   (trainers: view only)
  01_Ingestion/Inbox                  shortcuts to source decks (restricted)
  01_Ingestion/Converted              slide-changer outputs + review logs
  02_Trainings/<YYYY-MM>_<Client>_<level>/
    00_Input  01_Builds/v1..  02_Delivered  03_Feedback
  99_Archive
```

## Checks run by /plan and after /build

Blocking: client term found; leftover placeholder (`[Client`, `<client`, `{{`); a planned slide changed since indexing (fingerprint), or its index entry changed since the plan.
Warning: level mismatch (above-level slide without opt-in, or >15% above level per day); topic missing or partial; missing prerequisite; time overrun; stale content (banner); unreviewed entry; wrong-domain example; unchecked screenshot; duplicate variant.
Info: persona mismatch.
Thresholds live in the index version (`thresholds`); change them with a /reindex field edit.

## Build phases

0. Set up (2 to 3 days): folders and permissions, freeze master ID, connect Slides/Sheets connectors, repo skeleton (`.claude-plugin/plugin.json`, `skills/`, `scripts/`, `master_deck_id.txt`, `index_sheet_id.txt`), spec template.
1. Clean master, fill index (5 to 8 days): extract per slide; move curation notes off slides; sanitise; mark domain slides; template agendas; pair variants; LLM drafts fields, named reviewer sets `valid`; seed client registry.
2. `/verify` and `/plan` (about 5 days). Exit gate: the BSCI curriculum plan picks most of the 33 "used" slides, every miss explained.
3. `/build` and QA (about 5 days). Exit gate: BSCI rebuild plus two synthetic curricula build without manual deck fixes.
4. `/ingest` (about 5 days + conversion): advanced .pptx first, then EF 2025 decks. Re-ingesting never duplicates (I-6).
5. Freshness and feedback (about 3 days): review dates (3 months volatile, 8 months stable), `/feedback`, harvest edits back to master.
6. Optional hosted executor (DemoHub / MCP) only if people without Claude need it.

Scale limits: Claude whole-index reads about 500 slides (then filter first); single master about 800 to 1,000 slides; one maintainer's review load about 1,000 to 1,500 slides; the index file goes through one `create_file` call when published (about 1 KB per slide), so split it per module past about 500 slides.
