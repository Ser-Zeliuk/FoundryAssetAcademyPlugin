---
name: setup
description: One-time maintainer setup for the Foundry Training Builder. Creates the "Foundry Training Assets" folder tree on the shared drive under 22_Palantir Foundry Academy and records the folder IDs in config/drive_folders.json. Use it only when a maintainer asks to set up or repair the training builder's Drive folders.
---

# /setup: Drive folder tree (maintainer, once)

Read `../../references/connectors.md` first. Run this from a clone of the plugin
repository: it writes `config/drive_folders.json`, which the maintainer commits.

1. `get_file_metadata(fileId=<academy_folder from config/drive_folders.json>)`. It needs
   `capabilities.canAddChildren=true`; if it's false, stop and say who has to grant access.
2. Check what exists already (`search_files` for "Foundry Training Assets" with that parent).
   Reuse existing folders; never create duplicates.
3. Show the user the tree to create and ask for a yes:
   ```
   Foundry Training Assets/
     00_Master Templates/
     01_Ingestion/Inbox/          (inheritedPermissionsDisabled=true: sources still carry client names)
     01_Ingestion/Converted/
     02_Trainings/
     99_Archive/
   ```
4. Create the missing folders with `create_file(contentMimeType="application/vnd.google-apps.folder", parentId=…)`
   and write the IDs into `config/drive_folders.json` (`assets_root`, `master_templates`,
   `ingestion_inbox`, `ingestion_converted`, `trainings`, `archive`).
5. List the manual steps the connector cannot do:
   - move the master deck (v2, `config/master_deck_id.txt`) into `00_Master Templates` and keep its file ID forever;
   - move master v1 (`1JIgzlgAAl9vnuGfWzKcwXJiZtmt4jUpte3V8K2Rx1Xk`) to `99_Archive`;
   - make trainers **viewers** on `00_Master Templates` and editors on `02_Trainings`;
   - after /extract: put the index Sheet in `00_Master Templates` and its ID in `config/index_sheet_id.txt`.
