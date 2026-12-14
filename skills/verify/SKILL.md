---
name: verify
description: Preflight for the Foundry Training Builder. Loads the latest version of the slide index from Google Drive, validates it, and checks the Google Drive and Slides connectors, the master deck and the index's frozen release deck. Run it first, before /plan, /build or /reindex, or when the user asks whether the training builder is ready.
---

# /verify: fail fast

Read `../../references/connectors.md` first. `SCRIPTS` = `<plugin root>/scripts`, `WORK` = `./.ftb/`,
`INDEX_FOLDER` = `index_folder` in `<plugin root>/config/drive.json`. If it is empty, stop: "The training builder
isn't set up yet: a maintainer runs /setup."

1. **Connectors present.** Confirm that a Google Drive tool (`get_file_metadata`) and a Google Slides tool
   (`read_presentation`) are callable. If Slides shows only `authenticate`, stop: "Connect Google Slides with
   `/mcp` → claude.ai Google Slides, then re-run /verify."
2. **Latest index version.**
   - `search_files(query="parentId = '<INDEX_FOLDER>' and title contains 'index_v'", excludeContentSnippets=true, pageSize=100)`
     → `WORK/index/listing.json` (all pages; there's one file per version).
   - `python3 SCRIPTS/index_store.py latest --listing WORK/index/listing.json`
     It prints the latest file. Exit 1 on two files with the same version: report both IDs to a maintainer.
   - Skip the download when `WORK/index/index_vNNN.json` for that version exists already (versions never change):
     `python3 SCRIPTS/index_store.py load --download WORK/index/index_vNNN.json`. Otherwise
     `download_file_content(fileId=<that file>)` → `WORK/index/download.json`, then
     `python3 SCRIPTS/index_store.py load --download WORK/index/download.json`.
     Never use `read_file_content` for the index: it truncates.
3. **Master and release deck.** From `WORK/index/current.json` take `master_deck_id` and `release.deck_id`:
   - `get_file_metadata(fileId=<master_deck_id>, excludeContentSnippets=true)` → `WORK/master_meta.json`
   - `get_file_metadata(fileId=<release deck_id>, excludeContentSnippets=true)` → `WORK/release_meta.json`
     (skip while the index is still the empty version 0)
4. **Slides read.** `read_presentation` on the master with fields `presentationId,revisionId,title`
   → `WORK/master_header.json`.
5. `python3 SCRIPTS/verify_env.py --master-meta WORK/master_meta.json --release-meta WORK/release_meta.json --slides-header WORK/master_header.json`

Report the OK, NOTE and FAIL lines as they are, with the one-line fix for each FAIL. Exit 0 writes
`WORK/verify.json`, which /plan records. Don't continue to /plan, /build or /reindex after a FAIL.

If a NOTE says the master changed after the latest re-index, tell the user plainly: planning and building use the
latest published version and its frozen release deck, so unpublished edits in the master don't reach any client
deck until a maintainer runs /reindex.
