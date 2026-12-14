"""Shared helpers for the Foundry Training Builder scripts.

Conventions (copied from ku-asset-search):
- Scripts never call Google: connector results arrive as files.
- Exit codes are a contract: see EXIT_* below.
- Nothing is written on failure: every output goes through atomic_write.
- Scripts print counts; they never rank or truncate.

The slide index lives on Google Drive as numbered, never-edited JSON files
(00_Master Templates/Index/index_v003.json). Each version names the frozen copy
of the master it describes (00_Master Templates/Releases/Foundry Master v003);
builds copy that release, never the live master. A version carries everything:
slides, deck order, modules, topics, client registry, thresholds, Drive folder
IDs, and a hash over its own content that load_index checks.
"""

import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile

try:
    import yaml
except ImportError:
    yaml = None

EXIT_OK = 0
EXIT_CHECK_FAILED = 1   # a check fired (blocking flag, invalid index, QA not deliverable)
EXIT_BAD_INPUT = 2      # input file missing, unreadable or malformed
EXIT_GUARD = 3          # a safety guard refused (master ID, unrecorded copy, unapproved plan, changed slides)

INDEX_FORMAT = "ftb-index/1"
INDEX_FILE_RE = re.compile(r"^index_v(\d{3,})\.json$")

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(PLUGIN_ROOT, "config")

LEVELS = ["beginner", "intermediate", "advanced"]
STATUSES = ["draft", "valid", "review due", "outdated", "retired"]
SLIDE_TYPES = ["concept", "how-to", "demo", "exercise intro", "divider", "recap", "agenda", "team", "title"]
BLOCKS = ["theory", "hands-on", "recap", "appendix"]
TEMPLATE_KINDS = ["weekly_agenda", "daily_agenda", "divider", "team", "gap"]

# Field order of a slide entry in the index file. Position comes from the index's "order" list.
SLIDE_FIELDS = [
    "slide_id", "master_object_id", "notes_tag", "content_hash", "title", "summary",
    "slide_type", "level", "depth", "status", "shelf_life", "origin",
    "modules", "topics", "personas", "foundry_features", "prerequisites",
    "domain_specific", "domain", "domain_replace", "client_refs",
    "contains_screenshots", "screenshots_checked", "placeholders",
    "variant_group", "variant", "generated", "template_kind", "hidden",
    "source_deck", "source_page", "est_minutes",
    "last_validated", "validated_by", "indexed_at", "retired_at", "used_in", "notes",
]
LIST_FIELDS = {"modules", "topics", "personas", "foundry_features", "prerequisites", "client_refs",
               "placeholders", "used_in"}
BOOL_FIELDS = {"domain_specific", "contains_screenshots", "generated", "hidden"}
ENUMS = {
    "level": LEVELS,
    "slide_type": SLIDE_TYPES,
    "status": STATUSES,
    "depth": ["core", "bonus", "backup"],
    "variant": ["presenter", "reference"],
    "shelf_life": ["stable", "volatile"],
    "origin": ["Unit8", "Cre-derived", "Palantir docs"],
    "template_kind": TEMPLATE_KINDS,
}

DEFAULT_THRESHOLDS = {
    "level_above_max_pct": 15,
    "review_months_volatile": 3,
    "review_months_stable": 8,
    "time_overrun_tolerance_pct": 10,
    "persona_mismatch_pct": 50,
    "day_start": "09:00",
    "day_end": "17:00",
    "lunch_start": "12:30",
    "lunch_minutes": 60,
    "break_minutes": 15,
    "minutes_concept": 3,
    "minutes_how-to": 4,
    "minutes_demo": 5,
    "minutes_exercise intro": 3,
    "minutes_recap": 2,
    "minutes_divider": 0.5,
}

# Seed for the client registry; every term ever seen in a client deck belongs here.
SEED_REGISTRY = [
    ("BSCI", "client", "BSCI"),
    ("Boston Scientific", "client", "BSCI"),
    ("BSci", "client", "BSCI"),
    ("Stargate", "platform", "CRe"),
    ("ContactOne", "system", "CRe"),
    ("ServiceNow", "system", "CRe"),
]

