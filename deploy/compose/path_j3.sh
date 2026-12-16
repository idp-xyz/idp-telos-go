# PATH J3 (two-stage delivery of the files given to members; idp-host D268 to D278, idp-sandbox D44 to D50; docs/adr/delivered-files-design-v2.md sections 2 to 8), sourced by deploy/compose/e2e.sh after PATH J2 and before PATH S2 (which, like J2 and
# the V paths, delivers files through the staged path too) and before PATH P5, which erases dave. The steps are in deploy/compose/j3_check.py (one process: its steps share the sandbox workspace they make). The sandbox runs with
# IDP_SANDBOX_STAGED_DELIVERY=1 and the HOST has `gateways[].deliveries` (platform.yaml, e2e.sh); mcp_setup.py granted the commit and discard tools to the HOST's role. What the model double must do: the `call:` and `loop:` flows
# and the request-body log (FAKEMODEL_LOG_BODIES=1 on its compose service), as J2 reads them. The member is dave. What the caller supplies: HOST, WS, `user_token`, `mcp_token`, `mcp_token_system`, ${C[@]} (compose), L, ISSUER,
# AGENT_MODEL, INGEST_DIGEST (the approved catalogue of the ingest sandbox at set-up).
set -u
RJ3="$(openssl rand -hex 3)"
j3_bad() { echo "FAIL: PATH J3 $*" >&2; exit 1; }
J3_CFG="$L/j3-config.json"
(umask 077; python3 - "$J3_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({'r': '$RJ3', 'host': '$HOST', 'ws': '$WS', 'model': '$AGENT_MODEL',
  'tokens': {'alice': '$(user_token alice)', 'dave': '$(user_token dave)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': {'fakemodel': C + ['logs', '--no-log-prefix', 'fakemodel'], 'sandbox': C + ['logs', '--no-log-prefix', 'sandbox']},
  'office': ['docker', 'run', '--rm', '-i', '--network', 'none', '--read-only', '--cap-drop', 'ALL', '--user', '65534:65534', '--tmpfs', '/tmp:rw,noexec,size=16m', '-e', 'HOME=/tmp',
             'idp-sandbox-office:dev', 'sh', '-c', 'cat > /tmp/o.pdf && pdftext /tmp/o.pdf'],
  'registry': 'http://127.0.0.1:8250', 'registry_token': '$(mcp_token bob reviewer)', 'ingest_reviewer_token': '$(mcp_token_system bob reviewer)', 'ingest_digest': '$INGEST_DIGEST',
  'issuer': '$ISSUER', 'ca': '$L/tls/ca.crt', 'clients_file': '$L/clients.json', 'gateway_audience': 'http://mcp-gateway:3320/mcp', 'gateway_url': 'http://127.0.0.1:3320/mcp'}, open(sys.argv[1], 'w'))
PY
)
J3_OUT="$(python3 -I deploy/compose/j3_check.py "$J3_CFG")" || j3_bad "the steps above failed"
declare -A J3R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && J3R[$id]="$what"; done <<< "$J3_OUT"
for id in J3a J3b J3c J3d J3e; do [[ -n "${J3R[$id]:-}" ]] || j3_bad "the steps did not report $id: $J3_OUT"; done
echo "PASS: PATH J3a — ${J3R[J3a]}"
echo "PASS: PATH J3b — ${J3R[J3b]}"
echo "PASS: PATH J3c — ${J3R[J3c]}"
echo "PASS: PATH J3d — ${J3R[J3d]}"
echo "PASS: PATH J3e — ${J3R[J3e]}"
