# PATH S2 (DeepSeek's reasoning_content given back; idp-host ADR-0001 D174 to D189; docs/adr/deepseek-adapter-design.md section 7), sourced by deploy/compose/e2e.sh after PATH J2 and before PATH U1 (dave is erased later, by P5). The steps are in
# deploy/compose/s2_check.py (one process: its steps share the conversations they make). The provider `deepseek` is the second model double (the service fakemodel-deepseek, FAKEMODEL_DEEPSEEK=1: strict like DeepSeek's API; FAKEMODEL_LOG_BODIES=1: its log
# holds each request body, which the checker reads and the leak scan never does), configured in the generated host.yaml by e2e.sh. Needs IDP_HOST_CREDENTIAL_KEY (set for every run) or the HOST keeps no reasoning.
# The member is dave. The web search count (three a day) is zeroed before and after: the path makes one search. What the caller supplies: HOST, WS, TENANT, `user_token`, ${C[@]} (compose), L, AGENT_MODEL.
set -u
RS2="$(openssl rand -hex 3)"
s2_bad() { echo "FAIL: PATH S2 $*" >&2; exit 1; }
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
S2_CFG="$L/s2-config.json"
(umask 077; python3 - "$S2_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({'r': '$RS2', 'host': '$HOST', 'ws': '$WS', 'model': '$AGENT_MODEL',
  'tokens': {'alice': '$(user_token alice)', 'dave': '$(user_token dave)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': {'deepseek': C + ['logs', '--no-log-prefix', 'fakemodel-deepseek'], 'local': C + ['logs', '--no-log-prefix', 'fakemodel'],
           'hostws': C + ['logs', '--no-log-prefix', 'host', 'host-worker', 'workspace']}}, open(sys.argv[1], 'w'))
PY
)
S2_OUT="$(python3 -I deploy/compose/s2_check.py "$S2_CFG")" || s2_bad "the steps above failed"
declare -A S2R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && S2R[$id]="$what"; done <<< "$S2_OUT"
for id in S2a S2b S2c S2d S2e S2f; do [[ -n "${S2R[$id]:-}" ]] || s2_bad "the steps did not report $id: $S2_OUT"; done
"${C[@]}" exec -T postgres psql -U postgres -d idp_web -Atc "DELETE FROM daily_usage WHERE tenant = '$TENANT'" >/dev/null
echo "PASS: PATH S2a — ${S2R[S2a]}"
echo "PASS: PATH S2b — ${S2R[S2b]}"
echo "PASS: PATH S2c — ${S2R[S2c]}"
echo "PASS: PATH S2d — ${S2R[S2d]}"
echo "PASS: PATH S2e — ${S2R[S2e]}"
echo "PASS: PATH S2f — ${S2R[S2f]}"
