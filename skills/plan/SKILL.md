---
name: plan
description: Plan a client-specific Palantir Foundry training as a dry run. Turns the trainer's curriculum (email, notes, agenda, any form) into a curriculum spec, selects slides per agenda item from the slide index, checks level, prerequisites, timing, freshness and gaps, and writes plan.json for the trainer to approve. Use it whenever a trainer wants to prepare, scope or plan a Foundry training or academy for a client. Touches no deck.
---

# /plan: curriculum → approved plan (dry run)

Read `../../references/connectors.md` first. `SCRIPTS` = `<plugin root>/scripts`;
`T` = `WORK/<training_id>/`, where `training_id` = `<YYYY-MM>_<Client>_<level>`.
Nothing is copied or edited here. /build runs only a plan the trainer approved.

## 1. Preflight
Run /verify. Stop on any FAIL. The index is the latest version /verify loaded (`WORK/index/current.json`); the plan
is pinned to that version and its release deck.

## 2. Intake: the spec
Turn whatever the trainer gave you into `T/curriculum_spec.yaml`, following
`<plugin root>/templates/curriculum_spec.yaml`. Ask **at most three** questions,
only for what you cannot infer: level, personas, days and times, domain and
mini use case, exclusions. Fill `client_tokens` for every `[Client]`-style token
the library uses (`[Client]`, `[Client claims system]`, `[Client sponsor]`, `[Project]`).
Show the YAML back and get a yes before going on.

`python3 SCRIPTS/spec_check.py T/curriculum_spec.yaml --out T/spec.json`
If it reports topics not in the index, map each one to topic IDs yourself
(edit the item's `topics` to IDs) or ask a maintainer to add a synonym (/reindex edit), then re-run.

## 3. Stage 1: filter (script)
`python3 SCRIPTS/candidates.py --spec T/spec.json --out T/candidates.json`
It prints counts per item and never ranks. Read `T/candidates.json`.

## 4. Stage 2: choose (you)
Per agenda item, judge every candidate on its summary and pick the ordered
slides that fit the minutes, level and personas:
- One slide per `variant_group`: `presenter` for live delivery, `reference` only when the trainer wants a handout-style deck.
- `above_level` slides only when the item has `include_above_level: true` (D-2).
- **Backup slides:** when a topic needs more depth than the strict slides give (Automate and AIP are typical), ask the
  trainer whether to include that topic's backup slides. If yes, put them in an `appendix` item, not the main flow.
- **Widen before rating anything missing.** If strict is thin, read `widened`, run
  `candidates.py --widen <item_id>` and search the summaries in `WORK/index/current.json`. Rate `covered`, `partial`
  or `missing` and list the closest slides by ID as `near_misses`. A missing label is not evidence of absence.
- Use `read_slide_page_thumbnail` only for borderline slides (2 or 3 per plan, not per item).
- Hands-on items normally get no slides (an exercise intro at most).
- **Client references.** Never pick a slide whose `foreign_client_terms` is non-empty: it still carries another
  client's names and blocks the plan. Pick a neutral alternative on the same topic instead.
- **Domain fit.** Prefer `domain_match` `yes` or `neutral`. When the best slide for a point is an example from
  another domain (`no`, e.g. the manufacturing shift story for an insurance client), keep it only with an
  adaptation proposal: a concrete example in the client's domain, built on the spec's `mini_use_case` (e.g. "show
  claims, policies and adjusters as the three objects instead of containers, operations and shifts"), or an
  `alternative_slide_id` from the index. Nothing is rewritten; the proposal goes to the trainer's adaptation list
  and the build manifest.

Write `T/plan_draft.json`:
```json
{"training_id": "2027-02_Acme_beginner", "build_version": "v1",
 "days": [{"day": 1, "items": [
   {"item_id": "d1-i01", "slides": ["PIP-001", "PIP-002"], "rating": "covered",
    "near_misses": [], "rationale": "one line"}]}]}
```
`build_version`: v1 for a new training; a changed spec on an existing training gets the next version (D-6).
Adaptation proposals go on the item: `"adaptations": [{"slide_id": "ONT-004", "proposal": "…",
"alternative_slide_id": "ONT-009"}]` (either field may be left out).

## 5. Checks (script)
`python3 SCRIPTS/plan_check.py check --draft T/plan_draft.json --spec T/spec.json --verify WORK/verify.json --out T/plan.json`
Exit 1 = blocking flags (unknown slide, a token without a value, index not the one /verify checked): fix them and
re-run.
Warnings are for the trainer to accept or fix.

## 6. Present the plan
Show per day: a time-boxed agenda (start–end, item, slides by ID and title,
planned vs. estimated minutes, rating), then the flags grouped by severity,
then the gap report (missing/partial items with near-misses), then the
adaptation list: per other-domain slide, the proposed client-domain example or the alternative slides
the check listed, then stale slides that get a banner. Ask the trainer to accept, change or drop each proposal.
State the index version the plan is pinned to (`index.version`, e.g. v003).

## 7. Approval
Only on the trainer's explicit yes:
`python3 SCRIPTS/plan_check.py approve --plan T/plan.json --by "<trainer name>"`
Then ask before uploading. On a yes, create the client folder tree if missing
(see /build step 2) and upload `curriculum_spec.yaml` to `00_Input` and `plan.json`
to `01_Builds/<build_version>` (`disableConversionToGoogleType=true`).
Any edit after approval invalidates it: re-check and re-approve.