DEFAULT_MODULES = [
    ("M1", "Foundry basics and data pipelines"),
    ("M2", "Ontology and Workshop apps"),
    ("M3", "AIP and Automate"),
    ("M4", "Governance and security"),
    ("M5", "Data connections and streaming"),
    ("M6", "Quiver and time series"),
    ("M7", "Pro-code"),
]

PLACEHOLDER_RE = re.compile(r"\[(?:Client|Project)[^\]]*\]|<client[^>]*>|\{\{[^}]*\}\}", re.IGNORECASE)
LEFTOVER_RE = re.compile(r"\[Client|\[Project|<client|\{\{", re.IGNORECASE)
NOTES_TAG_RE = re.compile(r"\[\[([A-Z]{2,5}-\d{2,4})\]\]")
SLIDE_ID_RE = re.compile(r"^[A-Z]{2,5}-\d{3,4}$|^TMP-\d{3,4}$")


def fail(code, message):
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(code)


def work_dir(sub=None):
    """Working folder in the current directory; the plugin cache is read-only."""
    base = os.environ.get("FTB_WORK") or os.path.join(os.getcwd(), ".ftb")
    path = os.path.join(base, sub) if sub else base
    os.makedirs(path, exist_ok=True)
    return path


def drive_config():
    """The one Drive setting the plugin ships with: where the index versions live."""
    with open(os.path.join(CONFIG_DIR, "drive.json"), encoding="utf-8") as fh:
        return json.load(fh)


def index_file(version):
    return f"index_v{int(version):03d}.json"


def current_index_path():
    """The index version /verify loaded last; scripts use it unless --index names another."""
    return os.path.join(work_dir("index"), "current.json")


def atomic_write(path, data):
    """Write text or bytes to path via a temp file + rename, so a failure leaves nothing half-written."""
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp_")
    try:
        with os.fdopen(fd, mode, **({} if mode == "wb" else {"encoding": "utf-8"})) as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_json(path, obj):
    atomic_write(path, json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=False) + "\n")


def load_json_loose(path):
    """Load a connector result saved to disk.

    Accepts plain JSON, an MCP content-block list ([{"type": "text", "text": "{...}"}]),
    or a {"result": ...} wrapper. Exits with EXIT_BAD_INPUT if nothing parses.
    """
    if not os.path.exists(path):
        fail(EXIT_BAD_INPUT, f"file not found: {path}")
    with open(path, encoding="utf-8") as fh:
        raw = fh.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        if start < 0:
            fail(EXIT_BAD_INPUT, f"no JSON in {path}")
        try:
            data = json.loads(raw[start:raw.rfind("}") + 1])
        except json.JSONDecodeError as exc:
            fail(EXIT_BAD_INPUT, f"cannot parse JSON in {path}: {exc}")
    return unwrap(data)


def unwrap(data):
    if isinstance(data, list) and data and all(isinstance(b, dict) and "text" in b for b in data):
        texts = [b["text"] for b in data if b.get("type", "text") == "text"]
        for text in texts:
            try:
                return unwrap(json.loads(text))
            except (json.JSONDecodeError, TypeError):
                continue
    if isinstance(data, dict) and len(data) == 1 and next(iter(data)) in ("result", "presentation", "file"):
        return unwrap(next(iter(data.values())))
    return data


def find_b64(obj, depth=0):
    """Pull a base64 payload out of whatever shape a connector result arrived in (from ku-asset-search sync.py)."""
    if depth > 6:
        return None
    if isinstance(obj, str):
        text = obj.strip()
        if text.startswith(("{", "[")):
            try:
                return find_b64(json.loads(text), depth + 1)
            except json.JSONDecodeError:
                return None
        return text if len(text) > 512 else None
    if isinstance(obj, list):
        for item in obj:
            got = find_b64(item, depth + 1)
            if got:
                return got
        return None
    if isinstance(obj, dict):
        for key in ("content", "base64Content", "data", "text", "fileContent"):
            if key in obj:
                got = find_b64(obj[key], depth + 1)
                if got:
                    return got
        for value in obj.values():
            got = find_b64(value, depth + 1)
            if got:
                return got
    return None


