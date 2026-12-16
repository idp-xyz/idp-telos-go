# PATH J2 (delegated delivery and export; idp-host D148 to D155, idp-sandbox D26 to D30, idp-workspace D39; docs/adr/delegated-delivery-and-export-design.md section 6), sourced by deploy/compose/e2e.sh after PATH J0 (it needs the
# sandbox with IDP_SANDBOX_DOCUMENT_EXPORT=1, which the compose file sets, and the grants mcp_setup.py makes) and before PATH P5, which erases dave. The steps are in deploy/compose/j2_check.py (one process: its steps share the
# conversations they make). What the model double must do besides its other flows: the `loop:` flow of step (d) and the request-body log (FAKEMODEL_LOG_BODIES=1 on its compose service, as S1 reads it).
# The member is dave. The web search count (three a day) is zeroed before and after: the path makes one search. What the caller supplies: HOST, WS, `user_token`, ${C[@]} (compose), L, AGENT_MODEL.
set -u
RJ="$(openssl rand -hex 3)"
j2_bad() { echo "FAIL: PATH J2 $*" >&2; exit 1; }
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
J2_CFG="$L/j2-config.json"
(umask 077; python3 - "$J2_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({'r': '$RJ', 'host': '$HOST', 'ws': '$WS', 'model': '$AGENT_MODEL',
  'tokens': {'alice': '$(user_token alice)', 'dave': '$(user_token dave)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': {'fakemodel': C + ['logs', '--no-log-prefix', 'fakemodel'], 'sandbox': C + ['logs', '--no-log-prefix', 'sandbox']},
  'office': ['docker', 'run', '--rm', '-i', '--network', 'none', '--read-only', '--cap-drop', 'ALL', '--user', '65534:65534', '--tmpfs', '/tmp:rw,noexec,size=16m', '-e', 'HOME=/tmp',
             'idp-sandbox-office:dev', 'sh', '-c', 'cat > /tmp/o.pdf && pdftext /tmp/o.pdf']}, open(sys.argv[1], 'w'))
PY
)
J2_OUT="$(python3 -I deploy/compose/j2_check.py "$J2_CFG")" || j2_bad "the steps above failed"
declare -A J2R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && J2R[$id]="$what"; done <<< "$J2_OUT"
for id in J2a J2b J2c J2d J2e J2f J2g J2h J2i; do [[ -n "${J2R[$id]:-}" ]] || j2_bad "the steps did not report $id: $J2_OUT"; done
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
echo "PASS: PATH J2a — ${J2R[J2a]}"
echo "PASS: PATH J2b — ${J2R[J2b]}"
echo "PASS: PATH J2c — ${J2R[J2c]}"
echo "PASS: PATH J2d — ${J2R[J2d]}"
echo "PASS: PATH J2e — ${J2R[J2e]}"
echo "PASS: PATH J2f — ${J2R[J2f]}"
echo "PASS: PATH J2g — ${J2R[J2g]}"
echo "PASS: PATH J2h — ${J2R[J2h]}"
echo "PASS: PATH J2i — ${J2R[J2i]}"
