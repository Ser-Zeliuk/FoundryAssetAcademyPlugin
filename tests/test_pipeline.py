"""End-to-end tests on a fake master and a local stand-in for the Drive Index folder:
index versions (empty, baseline, incremental, edit, revert) -> spec -> plan -> build -> QA -> manifest.

Run: python3 -m unittest discover tests
"""

import base64
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import xlsx_io  # noqa: E402

MASTER = "MASTER_DECK_ID_0001"
INDEX_FOLDER = "INDEX_FOLDER_ID"


def shape(oid, text, placeholder=None, **extra):
    el = {"objectId": oid, "shape": {"text": {"textElements": [{"textRun": {"content": text}}]}}}
    if placeholder:
        el["shape"]["placeholder"] = {"type": placeholder}
    el.update(extra)
    return el


def slide(oid, elements, notes="", hidden=False):
    return {"objectId": oid, "pageElements": elements, "slideProperties": {
        "isSkipped": hidden,
        "notesPage": {"notesProperties": {"speakerNotesObjectId": f"{oid}_n"},
                      "pageElements": [shape(f"{oid}_n", notes)] if notes else []}}}


def fake_master(presentation_id=MASTER, revision="rev-master-1"):
    return {"presentationId": presentation_id, "revisionId": revision, "title": "MASTER", "slides": [
        slide("g_note", [shape("e1", "Work note: do not ship", "TITLE")]),
        slide("g_over", [shape("e2", "Foundry overview", "TITLE"), shape("e3", "used"),
                         shape("e4", "Foundry connects data, logic and actions.")], notes="[[PIP-001]]\nIntro"),
        slide("g_pipe", [shape("e5", "Pipeline Builder", "TITLE"), shape("e6", "ID new-12"),
                         {"objectId": "e7", "image": {"contentUrl": "x"}, "description": "screenshot",
                          "size": {"width": {"magnitude": 100}, "height": {"magnitude": 50}}}]),
        slide("g_adv", [shape("e8", "Spark tuning", "TITLE"), shape("e9", "Executors and partitions")]),
        slide("g_back", [shape("e10", "Incremental details", "TITLE"), shape("e11", "Backup")]),
        slide("g_client", [shape("e12", "Working with [Client]", "TITLE"),
                           shape("e13", "As built for shift supervisors on the line")]),
        slide("g_leak", [shape("e18", "Container story", "TITLE"), shape("e19", "How BSCI tracks containers")]),
        slide("g_light", [shape("e20", "Foundry in one slide", "TITLE")]),
        slide("g_agenda", [shape("e14", "Agenda · {{day.title}}", "TITLE"), shape("e15", "{{agenda}}")], hidden=True),
        slide("g_div", [shape("e16", "{{session.title}}", "TITLE"), shape("e17", "{{session.time}}")], hidden=True),
    ], "layouts": [{"objectId": "lay1", "pageElements": [shape("e30", "Confidential – Boston Scientific")]}]}


def draft(oid, **fields):
    return dict(master_object_id=oid, **fields)


