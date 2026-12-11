"""End-to-end tests on a fake master: extract -> index -> sync -> spec -> plan -> build -> QA -> manifest.

Run: python3 -m unittest discover tests
"""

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
from ftb_common import CANARY_ID, master_id  # noqa: E402

MASTER = master_id()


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
                         {"objectId": "e7", "image": {"contentUrl": "x"}, "description": "screenshot"}]),
        slide("g_adv", [shape("e8", "Spark tuning", "TITLE"), shape("e9", "Executors and partitions")]),
        slide("g_back", [shape("e10", "Incremental details", "TITLE"), shape("e11", "Backup")]),
        slide("g_client", [shape("e12", "Working with [Client]", "TITLE"),
                           shape("e13", "As built for shift supervisors on the line")]),
        slide("g_leak", [shape("e18", "Container story", "TITLE"), shape("e19", "How BSCI tracks containers")]),
        slide("g_light", [shape("e20", "Foundry in one slide", "TITLE")]),
        slide("g_agenda", [shape("e14", "Agenda · {{day.title}}", "TITLE"), shape("e15", "{{agenda}}")], hidden=True),
        slide("g_div", [shape("e16", "{{session.title}}", "TITLE"), shape("e17", "{{session.time}}")], hidden=True),
    ], "layouts": [{"objectId": "lay1", "pageElements": [shape("e30", "Confidential – Boston Scientific")]}]}


