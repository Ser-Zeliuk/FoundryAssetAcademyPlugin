#!/usr/bin/env bash
# End-to-end test of the index flow on a sample presentation:
# master v1 -> extract -> index -> commit -> master v2 (edit, add, remove, reorder) -> re-index.
# Run from anywhere: bash tests/test_e2e.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
S="$ROOT/plugins/training-builder/scripts"
FX="$ROOT/tests/fixtures"
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT

mkdir -p "$W/library"
cp -r "$ROOT/library/config" "$W/library/"
cd "$W"
git init -q && git config user.email t@t && git config user.name test

fail() { echo "FAIL: $*"; exit 1; }
count() { python3 -c "import json,sys; r=json.loads(sys.stdin.read().split('\n',1)[1]); print(r['counts']['$1'])"; }

echo "== 1. extract v1 and index"
python3 "$S/extract.py" --presentation "$FX/master_v1.json" --library library/
R="$(python3 "$S/reindex.py" --library library/)"
[ "$(echo "$R" | count new)" = 3 ] || fail "expected 3 new"
echo "$R" | grep -q '"gC"' || fail "client term hit on gC expected"
grep -q "status: draft" library/slides/gA.md || fail "gA should be draft"
grep -q "| Combine datasets" library/slides/gB.md || fail "table text missing"
grep -q "Start with the big picture." library/slides/gA.md || fail "speaker notes missing"
grep -q "group gC_grp" library/slides/gC.md || fail "group signature missing"
grep -q "hidden: false" library/slides/gA.md || fail "gA should record hidden: false"

echo "== 2. simulate drafting + review, then commit"
python3 - "$S" <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1]); import slidefile
ids = {"gA": "PIP-001", "gB": "PIP-002", "gC": "PIP-003"}
for oid, sid in ids.items():
    p = Path("library/slides") / f"{oid}.md"
    h, b = slidefile.read(p)
    h.update(slide_id=sid, title="t", summary="s", topics=["x"], modules=["M1"], slide_type="concept",
             level="beginner", density="moderate", personas=["data-engineer"], foundry_features=["Pipeline Builder"],
             domain_specific="no", shelf_life="stable", origin="unit8", est_minutes=3,
             status="valid", validated_by="Test", last_validated="2026-12-14")
    slidefile.write(p, h, b)
EOF
C="$(python3 "$S/reindex.py" --library library/ --check || true)"
echo "$C" | grep -q "gC: client terms" || fail "--check should report the client term on gC"
git add -A && git commit -qm "baseline index"

echo "== 3. master edited: gB changed, gD added, gC removed, order changed, image URL rotated, gA hidden"
python3 "$S/extract.py" --presentation "$FX/master_v2.json" --library library/
R="$(python3 "$S/reindex.py" --library library/)"
echo "$R" | head -1
[ "$(echo "$R" | count new)" = 1 ] || fail "expected 1 new (gD)"
[ "$(echo "$R" | count changed)" = 1 ] || fail "expected 1 changed (gB)"
[ "$(echo "$R" | count unchanged)" = 1 ] || fail "expected 1 unchanged (gA)"
[ "$(echo "$R" | count retired)" = 1 ] || fail "expected 1 retired (gC)"
grep -q "status: changed" library/slides/gB.md || fail "gB should be changed"
grep -q "slide_id: PIP-002" library/slides/gB.md || fail "gB must keep its human fields"
grep -q "status: retired" library/slides/gC.md || fail "gC should be retired"
grep -q "hidden: true" library/slides/gA.md || fail "gA should record hidden: true"
grep -q "status: valid" library/slides/gA.md || fail "hiding gA must not change its status"
echo "$R" | python3 -c "import json,sys; r=json.loads(sys.stdin.read().split('\\n',1)[1]); assert r['hidden_changed']==['gA'], r['hidden_changed']" \
  || fail "hidden_changed should be [gA]"
git diff --stat -- library/slides/ | tail -1

echo "== 4. re-running without master changes is a no-op"
git add -A && git commit -qm "reindex"
R="$(python3 "$S/reindex.py" --library library/)"
[ "$(echo "$R" | count new)" = 0 ] && [ "$(echo "$R" | count changed)" = 0 ] || fail "second run should find nothing"
echo "$R" | grep -q '"pending_review": \[' || fail "pending_review missing"

echo "ALL PASSED"
