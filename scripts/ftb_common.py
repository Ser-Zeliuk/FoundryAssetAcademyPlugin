"""Shared helpers for the Foundry Training Builder scripts.

Conventions (copied from ku-asset-search):
- Scripts never touch the network. Connector results arrive as files.
- Exit codes are a contract: see EXIT_* below.
- Nothing is written on failure: every output goes through atomic_write.
- Scripts print counts; they never rank or truncate.
"""

import base64
import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile

EXIT_OK = 0
EXIT_CHECK_FAILED = 1   # a check fired (blocking flag, stale snapshot, missing canary)
EXIT_BAD_INPUT = 2      # input file missing, unreadable or malformed
EXIT_GUARD = 3          # a safety guard refused (master ID, unrecorded copy, unapproved plan, drift)

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(PLUGIN_ROOT, "config")
BUNDLED_SNAPSHOT = os.path.join(PLUGIN_ROOT, "data", "index_snapshot.json")

CANARY_ID = "__CANARY__"

LEVELS = ["beginner", "intermediate", "advanced"]
STATUSES = ["draft", "valid", "review due", "outdated", "retired"]
SLIDE_TYPES = ["concept", "how-to", "demo", "exercise intro", "divider", "recap", "agenda", "team", "title"]
BLOCKS = ["theory", "hands-on", "recap", "appendix"]
TEMPLATE_KINDS = ["weekly_agenda", "daily_agenda", "divider", "team", "gap"]

# Scalar columns of the Slides tab, in order. List fields live in the "Slide lists" tab.
SLIDE_COLUMNS = [
    "slide_id", "master_object_id", "notes_tag", "position", "title", "summary",
    "slide_type", "level", "depth", "status", "shelf_life", "origin",
    "source_deck", "source_page", "domain_specific", "domain", "domain_replace",
    "client_refs",
    "variant_group", "variant", "generated", "template_kind", "hidden",
    "contains_screenshots", "screenshots_checked",
    "client_refs_checked", "client_refs_reviewer",
    "last_validated", "validated_by", "est_minutes", "notes",
]
SLIDE_LIST_FIELDS = [
    "topics", "modules", "personas", "foundry_features", "prerequisites",
    "placeholders", "used_in", "client_terms",
]

TAB_COLUMNS = {
    "Slides": SLIDE_COLUMNS,
    "Slide lists": ["slide_id", "field", "value"],
    "Sources": ["source_id", "title", "drive_file_id", "kind", "origin", "ingested", "note"],
    "Modules": ["module_id", "name", "status", "description"],
    "Topics": ["topic_id", "module_id", "label"],
    "Topic synonyms": ["topic_id", "synonym"],
    "Client registry": ["term", "kind", "client", "added", "note"],
    "Thresholds": ["key", "value", "note"],
    "Build log": ["build_id", "training_id", "built_at", "built_by", "plan_hash", "decks", "status"],
}

DEFAULT_THRESHOLDS = [
    ("level_above_max_pct", 15, "Warn when more than this % of a day's content slides sit above the level (D-2)"),
    ("review_months_volatile", 3, "F-1 review interval for volatile slides"),
    ("review_months_stable", 8, "F-1 review interval for stable slides"),
    ("snapshot_max_age_days", 7, "/verify fails when the index snapshot is older"),
    ("time_overrun_tolerance_pct", 10, "D-4 tolerance before warning on minutes"),
    ("persona_mismatch_pct", 50, "Info when more than this % of an item's slides miss the audience personas"),
    ("day_start", "09:00", "A-4 default day frame"),
    ("day_end", "17:00", "A-4 default day frame"),
    ("lunch_start", "12:30", "A-4 default lunch"),
    ("lunch_minutes", 60, "A-4 default lunch"),
    ("break_minutes", 15, "A-4 default short break (two per day)"),
    ("minutes_concept", 3, "Default est_minutes by slide_type until reviewed"),
    ("minutes_how-to", 4, ""),
    ("minutes_demo", 5, ""),
    ("minutes_exercise intro", 3, ""),
    ("minutes_recap", 2, ""),
    ("minutes_divider", 0.5, ""),
]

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