DRAFTS = {
    "slides": [
        {"master_object_id": "g_note", "slide_id": "ADM-001", "summary": "Internal note", "slide_type": "title",
         "level": "beginner", "topics": ["internal"]},
        {"master_object_id": "g_over", "summary": "What Foundry is", "slide_type": "concept", "level": "beginner",
         "topics": ["foundry-overview"], "modules": ["M1"], "personas": ["data engineer"], "est_minutes": 5},
        {"master_object_id": "g_pipe", "slide_id": "PIP-002", "summary": "Pipeline Builder basics",
         "slide_type": "how-to", "level": "beginner", "topics": ["pipeline-builder"], "modules": ["M1"],
         "est_minutes": 10, "prerequisites": ["PIP-001"]},
        {"master_object_id": "g_adv", "slide_id": "PIP-003", "summary": "Spark tuning", "slide_type": "concept",
         "level": "advanced", "topics": ["pipeline-builder"], "modules": ["M1", "M7"], "est_minutes": 5},
        {"master_object_id": "g_back", "slide_id": "PIP-004", "summary": "Incremental", "slide_type": "concept",
         "level": "intermediate", "topics": ["pipeline-builder"], "modules": ["M1"]},
        {"master_object_id": "g_client", "slide_id": "ONT-001", "summary": "Client example",
         "slide_type": "concept", "level": "beginner", "topics": ["foundry-overview"], "domain_specific": "yes",
         "domain": "manufacturing", "domain_replace": "shift supervisor example", "status": "valid",
         "client_refs": "no"},
        {"master_object_id": "g_leak", "slide_id": "ONT-002", "summary": "Container story", "slide_type": "concept",
         "level": "beginner", "topics": ["foundry-overview"],
         "client_refs_found": [{"term": "Jane Roe", "kind": "person", "client": "BSCI", "where": "picture"}]},
        {"master_object_id": "g_light", "slide_id": "PIP-005", "summary": "Foundry in one slide",
         "slide_type": "concept", "level": "beginner", "topics": ["foundry-overview"]},
        {"master_object_id": "g_agenda", "slide_id": "GEN-001", "summary": "Daily agenda template",
         "slide_type": "agenda", "template_kind": "daily_agenda"},
        {"master_object_id": "g_div", "slide_id": "GEN-002", "summary": "Divider template",
         "slide_type": "divider", "template_kind": "divider"},
    ],
    "topics": [
        {"topic_id": "foundry-overview", "module_id": "M1", "label": "Foundry overview", "synonyms": ["platform intro"]},
        {"topic_id": "pipeline-builder", "module_id": "M1", "label": "Pipeline Builder", "synonyms": ["ETL"]},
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
            page = slides[find(body["elementProperties"]["pageObjectId"])]
            page["pageElements"].append(shape(body["objectId"], ""))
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
            target = body["insertionIndex"] - (1 if old < body["insertionIndex"] else 0)
            slides.insert(target, moved)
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


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.env = dict(os.environ, FTB_WORK=os.path.join(self.tmp, ".ftb"), FTB_SPILL=os.path.join(self.tmp, "x"))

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

    def prepare_index(self):
        # MCP content-block wrapping, as connector results arrive
        self.put("chunk1.json", [{"type": "text", "text": json.dumps(fake_master())}])
        out = self.run_script("slides_extract.py", self.path("chunk1.json"), "--out", self.path("extract.json"),
                              "--report", self.path("cleanup.md"))
        self.assertIn("used_markers: 1", out)
        self.assertIn("id_labels: 1", out)
        self.assertIn("backup_labels: 1", out)
        self.assertIn("slides_with_registry_hits: 1", out)
        self.assertIn("layout_master_hits: 1", out)
        self.put("drafts.json", DRAFTS)
        out = self.run_script("index_draft.py", "--extract", self.path("extract.json"), "--drafts",
                              self.path("drafts.json"), "--out", self.path("index.xlsx"))
        self.assertIn("status ignored", out)
        self.assertIn("client_refs=no ignored", out)
        self.assertIn("1 new registry terms proposed: Jane Roe", out)
        self.run_script("index_sync.py", "--from-xlsx", self.path("index.xlsx"),
                        "--out", self.path(".ftb/index_snapshot.json"))
        return self.load(".ftb/index_snapshot.json")

    def verify(self, modified="2026-12-09T15:39:43.274Z"):
        self.put("meta.json", {"id": MASTER, "title": "MASTER", "mimeType": "application/vnd.google-apps.presentation",
                               "modifiedTime": modified, "capabilities": {"canEdit": False}})
        self.put("header.json", {"presentationId": MASTER, "revisionId": "rev-master-1"})
        self.run_script("verify_env.py", "--master-meta", self.path("meta.json"), "--slides-header",
                        self.path("header.json"), "--need-index")

    def plan(self, slides_item2=("PIP-002", "PIP-003")):
        self.put("spec.yaml", SPEC)
        self.run_script("spec_check.py", self.path("spec.yaml"), "--snapshot", self.path(".ftb/index_snapshot.json"),
                        "--out", self.path("spec.json"))
        out = self.run_script("candidates.py", "--spec", self.path("spec.json"), "--out", self.path("cand.json"))
        self.assertIn("d1-i02 'Pipelines': strict 1, above_level 1, backup 1", out)
        self.put("draft.json", {"days": [{"day": 1, "items": [
            {"item_id": "d1-i01", "slides": ["PIP-001", "ONT-001"], "rating": "covered"},
            {"item_id": "d1-i02", "slides": list(slides_item2), "rating": "covered"}]}]})
        return self.run_script("plan_check.py", "check", "--draft", self.path("draft.json"), "--spec",
                               self.path("spec.json"), "--verify", self.path(".ftb/verify.json"),
                               "--out", self.path("plan.json"))

    def test_snapshot_round_trip(self):
        snap = self.prepare_index()
        ids = [s["slide_id"] for s in snap["slides"]]
        self.assertEqual(len(ids), 10)
        self.assertNotIn(CANARY_ID, ids)
        over = next(s for s in snap["slides"] if s["master_object_id"] == "g_over")
        self.assertEqual(over["slide_id"], "PIP-001")  # from the notes tag
        self.assertEqual(over["used_in"], ["BSCI-2026-12"])
        client = next(s for s in snap["slides"] if s["slide_id"] == "ONT-001")
        self.assertEqual(client["status"], "draft")  # drafts can never set valid (I-4)
        self.assertEqual(client["placeholders"], ["[Client]"])
        self.assertEqual(next(s for s in snap["slides"] if s["slide_id"] == "PIP-004")["depth"], "backup")
        leak = next(s for s in snap["slides"] if s["slide_id"] == "ONT-002")
        self.assertEqual(leak["client_refs"], "yes")
        self.assertEqual(leak["client_terms"], ["BSCI", "Jane Roe"])
        self.assertEqual(client["client_refs"], "")  # blank = unchecked
        self.assertIn("Jane Roe", [r["term"] for r in snap["client_registry"]])

    def test_canary_missing_fails(self):
        tabs = xlsx_io.read_xlsx(xlsx_io.write_xlsx([("Slides", ["slide_id", "master_object_id", "title", "status",
                                                                 "level"], [["A-1", "g1", "t", "draft", "beginner"]])]))
        self.assertEqual(tabs["Slides"][1][0], "A-1")
        with open(self.path("bad.xlsx"), "wb") as fh:
            fh.write(xlsx_io.write_xlsx([("Slides", ["slide_id", "master_object_id", "title", "status", "level"],
                                          [["A-1", "g1", "t", "draft", "beginner"]])]))
        out = self.run_script("index_sync.py", "--from-xlsx", self.path("bad.xlsx"), "--out", self.path("s.json"),
                              expect=1)
        self.assertIn("canary", out)
        self.assertFalse(os.path.exists(self.path("s.json")))

    def test_plan_flags_and_approval(self):
        self.prepare_index()
        self.verify()
        out = self.plan()
        self.assertIn("level_mismatch", out)
        self.assertNotIn("wrong_domain", out)  # ONT-001 carries a token, so it is adaptable
        self.assertNotIn("client_reference", out)
        self.assertIn("unreviewed_entry", out)
        self.assertIn("unchecked_screenshot", out)
        plan = self.load("plan.json")
        domain = next(a for a in plan["adaptations"] if a["slide_id"] == "ONT-001")
        self.assertEqual(domain["kind"], "domain")
        self.assertEqual(domain["alternatives"], ["PIP-005"])  # neutral, same topic, not in the plan
        self.assertEqual(plan["summary"]["blocking"], 0)
        self.assertEqual(plan["days"][0]["items"][0]["start"], "09:00")
        self.run_script("build_requests.py", "precheck", "--plan", self.path("plan.json"), "--verify",
                        self.path(".ftb/verify.json"), expect=3)  # not approved yet
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "Tester")
        self.run_script("build_requests.py", "precheck", "--plan", self.path("plan.json"), "--verify",
                        self.path(".ftb/verify.json"))

    def test_unknown_slide_and_unfilled_token_block(self):
        self.prepare_index()
        self.verify()
        self.put("spec.yaml", SPEC.replace('client_tokens: {"[Client]": "Acme"}', "client_tokens: {}"))
        self.run_script("spec_check.py", self.path("spec.yaml"), "--out", self.path("spec.json"))
        self.put("draft.json", {"days": [{"day": 1, "items": [
            {"item_id": "d1-i01", "slides": ["ONT-001", "NOPE-1"]}]}]})
        out = self.run_script("plan_check.py", "check", "--draft", self.path("draft.json"), "--spec",
                              self.path("spec.json"), "--verify", self.path(".ftb/verify.json"),
                              "--out", self.path("plan.json"), expect=1)
        self.assertIn("unknown slide_id NOPE-1", out)
        self.assertIn("leftover_placeholder", out)
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "T", expect=1)

    def check_draft(self, items, expect=0):
        self.put("spec.yaml", SPEC)
        self.run_script("spec_check.py", self.path("spec.yaml"), "--snapshot", self.path(".ftb/index_snapshot.json"),
                        "--out", self.path("spec.json"))
        self.put("draft.json", {"days": [{"day": 1, "items": items}]})
        return self.run_script("plan_check.py", "check", "--draft", self.path("draft.json"), "--spec",
                               self.path("spec.json"), "--verify", self.path(".ftb/verify.json"),
                               "--out", self.path("plan.json"), expect=expect)

    def test_other_client_reference_blocks_with_alternatives(self):
        self.prepare_index()
        self.verify()
        out = self.check_draft([{"item_id": "d1-i01", "slides": ["PIP-001", "ONT-002"]}], expect=1)
        self.assertIn("ONT-002 still carries another client's terms (BSCI, Jane Roe)", out)
        self.assertIn("pick an alternative: PIP-005", out)

    def test_adaptation_proposal_reaches_manifest(self):
        self.prepare_index()
        self.verify()
        self.check_draft([{"item_id": "d1-i01", "slides": ["PIP-001", "ONT-001"], "adaptations": [
            {"slide_id": "ONT-001", "proposal": "use a claims-triage example instead of the shift supervisor"}]},
            {"item_id": "d1-i02", "slides": ["PIP-002"]}])
        plan = self.load("plan.json")
        domain = next(a for a in plan["adaptations"] if a["slide_id"] == "ONT-001")
        self.assertEqual(domain["proposal"], "use a claims-triage example instead of the shift supervisor")
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "Tester")
        self.put("state.json", {"training_id": plan["training_id"], "build_version": "v1",
                                "plan_hash": self.load("plan.json")["plan_hash"], "days": {}})
        self.run_script("manifest.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                        "--by", "Tester", "--out-dir", self.tmp)
        with open(self.path("2027-02_Acme_beginner_v1_manifest.xlsx"), "rb") as fh:
            rows = xlsx_io.records(xlsx_io.read_xlsx(fh.read())["Manifest"])
        ont = next(r for r in rows if r.get("slide_id") == "ONT-001")
        self.assertEqual(ont["domain_match"], "no")
        self.assertIn("claims-triage", ont["proposal"])
        # an alternative that does not exist is a blocking plan error
        out = self.check_draft([{"item_id": "d1-i01", "slides": ["ONT-001"], "adaptations": [
            {"slide_id": "ONT-001", "alternative_slide_id": "NOPE-9"}]}], expect=1)
        self.assertIn("alternative NOPE-9", out)

    def build(self, slides_item2=("PIP-002", "PIP-003")):
        self.prepare_index()
        self.verify()
        self.plan(slides_item2)
        self.run_script("plan_check.py", "approve", "--plan", self.path("plan.json"), "--by", "Tester")
        copy_pres = fake_master("COPY_DAY1", "rev-copy-1")
        self.put("copy.json", {"id": "COPY_DAY1", "title": "Acme Day 1",
                               "mimeType": "application/vnd.google-apps.presentation"})
        self.run_script("build_requests.py", "record-copy", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-result", self.path("copy.json"))
        self.put("copy_header.json", copy_pres)
        self.run_script("build_requests.py", "requests", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-header", self.path("copy_header.json"),
                        "--verify", self.path(".ftb/verify.json"), "--out", self.path("batch.json"))
        batch = self.load("batch.json")
        built = apply_batch(copy_pres, batch)
        self.put("built.json", built)
        return batch, built

    def test_build_requests_and_qa(self):
        batch, built = self.build()
        self.assertEqual(batch["writeControl"]["requiredRevisionId"], "rev-copy-1")
        kinds = [next(iter(r)) for r in batch["requests"]]
        self.assertLess(kinds.index("duplicateObject"), kinds.index("deleteObject"))
        self.assertLess(kinds.index("deleteObject"), kinds.index("updateSlidesPosition"))
        order = [s["objectId"] for s in built["slides"]]
        self.assertEqual(order, ["ftb_d1_agenda", "ftb_d1_d1-i01_div", "g_over", "g_client",
                                 "ftb_d1_d1-i02_div", "g_pipe", "g_adv"])
        agenda_text = " ".join(e["shape"]["text"]["textElements"][0]["textRun"]["content"]
                               for e in built["slides"][0]["pageElements"])
        self.assertIn("09:00–09:30  Overview", agenda_text)
        self.assertFalse(built["slides"][0]["slideProperties"]["isSkipped"])
        # the layout footer still names the old client: QA must block (cross-client leak)
        out = self.run_script("qa_scan.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                              "--day", "1", "--deck", self.path("built.json"), "--out", self.path("qa.json"),
                              expect=1)
        self.assertIn("client_term", out)
        self.assertNotIn("leftover_placeholder", out)
        out = self.run_script("manifest.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                              "--qa", self.path("qa.json"), "--by", "Tester", "--out-dir", self.tmp)
        self.assertIn("NOT deliverable", out)
        with open(self.path("2027-02_Acme_beginner_v1_manifest.xlsx"), "rb") as fh:
            tabs = xlsx_io.read_xlsx(fh.read())
        self.assertEqual(len(tabs["Manifest"]), 8)  # header + 7 slides

    def test_guards(self):
        self.build()
        # master ID as copy result
        self.put("bad_copy.json", {"id": MASTER, "mimeType": "application/vnd.google-apps.presentation"})
        self.run_script("build_requests.py", "record-copy", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-result", self.path("bad_copy.json"), expect=3)
        # unrecorded presentation
        self.put("other.json", fake_master("SOMEONE_ELSES", "r"))
        self.run_script("build_requests.py", "requests", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-header", self.path("other.json"),
                        "--verify", self.path(".ftb/verify.json"), "--out", self.path("b2.json"), expect=3)
        self.assertFalse(os.path.exists(self.path("b2.json")))
        # master header passed as the copy
        self.put("master_header.json", fake_master())
        self.run_script("build_requests.py", "requests", "--plan", self.path("plan.json"), "--state",
                        self.path("state.json"), "--day", "1", "--copy-header", self.path("master_header.json"),
                        "--verify", self.path(".ftb/verify.json"), "--out", self.path("b3.json"), expect=3)
        # plan edited after approval
        plan = self.load("plan.json")
        plan["days"][0]["items"][0]["slides"].pop()
        self.put("plan.json", plan)
        self.run_script("build_requests.py", "precheck", "--plan", self.path("plan.json"), "--verify",
                        self.path(".ftb/verify.json"), expect=3)

    def test_drift_guard(self):
        self.build()
        self.verify(modified="2027-01-01T00:00:00Z")
        out = self.run_script("build_requests.py", "precheck", "--plan", self.path("plan.json"), "--verify",
                              self.path(".ftb/verify.json"), expect=3)
        self.assertIn("plan drift", out)

    def test_clean_build_is_deliverable(self):
        self.build(slides_item2=("PIP-002",))
        plan = self.load("plan.json")
        plan_client = plan["days"][0]["items"][0]["slides"]
        self.assertEqual([s["slide_id"] for s in plan_client], ["PIP-001", "ONT-001"])
        built = self.load("built.json")
        for s in built["slides"]:  # sanitise the leak as a maintainer would in the master
            for el in s["pageElements"]:
                for te in (el.get("shape") or {}).get("text", {}).get("textElements", []):
                    te["textRun"]["content"] = te["textRun"]["content"].replace("BSCI", "the")
        built["layouts"] = []  # and the client name in the layout footer
        self.put("built.json", built)
        out = self.run_script("qa_scan.py", "--plan", self.path("plan.json"), "--state", self.path("state.json"),
                              "--day", "1", "--deck", self.path("built.json"), "--out", self.path("qa.json"))
        self.assertIn("0 blocking", out)


class XlsxIO(unittest.TestCase):
    def test_round_trip_types(self):
        data = xlsx_io.write_xlsx([("T", ["a", "b", "c"], [["x & <y>", 3, 1.5], {"a": "only a"}])])
        rows = xlsx_io.read_xlsx(data)["T"]
        self.assertEqual(rows[1], ["x & <y>", 3, 1.5])
        self.assertEqual(xlsx_io.records(rows)[1]["a"], "only a")


if __name__ == "__main__":
    unittest.main()
