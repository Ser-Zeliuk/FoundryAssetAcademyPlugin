# Foundry Training Builder: build plan and design review

Dec 10, 2026 · @Serhii Zeliuk

## Summary

A Claude plugin is the right v1 tool, but four assumptions should change before building: plan before copying, never copy the index, clean the master once, and read the index rather than the deck at build time. Two design rules come with them: scripts execute what Claude plans, and no vector search is needed.

- **Plan first, copy second.** Selection, level checks and gap flags run as a dry run the trainer approves. Copying comes after, so a wrong scope costs minutes, not a rebuilt deck.
- **Copy the master whole, then delete.** The Slides API cannot copy one slide into another presentation. A Drive copy of a whole presentation keeps every slide's object ID, so each slide in a client deck traces back to its index entry.
- **One index, many manifests.** The master index stays the single source of truth. Each client folder gets a generated build manifest that points at index entries, not a copy of the index.
- **Clean the master once.** Legacy client references are removed when a slide enters the library, not in every training build. The build only fills placeholders for the new client and scans for leftovers as a safety net.
- **Claude proposes, scripts execute.** Claude maps the curriculum to slides and writes a plan file. Python scripts turn the plan into Slides API calls and checks, so the same plan always gives the same deck.
- **No vector search needed.** At 148 slides today (theoretically up to 400 later) and about 100 tokens per entry, the whole index fits in one context, the way ku-asset-search handles its 315 rows.

Two blockers come before any build: the Google Slides connector is in your org's connector list but not connected on your account, and the master exists as two separate files (v1 and v2), so its file ID is not yet stable.

## What was reviewed

The master deck already holds most of what the builder needs, but it also carries curation notes, two client names and BSCI-specific schedules that a builder would copy into the next client's deck.

| Source | What it is | What it showed |
| --- | --- | --- |
| Spec draft v0.1 (Dec 9) | WP1 to WP3, 17-field index schema, rules I-1 to I-8 and D-1 to D-6 | The base for this plan; its rule numbers are reused here |
| MASTER\_Nov26\_BSci\_Foundry\_Training\_Unit8\_v2 | Google Slides, 148 slides, 12.9 MB, shared drive | A separate v1 file also exists; the Drive connector can read and copy it but not edit it |
| Day 1 to 3 PDFs | 63 + 74 + 41 pages titled "Advanced Stargate Trainings" | Advanced, mostly pro-code material (Polars, incremental transforms, Spark tuning, Funnel indexing, Python functions, Jest tests, materializations). Not in the Unit8 template; "Stargate" appears 23 times |
| Other Drive training decks | EF Foundry Academy 2025 (TypeScript, AIP, Ontology, Workshop), Unit8 Foundry Academy Feb 2025, an advanced academy folder | Candidates for later ingestion; none are in the ku-asset-search index (2 Foundry training rows, snapshot 86 days old) |
| Serhii and Marc call, Dec 9 | Meeting transcript | Theory slides seen as close to reusable; domain examples need marking; advanced trainings need more pro-code content |
| ku-asset-search, unit8-slide-changer 0.2.0 | Team skill and plugin | Drive access pattern, sanitisation rules, QA scripts (next section) |

What the master deck contains beyond content, from its text export:

- **Curation notes on slides:** 33 slides carry a "used" marker; the deck holds 132 on-slide "ID n" or "ID new-n" labels and 98 "Backup" labels. Slide 1 is an internal work note.
- **Legacy client references:** slide 7 is titled with the BSCI client name and lists the Unit8 team. Slide 84 describes another client's access process (its platform name and a ServiceNow request).
- **Two placeholder styles:** 7 "\[Client …\]" tokens and 4 "\<client …>" tokens.
- **Domain examples:** medtech devices, MDR reportability and a named site on the Ontology slides; the BSCI container and shift story on the capstone slide.
- **Intentional duplicates:** dense and light versions of the same slide (14/15, 30/31, 43/44, 45/46, 47/48, 54/55, 77/78, 91/93, 97/98), and the AI capability progression three times (11, 33, 70).
- **Schedule-bound slides:** the day agendas and session dividers carry BSCI times and TH codes.
- **Volatile content:** model token prices on slide 92, and both "AIP Chatbot Studio" (5 times) and "Agent Studio" (21 times) for the agent builder.
- **Mixed origin:** at least a dozen master slides reuse text from the advanced PDFs (datasets vs object types, indexing, Automate tips, roles, markings), so origin tracking matters from day one.

