# PATH W2 (delegation: a token ceiling over a whole tree of runs, and the structured brief; idp-host ADR-0001 D410 to D412 and D420 to D422; docs/adr/host-steering-delegation-design.md sections 2 and 3), sourced by deploy/compose/e2e.sh after PATH W1.
# The steps are in deploy/compose/w2_check.py. The model is the first double (provider `local`), its call: and loop: flows and its request-body log; the tool is the data tool double's fin__shipment_profit_unlisted (read-only, no quota, no sandbox). The
# member is erin. For three runs the tenant's HOST policy has a ceiling (step c): the check reads the policy first and puts it back, also when a step fails or the check is stopped. What the caller supplies: HOST, `user_token`, ${C[@]}, L.
set -u
RW2="$(openssl rand -hex 3)"
w2_bad() { echo "FAIL: PATH W2 $*" >&2; exit 1; }
W2_CFG="$L/w2-config.json"
(umask 077; python3 -I - "$W2_CFG" "${C[@]}" <<PY
import json, sys
C = sys.argv[2:]
json.dump({'r': '$RW2', 'host': '$HOST', 'tool': 'fin__shipment_profit_unlisted',
  'tokens': {'erin': '$(user_token erin)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'logs': C + ['logs', '--no-log-prefix', '--since', '20m', 'fakemodel']}, open(sys.argv[1], 'w'))
PY
) || w2_bad "the configuration of the steps could not be written"
W2_OUT="$(python3 -I deploy/compose/w2_check.py "$W2_CFG")" || w2_bad "the steps above failed"
declare -A W2R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && W2R[$id]="$what"; done <<< "$W2_OUT"
for id in W2a W2b W2c W2d W2e W2f W2g; do [[ -n "${W2R[$id]:-}" ]] || w2_bad "the steps did not report $id: $W2_OUT"; done
echo "PASS: PATH W2a — ${W2R[W2a]}"
echo "PASS: PATH W2b — ${W2R[W2b]}"
echo "PASS: PATH W2c — ${W2R[W2c]}"
echo "PASS: PATH W2d — ${W2R[W2d]}"
echo "PASS: PATH W2e — ${W2R[W2e]}"
echo "PASS: PATH W2f — ${W2R[W2f]}"
echo "PASS: PATH W2g — ${W2R[W2g]}"
