# PATH R1: an inbox item whose run follower was lost is brought up to date when its member comes back (idp-workspace ADR-0001 D71 to D75, docs/adr/workspace-run-item-recovery-design.md), sourced by deploy/compose/e2e.sh
# after PATH I, whose app `careful` it uses (its agent's sandbox call waits for the run owner). The follower of a run lives in the workspace process, so the path restarts the workspace while the run waits and lets the run end after that.
# Reading the inbox through the API (the list and the stream, nothing else) is what asks for a recovery round, so every wait below reads the item from the workspace's DATABASE, and the API's inbox is read exactly where a step says so.
# The limits it meets are the workspace's defaults: a run must have ended 30 s ago before its events are read again, and a member's rounds are 60 s apart. Compose only.
# What the caller supplies: WS, BOB (a fresh token: path_start), `call`, `field`, ${C[@]} (compose).
set -u
r1_sql() { "${C[@]}" exec -T postgres psql -U postgres -d idp_workspace -tAc "$1"; }
r1_item() { r1_sql "SELECT json_build_object('id', id, 'title', title, 'summary', summary, 'version', version, 'subjects', assignee_subjects, 'roles', assignee_roles) FROM inbox_items WHERE producer = 'idp-workspace' AND external_ref = 'run:$R1_RUN'"; }
r1_ended() { r1_sql "SELECT count(*) FROM file_runs_ended WHERE run = '$R1_RUN'"; }   # the run's file tickets were ended (idp-workspace D27)
r1_logs() { "${C[@]}" logs --no-log-prefix --since "$R1_SINCE" workspace 2>&1; }
r1_age() { python3 -I -c 'import sys,time,datetime,re; print(int(time.time() - datetime.datetime.fromisoformat(re.sub(r"(\.\d{1,6})\d*", r"\1", sys.argv[1]).replace("Z", "+00:00")).timestamp()))' "$1"; }   # whole seconds since a time of idp-host's
r1_bad() {
  echo "FAIL: PATH R1 $*" >&2
  { echo "-- the item in the database: $(r1_item)"; echo "-- the run on idp-host: $(call 200 GET "$WS/v1/workspaces/us-ops/runs/$R1_RUN" "$BOB" | cut -c1-1500)"
    echo "-- the workspace's log:"; "${C[@]}" logs --no-log-prefix --tail 40 workspace 2>&1 | sed -E 's/Bearer [^" ]+/Bearer [removed]/g; s/eyJ[A-Za-z0-9_.-]+/[token removed]/g'; } >&2 || true
  exit 1
}

# (a) the run waits for bob, and the live follower says so
R1_RUN="$(call 201 POST "$WS/v1/workspaces/us-ops/actions/invoke" "$BOB" '{"app":"careful","action":"run","input":{"message":"run python: print(\"recovered\", 6 * 7)"}}' | field "['result']['id']")"
R1_A=""
for _ in $(seq 1 240); do
  R1_A="$(r1_item)"
  [[ -n "$R1_A" && "$(echo "$R1_A" | field "['title']")" == *" — awaiting confirmation" ]] && break; sleep 0.5
done
[[ -n "$R1_A" && "$(echo "$R1_A" | field "['title']")" == *" — awaiting confirmation" ]] || r1_bad "(a): the item of run $R1_RUN never said that it awaits a confirmation"
R1_CALL="$(call 200 GET "$WS/v1/workspaces/us-ops/runs/$R1_RUN/tool-calls" "$BOB" | python3 -c "
import json,sys
print(*[c['toolCallId'] for c in json.load(sys.stdin)['toolCalls'] if c['state'] == 'PENDING_CONFIRMATION' and c['tool'] == 'sandbox__sandbox_run'])")"
[[ -n "$R1_CALL" && "$R1_CALL" != *" "* ]] || r1_bad "(a): not one waiting sandbox call but '$R1_CALL'"
echo "PASS: PATH R1a — bob's run $R1_RUN of careful-coder waits for his confirmation, and its live follower wrote '$(echo "$R1_A" | field "['title']")' (item version $(echo "$R1_A" | field "['version']"), read from the database)"

# (b) the workspace restarts, the run goes on and ends, and nobody tells the item
R1_CID="$("${C[@]}" ps -q workspace)"; R1_UP0="$(docker inspect -f '{{.State.StartedAt}}' "$R1_CID")"
R1_SINCE="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
"${C[@]}" restart workspace >/dev/null 2>&1 || r1_bad "(b): the workspace was not restarted"
for _ in $(seq 1 120); do curl -sf --noproxy '*' -o /dev/null "$WS/healthz" && break; sleep 0.5; done
curl -sf --noproxy '*' -o /dev/null "$WS/healthz" || r1_bad "(b): the workspace is not ready after its restart"
[[ "$(docker inspect -f '{{.State.StartedAt}}' "$("${C[@]}" ps -q workspace)")" != "$R1_UP0" ]] || r1_bad "(b): the workspace's process is still the old one"
call 200 POST "$WS/v1/workspaces/us-ops/runs/$R1_RUN/tool-calls/$R1_CALL/decide" "$BOB" '{"decision":"confirm"}' >/dev/null
R1_DOC=""
for _ in $(seq 1 240); do
  R1_DOC="$(call 200 GET "$WS/v1/workspaces/us-ops/runs/$R1_RUN" "$BOB")"
  case "$(echo "$R1_DOC" | field "['status']")" in COMPLETED|FAILED|CANCELED) break;; esac; sleep 0.5