DRAFTS = {
    "slides": [
        draft("g_note", slide_id="ADM-001", summary="Internal note", slide_type="title", level="beginner",
              topics=["internal"]),
        draft("g_over", summary="What Foundry is", slide_type="concept", level="beginner",
              topics=["foundry-overview"], modules=["M1"], personas=["data engineer"], est_minutes=5),
        draft("g_pipe", slide_id="PIP-002", summary="Pipeline Builder basics", slide_type="how-to",
              level="beginner", topics=["pipeline-builder"], modules=["M1"], est_minutes=10,
              prerequisites=["PIP-001"]),
        draft("g_adv", slide_id="PIP-003", summary="Spark tuning", slide_type="concept", level="advanced",
              topics=["pipeline-builder"], modules=["M1", "M7"], est_minutes=5),
        draft("g_back", slide_id="PIP-004", summary="Incremental", slide_type="concept", level="intermediate",
              topics=["pipeline-builder"], modules=["M1"], depth="backup"),
        draft("g_client", slide_id="ONT-001", summary="Client example", slide_type="concept", level="beginner",
              topics=["foundry-overview"], domain_specific=True, domain="manufacturing",
              domain_replace="shift supervisor example"),
        draft("g_leak", slide_id="ONT-002", summary="Container story", slide_type="concept", level="beginner",
              topics=["foundry-overview"],
              client_refs_found=[{"term": "Jane Roe", "kind": "person", "client": "BSCI", "where": "picture"}]),
        draft("g_light", slide_id="PIP-005", summary="Foundry in one slide", slide_type="concept",
              level="beginner", topics=["foundry-overview"]),
        draft("g_agenda", slide_id="GEN-001", summary="Daily agenda template", slide_type="agenda",
              template_kind="daily_agenda"),
        draft("g_div", slide_id="GEN-002", summary="Divider template", slide_type="divider", template_kind="divider"),
    ],
    "topics": [
        {"topic_id": "foundry-overview", "module_id": "M1", "label": "Foundry overview", "synonyms": ["platform intro"]},
        {"topic_id": "pipeline-builder", "module_id": "M1", "label": "Pipeline Builder", "synonyms": ["ETL"]},
        {"topic_id": "internal", "module_id": "", "label": "Internal notes"},
    ],
}

SPEC = """
training:
  client: Acme
  id: 2027-02_Acme_beginner
  level: beginner
  personas: [data engineer]
  domain: insurance
  client_tokens: {"[Client]": "Acme"}
days:
  - day: 1
    title: Basics
    items:
      - {title: Overview, topics: [platform intro], minutes: 30, block: theory}
      - {title: Pipelines, topics: [ETL], minutes: 30, block: theory}
"""


def apply_batch(presentation, batch):
    """A small simulator of the Slides batchUpdate requests the builder emits."""
    pres = copy.deepcopy(presentation)
    slides = pres["slides"]

    def find(oid):
        return next(i for i, s in enumerate(slides) if s["objectId"] == oid)

    for request in batch["requests"]:
        (kind, body), = request.items()
        if kind == "duplicateObject":
            i = find(body["objectId"])
            new = copy.deepcopy(slides[i])
            new["objectId"] = body["objectIds"][body["objectId"]]
            for el in new["pageElements"]:
                el["objectId"] = new["objectId"] + "_" + el["objectId"]
            slides.insert(i + 1, new)
        elif kind == "updateSlideProperties":
            slides[find(body["objectId"])]["slideProperties"]["isSkipped"] = body["slideProperties"]["isSkipped"]
        elif kind == "createShape":
            slides[find(body["elementProperties"]["pageObjectId"])]["pageElements"].append(shape(body["objectId"], ""))
        elif kind == "insertText":
            for s in slides:
                for el in s["pageElements"]:
                    if el["objectId"] == body["objectId"]:
                        el["shape"]["text"]["textElements"][0]["textRun"]["content"] = body["text"]
        elif kind == "deleteObject":
            slides.pop(find(body["objectId"]))
        elif kind == "updateSlidesPosition":
            (oid,) = body["slideObjectIds"]
            old = find(oid)
            moved = slides.pop(old)
            slides.insert(body["insertionIndex"] - (1 if old < body["insertionIndex"] else 0), moved)
        elif kind == "replaceAllText":
            pages = body.get("pageObjectIds")
            for s in slides:
                if pages and s["objectId"] not in pages:
                    continue
                for el in s["pageElements"]:
                    for te in (el.get("shape") or {}).get("text", {}).get("textElements", []):
                        run = te["textRun"]
                        run["content"] = run["content"].replace(body["containsText"]["text"], body["replaceText"])
    pres["revisionId"] = "rev-after"
    return pres


def texts(slide_obj):
    return " ".join(te["textRun"]["content"] for el in slide_obj["pageElements"]
                    for te in (el.get("shape") or {}).get("text", {}).get("textElements", []))


def retitle(pres, index, text):
    pres["slides"][index]["pageElements"][0]["shape"]["text"]["textElements"][0]["textRun"]["content"] = text


