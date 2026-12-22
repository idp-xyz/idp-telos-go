# PATH X1 (H6: deleting a conversation and erasing a person; docs/adr/h6-erasure-design.md section 9; idp-host D102 to D121, idp-cmi D82, idp-workspace D37, idp-mcp D55), sourced by deploy/compose/e2e.sh after PATH P5 (compose only).
# The steps are in deploy/compose/x1_check.py (one process: its steps share the conversations they make); this script makes what they need: the secret phrases, a Word file that holds one, the tokens of the two erasers (eli
# and eva, and mia, an eraser of another tenant), the token of Keycloak's administrator (the account is deactivated first: step 0 of the RUNBOOK), and the coordinator tools/erase_subject.py, which the check runs.
# Members: frank (the person who is erased), gina (who must be untouched). P0, P2, P3, P5 and U1 erase or use bob, carol, dave and erin, so X1 has members of its own. It needs PATH J0 (the office agent and app it edits a file with);
# frank and gina also hold authorizations at the third party of PATH O through idp-mcp-bridge (deploy/compose/lib_thirdparty.sh; PATH O itself is not needed): X1g and X1h are what becomes of them.
# the web search count (three a day) is zeroed before and after (the path makes three searches). What the caller supplies: CMI, WS, HOST, TENANT, ISSUER, KC, `user_token`, `secret_of`, `token_json`, `call`, `field`, `bridge_sql`, TP, TP_BASE, ${C[@]}, L, KC_BOOTSTRAP_ADMIN_PASSWORD.
set -u
RX="$(openssl rand -hex 3)"
x1w() { echo "$1${RX//[0-9]/x}"; }
x1_bad() { echo "FAIL: PATH X1 $*" >&2; exit 1; }
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
X1_S1="$(x1w secretone)"; X1_S2="$(x1w secrettwo)"; X1_S3="$(x1w secretthree)"; X1_G1="$(x1w ginanote)"
X1_SRC="x1-docs-$RX"; X1_KB="x1-ent-$RX"
ALICE_X="$(user_token alice)"
call 201 POST "$CMI/api/v1/sources" "$ALICE_X" '{"name":"'"$X1_SRC"'","displayName":"X1 documents","kind":"document-store","trust":"authoritative"}' >/dev/null
call 201 POST "$CMI/api/v1/knowledge/bases" "$ALICE_X" '{"name":"'"$X1_KB"'","displayName":"'"$X1_KB"'","scope":{"kind":"tenant"},"managers":{"subjects":[],"roles":[]},"defaultSensitivity":"internal","sensitivityCeiling":"confidential","source":"'"$X1_SRC"'","quotaDocuments":0,"quotaBytes":0,"ocr":false}' >/dev/null
# the file frank uploads: a Word document that holds the second secret (made in the office image, as PATH J does)
docker run --rm --network none --read-only --cap-drop ALL --user 65534:65534 --tmpfs /tmp:rw,noexec,size=16m -e HOME=/tmp idp-sandbox-office:dev sh -c \
  "cd /tmp && officecli create q.docx >/dev/null && officecli add q.docx /body --type paragraph --prop text=$X1_S2 >/dev/null && cat q.docx" > "$L/x1-secret.docx"