def read_index_document(path):
    """The index document in a file: the JSON itself, or a download_file_content result carrying it as base64."""
    if not os.path.exists(path):
        fail(EXIT_BAD_INPUT, f"file not found: {path}")
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict) and data.get("format") == INDEX_FORMAT:
        return data
    payload = find_b64(data) if data is not None else text.strip()
    try:
        doc = json.loads(base64.b64decode(payload or "", validate=False).decode("utf-8"))
    except (ValueError, TypeError, UnicodeDecodeError):
        doc = None
    if not isinstance(doc, dict) or doc.get("format") != INDEX_FORMAT:
        fail(EXIT_BAD_INPUT, f"no slide index in {path}. Fetch it with download_file_content (never "
                             "read_file_content, which truncates) and save the result as returned")
    return doc


def normalise_row(row):
    out = {}
    for field in SLIDE_FIELDS:
        value = row.get(field)
        if field in LIST_FIELDS:
            value = [str(v) for v in (value if isinstance(value, list) else ([value] if value else []))]
        elif field in BOOL_FIELDS:
            value = is_yes(value) if value not in (None, "") else False
        elif isinstance(value, (dt.date, dt.datetime)):
            value = value.isoformat()
        elif value is None:
            value = ""
        out[field] = value
    return out


def index_hash(doc):
    return canonical_hash({k: v for k, v in doc.items() if k != "hash"})


def load_index(path=None):
    """Load one index version into the in-memory index the scripts work on.

    The document's own hash must match: a truncated download or a hand edit fails here."""
    path = path or current_index_path()
    doc = read_index_document(path)
    if doc.get("hash") != index_hash(doc):
        fail(EXIT_BAD_INPUT, f"{path}: content hash mismatch: the file is truncated or was edited by hand. "
                             "Re-download it; published versions are never edited")
    slides = [normalise_row(row) for row in doc.get("slides", [])]
    position = {sid: i for i, sid in enumerate(doc.get("order", []), 1)}
    for row in slides:
        row["position"] = position.get(row["slide_id"], "")
    slides.sort(key=lambda r: (r["position"] == "", r["position"] or 0, r["slide_id"]))
    for topic in doc.get("topics", []):
        topic.setdefault("synonyms", [])
    return dict(doc, path=path, slides=slides)


def index_document(snap):
    """The JSON document for an in-memory index, with its hash; the inverse of load_index."""
    doc = {k: v for k, v in snap.items() if k not in ("path", "hash")}
    doc["format"] = INDEX_FORMAT
    doc["slides"] = [{k: row[k] for k in SLIDE_FIELDS if not is_blank(row[k])} for row in snap["slides"]]
    doc["hash"] = index_hash(doc)
    return doc


def is_blank(value):
    """Left out of the index file; normalise_row restores it on load."""
    return value is None or value is False or value == "" or value == []


