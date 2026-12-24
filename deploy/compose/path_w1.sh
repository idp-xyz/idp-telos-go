# PATH W1 (a member's message to a run in progress: "interjecting"; idp-host ADR-0001 D400 to D406, idp-workspace D120 to D122; docs/adr/host-steering-delegation-design.md section 1), sourced by deploy/compose/e2e.sh after PATH S3 and before PATH V1.
# The steps a to f and h are in deploy/compose/w1_check.py, the page (g) is deploy/compose/browser_steering.mjs (Chromium; playwright-core of idp-workspace, as PATH U1 and S1: without it BLOCKED, exit 2). The model is the first double (provider
# `local`; `local-so` for the run with a structured answer), its call: and loop: flows and its request-body log; the tool that wants a confirmation is the data tool double's fin__shipment_profit_unlisted (read-only, no quota, no sandbox).
# The member is erin (dave is the other member; P5 erases both later). The path makes an app of its own in us-ops and takes it out again, and deletes every conversation it made. What the caller supplies: HOST, WS, `user_token`, `secret_of`,
# `call`, ${C[@]} (docker compose), L.
set -u
RW1="$(openssl rand -hex 3)"
w1_bad() { echo "FAIL: PATH W1 $*" >&2; exit 1; }
W1_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$W1_PWC/package.json" ]] || { echo "BLOCKED: PATH W1 (g) needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
W1_CFG="$L/w1-config.json" W1_SPEC="$L/w1-page.json" W1_APP="w1ask-$RW1" W1_TOOL=fin__shipment_profit_unlisted
(umask 077; python3 -I - "$W1_CFG" "$W1_SPEC" "${C[@]}" <<PY
import json, sys
C, r, tool = sys.argv[3:], '$RW1', '$W1_TOOL'
# the logs of the last twenty minutes: the path takes two, and a line is looked for in them that must not be there
logs = lambda *service: C + ['logs', '--no-log-prefix', '--since', '20m', *service]
json.dump({'r': r, 'host': '$HOST', 'ws': '$WS', 'datatool': 'http://127.0.0.1:8591', 'tool': tool, 'agent': 'w1-ask-' + r, 'app': '$W1_APP', 'appTitle': 'W1 questions', 'actionTitle': 'W1 ' + r,
  'tokens': {'erin': '$(user_token erin)', 'dave': '$(user_token dave)', 'alice': '$(user_token alice)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'db': {'host': 'idp_host', 'workspace': 'idp_workspace'}, 'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': {'model': logs('fakemodel'), 'workspace': logs('workspace'), 'host': logs('host'), 'host-worker': logs('host-worker')}}, open(sys.argv[1], 'w'))
mark = 'w1-page-' + r
json.dump({'label': 'W1 questions · W1 ' + r, 'mark': mark, 'message': 'call: ' + tool + ' ' + json.dumps({'target': 7, 'jobId': mark}), 'words': 'and the return leg too, please ' + r}, open(sys.argv[2], 'w'))
PY
) || w1_bad "the configuration of the steps could not be written"
W1_OUT="$(python3 -I deploy/compose/w1_check.py "$W1_CFG")" || w1_bad "the steps above failed"

# (g) the page, as erin; then its conversation is deleted and the app taken out
W1_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-w1-artifacts-$RW1}"
W1_PAGE="$(WS_URL="$WS" ERIN_USER=erin ERIN_PASSWORD="$(secret_of erin)" STEER_SPEC="$W1_SPEC" U1_ARTIFACTS="$W1_ART" PLAYWRIGHT_CORE="$W1_PWC" node deploy/compose/browser_steering.mjs)" \
  || { echo "$W1_PAGE" >&2; w1_bad "the browser steps failed (screenshot and trace: $W1_ART)"; }
W1_OUT+=$'\n'"$(grep '^W1g' <<< "$W1_PAGE" || true)"
W1_THREAD="$(awk '$1 == "run" {print $3}' <<< "$W1_PAGE")"
[[ -n "$W1_THREAD" ]] || w1_bad "(g): the browser steps named no conversation: $W1_PAGE"
call 202 DELETE "$WS/v1/workspaces/us-ops/conversations/$W1_THREAD" "$(user_token erin)" >/dev/null
call 204 DELETE "$WS/api/v1/workspaces/us-ops/installations/$W1_APP" "$(user_token alice)" >/dev/null

declare -A W1R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && W1R[$id]="$what"; done <<< "$W1_OUT"
for id in W1a W1b W1c W1d W1e W1f W1g W1h; do [[ -n "${W1R[$id]:-}" ]] || w1_bad "the steps did not report $id: $W1_OUT"; done
echo "PASS: PATH W1a — ${W1R[W1a]}"
echo "PASS: PATH W1b — ${W1R[W1b]}"
echo "PASS: PATH W1c — ${W1R[W1c]}"
echo "PASS: PATH W1d — ${W1R[W1d]}"
echo "PASS: PATH W1e — ${W1R[W1e]}"
echo "PASS: PATH W1f — ${W1R[W1f]}"
echo "PASS: PATH W1g — ${W1R[W1g]}"
echo "PASS: PATH W1h — ${W1R[W1h]}"