class Base(unittest.TestCase):
    """The Drive side is simulated: `published` maps version -> the index file "uploaded" for it."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ, FTB_WORK=os.path.join(self.tmp, ".ftb"))
        self.published = {}
        self.put("folders.json", {"index": INDEX_FOLDER, "releases": "RELEASES_ID", "trainings": "TRAININGS_ID"})
        self.run_script("index_store.py", "init", "--master", MASTER, "--folders", self.path("folders.json"),
                        "--by", "Maintainer")
        self.publish(self.path(".ftb/index/index_v000.json"))

    def path(self, name):
        return os.path.join(self.tmp, name)

    def put(self, name, obj):
        with open(self.path(name), "w", encoding="utf-8") as fh:
            fh.write(obj if isinstance(obj, str) else json.dumps(obj))
        return self.path(name)

    def load(self, name):
        with open(self.path(name), encoding="utf-8") as fh:
            return json.load(fh)

    def run_script(self, script, *args, expect=0):
        proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], cwd=self.tmp, env=self.env,
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, expect, f"{script} {args}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return proc.stdout + proc.stderr

    def listing(self):
        return self.put("listing.json", {"files": [
            {"id": f"FILE_V{v}", "title": f"index_v{v:03d}.json", "mimeType": "application/json"}
            for v in self.published] + [{"id": "DOC", "title": "Slide index v001", "mimeType": "doc"}]})

    def publish(self, local_path, expect_latest=None):
        """What /reindex does on approval: re-list, upload, then load the new version as current."""
        with open(local_path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if expect_latest is not None:
            self.run_script("index_store.py", "latest", "--listing", self.listing(), "--expect", str(expect_latest))
        self.published[doc["version"]] = doc
        self.run_script("index_store.py", "latest", "--listing", self.listing())
        download = self.put("download.json", [{"type": "text", "text": json.dumps(
            {"content": base64.b64encode(json.dumps(doc).encode()).decode()})}])
        return self.run_script("index_store.py", "load", "--download", download)

    def extract_and_diff(self, master):
        self.put("chunk1.json", [{"type": "text", "text": json.dumps(master)}])
        out = self.run_script("slides_extract.py", self.path("chunk1.json"), "--out", self.path("extract.json"),
                              "--report", self.path("cleanup.md"))
        return out + self.run_script("reindex.py", "diff", "--extract", self.path("extract.json"),
                                     "--out", self.path("changes.json"))

    def version(self):
        return self.load(".ftb/index/current.json")["version"]

    def reindex(self, master, drafts, expect_write=0, publish=True):
        """Copy the master to a release (same object IDs, new presentation ID), index the copy."""
        release_id = f"RELEASE_V{self.version() + 1}"
        release = copy.deepcopy(master)
        release["presentationId"] = release_id
        out = self.extract_and_diff(release)
        self.put("drafts.json", drafts)
        self.put("release_copy.json", {"id": release_id, "title": f"Foundry Master v{self.version() + 1:03d}"})
        self.put("meta.json", {"id": MASTER, "modifiedTime": "2026-12-09T15:39:43.274Z"})
        out += self.run_script("reindex.py", "write", "--extract", self.path("extract.json"), "--changes",
                               self.path("changes.json"), "--drafts", self.path("drafts.json"), "--release-copy",
                               self.path("release_copy.json"), "--master-meta", self.path("meta.json"),
                               "--by", "Maintainer", expect=expect_write)
        if publish and expect_write == 0:
            version = self.version() + 1
            out += self.publish(self.path(f".ftb/reindex/index_v{version:03d}.json"), expect_latest=version - 1)
        return out

    def baseline(self):
        return self.reindex(fake_master(), DRAFTS)

    def verify(self, expect=0):
        current = self.load(".ftb/index/current.json")
        self.put("meta.json", {"id": MASTER, "title": "MASTER", "mimeType": "application/vnd.google-apps.presentation",
                               "modifiedTime": "2026-12-10T15:39:43.274Z", "capabilities": {"canEdit": False}})
        self.put("release_meta.json", {"id": current["release"].get("deck_id"), "title": "Foundry Master",
                                       "mimeType": "application/vnd.google-apps.presentation",
                                       "contentRestrictions": [{"readOnly": True}]})
        self.put("header.json", {"presentationId": MASTER, "revisionId": "rev-master-1"})
        return self.run_script("verify_env.py", "--master-meta", self.path("meta.json"), "--release-meta",
                               self.path("release_meta.json"), "--slides-header", self.path("header.json"),
                               expect=expect)

    def entry(self, sid, name=".ftb/index/current.json"):
        return next(r for r in self.load(name)["slides"] if r["slide_id"] == sid)

    def read(self, *parts):
        with open(os.path.join(*parts), encoding="utf-8") as fh:
            return fh.read()


class IndexVersions(Base):
    def test_baseline(self):
        out = self.baseline()
        self.assertIn("added 10, edited 0, removed 0", out)
        self.assertIn("layout_master_hits: 1", out)
        self.assertEqual(self.version(), 1)
        current = self.load(".ftb/index/current.json")
        self.assertEqual(current["release"]["deck_id"], "RELEASE_V1")
        self.assertEqual(current["parent_version"], 0)
        over = self.entry("PIP-001")  # slide_id from the notes tag
        self.assertEqual(over["status"], "valid")
        self.assertEqual(over["validated_by"], "Maintainer")
        self.assertTrue(over["content_hash"])
        self.assertEqual(self.entry("ONT-002")["client_refs"], ["BSCI", "Jane Roe"])
        self.assertNotIn("client_refs", self.entry("ONT-001"))  # empty fields are left out of the file
        self.assertTrue(self.entry("GEN-001")["generated"])
        self.assertTrue(self.entry("PIP-002")["contains_screenshots"])
        report = self.read(self.tmp, ".ftb", "reindex", "index_v001.md")
        self.assertIn("# Slide index v001", report)
        self.assertIn("10 added, 0 edited, 0 retired", report)
        self.assertIn("### M1 Foundry basics and data pipelines", report)
        self.assertIn("client refs: BSCI, Jane Roe", report)
        self.assertIn("client_registry: added `Jane Roe`", report)
        self.assertIn("RELEASE_V1/edit#slide=id.g_over", report)
        self.assertIn("index v001 is the latest on Drive", self.verify())

    def test_extract_from_live_master_is_refused(self):
        self.extract_and_diff(fake_master())
        self.put("drafts.json", DRAFTS)
        self.put("release_copy.json", {"id": "RELEASE_V1"})
        out = self.run_script("reindex.py", "write", "--extract", self.path("extract.json"), "--changes",
                              self.path("changes.json"), "--drafts", self.path("drafts.json"), "--release-copy",
                              self.path("release_copy.json"), "--by", "M", expect=2)
        self.assertIn("read the copy, not the live master", out)

    def test_incremental_only_changed_slides(self):
        self.baseline()
        self.assertIn("index is up to date", self.extract_and_diff(fake_master()))
        master = fake_master()
        retitle(master, 2, "Pipeline Builder 2")
        slides = master["slides"]
        slides.pop(3)                                       # remove g_adv (PIP-003)
        slides.append(slides.pop(3))                        # move g_back to the end
        slides.insert(1, slide("g_new", [shape("n1", "Data lineage", "TITLE")]))
        drafts = {"slides": [
            draft("g_new", slide_id="PIP-006", summary="Lineage", slide_type="concept", level="beginner",
                  topics=["pipeline-builder"], modules=["M1"]),
            draft("g_pipe", summary="Pipeline Builder, second edition")]}
        out = self.reindex(master, drafts)
        self.assertIn("added 1, edited 1, removed 1", out)
        self.assertEqual(self.version(), 2)
        v1, v2 = self.published[1], self.published[2]
        changed = sorted(a["slide_id"] for a, b in zip(sorted(v1["slides"], key=lambda r: r["slide_id"]),
                                                       sorted(v2["slides"], key=lambda r: r["slide_id"])) if a != b)
        self.assertEqual(changed, ["PIP-002", "PIP-003"])  # untouched entries are carried over as they were
        self.assertEqual(self.entry("PIP-003")["status"], "retired")
        self.assertEqual(self.entry("PIP-002")["summary"], "Pipeline Builder, second edition")
        self.assertEqual(self.entry("PIP-002")["level"], "beginner")  # untouched fields kept
        self.assertEqual(v2["releases"], [{"version": 1, "deck_id": "RELEASE_V1", "title": "Foundry Master v001"}])
        report = self.read(self.tmp, ".ftb", "reindex", "index_v002.md")
        self.assertIn("1 added, 1 edited, 1 retired", report)
        self.assertIn("`summary`: Pipeline Builder basics → Pipeline Builder, second edition", report)

    def test_rekeyed_slide_matched_by_notes_tag(self):
        self.baseline()
        master = fake_master()
        master["slides"][1]["objectId"] = "g_over_pasted"
        out = self.reindex(master, {"slides": []})
        self.assertIn("added 0, edited 1, removed 0", out)
        self.assertEqual(self.entry("PIP-001")["master_object_id"], "g_over_pasted")

    def test_invalid_draft_writes_nothing(self):
        self.baseline()
        master = fake_master()
        master["slides"].append(slide("g_x", [shape("x1", "New thing", "TITLE")]))
        out = self.reindex(master, {"slides": [draft("g_x", slide_id="PIP-009", summary="x", slide_type="concept",
                                                     level="beginner", topics=["no-such-topic"])]}, expect_write=1)
        self.assertIn("topic 'no-such-topic' not in the index's topic list", out)
        self.assertFalse(os.path.exists(self.path(".ftb/reindex/index_v002.json")))

    def test_edit_and_revert_make_new_versions(self):
        self.baseline()
        self.put("edits.json", {"note": "level fix", "slides": {"PIP-004": {"level": "advanced"}},
                                "client_registry": {"add": [{"term": "Acme Corp", "kind": "client",
                                                             "client": "Acme"}]},
                                "thresholds": {"level_above_max_pct": 20}})
        self.run_script("reindex.py", "edit", "--edits", self.path("edits.json"), "--by", "Maintainer")
        report = self.read(self.tmp, ".ftb", "reindex", "index_v002.md")
        self.assertIn("`level`: intermediate → advanced", report)
        self.assertIn("thresholds: `level_above_max_pct` 15 → 20", report)
        self.assertIn("(unchanged)", report)  # same release deck
        self.publish(self.path(".ftb/reindex/index_v002.json"), expect_latest=1)
        self.assertEqual(self.entry("PIP-004")["level"], "advanced")
        self.put("v1.json", self.published[1])
        self.run_script("index_store.py", "load", "--download", self.path("v1.json"), "--no-current")
        self.run_script("reindex.py", "revert", "--to", self.path(".ftb/index/index_v001.json"), "--by", "Maintainer")
        self.publish(self.path(".ftb/reindex/index_v003.json"), expect_latest=2)
        self.assertEqual(self.version(), 3)
        self.assertEqual(self.entry("PIP-004")["level"], "intermediate")
        self.assertIn("Content of v001 restored", self.read(self.tmp, ".ftb", "reindex", "index_v003.md"))

    def test_stale_publish_and_duplicates_refused(self):
        self.baseline()
        self.run_script("index_store.py", "latest", "--listing", self.listing(), "--expect", "0", expect=3)
        listing = self.load("listing.json")
        listing["files"].append({"id": "OTHER", "title": "index_v001.json"})
        self.put("listing.json", listing)
        self.assertIn("DUPLICATE", self.run_script("index_store.py", "latest", "--listing",
                                                   self.path("listing.json"), expect=1))

    def test_tampered_or_stale_index(self):
        self.baseline()
        doc = self.load(".ftb/index/current.json")
        doc["slides"][0]["level"] = "advanced"
        self.put("tampered.json", doc)
        self.assertIn("hash mismatch", self.run_script("index_store.py", "load", "--download",
                                                       self.path("tampered.json"), expect=2))
        self.put(".ftb/index/latest.json", {"version": 2})
        self.assertIn("Drive's latest is v2", self.verify(expect=1))


class PlanAndBuild(Base):
    def setUp(self):
        super().setUp()
        self.baseline()
        self.verify()
        self.index = self.path(".ftb/index/index_v001.json")

    def spec(self, text=SPEC):
        self.put("spec.yaml", text)
        self.run_script("spec_check.py", self.path("spec.yaml"), "--out", self.path("spec.json"))

    def check(self, items, expect=0):
        self.spec()
        self.put("draft.json", {"days": [{"day": 1, "items": items}]})
        return self.run_script("plan_check.py", "check", "--draft", self.path("draft.json"), "--spec",
                               self.path("spec.json"), "--verify", self.path(".ftb/verify.json"),
                               "--out", self.path("plan.json"), expect=expect)

    def precheck(self, expect=0, index=None):
        return self.run_script("build_requests.py", "precheck", "--plan", self.path("plan.json"), "--index",
                               index or self.index, expect=expect)

    def test_candidates_and_flags(self):
        self.spec()
        out = self.run_script("candidates.py", "--spec", self.path("spec.json"), "--out", self.path("cand.json"))
        self.assertIn("d1-i02 'Pipelines': strict 1, above_level 1, backup 1", out)
        out = self.check([{"item_id": "d1-i01", "slides": ["PIP-001", "ONT-001"]},
                          {"item_id": "d1-i02", "slides": ["PIP-002", "PIP-003"]}])
        self.assertIn("level_mismatch", out)
        self.assertIn("unchecked_screenshot", out)
        self.assertNotIn("wrong_domain", out)  # ONT-001 carries a token, so it is adaptable
        plan = self.load("plan.json")
        self.assertEqual(plan["summary"]["blocking"], 0)
        self.assertEqual(next(a for a in plan["adaptations"] if a["slide_id"] == "ONT-001")["alternatives"],
                         ["PIP-005"])
        self.assertEqual(plan["index"]["version"], 1)
        self.assertEqual(plan["index"]["release_deck_id"], "RELEASE_V1")
        self.precheck(expect=3)  # not approved yet
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "Tester")
        self.assertIn("copy the release deck RELEASE_V1", self.precheck())

    def test_blocking_flags(self):
        self.spec(SPEC.replace('client_tokens: {"[Client]": "Acme"}', "client_tokens: {}"))
        self.put("draft.json", {"days": [{"day": 1, "items": [
            {"item_id": "d1-i01", "slides": ["ONT-001", "NOPE-1", "ONT-002"]}]}]})
        out = self.run_script("plan_check.py", "check", "--draft", self.path("draft.json"), "--spec",
                              self.path("spec.json"), "--verify", self.path(".ftb/verify.json"),
                              "--out", self.path("plan.json"), expect=1)
        self.assertIn("unknown slide_id NOPE-1", out)
        self.assertIn("leftover_placeholder", out)
        self.assertIn("ONT-002 still carries another client's terms (BSCI, Jane Roe)", out)
        self.assertIn("pick an alternative: PIP-001, PIP-005", out)
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "T", expect=1)

    def build(self, mutate_copy=None):
        self.check([{"item_id": "d1-i01", "slides": ["PIP-001", "ONT-001"], "adaptations": [
                        {"slide_id": "ONT-001", "proposal": "use a claims-triage example instead"}]},
                    {"item_id": "d1-i02", "slides": ["PIP-002", "PIP-003"]}])
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "Tester")
        copy_pres = fake_master("COPY_DAY1", "rev-copy-1")  # a copy of the release keeps the object IDs
        if mutate_copy:
            mutate_copy(copy_pres)
        self.put("copy.json", {"id": "COPY_DAY1", "title": "Acme Day 1",
                               "mimeType": "application/vnd.google-apps.presentation"})
        self.run_script("build_requests.py", "record-copy", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-result", self.path("copy.json"),
                        "--index", self.index)
        self.put("copy_read.json", copy_pres)
        return copy_pres

    def requests(self, expect=0):
        return self.run_script("build_requests.py", "requests", "--plan", self.path("plan.json"), "--state",
                               self.path("state.json"), "--day", "1", "--copy-read", self.path("copy_read.json"),
                               "--index", self.index, "--out", self.path("batch.json"), expect=expect)

    def qa(self, expect=0):
        return self.run_script("qa_scan.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                               "--day", "1", "--deck", self.path("built.json"), "--index", self.index,
                               "--out", self.path("qa.json"), expect=expect)

    def test_build_qa_and_manifest(self):
        copy_pres = self.build()
        self.requests()
        batch = self.load("batch.json")
        self.assertEqual(batch["writeControl"]["requiredRevisionId"], "rev-copy-1")
        kinds = [next(iter(r)) for r in batch["requests"]]
        self.assertLess(kinds.index("duplicateObject"), kinds.index("deleteObject"))
        self.assertLess(kinds.index("deleteObject"), kinds.index("updateSlidesPosition"))
        built = apply_batch(copy_pres, batch)
        self.assertEqual([s["objectId"] for s in built["slides"]],
                         ["ftb_d1_agenda", "ftb_d1_d1-i01_div", "g_over", "g_client",
                          "ftb_d1_d1-i02_div", "g_pipe", "g_adv"])
        self.assertIn("09:00–09:30  Overview", texts(built["slides"][0]))
        self.assertIn("Working with Acme", texts(built["slides"][3]))
        self.put("built.json", built)
        self.assertIn("on layout lay1", self.qa(expect=1))  # the layout footer still names the old client
        built["layouts"] = []
        self.put("built.json", built)
        self.qa()
        out = self.run_script("manifest.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                              "--qa", self.path("qa.json"), "--index", self.index, "--by", "Tester",
                              "--out-dir", self.tmp)
        self.assertIn("(deliverable)", out)
        with open(self.path("2027-02_Acme_beginner_v1_manifest.xlsx"), "rb") as fh:
            rows = xlsx_io.records(xlsx_io.read_xlsx(fh.read())["Manifest"])
        self.assertEqual(len(rows), 7)
        ont = next(r for r in rows if r.get("slide_id") == "ONT-001")
        self.assertEqual(ont["domain_match"], "no")
        self.assertIn("claims-triage", ont["proposal"])
        self.assertIn("slide index v001", self.read(self.tmp, "2027-02_Acme_beginner_v1_build_report.md"))

    def test_edited_release_deck_is_refused(self):
        self.build(mutate_copy=lambda pres: retitle(pres, 2, "PB v2"))
        out = self.requests(expect=3)
        self.assertIn("slides in the copy differ from index v001: PIP-002", out)
        self.assertFalse(os.path.exists(self.path("batch.json")))

    def test_unplanned_slide_edits_do_not_matter(self):
        self.build(mutate_copy=lambda pres: retitle(pres, 7, "x"))  # g_light (PIP-005) is not in the plan
        self.requests()

    def test_guards(self):
        self.build()
        for protected in (MASTER, "RELEASE_V1"):
            self.put("bad_copy.json", {"id": protected, "mimeType": "application/vnd.google-apps.presentation"})
            self.run_script("build_requests.py", "record-copy", "--plan", self.path("plan.json"), "--state",
                            self.path("state.json"), "--day", "1", "--copy-result", self.path("bad_copy.json"),
                            "--index", self.index, expect=3)
        self.put("copy_read.json", fake_master("SOMEONE_ELSES", "r"))
        self.requests(expect=3)
        self.put("copy_read.json", fake_master())
        self.requests(expect=3)
        plan = self.load("plan.json")
        plan["days"][0]["items"][0]["slides"].pop()
        self.put("plan.json", plan)
        self.precheck(expect=3)

    def test_new_index_version_after_plan(self):
        self.build()
        master = fake_master()
        retitle(master, 2, "PB v2")
        self.reindex(master, {"slides": [draft("g_pipe", summary="changed")]})
        out = self.precheck(expect=3, index=self.path(".ftb/index/current.json"))
        self.assertIn("the plan was made from index v001", out)
        self.precheck()  # the plan's own version still builds: it is frozen with its release deck


class XlsxIO(unittest.TestCase):
    def test_round_trip_types(self):
        data = xlsx_io.write_xlsx([("T", ["a", "b", "c"], [["x & <y>", 3, 1.5], {"a": "only a"}])])
        rows = xlsx_io.read_xlsx(data)["T"]
        self.assertEqual(rows[1], ["x & <y>", 3, 1.5])
        self.assertEqual(xlsx_io.records(rows)[1]["a"], "only a")


if __name__ == "__main__":
    unittest.main()