## Lessons from ku-asset-search and unit8-slide-changer

The Drive pattern comes from ku-asset-search: it never authenticates on its own and reads everything through the built-in Google Drive connector. unit8-slide-changer has no Drive connection at all; it works on a local .pptx, so it belongs in ingestion, not in the per-client build.

### ku-asset-search: Drive access and index handling

| What it does | Why it matters | Apply to the builder |
| --- | --- | --- |
| All Drive access goes through the Google Drive connector; scripts never touch the network, no OAuth, no client library, no service account | The connector already holds the user's Google session, so nothing can hang on a consent screen | Same rule. Scripts only parse what connector calls return |
| The index is a Google Sheet; its ID sits in `index_sheet_id.txt`; a TSV snapshot ships with the skill | Answers work immediately and the Sheet stays editable by people | Same for the slide index, plus `master_deck_id.txt` for the master |
| Refresh = `download_file_content` with xlsx export, then `sync.py` | `read_file_content` returned 98 of 315 rows with no truncation marker; csv export drops every tab but the first | xlsx export only, never a read, never csv. Modules, topics and the client registry live as tabs in the same Sheet |
| A canary row is appended last and checked by `verify` | Catches silent truncation in transit | Same canary in the slide index snapshot |
| `verify` first: snapshot age, row count, canary, refresh command | A stale index gives confidently wrong answers | `/verify` runs before every plan and build; it also checks connectors and the master's revision |
| Three stages, cheapest first: filter on columns, judge on summaries, read the file for the top 2 or 3 | The whole index fits in context at stage 2; reading every deck would not | Filter by module, level and status in a script; Claude judges on summaries; thumbnails only for borderline slides |
| Scripts never rank or truncate; they print counts. Claude handles precision. A thin result widens automatically | "A missing label is not evidence the thing is absent" | Before an agenda item is rated missing, widen to summaries and other source decks, and list the near-misses by name |
| A blank `disclosure_risks` field means unlabelled, not cleared | 211 of 315 rows were blank, including rows naming staff and client figures | Blank confidentiality or domain fields mean unchecked. The builder warns on them |
| Exit codes as a contract; nothing written on failure; no script named after a stdlib module | A broken sync leaves no half-written index; `inspect.py` once broke every xlsx parse | Copy these conventions as they are |

### unit8-slide-changer: conversion and sanitisation

| What it does | Why it matters | Apply to the builder |
| --- | --- | --- |
| Converts a .pptx, PDF, screenshots or a description into the Unit8 template with python-pptx; outputs `<Source>_Unit8.pptx` and a review log | Marc turned a 30-page PDF into a Unit8 deck in about 15 minutes, and ended with a Google Slides version | Step I-1 of ingestion for every non-Unit8 deck (the three advanced PDFs first). Not used at build time |
| `terms.json` maps client terms to neutral tokens: `[Client]`, `[Client claims system]`, `[Client sponsor]`, `[Project]` | One token style makes leftovers easy to scan for | Adopt these tokens library-wide and replace the master's `<client …>` style |
| `qa_check.py` rule X1 scans slide text, notes, tables, chart labels, alt text, shape names, hyperlinks and metadata | Notes and alt text carry names more often than slide text | Run the same scan on every built deck, against a registry of every client term ever seen, not only the current client's |
| Screenshot gate: a picture is kept only if it is a real UI screenshot or a photo, and every kept picture is logged | A text scan cannot see a client name inside a screenshot | Flag `contains_screenshots` in the index; pictures get a visual check at ingestion |
| Restyle only: content rules are flagged, never applied; a short list of allowed text edits | Keeps conversion trustworthy | The builder may delete, reorder and fill placeholders. Everything else is flagged for the trainer |
| Review log template: status counts, slide mapping, replacements, pictures kept, open items | Reviewers know exactly what changed | Base the build report on it |

