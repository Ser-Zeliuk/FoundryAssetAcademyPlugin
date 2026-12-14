---
name: reindex
description: Maintainer task for the Foundry Training Builder. Publishes a new version of the slide index on Google Drive. Run it after editing the master slide deck (re-indexes only added, edited and removed slides, with a frozen copy of the deck), to fix index fields, topics, the client registry or thresholds without a deck change, or to roll back to an earlier version. Use it when someone says they changed the master deck, wants to update, correct or create the slide index, or asks to re-index or undo a re-index.
---

# /reindex: publish a new index version

Read `../../references/connectors.md` first. `SCRIPTS` = `<plugin root>/scripts`, `WORK` = `./.ftb/`,
`R` = `WORK/reindex/`. Folder IDs are under `drive` in `WORK/index/current.json` (`index`, `releases`).

**How versions work.** Every published version is a new file `index_vNNN.json` in the Index folder, with a
readable Google Doc "Slide index vNNN" next to it, and both are locked. Nothing published is ever edited. A
version after a deck change also has its own frozen deck copy `Foundry Master vNNN` in Releases, locked too.
Builds copy that frozen deck, so the index always matches the slides it describes. Ask the maintainer's name for
`--by` once.

This skill **reads** the master and never writes to it. It writes to Drive only in the publish step, and only
after the maintainer says yes.

## Which kind
- The master deck changed, or the first index (version 0 is empty): **A. Re-index**.
- Only index content changes, such as a summary, level, topics, a synonym, registry terms or thresholds: **B. Field edits**.
- Undo a version: **C. Revert**.

Start every kind with /verify. Note the current version `N` (`version` in `WORK/index/current.json`).

## A. Re-index after a deck change
1. **Freeze the deck.** `copy_file(fileId=<master_deck_id>, parentId=<drive.releases>, title="Foundry Master v<N+1, 3 digits>")`
   → `R/release_copy.json`. From here on, read this copy, not the master: edits made to the master meanwhile
   belong to the next version.
2. **What changed.** Read the copy with the **text-extraction mask** (chunks if large, saved in deck order as
   `R/chunk_01.json`, …), then:
   `python3 SCRIPTS/slides_extract.py R/chunk_*.json --out R/extract.json --report R/cleanup.md`
   `python3 SCRIPTS/reindex.py diff --extract R/extract.json --out R/changes.json`
   - "index is up to date": `trash_file` the copy, say so and stop.
   - **Gate 1.** Show the added, edited, removed and moved slides and ask whether this matches what was changed.
     If many slides show as edited after a small change, the read was incomplete or the mask differs: re-read,
     don't re-index. On a no, trash the copy and stop.
3. **Draft only the changed slides.** Write `R/drafts.json` with an entry for every added and every edited slide,
   nothing else. Base it on `R/extract.json` (text and notes); for edited slides give only the fields that should
   change, starting from the entry in `WORK/index/current.json`.
   ```json
   {"slides": [{"master_object_id": "g2f4a…", "slide_id": "ONT-007", "summary": "1-2 sentences",
                "slide_type": "concept|how-to|demo|exercise intro|divider|recap|agenda|team|title",
                "level": "beginner|intermediate|advanced", "topics": ["ontology-objects"], "modules": ["M2"],
                "personas": ["app builder"], "foundry_features": ["Ontology Manager"],
                "shelf_life": "stable|volatile", "origin": "Unit8|Cre-derived|Palantir docs",
                "domain_specific": true, "domain": "medtech", "domain_replace": "device and MDR example",
                "depth": "core|bonus|backup", "variant_group": "VG-03", "variant": "presenter|reference",
                "template_kind": "daily_agenda|weekly_agenda|divider|team|gap", "est_minutes": 3,
                "prerequisites": ["ONT-001"], "source_deck": "<file id>", "source_page": 12,
                "screenshots_checked": true,
                "client_refs_found": [{"term": "Jane Roe", "kind": "person", "client": "BSCI", "where": "picture"}]}],
    "topics": [{"topic_id": "ontology-objects", "module_id": "M2", "label": "Object types",
                "synonyms": ["data model", "entities"]}]}
   ```
   - **slide_id** for added slides: `<PREFIX>-<nnn>` (PIP, ONT, AIP, GOV, CON, QUI, PRO; GEN for templates; ADM for
     internal notes), the next free number. Keep a `[[XXX-nnn]]` notes tag when the slide has one. Never rename an
     existing slide_id.
   - **Topics** must be in the index's topic list. Add new ones under `"topics"`, with synonyms a client curriculum
     might use.
   - **Client references.** The script already found registry terms. Also read each changed slide for unlisted
     ones (companies, people, sites, internal systems and platforms, project names, real figures) and list them in
     `client_refs_found`. For changed slides with pictures (`images > 0`), look at `read_slide_page_thumbnail` of
     the release copy and report names, logos or real data you can read (`"where": "picture"`), then set
     `"screenshots_checked": true`. Say how many thumbnails you checked.
   - **Domain.** Mark examples bound to a client domain (medtech devices, MDR, the BSCI container and shift story)
     `domain_specific: true` with the domain and what to replace.
   - **Variants.** Dense and light versions of the same slide share a `variant_group` (dense = reference,
     light = presenter).
   - Don't set computed fields (fingerprint, client_refs, placeholders, screenshots, review dates): the script
     owns them.
