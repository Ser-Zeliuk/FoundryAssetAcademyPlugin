---
name: ingest
description: Not available in v0 of the Foundry Training Builder. Planned flow for adding a new source deck (advanced CRe decks, EF Foundry Academy 2025) to the master slide library. Use it only to explain what ingestion will do and what to do manually meanwhile.
---

# /ingest: not in v0

Tell the user that ingestion is planned for Phase 4 and isn't automated yet. Planned flow:

1. The deck goes to `01_Ingestion/Inbox`. Decks not in the Unit8 template go through
   unit8-slide-changer (`convert`) first, from .pptx when possible (notes and tables survive).
   The review log is checked, and the result is uploaded as Google Slides with one visual check.
2. Claude drafts index rows (as in /extract). A script flags near-duplicates against existing
   summaries (I-5), and the source deck's client names join the Client registry.
3. The maintainer accepts slides and pastes them into the master. /extract then re-indexes with
   `--existing`, keyed on object IDs, so re-ingesting never duplicates rows (I-6).

Meanwhile, for a maintainer: paste the approved slides into the master by hand, then run /extract with
`--existing` on the current snapshot.