One caution: the converter's output is .pptx, and Drive converts it to Google Slides on upload. Conversion can shift fonts and spacing, so a converted deck gets one visual check before its slides join the master.

## Your assumptions, checked one by one

Seven of the eleven assumptions hold with changes or as they are; four should change, mostly about the order of the steps and where sanitisation happens.

| Assumption | Verdict | Reason | Change |
| --- | --- | --- | --- |
| A Claude plugin is the best tool | Holds | The org already ships plugins (slide-changer, demohub). Connectors give Drive and Slides access with nothing to host. Curriculum matching needs judgment | Keep Claude on planning; scripts do the execution. A hosted executor stays an option for later (next section) |
| Step 1: copy the master deck into a client folder | Holds | With the Slides REST API, copying the whole deck and deleting is the only way to move slides without Apps Script. The copy keeps slide object IDs | Copy once per training day, after the plan is approved |
| Step 1: copy the index along with the deck | Change it | A copied index forks. Review dates, trainer feedback and fixes never reach the copies, and the copies drift from the master | Write a build manifest instead: per slide, its position, index ID, short description, keywords, source and status, pointing back at the master index |
| Step order: copy, select, adjust, index, flag | Change it | Flags at the end arrive after the expensive work. A beginner track full of advanced slides should be caught before a file exists | Intake, then a dry-run plan with all flags, trainer approval, then copy and prune, adapt, manifest and QA (section 9) |
| Step 3: remove legacy client references in each build | Change it | Every build repeats the same clean-up, and one miss puts client A's names in client B's deck. Spec rule I-7 already keeps unsanitised slides out of the library | Clean the master once at ingestion. Builds only fill placeholders, then scan against the client registry as a safety net |
| Step 3: add new client references on request | Holds, with changes | Text tokens replace reliably with `replaceAllText`. Diagrams with domain nouns, screenshots and code samples do not | Index lists what to replace per slide. Builder fills text tokens; visuals go to the trainer's adaptation list |
| The index works like RAG | Holds, with changes | No embeddings needed at this size: about 100 tokens per slide, so 400 slides is roughly 40k tokens, in one context | A Sheet plus a JSON snapshot. Add a vector store only if the library outgrows one context |
| Claude reads the deck and its description at build time | Change it | The master's text export is 156 KB, about 40k tokens, and adds nothing a good index lacks. Reading it every build is slow and costly | The deck is read once at ingestion. At build time Claude reads the index, plus thumbnails of borderline slides |
| Master assets live in a Drive folder | Holds, with changes | Right place, and the masters already sit in a shared drive. But v1 and v2 of the master are separate files, so index links break at every new version | One permanent master file ID; versions through Drive version history; trainers view-only (section 6) |
| Non-Unit8 slides go through slide-changer | Holds, with changes | Correct tool, but it outputs .pptx and has no Drive hookup | Use it in the ingestion inbox only. Accepted slides are pasted into the master and re-indexed |
| Flag level mismatches and missing topics | Holds, with changes | Both need data that does not exist yet: no slide has a reviewed level, topic or time estimate | Fill and review the index first (Phase 1); thresholds live in config (section 10) |

## Recommended architecture

A Claude plugin with five skills, a handful of Python scripts and the Google connectors covers v1, with nothing to host.

&#91;embedded content: build flow · one approval gate, three read-only stores\]

The trainer approves the plan before any copy exists, so a rejected plan loops back to the spec at no cost. The stores on the left are only read during a build.

### Components

| Component | Runs where | Does | Modelled on |
| --- | --- | --- | --- |
| Skills: `/verify`, `/plan`, `/build`, `/ingest`, `/feedback` | Claude (desktop, web, Claude Code) | The protocol: what to call, in what order, what to report | ku-asset-search SKILL.md |
| Python scripts | Claude's sandbox | Parse the index snapshot, filter, compute flags, validate `plan.json`, turn it into Slides requests, scan for client terms | `ku.py`, `sync.py`, `qa_check.py` |
| Google Drive connector | Anthropic-hosted, the user's own Google session | Copy the master, create folders, export the index as xlsx and decks as PDF | Already connected |
| Google Slides connector | Same | Read decks and thumbnails; `deleteObject`, `updateSlidesPosition`, `duplicateObject`, `replaceAllText` | Not connected yet |
| Google Sheets connector | Same | Write draft index rows at ingestion and slide confirmations after a training | Not connected yet; needed from Phase 4 |
| Slide index Sheet | Shared drive | Source of truth: slides, modules, topics with synonyms, client registry, build log | ku-asset-search index Sheet |
| Master deck | Shared drive | Every approved slide, in one permanent file | Today's v2 |