done
[[ "$(echo "$R1_DOC" | field "['status']")" == COMPLETED ]] || r1_bad "(b): the confirmed run did not complete"
R1_FIN="$(echo "$R1_DOC" | field "['finishedAt']")"
while (( $(r1_age "$R1_FIN") < 6 )); do sleep 0.5; done
R1_B="$(r1_item)"; R1_BAGE="$(r1_age "$R1_FIN")"; R1_BT="$(echo "$R1_B" | field "['title']")"; R1_BV="$(echo "$R1_B" | field "['version']")"
[[ "$R1_BT" != *" — finished" ]] || r1_bad "(b): the item says the end without a reader: the follower was not lost, or something else wrote it"
R1_ENDED0="$(r1_ended)"
[[ "$R1_ENDED0" == 0 ]] || r1_bad "(b): the run's file tickets were ended although its follower was lost"
echo "PASS: PATH R1b — the workspace restarted, bob confirmed, idp-host COMPLETED the run at $R1_FIN; ${R1_BAGE} s later the item in the database still says '$R1_BT' (version $R1_BV): the follower was lost with the old process"

# (c) bob comes back: ONE read of his inbox
while (( $(r1_age "$R1_FIN") < 32 )); do sleep 0.5; done
R1_READAGE="$(r1_age "$R1_FIN")"; R1_T0="$(date +%s%N)"
call 200 GET "$WS/v1/workspaces/us-ops/inbox?kind=run" "$BOB" >/dev/null
R1_C=""
while (( ($(date +%s%N) - R1_T0) / 1000000 < 30000 )); do
  R1_C="$(r1_item)"; [[ "$(echo "$R1_C" | field "['title']")" == *" — finished" ]] && break; sleep 0.2
done
R1_TOOK="$(( ($(date +%s%N) - R1_T0) / 1000000 ))"
R1_CT="$(echo "$R1_C" | field "['title']")"; R1_CV="$(echo "$R1_C" | field "['version']")"
[[ "$R1_CT" == *" — finished" ]] || r1_bad "(c): 30 s after bob read his inbox (${R1_READAGE} s after the run's end) the item still says '$R1_CT'"
[[ "$(echo "$R1_C" | field "['summary']")" == *"recovered 42"* ]] || r1_bad "(c): the item's summary does not hold what the code printed"
(( R1_CV == R1_BV + 1 )) || r1_bad "(c): the recovery wrote the item more than once (version $R1_BV, then $R1_CV)"
call 200 GET "$WS/v1/workspaces/us-ops/inbox?kind=run" "$BOB" | python3 -I -c "
import json,sys
db=json.loads(sys.argv[1]); its=[i for i in json.load(sys.stdin)['items'] if i['externalRef']==sys.argv[2]]
assert len(its)==1, ('items of the run', len(its))
i=its[0]
assert (i['itemId'],i['title'],i['summary'],i['version'])==(db['id'],db['title'],db['summary'],db['version']), ('the API and the database differ', i, db)
assert i['assignees'].get('subjects')==['bob'] and not i['assignees'].get('roles'), i['assignees']" "$R1_C" "run:$R1_RUN" || r1_bad "(c): the inbox does not show bob the recovered item"
echo "PASS: PATH R1c — bob read his inbox once, ${R1_READAGE} s after the run's end; ${R1_TOOK} ms later the item in the database says '$R1_CT' (version $R1_BV -> $R1_CV) with 'recovered 42' in its summary, and his inbox shows the same item, assigned to bob alone"

# (d) the end stays, and the credential of bob's request is not in the log
call 200 GET "$WS/v1/workspaces/us-ops/inbox?kind=run" "$BOB" >/dev/null
sleep 5
R1_D="$(r1_item)"
[[ "$(echo "$R1_D" | field "['title']")" == "$R1_CT" && "$(echo "$R1_D" | field "['version']")" == "$R1_CV" ]] || r1_bad "(d): the item changed after its end"
R1_LOG="$(r1_logs)"
[[ "$R1_LOG" == *"idp-workspace listening"* ]] || r1_bad "(d): the workspace's log since the restart was not read"
[[ "$R1_LOG" != *"Bearer "* && "$R1_LOG" != *"${BOB:0:20}"* ]] || r1_bad "(d): the workspace's log since the restart holds a credential"
R1_WARN="$(grep -E '"level":"(WARN|ERROR)"|level=(WARN|ERROR)|brought up to date' <<<"$R1_LOG" | grep -v 'app tokens are signed with an ephemeral key' || true)"   # that one is said at every start in dev mode
[[ -z "$R1_WARN" ]] || printf 'PATH R1: the workspace logged since its restart:\n%s\n' "$R1_WARN"
echo "PASS: PATH R1d — read again, the item is unchanged 5 s later (version $R1_CV); the workspace's log since the restart ($(wc -l <<<"$R1_LOG") lines, $(grep -c . <<<"$R1_WARN" || true) warnings or failed recoveries beside the dev-mode key's) holds no 'Bearer ' and not the start of bob's token"

# (e) the recovery ended the run's file tickets, which the lost follower would have done
[[ "$(r1_ended)" == 1 ]] || r1_bad "(e): the recovery did not end the run's file tickets"
echo "PASS: PATH R1e — the run's file tickets were ended by the recovery: the workspace had no record of the run's end after (b) and has it now"