def write_index(path, doc):
    """Index files are compact: they travel through a tool call when published."""
    atomic_write(path, json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")


def validate_index(snap):
    """Schema and consistency problems in the index; an empty list means valid."""
    problems = []
    if not str(snap.get("master_deck_id") or "").strip():
        problems.append("master_deck_id is empty")
    if snap["slides"] and not (snap.get("release") or {}).get("deck_id"):
        problems.append("no release deck: an index with slides must name the frozen copy it describes")
    seen_ids, seen_objects = set(), {}
    all_ids = {r["slide_id"] for r in snap["slides"]}
    for row in snap["slides"]:
        sid = row["slide_id"]
        if not sid:
            problems.append(f"slide at position {row.get('position')}: slide_id missing")
            continue
        if not SLIDE_ID_RE.match(sid):
            problems.append(f"{sid}: slide_id must look like PIP-014")
        if sid in seen_ids:
            problems.append(f"{sid}: duplicate slide_id")
        seen_ids.add(sid)
        oid = row["master_object_id"]
        if not oid:
            problems.append(f"{sid}: master_object_id missing")
        elif oid in seen_objects and row["status"] != "retired":
            problems.append(f"{sid}: master_object_id {oid} also on {seen_objects[oid]}")
        if row["status"] != "retired":
            seen_objects[oid] = sid
        for field, allowed in ENUMS.items():
            if row[field] not in ("", None) and row[field] not in allowed:
                problems.append(f"{sid}: {field}={row[field]!r} not in {allowed}")
        if row["status"] != "retired" and not row["generated"]:
            for field in ("title", "level", "slide_type"):
                if not row[field]:
                    problems.append(f"{sid}: {field} is required")
            if not row["topics"]:
                problems.append(f"{sid}: topics is required")
        for prereq in row["prerequisites"]:
            if prereq not in all_ids:
                problems.append(f"{sid}: prerequisite {prereq} is not in the index")
    live = {r["slide_id"] for r in snap["slides"] if r["status"] != "retired"}
    ordered = set(snap.get("order", []))
    for sid in sorted(live - ordered):
        problems.append(f"order: {sid} is missing")
    for sid in sorted(ordered - live):
        problems.append(f"order: {sid} is not a live slide")
    topic_ids = {t.get("topic_id") for t in snap.get("topics", [])}
    for row in snap["slides"]:
        for topic in row["topics"]:
            if topic not in topic_ids:
                problems.append(f"{row['slide_id']}: topic {topic!r} not in the index's topic list")
    return problems


def load_valid_index(path=None):
    """The index for planning and building; exits when it is invalid."""
    snap = load_index(path)
    problems = validate_index(snap)
    if problems:
        for problem in problems[:50]:
            print(f"INVALID: {problem}", file=sys.stderr)
        fail(EXIT_CHECK_FAILED, f"{len(problems)} index problems in {snap['path']}")
    return snap


def protected_decks(snap):
    """Presentation IDs no batch may touch: the live master and every release deck the index history names."""
    ids = {str(snap.get("master_deck_id") or "").strip(), str((snap.get("release") or {}).get("deck_id") or "")}
    ids |= {str(r.get("deck_id") or "") for r in snap.get("releases", [])}
    return {i for i in ids if i}


def assert_not_master(presentation_id, snap):
    """Rule D-1: no Slides batch may target the master deck or a frozen release of it."""
    if presentation_id.strip() in protected_decks(snap):
        fail(EXIT_GUARD, f"refusing to write to {presentation_id}: it is the master deck or a release deck (rule D-1)")


def thresholds(snap):
    values = dict(DEFAULT_THRESHOLDS)
    values.update((snap or {}).get("thresholds", {}) or {})
    return values


def registry_clients(snap):
    """term (lowercase) -> client it belongs to, from the seed and the index's client registry."""
    clients = {t.lower(): c for t, _, c in SEED_REGISTRY}
    clients.update({str(r["term"]).lower(): str(r.get("client", "")) for r in (snap or {}).get("client_registry", [])})
    return clients


def foreign_terms(row, client, clients):
    """Client references on an index row that belong to a client other than this training's."""
    own = client.strip().lower()
    return [t for t in row.get("client_refs", [])
            if clients.get(t.lower(), "").strip().lower() != own and t.strip().lower() != own]


def domain_match(row, domain):
    """neutral (not domain-bound), yes (same domain as the client) or no."""
    if not is_yes(row.get("domain_specific")):
        return "neutral"
    return "yes" if str(row.get("domain") or "").strip().lower() == (domain or "").strip().lower() else "no"


def slides_by_id(snap):
    return {row["slide_id"]: row for row in snap.get("slides", [])}


def canonical_hash(obj):
    payload = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def now_iso():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def today():
    return dt.date.today()


def parse_date(value):
    if not value:
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def is_yes(value):
    return str(value).strip().lower() in ("yes", "y", "true", "1", "x")


def level_rank(level):
    level = str(level or "").strip().lower()
    return LEVELS.index(level) if level in LEVELS else None


def add_months(day, months):
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    last = [31, 29 if year % 4 == 0 and (year % 100 or year % 400 == 0) else 28,
            31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
    return dt.date(year, month, min(day.day, last))


def effective_status(row, limits, on=None):
    """Status after rule F-1: past the review date, a valid slide counts as 'review due'."""
    status = str(row.get("status") or "draft").strip().lower()
    if status != "valid":
        return status
    validated = parse_date(row.get("last_validated"))
    if not validated:
        return "review due"
    shelf = str(row.get("shelf_life") or "volatile").strip().lower()
    months = limits["review_months_stable"] if shelf == "stable" else limits["review_months_volatile"]
    return "review due" if add_months(validated, int(months)) < (on or today()) else "valid"