### Rules that make it repeatable

- **The plan file is the contract.** `/plan` writes `plan.json`: spec hash, index snapshot date, master revision, slides per day in order, flags. `/build` executes only a saved, approved plan, so a re-run gives the same deck.
- **Guarded writes.** Each Slides batch carries the `requiredRevisionId` of a fresh read, so a deck someone edited meanwhile is never patched at stale positions. Batches of only `replaceAllText` are the exception.
- **Rule D-1 (never edit the master), enforced three ways.** Trainers are viewers on the master folder. The build script refuses any batch whose presentation ID is the master's. A build only touches the ID that `copy_file` returned.
- **Fail fast.** `/verify` stops with a one-line fix when a connector is missing, the snapshot is stale or the canary row is gone.
- **Its own repository.** The builder ships from a separate repository with its own marketplace, and reaches trainers through it or the org's plugin list.

### Alternatives considered

| Option | Strength | Weakness | Use it |
| --- | --- | --- | --- |
| Plugin with connectors | No hosting; runs with the user's own permissions; Claude's judgment where it is needed | Every trainer must turn the connectors on; a long build stays in one chat | v1 |
| Apps Script bound to the master | `insertSlide` copies a slide from another presentation, so several masters become possible | A second codebase in another runtime, no judgment, harder for one maintainer | Only as a small helper if pasting slides at ingestion gets tedious |
| Hosted MCP server on DemoHub | One deterministic executor for any client, including a later HTML app | Hosting, a service account on the shared drive, per-user audit trail lost | Phase 6, if people without Claude need it |
| .pptx round trip (export, python-pptx, re-upload) | Reuses slide-changer's python-pptx helpers | 12.9 MB through tool calls, conversion drift twice, slide object IDs lost | No |

## Drive folder structure

Your two-folder idea (Master Templates, Trainings) works; add an ingestion area, number the folders so they sort, and put it under the existing `22_Palantir Foundry Academy` folder on the shared drive.

| Path under `Foundry Training Assets/` | Holds | Who edits |
| --- | --- | --- |
| `00_Master Templates/Foundry Master Deck` | Every approved slide, in one Google Slides file with a permanent ID. Hidden template slides for weekly agenda, daily agenda, session divider, team and gap skeleton | Content maintainers |
| `00_Master Templates/Foundry Slide Index` | Google Sheet with tabs: Slides, Modules, Topics and synonyms, Client registry, Thresholds, Build log | Maintainers edit; trainers comment |
| `00_Master Templates/Curriculum spec template` | The fields from the spec: days, times, breaks, agenda items, level, personas, domain, mini use case, exclusions | Maintainers |
| `01_Ingestion/Inbox` | Decks waiting for conversion or review: the three advanced PDFs, EF Foundry Academy 2025 decks | Maintainers; restricted, since sources still carry client names |
| `01_Ingestion/Converted` | slide-changer outputs and their review logs | Maintainers |
| `02_Trainings/<YYYY-MM>_<Client>_<level>/00_Input` | Curriculum spec, scoping notes, sample data description | Trainer; engagement team only |
| `02_Trainings/…/01_Builds/v1, v2, …` | Day decks, `plan.json`, build manifest, gap and coverage report. A new spec makes a new version; old ones stay (rule D-6) | Plugin writes; trainer edits decks |
| `02_Trainings/…/02_Delivered` | Decks and PDF exports as delivered | Trainer |
| `02_Trainings/…/03_Feedback` | Slide confirmations, trainer notes, participant feedback | Trainer; plugin reads |
| `99_Archive` | Master v1, retired slides, superseded index snapshots | Maintainers |

