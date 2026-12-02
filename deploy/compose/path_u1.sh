# PATH U1: the first browser path (KB5; idp-workspace D35 and D36). Chromium (playwright-core) signs dave and erin in through Keycloak and uses the knowledge pages of the Workspace shell; the steps are in
# deploy/compose/browser_kb.mjs, this script makes what they need: a team that dave belongs to and a department base he manages (so the shell offers him 知识库管理, and offers erin, a member of no department, nothing),
# an enterprise base with one document that dave owns (a heading, a place, a word), an agent with the HOST's knowledge tools and an app whose action asks it, and one conversation of each member that cites the document
# (the model double's know: flow). Sourced by deploy/compose/e2e.sh after PATH P4 and before PATH P5, which erases dave and erin (the manifest's `erases`).
# It needs node and the playwright-core of idp-workspace (npm ci in idp-workspace; CI installs the Chromium of the pinned playwright-core (cached), locally the headless shell of ~/.cache/ms-playwright is used
# or CHROMIUM names a browser): without them the path is BLOCKED (exit 2), as the other paths that need a tool say so. What the caller supplies: CMI, WS, HOST, `user_token`, `secret_of`, `call`, `field`, L.
set -u
R1="$(openssl rand -hex 3)"
u1w() { echo "$1${R1//[0-9]/x}"; }
u1_bad() { echo "FAIL: PATH U1 $*" >&2; exit 1; }
U1_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$U1_PWC/package.json" ]] || { echo "BLOCKED: PATH U1 needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
U1_WORD="$(u1w pickuprule)"; U1_SRC="u1-docs-$R1"; U1_USRC="u1-notes-$R1"; U1_TEAM="u1-team-$R1"; U1_DEPT="u1-dept-$R1"; U1_ENT="u1-ent-$R1"
ALICE1="$(user_token alice)"; DAVE1="$(user_token dave)"; ERIN1="$(user_token erin)"; HADMIN1="$(user_token hostadmin)"; HAPPROVER1="$(user_token hostapprover)"
u1_sub() { python3 -c "import base64,json,sys; t=sys.argv[1].split('.')[1]; print(json.loads(base64.urlsafe_b64decode(t+'='*(-len(t)%4)))['sub'])" "$1"; }
DAVE1_ID="$(u1_sub "$DAVE1")"
call 201 POST "$CMI/api/v1/sources" "$ALICE1" '{"name":"'"$U1_SRC"'","displayName":"U1 documents","kind":"document-store","trust":"authoritative"}' >/dev/null
curl -s --noproxy '*' -o /dev/null -X POST "$CMI/api/v1/sources" -H "Authorization: Bearer $ALICE1" -H 'Content-Type: application/json' --data '{"name":"'"$U1_USRC"'","displayName":"U1 members notes","kind":"user","trust":"informational"}'   # 201, or 409 on a rerun
call 200 PUT "$CMI/api/v1/units" "$ALICE1" '{"kind":"team","id":"'"$U1_TEAM"'","displayName":"U1 team","members":["'"$DAVE1_ID"'"],"roles":[]}' >/dev/null
u1_kb() { call 201 POST "$CMI/api/v1/knowledge/bases" "$ALICE1" '{"name":"'"$1"'","displayName":"'"$1"'","scope":'"$2"',"managers":{"subjects":'"$3"',"roles":[]},"defaultSensitivity":"internal","sensitivityCeiling":"confidential","source":"'"$U1_SRC"'","quotaDocuments":0,"quotaBytes":0,"ocr":false}' >/dev/null; }
u1_kb "$U1_DEPT" '{"kind":"team","id":"'"$U1_TEAM"'"}' '["'"$DAVE1_ID"'"]'
u1_kb "$U1_ENT" '{"kind":"tenant"}' '[]'
call 201 POST "$CMI/api/v1/knowledge/documents" "$ALICE1" "$(python3 -c "import json,sys; print(json.dumps({'source': sys.argv[1], 'knowledgeBase': sys.argv[2], 'uri': 'kb://'+sys.argv[2]+'/rota.md', 'title': 'Pickup rota', 'owner': sys.argv[4], 'text': '# Pickup rota\n\n## Pickup rule\n\nThe pickup rule ' + sys.argv[3] + ' says the slot is at nine.\n\n## Other\n\nNothing else here.\n'}))" "$U1_SRC" "$U1_ENT" "$U1_WORD" "$DAVE1_ID")" >/dev/null
# the agent (four eyes) with the knowledge tools, an app whose action asks it, both members in us-ops, and a conversation of each that cites the document
A_U1="u1-reader-$R1"
call 201 POST "$HOST/api/v1/agents" "$HADMIN1" '{"name":"'"$A_U1"'","displayName":"'"$A_U1"'","definition":{"instructions":"Answer from the passages and cite them as [n].","model":{"provider":"local","model":"fake-1"},"tools":{},"confirmation":{"default":"auto"},"context":{"cmi":true,"purpose":"assist","maxItems":5,"kinds":["knowledge"],"tools":["knowledge__search","knowledge__read","knowledge__find"]}}}' >/dev/null
REL1="$(call 201 POST "$HOST/api/v1/agents/$A_U1/releases" "$HADMIN1" | field "['releaseId']")"
call 200 POST "$HOST/api/v1/releases/$REL1/approve" "$HAPPROVER1" >/dev/null
call 201 POST "$WS/api/v1/apps" "$ALICE1" '{"schemaVersion":"idp.workspace.app/v1","name":"u1ask","version":"1.0.0","title":"U1 questions","publisher":"IDP","capabilities":[],"actions":[{"name":"ask","title":"Ask with sources","target":{"kind":"host.run","agent":"'"$A_U1"'"},"input":{"type":"object","required":["message"],"properties":{"message":{"type":"string"}},"additionalProperties":false}}]}' >/dev/null
call 201 PUT "$WS/api/v1/workspaces/us-ops/installations/u1ask" "$ALICE1" '{"version":"1.0.0"}' >/dev/null
for m in dave erin; do call 200 PUT "$WS/api/v1/workspaces/us-ops/members/$m" "$ALICE1" '{"roles":[]}' >/dev/null; done
u1_ask() { # u1_ask TOKEN: a conversation with an answer that cites the document; waits for the run
  local run st t0
  run="$(call 201 POST "$WS/v1/workspaces/us-ops/actions/invoke" "$1" '{"app":"u1ask","action":"ask","input":{"message":"know: '"$U1_WORD"'"}}' | field "['result']['id']")"
  t0=$(date +%s)
  while :; do
    st="$(call 200 GET "$WS/v1/workspaces/us-ops/runs/$run" "$1" | field "['status']")"
    [[ "$st" == COMPLETED || "$st" == FAILED || "$st" == CANCELLED ]] && break
    (( $(date +%s) - t0 > 120 )) && u1_bad "the run $run is '$st' after 120 s"; sleep 1
  done
  [[ "$st" == COMPLETED ]] || u1_bad "the run $run ended '$st'"
}
u1_ask "$DAVE1"; u1_ask "$ERIN1"
U1_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-u1-artifacts-$R1}"   # CI sets U1_ARTIFACTS (uploaded on failure); not under .local
U1_OUT="$(WS_URL="$WS" DAVE_USER=dave DAVE_PASSWORD="$(secret_of dave)" ERIN_USER=erin ERIN_PASSWORD="$(secret_of erin)" UPLOAD_NAME="u1-note-$R1.md" \
  UPLOAD_TEXT=$'# U1 note\n\nA line with a literal <i>x</i> and a & b, then a plain sentence.\n' WORD="$U1_WORD" REPORT_TEXT="The pickup slot is wrong, said $R1." U1_ARTIFACTS="$U1_ART" PLAYWRIGHT_CORE="$U1_PWC" \
  node deploy/compose/browser_kb.mjs)" || { echo "$U1_OUT" >&2; u1_bad "the browser steps failed (screenshots and traces of the failing member: $U1_ART)"; }
echo "PASS: PATH U1 — $U1_OUT"
