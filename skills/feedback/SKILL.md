---
name: feedback
description: Not available in v0 of the Foundry Training Builder. Planned post-training step that confirms or flags the slides used in a delivered training and updates review dates. Use it only to explain what it will do and what to do manually meanwhile.
---

# /feedback: not in v0

Tell the user that feedback is planned for Phase 5. Planned flow:

1. From the build manifest, list the slides used in the delivered training.
2. The trainer confirms or flags each one (F-2). Confirmed slides get a new `last_validated`.
   Flags and comments land in the slide's `notes` with name and date (F-3), and `used_in` gets the build ID.
3. Harvest: diff the delivered deck against the master on shared object IDs, and propose text fixes back to
   the master, re-sanitised, for the maintainer.

Meanwhile: the trainer records confirmations directly in the index Sheet (Slides tab:
`last_validated`, `validated_by`, `notes`; Slide lists tab: a `used_in` row).
