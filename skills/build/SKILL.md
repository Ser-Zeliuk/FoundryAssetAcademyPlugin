---
name: build
description: Build the day decks for a Foundry training from an approved plan.json. Copies the plan's frozen release deck once per training day into the client's Drive folder, deletes unselected slides, reorders, generates agenda and divider slides, fills client tokens, runs the QA scan for client names and leftover placeholders, and writes the build manifest and report. Use it after /plan was approved.
---

# /build: approved plan → day decks + manifest + QA

Read `../../references/connectors.md` first. `T` = `WORK/<training_id>/`.
The scripts are the executor; you only make the connector calls they ask for
and pass on their output. **Never call `update_presentation` on the master or a release deck**,
and never send a batch you edited by hand.

## 1. Preflight
1. Run /verify.
2. Load `T/plan.json` (download it from `01_Builds/<version>` if it is not local).
3. **The plan's index version.** The plan is pinned to `plan.index.version` (call it P) and its release deck.
   - If P is not the latest version, tell the trainer: "This plan was made on index vP; vL is newer." Ask whether to
     build from vP as planned (the frozen release keeps it exact) or to re-run /plan on vL.
   - Make sure `WORK/index/index_vP.json` exists: if not, find `index_vP.json` in `WORK/index/listing.json`,
     `download_file_content` → `WORK/index/download.json`, then
     `python3 SCRIPTS/index_store.py load --download WORK/index/download.json --version P --no-current`.
   `IDX` = `WORK/index/index_vP.json` below.
4. `python3 SCRIPTS/build_requests.py precheck --plan T/plan.json --index IDX`
   Exit 3 = not approved, edited after approval, or IDX is not the plan's version. Stop and send the trainer back to
   /plan. Don't work around it.

## 2. Client folder
Under `drive.trainings` in IDX, find or create (ask the user before creating anything):
```
<training_id>/00_Input  01_Builds/<build_version>  02_Delivered  03_Feedback
```
Ask whether the client's material is confidential. If yes, create the `<training_id>`
folder with `inheritedPermissionsDisabled=true`. If `01_Builds/<build_version>` already
holds decks, stop: a new spec means a new version (D-6), and earlier builds stay.

## 3. Per training day (one day at a time)
1. `copy_file(fileId=<plan.index.release_deck_id>, parentId=<01_Builds/vN id>, title="<training_id> Day N <day title>")` → `T/copy_dayN.json`.
   Copy the **release deck**, never the live master.
2. `python3 SCRIPTS/build_requests.py record-copy --plan T/plan.json --state T/build_state.json --day N --copy-result T/copy_dayN.json --folder-id <vN id> --index IDX`
3. `read_presentation(<copy id>)` with the **text-extraction mask** (chunks in deck order if large) → `T/copy_dayN_*.json`
4. `python3 SCRIPTS/build_requests.py requests --plan T/plan.json --state T/build_state.json --day N --copy-read T/copy_dayN_*.json --index IDX --out T/batch_dayN.json`
   Exit 3 naming slides that "differ from index vP" means the copy isn't from the release deck, or someone edited
   the release deck after it was published. Stop, leave the copy, and tell the user to ask a maintainer.
5. `update_presentation` with `T/batch_dayN.json` exactly as written (presentationId, requests, writeControl).
   - A revision conflict means someone touched the copy: repeat steps 3 to 5 **once**. If it fails again, stop and report.
   - Any other error: stop, report it with the copy's link, and leave the copy for inspection. Never patch the deck by hand.
6. **QA:** `read_presentation(<copy id>)` with the text-extraction mask (in chunks if needed) → `T/built_dayN_*.json`, then
   `python3 SCRIPTS/qa_scan.py --plan T/plan.json --state T/build_state.json --day N --deck T/built_dayN_*.json --index IDX --out T/qa_dayN.json`
   Exit 1 = **not deliverable** (a client term from another client, a leftover placeholder, slide order ≠ plan).
   Keep building the other days, but report every blocking finding in full.

## 4. Manifest and report
`python3 SCRIPTS/manifest.py --plan T/plan.json --state T/build_state.json --qa T/qa_day*.json --index IDX --by "<user>" --out-dir T`
Upload to `01_Builds/<build_version>` (ask first): the manifest xlsx as a Google Sheet,
and the build report as markdown. Both record the index version and release deck the decks came from.

## 5. Tell the trainer
Per day: deck link, slide count, generated slides, banners, QA result. Then:
- blocking findings, if any: the deck is **not deliverable** until they are fixed in the master (then /reindex,
  re-plan and rebuild) or in the copy;
- the adaptation list (domain examples, screenshots to check by eye: a text scan cannot see names in pictures);
- that they review every deck before it reaches participants.
