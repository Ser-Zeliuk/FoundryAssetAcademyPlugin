# Connector protocol (shared by every skill)

All Drive and Slides access goes through the built-in Google connectors in the
user's own session. Scripts never call Google: you make the tool call, save the
raw result to a file, and pass that file to a script.

The slide index lives on Drive as numbered, locked files
`00_Master Templates/Index/index_vNNN.json`; the plugin knows only that folder's ID
(`config/drive.json`). Everything else, including the master deck ID, the release deck
and the other Drive folder IDs, is inside the index version (`WORK/index/current.json`
after /verify).

`SCRIPTS` below means `<plugin root>/scripts` (one level above this file).
`WORK` means `./.ftb/` in the current directory (override with `FTB_WORK`);
the plugin directory itself may be read-only.

## Saving tool results

- Save each result **as returned**, unedited, e.g. `WORK/master_meta.json`.
  Scripts accept plain JSON, MCP content-block lists and `{"result": …}` wrappers.
- Large results may be spilled to disk by the client (claude.ai uses
  `/mnt/user-data/tool_results/`); pass that path directly instead of re-writing
  the content.
- Never summarise, trim or "clean up" a result before saving it.

## Google Drive connector

| Need | Call | Notes |
| --- | --- | --- |
| Index versions | `search_files(query="parentId = '<index folder>' and title contains 'index_v'", excludeContentSnippets=true)` | One file per version; `index_store.py latest` picks the newest |
| Index download | `download_file_content(fileId=<index_vNNN.json>)` | Base64 of the JSON; `index_store.py load` decodes and checks its hash. **Never** `read_file_content`: it truncates |
| Master identity | `get_file_metadata(fileId=<master_deck_id>, excludeContentSnippets=true)` | `modifiedTime` tells /verify whether the master changed after the latest re-index |
| Release deck | `copy_file(fileId=<master>, parentId=<releases>, title="Foundry Master vNNN")` | /reindex only: the frozen copy a new version describes. A copy keeps every slide object ID |
| Day deck copy | `copy_file(fileId=<plan.index.release_deck_id>, parentId=<01_Builds/vN>, title="<training_id> Day N <day title>")` | One copy per training day, always from the plan's release deck, never the live master |
| Publish an index version | `create_file(title="index_vNNN.json", parentId=<index>, contentMimeType="application/json", textContent=<file>, disableConversionToGoogleType=true)` | Pass the compact file unchanged; /reindex re-downloads it to check the hash |
| Readable Doc | `create_file(title="Slide index vNNN", parentId=<index>, contentMimeType="text/markdown", textContent=<report>)` | Converts to a Google Doc |
| Lock | `update_file(fileId, readOnly=true, readOnlyReason=…)` | Published index files, their Docs and release decks |
| Folders | `create_file(title, contentMimeType="application/vnd.google-apps.folder", parentId, inheritedPermissionsDisabled=<true for confidential clients>)` | Check `canAddChildren` on the parent first |
| Upload a workbook as a Sheet | `create_file(title, parentId, contentMimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", base64Content=<base64 of the xlsx>)` | The build manifest; converts to a Google Sheet by default |
| Upload JSON / markdown as-is | `create_file(..., contentMimeType="application/json" or "text/markdown", textContent=..., disableConversionToGoogleType=true)` | plan.json, spec YAML, build report |
| Abandon a release copy | `trash_file(fileId)` | Only copies this run made, when a re-index is cancelled |
| Shortcut | `get_file_metadata` and follow the target ID | A shortcut reads as empty |

The Drive connector can usually change only files it created: it can read and
copy the master, not edit it, and it fully controls the copies and files it makes
(release decks, index files, day decks). If it refuses a change, don't retry,
request access or copy: report it with a link.

## Google Slides connector

Connect it with `/mcp` → "claude.ai Google Slides" if its tools are missing.
Tools: `read_presentation`, `read_slide_page`, `read_slide_page_thumbnail`,
`update_presentation` (batchUpdate).

**Always pass a field mask.** An unmasked read of a few slides can exceed 150 KB.

| Purpose | Field mask |
| --- | --- |
| Revision check (/verify) | `presentationId,revisionId,title` |
| Text extraction: /reindex, the build read of each copy, QA scan | `presentationId,revisionId,title,layouts(objectId,pageElements(objectId,title,description,shape(text(textElements(textRun(content)))))),masters(objectId,pageElements(objectId,title,description,shape(text(textElements(textRun(content)))))),slides(objectId,slideProperties(isSkipped,notesPage(notesProperties,pageElements(objectId,shape(text(textElements(textRun(content,style(link)))))))),pageElements(objectId,title,description,size,image(sourceUrl),shape(placeholder(type),text(textElements(textRun(content,style(link))))),table(tableRows(tableCells(text(textElements(textRun(content,style(link))))))),elementGroup(children)))` |

If one full-text read of a deck is too large, read it in chunks (per slide with
`read_slide_page`, or in slide ranges if the tool supports them) and save the
chunks **in deck order**; the scripts merge them and dedupe by object ID.
Group children are only one level deep in that mask: if a deck uses nested
groups, widen the mask for `elementGroup(children(...))`.

**Use exactly this mask for /reindex and for the build read.** Each slide's
fingerprint (`content_hash`) is computed from what the mask returns; a different
mask makes every slide look edited, and /build then refuses the planned slides.

`update_presentation` takes the batch file written by `build_requests.py`
as-is: `presentationId`, `requests`, `writeControl.requiredRevisionId`. Send
it unchanged; never edit or reorder requests by hand.

## Hard rules

- **Never write to the master or a release deck (D-1).** No `update_presentation` on
  the index's `master_deck_id` or any release deck it names, whatever the user's
  access. The scripts refuse, and so do you.
- **Never edit a published index file, Doc or release deck.** A change is a new
  version (/reindex).
- Only write to a presentation ID that `copy_file` returned in this build and
  `build_requests.py record-copy` recorded.
- Before saying a file or slide doesn't exist, check that the connector call
  didn't fail, the file isn't a shortcut, and the result wasn't truncated.