- **Permissions:** trainers are viewers on `00_Master Templates`. Copying needs read access to the master and write access to the client folder only.
- **Client folders:** create them with inherited permissions off when the client's sample data is confidential. The Drive connector can set this at folder creation.
- **One master, forever:** keep today's v2 file as the master, move v1 to `99_Archive`, and record the master's ID in the plugin (like `index_sheet_id.txt`). A new master file would break every link in the index.
- **Connector limits are a feature here:** the Drive connector can usually change only files it created. It can read and copy the master but not edit it, and it fully controls the copies it makes.

## Slide index: fields to add

The spec's 17 fields are a sound base; eleven additions come straight from what the master deck contains today, and each one feeds a check the builder runs.

| Field | Type | Why it is needed |
| --- | --- | --- |
| `master_object_id` | string, split out of `source` | Primary key for re-runs (rule I-6) and for copy-and-prune: a Drive copy keeps it, so the build deletes by it |
| `notes_tag` | `[[PIP-014]]` as the first line of speaker notes | Fallback key when a slide gets a new object ID (a manual paste, a duplicate). Replaces the 132 on-slide ID labels |
| `variant_group`, `variant` | group ID; presenter or reference | Dense and light versions of nine slides exist today. The builder picks one per group by audience and use |
| `depth` | core, bonus, backup | "Backup" is written on slides 98 times. Backup slides go to an appendix, not the main flow |
| `generated` | yes or no | Agendas, dividers and the team slide are rebuilt from the spec and a people list, never copied (rule A-5) |
| `placeholders` | list of tokens on the slide | Tells the build what to fill (`[Client]`, `{{domain.object_1}}`) and lets QA prove none are left |
| `contains_screenshots` | yes or no + checked date | A text scan cannot see client names in pixels; pictures need a visual check at ingestion |
| `client_refs_checked` | date + reviewer | Blank means unchecked, not clean (the ku-asset-search lesson) |
| `source_deck` | file ID + page of the deck the slide came from | The spec's `origin` enum says Unit8, Cre-derived or Palantir docs, but not which deck. A dozen master slides already trace to the advanced PDFs |
| `used_in` | list of build IDs | Replaces the 33 "used" stickers. Usage plus trainer feedback ranks candidates in the next plan |
| `est_minutes` | number, required for content slides | Spec marks it optional, but rules D-4 and A-3 cannot check timing without it. Default by `slide_type` until reviewed |

Storage: the spec recommends JSON or YAML in GitHub. A Google Sheet as the source of truth fits the maintenance rule better ("one person should be able to run ingestion and reviews without the original engineer"), and the plugin already reads Sheets through the connector. Commit a JSON snapshot to the plugin repository at each sync, so every change still shows up as a reviewable diff.

The Topics tab carries synonyms per controlled topic ("data integration", "ETL" → `pipeline-builder`), because client curricula never use the library's words.

## Step-by-step build plan

Six phases take WP1 from today's master to a plugin that builds a client deck end to end; the effort figures are rough estimates for one engineer, about five to six weeks in total before Phase 6.

### Phase 0: decide and set up (2 to 3 days)

1. Settle the open questions in the last section with Marc and Jonas, and the exercises decision with Sung-Lin.
2. Create the folder structure on the shared drive and set permissions (section 6).
3. Freeze one master: keep the v2 file, move v1 to `99_Archive`, record the master ID.
4. Turn on the Google Slides connector (and Sheets, for Phase 4) for yourself and one trainer; confirm the Drive connector reaches both shared drives.
5. Create the plugin skeleton in its own repository and marketplace: `.claude-plugin/plugin.json`, `skills/`, `scripts/`, `master_deck_id.txt`, `index_sheet_id.txt`.
6. Write the curriculum spec template. The trainer may paste anything (an e-mail, notes); `/plan` turns it into spec YAML and shows it back for confirmation.

**Exit gate:** one master ID, folders in place, connectors answering from a test chat.

### Phase 1: clean the master and fill the index (5 to 8 days)

This is the baseline load (rule I-8), and the phase that decides quality.

