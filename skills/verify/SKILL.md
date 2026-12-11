---
name: verify
description: Preflight for the Foundry Training Builder. Checks the Google Drive and Slides connectors, the master deck, the index snapshot (age, canary) and records the master's identity for drift detection. Run it first, before /plan or /build, or when the user asks whether the training builder is ready.
---

# /verify: fail fast

Read `../../references/connectors.md` first. `SCRIPTS` = `<plugin root>/scripts`, `WORK` = `./.ftb/`.

1. **Connectors present.** Confirm that a Google Drive tool (`get_file_metadata`)
   and a Google Slides tool (`read_presentation`) are callable. If Slides
   shows only `authenticate`, stop: "Connect Google Slides with `/mcp` →
   claude.ai Google Slides, then re-run /verify."
2. **Master.** `get_file_metadata(fileId=<config/master_deck_id.txt>, excludeContentSnippets=true)`
   → save to `WORK/master_meta.json`.
3. **Master revision.** `read_presentation` on the master with fields
   `presentationId,revisionId,title` → `WORK/master_header.json`.
4. **Index.** If `config/index_sheet_id.txt` is set: `download_file_content`
   with the xlsx export → save (or use the spilled path) →
   `python3 SCRIPTS/index_sync.py --from-toolresult <path>`.
   Exit 1 means the canary is missing or keys are duplicated: report the
   PROBLEM lines and stop. If the file is empty, say the index does not exist
   yet and point to /extract.
5. `python3 SCRIPTS/verify_env.py --master-meta WORK/master_meta.json --slides-header WORK/master_header.json [--need-index]`
   (pass `--need-index` when called from /plan or /build).

Report the OK/FAIL lines as they are, with the one-line fix for each FAIL.
Exit 0 writes `WORK/verify.json`; /plan records it, and /build compares
against it. Don't continue to /plan or /build after a FAIL.