[[ -s "$L/x1-secret.docx" ]] || x1_bad "the Word file with the secret could not be made"
x1_mcp() { "${C[@]}" run --rm -T mcp-admin dev-token "${3:-$TENANT}" "$1" "$2" | tail -1; }   # the registry's own (development) administrator tokens: idp-mcp's eraser role is carried by them in this platform
x1_sub() { python3 -c "import base64,json,sys; t=sys.argv[1].split('.')[1]; print(json.loads(base64.urlsafe_b64decode(t+'='*(-len(t)%4)))['sub'])" "$1"; }
FRANK_X="$(user_token frank)"; GINA_X="$(user_token gina)"
KC_ADMIN_X="$("${KC[@]}" "${ISSUER%/realms/idp}/realms/master/protocol/openid-connect/token" -d grant_type=password -d client_id=admin-cli -d username=admin --data-urlencode "password=$KC_BOOTSTRAP_ADMIN_PASSWORD" | token_json)"
# the third-party authorizations (X1g, X1h; idp-mcp-bridge D44): frank connects both OAuth connections and gina one; frank has also started an authorization he does not finish, and has a revocation that was never
# confirmed, of a connection that is gone since (a row written here in SQL: the only two OAuth connections are the two he holds, and connecting again would have cleared it). The third party will refuse to revoke
# what it issued for /pre/mcp (thirdparty-pre). x1_check.py looks at all of it again right before the account is disabled.
TP_PATH=X1
source deploy/compose/lib_thirdparty.sh
tp /_test/config >/dev/null || x1_bad "the third party double does not answer"
connect "$FRANK_X" frank thirdparty >/dev/null
connect "$FRANK_X" frank thirdparty-pre >/dev/null
connect "$GINA_X" gina thirdparty >/dev/null
connect_start "$FRANK_X" thirdparty >/dev/null
bridge_sql "INSERT INTO unconfirmed_revocations (tenant, member, connection, at) VALUES ('$TENANT', '$(x1_sub "$FRANK_X")', 'x1-earlier', now()) ON CONFLICT DO NOTHING" >/dev/null
tp_set '{"revoke_fail":"/pre/mcp"}'
X1_CFG="$L/x1-config.json"
(umask 077; python3 - "$X1_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({
  'r': '$RX', 'ws': '$WS', 'cmi': '$CMI', 'host': '$HOST', 'registry': 'http://127.0.0.1:8250', 'tenant': '$TENANT',
  'tokens': {'alice': '$ALICE_X', 'frank': '$FRANK_X', 'gina': '$GINA_X', 'eli': '$(user_token eli)', 'eva': '$(user_token eva)', 'mia': '$(user_token mia)',
             'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)',
             'mcp_operator': '$(x1_mcp alice operator)', 'mcp_eli': '$(x1_mcp eli mcp-eraser)', 'mcp_eva': '$(x1_mcp eva mcp-eraser)', 'mcp_mia': '$(x1_mcp mia mcp-eraser 00000000-0000-4000-8000-00000000a0a0)'},
  'ids': {'frank': '$(x1_sub "$FRANK_X")', 'gina': '$(x1_sub "$GINA_X")'},
  'phrases': ['$X1_S1', '$X1_S2', '$X1_S3', '$X1_G1'], 'q': 'how many parcels did the harbour depot sort in october', 'tq': 'what does the carrier tariff pdf say about the fuel surcharge for zone 3',
  'src_doc': '$X1_SRC', 'kb_ent': '$X1_KB', 'docx': '$L/x1-secret.docx',
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'], 'dbs': {'host': 'idp_host', 'cmi': 'idp_cmi', 'workspace': 'idp_workspace', 'mcp': 'idp_mcp', 'bridge': 'idp_bridge'},
  'kc': '${ISSUER%/realms/idp}', 'kc_ca': '$L/tls/ca.crt', 'kc_admin': '$KC_ADMIN_X', 'cli_secret': '$(secret_of e2e-cli)', 'frank_password': '$(secret_of frank)',
  'tool': 'tools/erase_subject.py',
  'tp': '$TP', 'tp_base': '$TP_BASE', 'bridge_logs': C + ['logs', '--no-color', '--no-log-prefix', 'bridge'],
  'logs': C + ['logs', '--no-log-prefix', 'host', 'host-worker', 'workspace', 'cmi', 'cmi-worker', 'mcp-gateway', 'mcp-registry'],
}, open(sys.argv[1], 'w'))
PY
)
X1_RC=0
X1_OUT="$(python3 -I deploy/compose/x1_check.py "$X1_CFG")" || X1_RC=$?
tp_set '{"revoke_fail":null}'   # whatever came of it: a stack that is kept after a failure must not refuse revocations
((X1_RC == 0)) || x1_bad "the steps above failed"
declare -A X1R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && X1R[$id]="$what"; done <<< "$X1_OUT"
for id in X1a X1b X1c X1d X1e X1f X1g X1h; do [[ -n "${X1R[$id]:-}" ]] || x1_bad "the steps did not report $id: $X1_OUT"; done
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
echo "PASS: PATH X1a — ${X1R[X1a]}"
echo "PASS: PATH X1b — ${X1R[X1b]}"
echo "PASS: PATH X1c — ${X1R[X1c]}"
echo "PASS: PATH X1d — ${X1R[X1d]}"
echo "PASS: PATH X1e — ${X1R[X1e]}"
echo "PASS: PATH X1f — ${X1R[X1f]}"
echo "PASS: PATH X1g — ${X1R[X1g]}"
echo "PASS: PATH X1h — ${X1R[X1h]}"
