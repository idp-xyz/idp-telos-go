# PATH P5 (KB5: the knowledge base as members use it; platform plan knowledge-base-plan.md sections 2.9, 2.11 and 8; idp-cmi ADR-0001 D81 with its supplements, idp-workspace D35 and D36, idp-host 1.14.0), sourced by
# deploy/compose/e2e.sh after PATH P4 (compose only). The steps are in deploy/compose/kb5_check.py (Python, one process: its steps share the documents they make); this script makes what they need and runs it.
# Everything a member does goes through the WORKSPACE's /v1/knowledge/... routes with the member's own token (the Workspace forwards it to the CMI): uploads of a PDF, a Markdown file (awaitsOriginal and its own text, then the
# original), a folder and a zip; the same bytes again (an alias) and in another base (a document); the import's refusals (411, 413, 429 IMPORT_LIMIT); metadata and the owner and reviewOverdue filters; the outline, one place read as
# text, the original's headers; a member of no department gets 404 on a department document; reports; an orphaned alias; a citation's locator opened through the outline; the erasure of the importer and the reporter.
# Members: dave (manager of the department's base and a member of its team), erin (a member of no department), alice (administrator). They are erased at the end, so no later path may use them (the manifest's `erases`).
# What the caller supplies: CMI, WS, HOST, TENANT, `user_token NAME`, `call EXPECTED METHOD URL TOKEN [BODY]`, `field`, ${C[@]}, L, IDP_KB_S3_ACCESS_KEY and IDP_KB_S3_SECRET_KEY. Tokens live ten minutes: the path is meant to take about two.
set -u
R5="$(openssl rand -hex 3)"
p5w() { echo "$1${R5//[0-9]/x}"; }
p5_bad() { echo "FAIL: PATH P5 $*" >&2; exit 1; }
P5_SRC_DOC="p5-docs-$R5"; P5_SRC_USER="p5-notes-$R5"; P5_TEAM="p5-team-$R5"; P5_KB_DEPT="p5-dept-$R5"; P5_KB_ENT="p5-ent-$R5"
ALICE5="$(user_token alice)"; ELI5="$(user_token eli)"; EVA5="$(user_token eva)"; DAVE5="$(user_token dave)"; ERIN5="$(user_token erin)"; HADMIN5="$(user_token hostadmin)"; HAPPROVER5="$(user_token hostapprover)"
p5_sub() { python3 -c "import base64,json,sys; t=sys.argv[1].split('.')[1]; print(json.loads(base64.urlsafe_b64decode(t+'='*(-len(t)%4)))['sub'])" "$1"; }
DAVE5_ID="$(p5_sub "$DAVE5")"; ERIN5_ID="$(p5_sub "$ERIN5")"
# setup (administrator): a document-store source and a user source (a personal base takes the first one of that kind), a team that dave belongs to, a department base he manages and an enterprise base
call 201 POST "$CMI/api/v1/sources" "$ALICE5" '{"name":"'"$P5_SRC_DOC"'","displayName":"P5 documents","kind":"document-store","trust":"authoritative"}' >/dev/null
curl -s --noproxy '*' -o /dev/null -X POST "$CMI/api/v1/sources" -H "Authorization: Bearer $ALICE5" -H 'Content-Type: application/json' --data '{"name":"'"$P5_SRC_USER"'","displayName":"P5 members notes","kind":"user","trust":"informational"}'   # 201, or 409 on a rerun
call 200 PUT "$CMI/api/v1/units" "$ALICE5" '{"kind":"team","id":"'"$P5_TEAM"'","displayName":"P5 team","members":["'"$DAVE5_ID"'"],"roles":[]}' >/dev/null
p5_kb() { call 201 POST "$CMI/api/v1/knowledge/bases" "$ALICE5" '{"name":"'"$1"'","displayName":"'"$1"'","scope":'"$2"',"managers":{"subjects":'"$3"',"roles":[]},"defaultSensitivity":"internal","sensitivityCeiling":"confidential","source":"'"$P5_SRC_DOC"'","quotaDocuments":0,"quotaBytes":0,"ocr":false}' >/dev/null; }
p5_kb "$P5_KB_DEPT" '{"kind":"team","id":"'"$P5_TEAM"'"}' '["'"$DAVE5_ID"'"]'
p5_kb "$P5_KB_ENT" '{"kind":"tenant"}' '[]'
P5_CFG="$L/p5-config.json"
(umask 077; python3 - "$P5_CFG" "${C[@]}" <<PY
import json,sys
json.dump({
  'ws': '$WS', 'cmi': '$CMI', 'host': '$HOST', 'r': '$R5',
  'tokens': {'alice': '$ALICE5', 'eli': '$ELI5', 'eva': '$EVA5', 'dave': '$DAVE5', 'erin': '$ERIN5', 'hostadmin': '$HADMIN5', 'hostapprover': '$HAPPROVER5'},
  'ids': {'dave': '$DAVE5_ID', 'erin': '$ERIN5_ID'},
  'src_doc': '$P5_SRC_DOC', 'kb_dept': '$P5_KB_DEPT', 'kb_ent': '$P5_KB_ENT',
  'w_pdf': ['$(p5w pdfone)', '$(p5w pdftwo)', '$(p5w pdfthree)'], 'w_md': '$(p5w mdnote)', 'w_dir': '$(p5w dirfile)', 'w_zip': '$(p5w zipfile)',
  'psql': sys.argv[2:] + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'idp_cmi', '-Atc'],
  's3_list': 'http://127.0.0.1:19510/knowledge-originals?list-type=2&max-keys=1000', 's3_user': '$IDP_KB_S3_ACCESS_KEY:$IDP_KB_S3_SECRET_KEY',
}, open(sys.argv[1], 'w'))
PY
)
P5_OUT="$(python3 -I deploy/compose/kb5_check.py "$P5_CFG")" || p5_bad "the steps above failed"
declare -A P5R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && P5R[$id]="$what"; done <<< "$P5_OUT"
for id in P5a P5b P5c P5d P5e P5f P5g P5h P5i P5j P5k; do [[ -n "${P5R[$id]:-}" ]] || p5_bad "the steps did not report $id: $P5_OUT"; done
echo "PASS: PATH P5a — ${P5R[P5a]}"
echo "PASS: PATH P5b — ${P5R[P5b]}"
echo "PASS: PATH P5c — ${P5R[P5c]}"
echo "PASS: PATH P5d — ${P5R[P5d]}"
echo "PASS: PATH P5e — ${P5R[P5e]}"
echo "PASS: PATH P5f — ${P5R[P5f]}"
echo "PASS: PATH P5g — ${P5R[P5g]}"
echo "PASS: PATH P5h — ${P5R[P5h]}"
echo "PASS: PATH P5i — ${P5R[P5i]}"
echo "PASS: PATH P5j — ${P5R[P5j]}"
echo "PASS: PATH P5k — ${P5R[P5k]}"
