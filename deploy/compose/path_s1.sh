# PATH S1 (HOST structured output, thinking effort and ACTIVITY_SNAPSHOT; idp-host ADR-0001 D127 to D135, contract idp.telos.host 1.16.0; idp-workspace D38), sourced by deploy/compose/e2e.sh after PATH P4 and before PATH U1.
# The steps (a) to (e) are in deploy/compose/s1_check.py (one process: its steps share the conversations they make), step (f) is deploy/compose/browser_activity.mjs (Chromium, as PATH U1 does). The provider is `local-so` of
# the generated host.yaml: the model double as a constrained provider (structuredOutput json_schema strict with a view that drops maxLength, effort fragments off and low as chat_template_kwargs). The double must answer
# `json: <text>` with exactly <text> and log each OpenAI-wire request body as a line `request-body <json>` (idp-host tests/fixtures/fakemodel). The member is dave (P5 erases him later; U1 uses him too).
# What the caller supplies: HOST, WS, TENANT, `user_token`, `secret_of`, `call`, `field`, ${C[@]} (compose), L.
set -u
RS="$(openssl rand -hex 3)"
s1_bad() { echo "FAIL: PATH S1 $*" >&2; exit 1; }
S1_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$S1_PWC/package.json" ]] || { echo "BLOCKED: PATH S1 (f) needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
S1_CFG="$L/s1-config.json"
(umask 077; python3 - "$S1_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({'r': '$RS', 'host': '$HOST', 'tokens': {'dave': '$(user_token dave)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': C + ['logs', '--no-log-prefix', 'fakemodel']}, open(sys.argv[1], 'w'))
PY
)
S1_OUT="$(python3 -I deploy/compose/s1_check.py "$S1_CFG")" || s1_bad "the steps above failed"
declare -A S1R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && S1R[$id]="$what"; done <<< "$S1_OUT"
for id in S1a S1b S1c S1d S1e; do [[ -n "${S1R[$id]:-}" ]] || s1_bad "the steps did not report $id: $S1_OUT"; done
echo "PASS: PATH S1a — ${S1R[S1a]}"
echo "PASS: PATH S1b — ${S1R[S1b]}"
echo "PASS: PATH S1c — ${S1R[S1c]}"
echo "PASS: PATH S1d — ${S1R[S1d]}"
echo "PASS: PATH S1e — ${S1R[S1e]}"

# (f) the Workspace shell: a finished run of the activity agent, started from the shell's own API as dave (an app whose action runs it), opened in Chromium
ALICE_S1="$(user_token alice)"; DAVE_S1="$(user_token dave)"
S1_WORD="plan$(echo "$RS" | tr '0-9' 'x')"
call 200 PUT "$WS/api/v1/workspaces/us-ops/members/dave" "$ALICE_S1" '{"roles":[]}' >/dev/null
call 201 POST "$WS/api/v1/apps" "$ALICE_S1" '{"schemaVersion":"idp.workspace.app/v1","name":"s1plan","version":"1.0.0","title":"Plans","publisher":"IDP","capabilities":[],"actions":[{"name":"plan","title":"Plan","target":{"kind":"host.run","agent":"s1-act-'"$RS"'"},"input":{"type":"object","required":["message"],"properties":{"message":{"type":"string"}},"additionalProperties":false}}]}' >/dev/null
call 201 PUT "$WS/api/v1/workspaces/us-ops/installations/s1plan" "$ALICE_S1" '{"version":"1.0.0"}' >/dev/null
S1_RUN="$(call 201 POST "$WS/v1/workspaces/us-ops/actions/invoke" "$DAVE_S1" '{"app":"s1plan","action":"plan","input":{"message":"json: {\"summary\":\"'"$S1_WORD"'\",\"id\":7}"}}' | field "['result']['id']")"
t0=$(date +%s)
while :; do
  st="$(call 200 GET "$WS/v1/workspaces/us-ops/runs/$S1_RUN" "$DAVE_S1" | field "['status']")"
  [[ "$st" == COMPLETED || "$st" == FAILED || "$st" == CANCELLED ]] && break
  (( $(date +%s) - t0 > 120 )) && s1_bad "(f): the run $S1_RUN is '$st' after 120 s"; sleep 1
done
[[ "$st" == COMPLETED ]] || s1_bad "(f): the run $S1_RUN ended '$st'"
S1_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-s1-artifacts-$RS}"
S1F="$(WS_URL="$WS" DAVE_USER=dave DAVE_PASSWORD="$(secret_of dave)" WORD="$S1_WORD" U1_ARTIFACTS="$S1_ART" PLAYWRIGHT_CORE="$S1_PWC" node deploy/compose/browser_activity.mjs)" \
  || { echo "$S1F" >&2; s1_bad "(f): the browser steps failed (screenshot and trace: $S1_ART)"; }
echo "PASS: PATH S1f — $S1F"