1. Extract per slide: object ID, text, speaker notes, thumbnail. Use Slides reads with field masks; a PDF export covers visual review.
2. Move curation notes off the slides: the "used" markers, the ID labels and "Backup" labels become index fields; slide 1 (work note) leaves the deck.
3. Sanitise: rebuild slide 7 as a generated team slide; rewrite slide 84 generically; convert every placeholder to the slide-changer token style; check notes and alt text.
4. Mark domain-bound slides (medtech examples, the container and shift story). Per slide, decide: neutralise it, or keep it as an example slot with tokens.
5. Replace the BSCI-timed agenda and divider slides with hidden template slides carrying `{{tokens}}`.
6. Pair the dense and light variants; fix the "Chatbot Studio" vs "Agent Studio" naming; date the slide 92 prices.
7. Claude drafts every required field (status `draft`); a script writes the xlsx and Drive uploads it as the index Sheet. A named reviewer sets `valid` (rule I-4).
8. Start the client registry with every client, platform, system and person name found so far.

**Exit gate:** every slide has all required fields reviewed; zero registry hits in slide text, notes and alt text; every slide with pictures has a visual check date.

### Phase 2: `/verify` and `/plan` (about 5 days)

1. `/verify`: connectors present, snapshot age and canary, master reachable, master revision recorded.
2. Spec intake and validation: days, minutes, breaks, level, personas, topics, exclusions; default day frame from rule A-4.
3. Stage 1 script: filter by module, level, persona and status; drop `generated` and retired slides.
4. Stage 2: Claude maps each agenda item to topics and picks slides on their summaries; widens before rating anything missing.
5. Checks script: every flag in section 10.
6. Output: `plan.json` plus a coverage and gap report in the client's `01_Builds/vN` folder, for the trainer to approve.

**Exit gate:** run the BSCI curriculum. The plan should pick most of the 33 slides marked "used", and every miss has a reason the trainer accepts.

### Phase 3: `/build` and QA (about 5 days)

1. Create the client folder tree.
2. `copy_file` the master once per training day into `01_Builds/vN`.
3. One guarded Slides batch per deck: `deleteObject` for unselected slides, `updateSlidesPosition` for order, `duplicateObject` + `replaceAllText` for agendas and dividers, `replaceAllText` for client tokens, a visible review banner on outdated slides (rule D-5), optional NEW DRAFT skeletons for gaps.
4. Write the build manifest (a Sheet per build): position, slide ID, master object ID, title, short description, keywords, source, status, adaptation needed, minutes.
5. QA: scan text, notes and alt text against the registry and for leftover tokens; compare slide counts with the plan; export a PDF and look at a sample of slides.
6. Build report, using the slide-changer review log as template.

**Exit gate:** the BSCI rebuild and two synthetic curricula (beginner analysts in banking; advanced pro-code engineers in insurance) build without manual fixes, and a trainer reviews the output in under a day.

### Phase 4: `/ingest` for new decks (about 5 days, plus conversion time per deck)

1. Decks go to `01_Ingestion/Inbox`; non-Unit8 decks run through slide-changer; the review log is checked; the result is uploaded as Google Slides.
2. Claude drafts index rows; a script flags near-duplicates against existing summaries (rule I-5).
3. The maintainer accepts slides and pastes them into the master. Object IDs are recorded and the source deck's client names join the registry.
4. First batch: the three advanced PDFs (pro-code, governance, Spark), then the EF Foundry Academy 2025 decks.

**Exit gate:** ingesting the same deck twice updates rows and never duplicates them (rule I-6).

### Phase 5: freshness and feedback (about 3 days)

1. A Sheet formula sets the next review date (3 months volatile, 8 months stable) and turns status to `review due` (rule F-1).
2. `/feedback` after each training: list the slides used, the trainer confirms or flags each (rules F-2, F-3), `used_in` updates.
3. Harvest: diff the delivered deck against the master on shared object IDs; propose text fixes back to the master, re-sanitised, for the maintainer.

**Exit gate:** one full cycle after a real training.

### Phase 6: optional hosted executor