def fail(code, message):
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(code)


def work_dir(sub=None):
    """Working folder in the trainer's current directory; the plugin cache is read-only."""
    base = os.environ.get("FTB_WORK") or os.path.join(os.getcwd(), ".ftb")
    path = os.path.join(base, sub) if sub else base
    os.makedirs(path, exist_ok=True)
    return path


def read_config(name):
    path = os.path.join(CONFIG_DIR, name)
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read().strip()


def master_id():
    value = read_config("master_deck_id.txt")
    if not value:
        fail(EXIT_BAD_INPUT, "config/master_deck_id.txt is empty")
    return value


def drive_folders():
    raw = read_config("drive_folders.json")
    return json.loads(raw) if raw else {}


def assert_not_master(presentation_id):
    """Rule D-1: no Slides batch may target the master deck."""
    if presentation_id.strip() == master_id():
        fail(EXIT_GUARD, f"refusing to write to the master deck {presentation_id} (rule D-1)")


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


SPILL_DIRS = [p for p in (os.environ.get("FTB_SPILL"), "/mnt/user-data/tool_results") if p]


def newest_spill(pattern):
    """Newest connector result spilled to disk whose name contains pattern (claude.ai spills large results)."""
    hits = []
    for directory in SPILL_DIRS:
        if os.path.isdir(directory):
            hits += [os.path.join(directory, n) for n in os.listdir(directory) if pattern in n]
    return max(hits, key=os.path.getmtime) if hits else None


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


def decode_download(path):
    """Return the bytes of a downloaded xlsx: a raw zip on disk, or base64 inside a connector result."""
    if not os.path.exists(path):
        fail(EXIT_BAD_INPUT, f"file not found: {path}")
    with open(path, "rb") as fh:
        head = fh.read()
    if head[:2] == b"PK":
        return head
    text = head.decode("utf-8", errors="replace")
    try:
        payload = find_b64(json.loads(text))
    except json.JSONDecodeError:
        payload = text.strip()
    blob = b""
    if payload:
        try:
            blob = base64.b64decode(payload, validate=False)
        except (ValueError, TypeError):
            blob = b""
    if blob[:2] != b"PK":
        fail(EXIT_BAD_INPUT, f"no xlsx in {path}. If it came from read_file_content it is truncated text, "
                             "not a workbook: re-fetch with download_file_content and the xlsx exportMimeType")
    return blob


def snapshot_path():
    local = os.path.join(work_dir(), "index_snapshot.json")
    return local if os.path.exists(local) else BUNDLED_SNAPSHOT


def load_snapshot(path=None):
    path = path or snapshot_path()
    if not os.path.exists(path):
        fail(EXIT_BAD_INPUT, f"no index snapshot at {path}; run /verify (index sync) or /extract first")
    with open(path, encoding="utf-8") as fh:
        snap = json.load(fh)
    if not snap.get("canary_ok"):
        fail(EXIT_CHECK_FAILED, f"snapshot {path} has no canary row: re-sync the index")
    return snap


def snapshot_hash(snap):
    """Content identity of a snapshot (sync time excluded), recorded in plans for drift detection."""
    return canonical_hash({k: snap.get(k) for k in ("slides", "topics", "client_registry", "thresholds", "modules")})


def thresholds(snap):
    values = {key: value for key, value, _ in DEFAULT_THRESHOLDS}
    values.update((snap or {}).get("thresholds", {}))
    return values


def registry_clients(snap):
    """term (lowercase) -> client it belongs to, from the seed and the Client registry tab."""
    clients = {t.lower(): c for t, _, c in SEED_REGISTRY}
    clients.update({str(r["term"]).lower(): str(r.get("client", "")) for r in (snap or {}).get("client_registry", [])})
    return clients


def foreign_terms(row, client, clients):
    """Client terms on an index row that belong to a client other than this training's."""
    own = client.strip().lower()
    return [t for t in row.get("client_terms", [])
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
