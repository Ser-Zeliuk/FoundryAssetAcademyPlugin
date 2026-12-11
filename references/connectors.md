# Connector protocol (shared by every skill)

All Drive and Slides access goes through the built-in Google connectors in the
user's own session. Scripts never touch the network: you make the tool call,
save the raw result to a file, and pass that file to a script.

`SCRIPTS` below means `<plugin root>/scripts` (one level above this file).
`WORK` means `./.ftb/` in the current directory (override with `FTB_WORK`);
the plugin directory itself may be read-only.

## Saving tool results

- Save each result **as returned**, unedited, e.g. `WORK/master_meta.json`.
  Scripts accept plain JSON, MCP content-block lists and `{"result": …}` wrappers.
- claude.ai spills large results to `/mnt/user-data/tool_results/`; pass that
  path directly instead of re-writing the content. `index_sync.py` finds the
  newest spilled `download_file_content` result on its own.
- Never summarise, trim or "clean up" a result before saving it.

## Google Drive connector

| Need | Call | Notes |
| --- | --- | --- |
| Master identity | `get_file_metadata(fileId=<config/master_deck_id.txt>, excludeContentSnippets=true)` | `modifiedTime` is the drift key recorded in the plan |
| Index refresh | `download_file_content(fileId=<config/index_sheet_id.txt>, exportMimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")` | **xlsx only.** Never `read_file_content` (returned 98 of 315 rows with no marker in ku-asset-search), never csv (first tab only) |
| Day deck copy | `copy_file(fileId=<master>, parentId=<01_Builds/vN>, title="<training_id> Day N <day title>")` | One copy per training day. The copy keeps every slide object ID |
| Folders | `create_file(title, contentMimeType="application/vnd.google-apps.folder", parentId, inheritedPermissionsDisabled=<true for confidential clients>)` | Check `canAddChildren` on the parent first |
| Upload a workbook as a Sheet | `create_file(title, parentId, contentMimeType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", base64Content=<base64 of the xlsx>)` | Converts to a Google Sheet by default |
| Upload JSON / markdown as-is | `create_file(..., contentMimeType="application/json" or "text/markdown", textContent=..., disableConversionToGoogleType=true)` | plan.json, spec YAML, build report |
| Shortcut | `get_file_metadata` and follow the target ID | A shortcut reads as empty |

The Drive connector can usually change only files it created: it can read and
copy the master, not edit it, and it fully controls the copies it makes. If it
refuses a change, don't retry, request access or copy: report it with a link.

## Google Slides connector

Connect it with `/mcp` → "claude.ai Google Slides" if its tools are missing.
Tools: `read_presentation`, `read_slide_page`, `read_slide_page_thumbnail`,
`update_presentation` (batchUpdate).

**Always pass a field mask.** An unmasked read of a few slides can exceed 150 KB.

| Purpose | Field mask |
| --- | --- |
| Revision check (verify, before every batch) | `presentationId,revisionId,title` |
| Build header of a copy | `presentationId,revisionId,slides(objectId,slideProperties(isSkipped))` |
| Text extraction / QA scan | `presentationId,revisionId,title,layouts(objectId,pageElements(objectId,title,description,shape(text(textElements(textRun(content)))))),masters(objectId,pageElements(objectId,title,description,shape(text(textElements(textRun(content)))))),slides(objectId,slideProperties(isSkipped,notesPage(notesProperties,pageElements(objectId,shape(text(textElements(textRun(content,style(link)))))))),pageElements(objectId,title,description,image(sourceUrl),shape(placeholder(type),text(textElements(textRun(content,style(link))))),table(tableRows(tableCells(text(textElements(textRun(content,style(link))))))),elementGroup(children)))` |

If one full-text read of a deck is too large, read it in chunks (per slide with
`read_slide_page`, or in slide ranges if the tool supports them) and save the
chunks **in deck order**; the scripts merge them and dedupe by object ID.
Group children are only one level deep in that mask: if a deck uses nested
groups, widen the mask for `elementGroup(children(...))`.

`update_presentation` takes the batch file written by `build_requests.py`
as-is: `presentationId`, `requests`, `writeControl.requiredRevisionId`. Send
it unchanged; never edit or reorder requests by hand.

## Hard rules

- **Never write to the master (D-1).** No `update_presentation` on the ID in
  `config/master_deck_id.txt`, whatever the user's access. The scripts refuse,
  and so do you.
- Only write to a presentation ID that `copy_file` returned in this build and
  `build_requests.py record-copy` recorded.
- Before saying a file or slide doesn't exist, check that the connector call
  didn't fail, the file isn't a shortcut, and the result wasn't truncated.
