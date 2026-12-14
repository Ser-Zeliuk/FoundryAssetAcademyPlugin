# Foundry Training Builder

Unit8's tool for building client-specific Palantir Foundry trainings from one master slide deck. Design: the doc "Foundry Training Builder: build plan and design review", tab **Plan v2** (https://claude.ai/artifact/9zYmbFavhHTwjcTMEUwZD6). Spec: Google Doc `1jmxoGMtmZHvNG8plXPPpjIFCLKp6rAkYrNtJ8kNFcNg`.

## Current scope: step one

Master deck → index → edits to master → re-index. Done when a maintainer can run `/reindex` after editing the master and get exactly the new, changed and removed slides, with index entries drafted for them.

Not yet: releases, units, `/plan`, `/build`, ingestion, trainer features. Don't build them unless asked.

## How the library works

- `library/slides/<objectId>.md`: one file per slide. YAML header = index entry (Claude drafts, maintainer validates). Body below the marker = extracted from the master by `extract.py`; never edit it by hand.
- The Google slide object ID is the permanent key: stable across edits, and Drive copies of the deck keep it.
- Change detection is git: extract, then compare bodies with `HEAD` (`reindex.py`). No fingerprints table.
- Statuses: `draft` (new), `changed` (body changed since last commit), `valid` (a named person reviewed it), `review_due`, `outdated`, `retired` (left the master; file kept for history).
- Vocabularies and required fields: `library/config/schema.yaml`. Client names that must never appear: `library/config/client_terms.yaml`.

## Rules

- Never set `status: valid` without the maintainer confirming; always stamp `validated_by` and `last_validated`.
- Keep human-set header fields on changed slides unless the change makes them wrong; say why when you change them.
- Never renumber an existing `slide_id`.
- Scripts never touch the network, except `fetch_presentation.py` (read-only Google login). Scripts never drop or rank slides; they print counts.
- Exit codes: 0 ok, 1 check problems, 2 bad input or setup. Nothing written on failure.
- Don't name a script after a Python standard-library module.
- Commit only when the maintainer agrees; push only when asked.
- Run `bash tests/test_e2e.sh` after changing a script.

## Decisions so far (Dec 10 to 14, 2026)

- Claude plugin, in this separate repository with its own marketplace.
- Git for the index in the first version; a Sheet view for non-engineers can be generated later. Never edit in two places.
- One working master deck, edited only by maintainers. Later, trainers build from locked releases (Drive copies of the master), never from the working master.
- Building a client deck = copy the release and delete unselected slides (the Slides API can't copy single slides between decks; Apps Script only for maintainers' slide imports).
- Exercises: undecided, pending alignment with Sung-Lin.

## Key IDs

- Working master: `1RYh2ap7IPIcDbvY4JuHVgnXVIgCKdChpjtkm8C1bu1g` (MASTER_Nov26_BSci_Foundry_Training_Unit8_v2, 148 slides; copied Dec 14 into its permanent folder). The earlier copy `15F2RKCrq2Iql3D8hi9UsaajC-8IfJB6e_woWrdxhutY` is no longer the master. v1 `1JIgzlgAAl9vnuGfWzKcwXJiZtmt4jUpte3V8K2Rx1Xk` is to be archived.
- Advanced (CRe) .pptx sources: folder `1Vq7hILx0bgmlJJOvaKqWmOH-9MAmjB3a`. BSCI Day PDFs and AI FDE material: folder `1OFg8wFy4nWmpgtmJ9KHz1qxhGAcwornv`.

## Known content issues in the master (to clean in the baseline)

- 33 slides carry a "used" marker; 132 on-slide "ID n" labels; 98 "Backup" labels; slide 1 is a work note.
- Slide 7 is titled with the BSCI client name (team slide); slide 84 describes another client's access process (Stargate, ServiceNow/ContactOne).
- Medtech examples on Ontology slides; BSCI container/shift story on the capstone slide.
- Dense/light variant pairs: 14/15, 30/31, 43/44, 45/46, 47/48, 54/55, 77/78, 91/93, 97/98.