Move the `plan.json` executor into an MCP server or the DemoHub HTML app only if people without Claude need it, or if several masters must be combined. The skills and the plan format stay unchanged.

## Trainer workflow at run time

Your five steps all stay; they run in a different order, with the flags moved before the copy and a feedback step added after delivery.

1. **Preflight** (`/verify`). Connectors, index snapshot age, master revision. Stops with a fix if anything is missing.
2. **Intake.** The trainer pastes the client's curriculum in any form. Claude writes the spec and asks at most three questions: level, personas, days and times, domain and mini use case, exclusions.
3. **Plan, as a dry run** (`/plan`; your steps 2 and 5). Slide selection per agenda item, time budget, level and gap flags, and the adaptation list. No file is touched. If a topic needs more depth than the main slides give, it asks whether to add that topic's backup slides. The trainer approves, or edits the spec and re-runs.
4. **Copy and prune** (`/build`; your step 1). Client folder created, master copied once per day, unselected slides deleted, order set, agendas and dividers generated.
5. **Adapt** (your step 3). Client tokens filled; slides that need hand work (diagrams, screenshots, code examples in the old domain) listed for the trainer.
6. **Manifest and QA** (your step 4). Per slide: position, short description, keywords, source, status. Registry scan and leftover-token check run here.
7. **Trainer review and delivery.** The trainer edits the copies freely. A changed spec makes a new build version; earlier ones stay.
8. **After the training** (`/feedback`). Slides confirmed or flagged, review dates updated, worthwhile edits proposed back to the master.

## Flags and consistency checks

Thirteen checks run in `/plan` and again after `/build`; three block a deck from going out, the rest go into the report for the trainer to accept or fix.

| Check | Fires when | Severity | Spec rule |
| --- | --- | --- | --- |
| Client term found | A registry term appears in the built deck's text, notes, alt text, shape names or links | Blocking | I-7 |
| Leftover placeholder | `[Client`, `<client` or `{{` remains after the build | Blocking | — |
| Plan drift | The master revision or index snapshot changed between plan and build; re-plan first | Blocking | D-6 |
| Level mismatch | A slide above the requested level enters without the spec asking for it, or over 15% of a day's content slides sit above it (starting threshold) | Warning | D-2 |
| Topic missing or partial | An agenda topic has no match even after widening (missing), or only widened matches (partial); near-misses listed by name | Warning | Gap report |
| Missing prerequisite | A selected slide's prerequisite is absent or comes later in the deck | Warning | D-3 |
| Time overrun | Estimated minutes exceed planned minutes for an agenda item, or a day runs past its end time | Warning | D-4, A-3 |
| Stale content | Status is `review due` or `outdated`; the slide goes in only with a visible banner | Warning | D-5, F-1 |
| Unreviewed entry | A selected slide is still `draft`, or its client-reference check is blank | Warning | I-4 |
| Wrong-domain example | A domain-specific slide's domain differs from the client's and has no token to replace | Warning | Adaptation list |
| Unchecked screenshot | A slide with pictures has no visual check date | Warning | I-7 |
| Duplicate variant | Two slides from the same variant group land in one deck | Warning | — |
| Persona mismatch | Most slides in a block target personas outside the audience | Info | D-2 |

Thresholds (15%, the review intervals, the default day frame) live in the index Sheet's Thresholds tab, so trainers tune them without a code change.

## Risks and mitigations

The costliest failure is one client's name or data appearing in another client's deck; the most likely one is an index that looks complete but was never reviewed.

