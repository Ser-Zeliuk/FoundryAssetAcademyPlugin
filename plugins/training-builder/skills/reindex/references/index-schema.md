# Slide index schema

Every slide file's YAML header. Allowed values come from `library/config/schema.yaml`, which wins if this page and that file disagree. Field order in the header follows this table.

| Field | Type | Who fills it | How |
| --- | --- | --- | --- |
| `master_object_id` | string | script | The slide's Google object ID; same as the file name. Never change it. |
| `status` | enum | script, then maintainer | `draft` (new), `changed` (body changed since last commit), `valid` (reviewed), `review_due`, `outdated`, `retired` (left the master). Only a named person sets `valid`. |
| `slide_id` | string | Claude, kept stable | `<module prefix>-<3 digits>`, e.g. `PIP-014`; prefixes in `schema.yaml`. Pick the next free number in that prefix. Never renumber an existing slide. |
| `title` | string | Claude | The slide's title as shown, cleaned of codes like "TH3" or "ID 6". |
| `summary` | string | Claude | 1 to 2 sentences: what a participant learns from this slide. Not a description of the layout. |
| `topics` | list | Claude | Lower-case, hyphenated: `pipeline-builder`, `joins`, `ontology-links`. Reuse topics already used in the library before inventing new ones. |
| `modules` | list | Claude, checked by maintainer | Module IDs from `library/config/modules.yaml`. A slide can be in several. |
| `slide_type` | enum | Claude | `concept`, `how-to`, `demo`, `exercise-intro`, `divider`, `agenda`, `recap`, `team`, `backup`. |
| `level` | enum | Claude, checked by maintainer | `beginner`, `intermediate`, `advanced`. |
| `personas` | list | Claude | `data-engineer`, `app-builder`, `business-analyst`, `admin`, `executive`. General slides (intro, agenda, team, platform overview) list all five. |
| `foundry_features` | list | Claude | Foundry apps or UI shown or explained: `Pipeline Builder`, `Workshop`, `AIP Logic`. |
| `domain_specific` | string | Claude | `no`, or `yes: <domain>: <what to replace>`, e.g. `yes: medtech: device, part and material examples`. |
| `shelf_life` | enum | Claude | `volatile` only if it shows UI screenshots, prices or AI model names; else `stable`. Naming Foundry features doesn't make a slide volatile. |
| `origin` | enum | Claude | `unit8`, `cre-derived`, `palantir-docs`. If unsure, `unit8` and say so in `notes`. |
| `est_minutes` | number | Claude | Minutes to present. Rough guide: divider or agenda 0.5, concept 2 to 4, dense reference slide 4 to 6, demo intro 1. |
| `prerequisites` | list | Claude, optional | `slide_id`s a participant should have seen first. |
| `variant_of` | string | Claude, optional | `slide_id` of a denser or lighter version of the same content. |
| `notes` | string | anyone | Flags (client terms found, doubts) and trainer feedback with name and date. |
| `validated_by` | string | maintainer | Name of the person who set `valid`. |
| `last_validated` | date | maintainer | `YYYY-MM-DD`. |

Example:

```yaml
---
master_object_id: g2f4a
status: valid
slide_id: PIP-014
title: Pipeline Builder creates pipeline workflows for data integration
summary: Explains what Pipeline Builder is for and walks through its input, transform, preview, deliver and output steps.
topics: [pipeline-builder, data-integration]
modules: [M1]
slide_type: concept
level: beginner
personas: [data-engineer, app-builder]
foundry_features: [Pipeline Builder]
domain_specific: "no"
shelf_life: volatile
origin: unit8
est_minutes: 4
variant_of: PIP-015
notes: ""
validated_by: Serhii Zeliuk
last_validated: 2026-12-15
---
```
