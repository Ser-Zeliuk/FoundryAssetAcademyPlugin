---
name: setup
description: One-time maintainer setup for the Foundry Training Builder. Creates the "Foundry Training Assets" folder tree on the shared drive, including the Index and Releases folders that hold the versioned slide index, and publishes the empty index version 0. Use it only when a maintainer asks to set up or repair the training builder's Drive folders.
---

# /setup: Drive folders and index version 0 (maintainer, once)

Read `../../references/connectors.md` first. `SCRIPTS` = `<plugin root>/scripts`, `WORK` = `./.ftb/`,
config in `<plugin root>/config/drive.json`. Current master: `15F2RKCrq2Iql3D8hi9UsaajC-8IfJB6e_woWrdxhutY`.

## 1. Folders
1. `get_file_metadata(fileId=<academy_folder from drive.json>)`: it needs `capabilities.canAddChildren=true`;
   if it's false, stop and say who has to grant access.
2. Check what exists already (`search_files` for "Foundry Training Assets" in that parent, then its children).
   Reuse existing folders; never create duplicates.
3. Show the user the tree to create and ask for a yes:
   ```
   Foundry Training Assets/
     00_Master Templates/         the live master deck (maintainers edit it)
       Index/                     index_v000.json, index_v001.json, … + "Slide index vNNN" Docs (locked)
       Releases/                  frozen deck copy per version: Foundry Master v001, … (locked)
     01_Ingestion/Inbox/          (inheritedPermissionsDisabled=true: sources still carry client names)
     01_Ingestion/Converted/
     02_Trainings/
     99_Archive/
   ```
4. Create the missing folders with `create_file(contentMimeType="application/vnd.google-apps.folder", parentId=…)`.
   Write their IDs to `WORK/setup/folders.json`:
   `{"academy_folder", "root", "master_templates", "index", "releases", "ingestion_inbox", "ingestion_converted", "trainings", "archive"}`.

## 2. Index version 0
1. `python3 SCRIPTS/index_store.py init --master <master deck id> --folders WORK/setup/folders.json --by "<maintainer>"`
2. `create_file(title="index_v000.json", parentId=<index>, contentMimeType="application/json", textContent=<WORK/index/index_v000.json>, disableConversionToGoogleType=true)`,
   then lock it: `update_file(fileId=…, readOnly=true, readOnlyReason="Published index version: never edit.")`.
3. Tell the maintainer to put the Index folder ID into `index_folder` in `config/drive.json` of the plugin
   repository and release the plugin once. It is the only Drive ID the plugin carries; everything else is in
   the index.

## 3. Manual steps to list for the user
- Move the master deck into `00_Master Templates`; its file ID stays the same.
- Move master v1 (`1JIgzlgAAl9vnuGfWzKcwXJiZtmt4jUpte3V8K2Rx1Xk`) to `99_Archive`.
- Make trainers **viewers** on `00_Master Templates` (they copy release decks, never edit) and editors on
  `02_Trainings`. Maintainers are editors on `00_Master Templates`. On a shared drive, check that trainers'
  shared-drive membership doesn't already give them edit rights.
- Then run /reindex for the baseline (version 1, with the first release deck).