| Risk | What it looks like | Mitigation |
| --- | --- | --- |
| Cross-client leak | A name in a screenshot, speaker note or chart label survives into the next client's deck | Clean at ingestion; registry of every past client term; scan each build; visual check of pictures; trainer sign-off before delivery |
| Unreviewed index | LLM-drafted levels and topics look plausible but are wrong (none of ku-asset-search's 315 rows were ever reviewed) | Only a named reviewer sets `valid`; the builder warns on drafts; Phase 1 exit gate requires review |
| Stale snapshot | The Sheet changed, the plugin plans on an old copy | `/verify` shows snapshot age; xlsx refresh with canary; plan records the snapshot date |
| Master edited by accident | Someone with edit rights runs a build against the master through the Slides connector (the Drive connector's limits do not apply to it) | Viewer rights for trainers; the script refuses the master's ID; build only on the copied ID |
| Lost slide identity | A manually pasted or duplicated slide gets a new object ID, so the index no longer matches | `notes_tag` in speaker notes as a second key; ingestion re-keys new object IDs |
| Large reads and batches | An unmasked read of a few slides can exceed 150 KB; one huge batch fails as a whole | Field masks; one batch per deck; retry with a fresh revision ID |
| Different decks from the same spec | Claude picks differently on each run | `plan.json` is saved and approved; `/build` only executes it |
| One maintainer, no engineer | Index or plugin rots after the builder moves on | Sheet-based index, no hosted parts in v1, every script with exit codes and a README in the ku-asset-search style |
| Foundry changes faster than reviews | UI and feature slides go wrong between trainings | Review dates by shelf life (rule F-1); trainer confirmation after each training; later a check against Palantir release notes (rule F-4) |

## Decisions needed and open questions

Six of seven design decisions were settled on Dec 10; how the exercises fit in waits for the WP2 alignment with Sung-Lin.

| Decision | Decided | Note |
| --- | --- | --- |
| Index storage | Google Sheet as source of truth, JSON snapshot committed at each sync | The plugin reads the live Sheet at each run; content changes need no plugin release |
| Slide copy method | Copy the whole master per day, delete what is not selected | Apps Script `insertSlide` only if several masters are needed later |
| Number of masters | One master deck for every module | Revisit around 800 to 1,000 slides |
| Curriculum spec format | YAML that Claude writes from the trainer's notes and shows back for confirmation, stored in `00_Input` | — |
| Plugin home | A separate repository with its own marketplace | — |
| Backup slides | Decided per training during planning | When a curriculum needs more depth on a topic than the main slides give (Automate or AIP, say), `/plan` asks the trainer whether to add that topic's backup slides |
| Exercises | Open: decide with Sung-Lin at the WP2 alignment | Options: an Exercises tab in the same index, so the plan pairs theory and hands-on, or a separate system. Foundry resources stay on Foundry either way |

Open questions:

- [ ] Who maintains content and runs reviews once the builder exists? (to be decided)
- [ ] May slides derived from the advanced client trainings be reused for other clients, and under which conditions? This sets the order of Phase 4.
- [ ] Will the org allow the Google Slides and Sheets connectors for every trainer?
- [ ] Which trainings are coming next, at which level and in which domain? The answer picks the two synthetic test curricula for Phase 3.

## Sources

- [Foundry Academy Training Builder Specification, Draft v0.1](https://docs.google.com/document/d/1jmxoGMtmZHvNG8plXPPpjIFCLKp6rAkYrNtJ8kNFcNg/edit)
- [MASTER\_Nov26\_BSci\_Foundry\_Training\_Unit8\_v2](https://docs.google.com/presentation/d/15F2RKCrq2Iql3D8hi9UsaajC-8IfJB6e_woWrdxhutY/edit) and [v1](https://docs.google.com/presentation/d/1JIgzlgAAl9vnuGfWzKcwXJiZtmt4jUpte3V8K2Rx1Xk/edit)
- [Serhii and Marc, Foundry training asset call, Dec 9 2026 (transcript)](https://docs.google.com/document/d/1IEFuV6VEKzjb_m5aW4oWAmwr1DnKwewnxHCo71llG48/edit)
- Day 1 to 3 PDFs ("Advanced Stargate Trainings") in the Foundry Academy Training Builder project
- ku-asset-search skill (SKILL.md, README, `ku.py`, `sync.py`, `confirm.py`) and unit8-slide-changer 0.2.0 (`convert` SKILL.md, `rules.md`, `qa_check.py`, review-log template), as installed in Claude
- [Google Slides API overview: object IDs and Drive copies](https://developers.google.com/workspace/slides/how-tos/overview)
- [Apps Script Presentation class: appendSlide and insertSlide](https://developers.google.com/apps-script/reference/slides/presentation)
- [Claude Code plugins reference](https://code.claude.com/docs/en/plugins-reference)