4. `python3 SCRIPTS/reindex.py write --extract R/extract.json --changes R/changes.json --drafts R/drafts.json --release-copy R/release_copy.json --master-meta WORK/master_meta.json --by "<maintainer>"`
   Exit 1 lists INVALID lines and writes nothing: fix `drafts.json` and re-run.
5. **Gate 2: review.** Show the "What changed" part of `R/index_v<N+1>.md`: added slides with their fields, field
   changes on edited slides, retired slides, slides now flagged with client references, new registry terms.
   The maintainer approves, or asks for changes ("ONT-007 is intermediate"): update `drafts.json`, re-run step 4,
   show it again. On a no, trash the release copy and stop.
6. **Publish** (below), then report: the version, the Doc link, the release deck link, and `R/cleanup.md` for
   anything to fix in the master (curation labels, `<client …>` placeholders, client names on layouts).

## B. Field edits (no deck change)
1. Write `R/edits.json` with only what changes (format in `reindex.py --help`): per slide the fields to set,
   topics or modules to add or replace, registry terms to add or remove, thresholds, and a one-line `note`.
2. `python3 SCRIPTS/reindex.py edit --edits R/edits.json --by "<maintainer>"`
3. Gate: show the "What changed" part of `R/index_v<N+1>.md` and get a yes. The release deck stays the same.
4. Publish.

## C. Revert
1. Find the version to go back to in the listing (`WORK/index/listing.json`); download it with
   `download_file_content` → `WORK/index/download.json`, then
   `python3 SCRIPTS/index_store.py load --download WORK/index/download.json --version <M> --no-current`.
2. `python3 SCRIPTS/reindex.py revert --to WORK/index/index_v<M>.json --by "<maintainer>"`
3. Gate: show the report and get a yes. Publish. History stays complete: the revert is a new version with the old
   content and the old release deck, so trainers' plans pinned to any version can still be built.

## Publish (A, B and C)
1. **Nobody published meanwhile.** List the Index folder again (as in /verify) →
   `WORK/index/listing.json`, then `python3 SCRIPTS/index_store.py latest --listing WORK/index/listing.json --expect <N>`.
   Exit 3: someone published version N+1 first. Trash your release copy (A) and start again from /verify.
2. `create_file(title="index_v<N+1>.json", parentId=<drive.index>, contentMimeType="application/json", textContent=<R/index_v<N+1>.json, exactly as written>, disableConversionToGoogleType=true)`
   → `R/published.json`. The file is compact on purpose; pass it unchanged, never re-format it.
3. **Check the upload.** `download_file_content(fileId=<the new file>)` → `WORK/index/download.json`, then
   `python3 SCRIPTS/index_store.py load --download WORK/index/download.json --version <N+1>`.
   A hash mismatch means the upload differs from what was reviewed: `trash_file` the upload and repeat step 2.
   On success this version is now `current.json`.
4. `create_file(title="Slide index v<N+1>", parentId=<drive.index>, contentMimeType="text/markdown", textContent=<R/index_v<N+1>.md>)`:
   converts to a Google Doc, the readable record of the version for everyone.
5. Lock what was published: `update_file(fileId=…, readOnly=true, readOnlyReason="Published index version: never edit. Publish a new version with /reindex.")`
   on the JSON file, the Doc and (A) the release deck. If Drive refuses a lock, say which file and carry on.
6. Tell the maintainer the change is live for every trainer's next /verify. Plans made on older versions still
   build from their own version.
