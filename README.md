# Foundry Training Builder

A Claude plugin that keeps an index of the Foundry training master deck, plus the index itself.

Step one, built here: **master deck → index → edits to the master → re-index.** Building client decks from the index comes next.

## What's in the repository

```
.claude-plugin/marketplace.json          marketplace entry, so the plugin can be installed from this repo
plugins/training-builder/                the plugin
  skills/reindex/SKILL.md                the /reindex flow Claude follows
  skills/reindex/references/             index schema (what each header field means)
  scripts/extract.py                     presentation JSON -> one file per slide + deck.yaml
  scripts/reindex.py                     new / changed / unchanged / retired, header checks, client-term scan
  scripts/fetch_presentation.py          read-only Google login, for when no Slides connector is available
library/                                 the index (content, not code)
  master.yaml                            which Google Slides deck is the master
  deck.yaml                              slide order and master revision (generated)
  slides/<objectId>.md                   one file per slide: YAML header = index entry, body = extracted text
  config/schema.yaml                     required fields and allowed values
  config/modules.yaml                    module list
  config/client_terms.yaml               names that must never appear in the library
tests/                                   end-to-end test on a sample presentation
```

## How it works

Each slide becomes `library/slides/<objectId>.md`. The object ID is Google's own slide ID, which stays the same when the deck is edited and when it is copied, so it is the permanent key.

- The **header** is the index entry: slide ID, summary, topics, module, level, status and so on. Claude drafts it; a maintainer reviews it.
- The **body** is extracted from the master: title, text, tables, speaker notes, and a list of the slide's elements. It is overwritten on every extraction and never edited by hand.

Because every slide is a text file in git, a re-index is a diff: after the master is edited, extraction rewrites the bodies, and git shows exactly which slides are new, changed or gone, and what changed in them.

## Setup (maintainers)

1. Clone this repository and open it in Claude Code.
2. Install the plugin from this repository: `/plugin marketplace add <path or GitHub URL of this repo>`, then `/plugin install training-builder@foundry-training-builder`.
3. `pip install -r plugins/training-builder/scripts/requirements.txt`
4. Give Claude a way to read the master:
   - the Google Slides connector, if your Claude Code session has it, or
   - a one-time read-only Google login: follow the setup in `scripts/fetch_presentation.py`.

### Plugin zip for Claude desktop

Desktop wants a zip with `.claude-plugin/plugin.json` at its top, so zip the plugin folder, not the repository. Build it from git (committed files only; no `__MACOSX`, `.DS_Store` or `__pycache__`):

```
git archive --format=zip -o training-builder.zip HEAD:plugins/training-builder
```

Don't zip from Finder: it adds `__MACOSX/` entries and can store paths twice. The plugin holds only the tools; the index stays in `library/`, so run it in a session opened on this repository.

## Use

In Claude Code, ask: **"re-index the master"** (or run `/training-builder:reindex`). Claude will:

1. fetch the master, extract it, and tell you how many slides are new, changed, unchanged or retired;
2. draft index entries for new slides and update entries for changed ones, using the git diff;
3. run the header checks and the client-term scan;
4. walk you through the drafts; you confirm which are valid;
5. commit, when you say so.

The first run indexes every slide (148 in today's master), in batches.

## Test

```
bash tests/test_e2e.sh
```

Runs extract and re-index on two versions of a sample deck (one slide edited, one added, one removed, order changed, an image URL rotated) and checks the result.
