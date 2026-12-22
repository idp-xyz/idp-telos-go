# PATH Q1: one owner may hold only a share of the tenant's concurrent runs (idp-host D320 to D322, docs/adr/host-run-limits-design.md), sourced by deploy/compose/e2e.sh after PATH I, whose app `careful` it uses: a run that nobody
# decides stays AWAITING_INPUT, which counts as active. The stack sets IDP_HOST_OWNER_RUN_SHARE=60 (platform.yaml) and the tenant's limit is the default 10, so an owner's limit is 6. Compose only.
# The members are carol, erin and gina, who have no other run at this point (checked first): every run makes a workspace in the sandbox that outlives it, a member may hold 16 of those, and later paths need bob's and dave's.
# The tenant's limit is asked before the owner's, so while carol holds 6 a second owner could get only 4: (c), which needs all 6 of gina's, runs after carol's and erin's runs were cancelled. The part of (d) that needs carol at
# her limit therefore runs before (c), and its line is printed at the end, with the number of all the runs that were cancelled.
# What the caller supplies: WS, HOST, TENANT, ALICE (a fresh token: path_start), `user_token`, `call`, `field`, ${C[@]} (compose).
set -u
Q1_LIMIT=6; Q1_TENANT_LIMIT=10
q1_sql() { "${C[@]}" exec -T postgres psql -U postgres -d idp_host -tAc "$1"; }
q1_active() { # q1_active [OWNER]: "<active runs of the tenant> <those of the owner>", counted as idp-host's activeRuns does (adapters/store/postgres/policy.go: each active run is followed to its root, evaluations are left out)
  q1_sql "WITH RECURSIVE up AS (
    SELECT owner, parent_run_id, purpose FROM runs WHERE tenant_id = '$TENANT' AND status IN ('QUEUED', 'RUNNING', 'AWAITING_INPUT', 'AWAITING_SUBAGENT')
    UNION ALL SELECT up.owner, p.parent_run_id, p.purpose FROM up JOIN runs p ON p.tenant_id = '$TENANT' AND p.id = up.parent_run_id)
    SELECT count(*) || ' ' || count(*) FILTER (WHERE owner = '${1:-}') FROM up WHERE parent_run_id IS NULL AND coalesce(purpose, '') <> 'evaluation'"
}
q1_rows() { q1_sql "SELECT count(*) FROM runs WHERE tenant_id = '$TENANT' AND owner = '$1'"; }   # every run the owner ever had, whatever its state
q1_waiting() { q1_sql "SELECT count(*) FROM runs WHERE tenant_id = '$TENANT' AND owner = '$1' AND status = 'AWAITING_INPUT'"; }
q1_sub() { python3 -I -c 'import base64,json,sys; p=sys.argv[1].split(".")[1]; print(json.loads(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)))["sub"])' "$1"; }
q1_bad() {
  echo "FAIL: PATH Q1 $*" >&2
  { echo "-- the runs of the path's members on idp-host:"; q1_sql "SELECT owner, id, status, failure_code, failure_message, created_at, finished_at FROM runs WHERE owner IN ('$Q1_CAROL_ID', '$Q1_ERIN_ID', '$Q1_GINA_ID') ORDER BY created_at"
    echo "-- the tenant's active runs:"; q1_sql "SELECT owner, id, status, created_at FROM runs WHERE status IN ('QUEUED', 'RUNNING', 'AWAITING_INPUT', 'AWAITING_SUBAGENT') ORDER BY created_at"
    echo "-- the logs of the host, its worker and the workspace:"; "${C[@]}" logs --no-log-prefix --tail 40 host host-worker workspace 2>&1 | sed -E 's/Bearer [^" ]+/Bearer [removed]/g; s/eyJ[A-Za-z0-9_.-]+/[token removed]/g'; } >&2 || true
  exit 1
}
q1_post() { # q1_post URL TOKEN BODY: the HTTP status on the first line, then the answer, whatever it is
  local out; out="$(mktemp)"
  curl -s --max-time 30 --noproxy '*' -o "$out" -w '%{http_code}\n' -X POST "$1" -H "Authorization: Bearer $2" -H 'Content-Type: application/json' -H "Idempotency-Key: q1-$(openssl rand -hex 8)" --data "$3"
  cat "$out"; rm -f "$out"
}
q1_start() { q1_post "$WS/v1/workspaces/us-ops/actions/invoke" "$1" '{"app":"careful","action":"run","input":{"message":"run python: print(\"share\", 6 * 7)"}}'; }   # without a threadId: a conversation of its own
q1_run() { # q1_run TOKEN WHAT: start a run through the Workspace; it must be accepted; prints its id
  local a; a="$(q1_start "$1")"
  [[ "${a%%$'\n'*}" == 201 ]] || q1_bad "$2 was not accepted: $a"
  echo "${a#*$'\n'}" | field "['result']['id']"
}
q1_wait() { # q1_wait OWNER N WHAT: until N runs of the owner wait for a confirmation, and no other run of theirs is active
  local t0; t0=$(date +%s)
  until [[ "$(q1_waiting "$1")" == "$2" ]]; do (( $(date +%s) - t0 < 60 )) || q1_bad "$3: after 60 s $(q1_waiting "$1") runs wait for a confirmation, want $2"; sleep 0.3; done
  [[ "$(q1_active "$1")" == *" $2" ]] || q1_bad "$3: '$(q1_active "$1")' active runs (tenant, member), want $2 of the member"
}
q1_cancel() { # q1_cancel URL TOKEN RUN: cancel a run; a waiting run ends at once
  call 200 POST "$1/runs/$3/cancel" "$2" >/dev/null || q1_bad "run $3 was not cancelled"
  Q1_CANCELLED=$((Q1_CANCELLED + 1))
}

Q1_CAROL="$(user_token carol)"; Q1_ERIN="$(user_token erin)"; Q1_GINA="$(user_token gina)"; Q1_CANCELLED=0
Q1_CAROL_ID="$(q1_sub "$Q1_CAROL")"; Q1_ERIN_ID="$(q1_sub "$Q1_ERIN")"; Q1_GINA_ID="$(q1_sub "$Q1_GINA")"
for m in carol erin gina; do call 200 PUT "$WS/api/v1/workspaces/us-ops/members/$m" "$ALICE" '{"roles":[]}' >/dev/null; done
# PATH I's rejected run may still be writing its answer: the counts below are the whole tenant's, so the path starts when nothing is active
Q1_T0=$(date +%s)
until [[ "$(q1_active)" == "0 0" ]]; do (( $(date +%s) - Q1_T0 < 20 )) || q1_bad "an earlier path left active runs"; sleep 0.3; done
for o in "$Q1_CAROL_ID" "$Q1_ERIN_ID" "$Q1_GINA_ID"; do [[ "$(q1_rows "$o")" == 0 ]] || q1_bad "a member of this path ($o) already has runs"; done

# (a) carol takes her share, and the next one is refused
Q1_CRUNS=()
for n in $(seq 1 $Q1_LIMIT); do r="$(q1_run "$Q1_CAROL" "(a): carol's run $n")"; Q1_CRUNS+=("$r"); done
[[ "$(q1_sql "SELECT owner FROM runs WHERE id = '${Q1_CRUNS[0]}'")" == "$Q1_CAROL_ID" ]] || q1_bad "(a): the owner of carol's run is not the subject of her token"
q1_wait "$Q1_CAROL_ID" $Q1_LIMIT "(a)"
[[ "$(q1_sql "SELECT count(DISTINCT thread_id) FROM runs WHERE owner = '$Q1_CAROL_ID'")" == "$Q1_LIMIT" ]] || q1_bad "(a): the runs are not each in a conversation of its own"
Q1_WSA="$(q1_start "$Q1_CAROL")"
[[ "${Q1_WSA%%$'\n'*}" == 409 ]] || q1_bad "(a): through the Workspace the run over the share answered, want 409: $Q1_WSA"
Q1_WSM="$(echo "${Q1_WSA#*$'\n'}" | python3 -I -c "
import json,re,sys
raw=sys.stdin.read(); e=json.loads(raw)['error']
assert e['code']=='TARGET_REJECTED', e
assert e['message']=='idp-host answered 429 QUOTA_EXCEEDED', e
assert not re.search(r'https?://|:8450|\d+\.\d+\.\d+\.\d+', raw), ('an address in the answer', raw)
print(e['code'] + ': ' + e['message'])")" || q1_bad "(a): the Workspace's refusal is not the one of the design: $Q1_WSA"
q1_body() { python3 -I -c 'import json,secrets; i="q1-"+secrets.token_hex(8); print(json.dumps({"threadId":"t"+i,"runId":i,"messages":[{"id":"m-"+i,"role":"user","content":"run python: print(\"share\", 6 * 7)"}],"tools":[],"context":[]}))'; }
Q1_HA="$(q1_post "$HOST/v1/agents/careful-coder/runs" "$Q1_CAROL" "$(q1_body)")"
[[ "${Q1_HA%%$'\n'*}" == 429 && "$Q1_HA" == *'"QUOTA_EXCEEDED"'* && "$Q1_HA" == *"the member's limit of $Q1_LIMIT concurrent runs is reached"* ]] || q1_bad "(a): idp-host itself answered: $Q1_HA"
[[ "$(q1_active "$Q1_CAROL_ID")" == "$Q1_LIMIT $Q1_LIMIT" && "$(q1_rows "$Q1_CAROL_ID")" == "$Q1_LIMIT" ]] || q1_bad "(a): a refused creation made a run ($(q1_rows "$Q1_CAROL_ID") rows, active '$(q1_active "$Q1_CAROL_ID")')"
echo "PASS: PATH Q1a — carol (0 runs before) has $Q1_LIMIT runs waiting; the 7th: Workspace 409 '$Q1_WSM' (no address), idp-host 429 QUOTA_EXCEEDED 'the member's limit of $Q1_LIMIT concurrent runs is reached'; still $Q1_LIMIT rows and $Q1_LIMIT active"

# (b) the rest of the tenant's limit is still there for another member
Q1_ERUN="$(q1_run "$Q1_ERIN" "(b): erin's run while carol is at her limit")"
q1_wait "$Q1_ERIN_ID" 1 "(b)"
[[ "$(q1_active "$Q1_CAROL_ID")" == "$((Q1_LIMIT + 1)) $Q1_LIMIT" ]] || q1_bad "(b): active '$(q1_active "$Q1_CAROL_ID")' (tenant, carol)"
echo "PASS: PATH Q1b — with carol at her $Q1_LIMIT, erin's run $Q1_ERUN of the same app was accepted: the tenant has $((Q1_LIMIT + 1)) active of its $Q1_TENANT_LIMIT"

# (d, first part: its line is the last one) carol cancels one and may start one again; then hers and erin's are cancelled, which (c) needs
q1_cancel "$WS/v1/workspaces/us-ops" "$Q1_CAROL" "${Q1_CRUNS[0]}"
Q1_T0=$(date +%s)
until [[ "$(q1_sql "SELECT status FROM runs WHERE id = '${Q1_CRUNS[0]}'")" == CANCELED ]]; do (( $(date +%s) - Q1_T0 < 30 )) || q1_bad "(d): the cancelled run did not end"; sleep 0.3; done
[[ "$(q1_active "$Q1_CAROL_ID")" == "$Q1_LIMIT $((Q1_LIMIT - 1))" ]] || q1_bad "(d): after one was cancelled, active '$(q1_active "$Q1_CAROL_ID")' (tenant, carol)"
Q1_AGAIN="$(q1_run "$Q1_CAROL" "(d): carol's run after she cancelled one")"
q1_wait "$Q1_CAROL_ID" $Q1_LIMIT "(d)"
for r in "${Q1_CRUNS[@]:1}" "$Q1_AGAIN"; do q1_cancel "$WS/v1/workspaces/us-ops" "$Q1_CAROL" "$r"; done
q1_cancel "$WS/v1/workspaces/us-ops" "$Q1_ERIN" "$Q1_ERUN"
Q1_T0=$(date +%s)
until [[ "$(q1_active)" == "0 0" ]]; do (( $(date +%s) - Q1_T0 < 30 )) || q1_bad "(d): carol's and erin's cancelled runs did not all end"; sleep 0.3; done

# (c) twelve at once by gina, at idp-host itself (its answer says which limit refused; the Workspace's says only the code)
Q1_C="$(python3 -I - "$HOST/v1/agents/careful-coder/runs" 3<<<"$Q1_GINA" <<'PY'
import json, os, secrets, sys, threading, time, urllib.error, urllib.request
url, token, n = sys.argv[1], os.fdopen(3).read().strip(), 12
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
gate, out = threading.Barrier(n), [None] * n
def one(k):
    i = 'q1c-%d-%s' % (k, secrets.token_hex(8))
    body = {'threadId': 't' + i, 'runId': i, 'messages': [{'id': 'm-' + i, 'role': 'user', 'content': 'run python: print("share", 6 * 7)'}], 'tools': [], 'context': []}
    req = urllib.request.Request(url, json.dumps(body).encode(), {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Idempotency-Key': 'key-' + i})
    gate.wait(); t = time.time()
    try:
        with opener.open(req, timeout=30) as r: st, text = r.status, r.read().decode()
    except urllib.error.HTTPError as e: st, text = e.code, e.read().decode()
    except Exception as e: st, text = 0, repr(e)
    out[k] = {'status': st, 'body': text[:400], 'run': i, 's': round(time.time() - t, 2)}
ts = [threading.Thread(target=one, args=(k,)) for k in range(n)]
[t.start() for t in ts]; [t.join() for t in ts]
print(json.dumps(out))
PY
)" || q1_bad "(c): the parallel creations could not be sent"
Q1_N="$(python3 -I -c "
import json,sys
o=json.loads(sys.argv[1]); words=\"the member's limit of %s concurrent runs is reached\" % sys.argv[2]
ok=[x for x in o if x['status']==202]
no=[x for x in o if x['status']==429 and 'QUOTA_EXCEEDED' in x['body'] and words in x['body']]
busy=[x for x in o if x['status']==503 and 'UNAVAILABLE' in x['body']]
assert len(ok)+len(no)+len(busy)==len(o), 'an answer that is none of 202, 429 with the member\'s limit, 503 UNAVAILABLE'
print(len(ok), len(no), len(busy), max(x['s'] for x in o), *[x['run'] for x in ok])" "$Q1_C" "$Q1_LIMIT")" || q1_bad "(c): the twelve answers: $Q1_C"
read -r Q1_OK Q1_NO Q1_BUSY Q1_SLOW Q1_GRUNS <<<"$Q1_N"
if (( Q1_BUSY == 0 )); then (( Q1_OK == Q1_LIMIT && Q1_NO == 12 - Q1_LIMIT )) || q1_bad "(c): $Q1_OK accepted and $Q1_NO refused of twelve: $Q1_C"
else (( Q1_OK <= Q1_LIMIT && (Q1_NO == 0 || Q1_OK == Q1_LIMIT) )) || q1_bad "(c): $Q1_OK accepted, $Q1_NO refused, $Q1_BUSY without a turn: $Q1_C"; fi
q1_wait "$Q1_GINA_ID" "$Q1_OK" "(c)"
# every run she ever had is one of the accepted ones, so she never had more active than that
[[ "$(q1_rows "$Q1_GINA_ID")" == "$Q1_OK" ]] || q1_bad "(c): $(q1_rows "$Q1_GINA_ID") run rows for $Q1_OK accepted creations"
echo "PASS: PATH Q1c — twelve creations at once by gina at idp-host: $Q1_OK accepted, $Q1_NO refused with the member's limit of $Q1_LIMIT, $Q1_BUSY answered 503 UNAVAILABLE (slowest ${Q1_SLOW} s); she has $(q1_rows "$Q1_GINA_ID") run rows in all, so never more than $Q1_OK active"

# (d, the rest) nothing of this path stays active; gina's runs were not started from the Workspace, which relays only its own, so they are cancelled at idp-host
for r in $Q1_GRUNS; do q1_cancel "$HOST/v1" "$Q1_GINA" "$r"; done
Q1_T0=$(date +%s)
until [[ "$(q1_active)" == "0 0" ]]; do (( $(date +%s) - Q1_T0 < 30 )) || q1_bad "(d): the cancelled runs did not all end"; sleep 0.3; done
Q1_ENDED="$(q1_sql "SELECT count(*) FROM runs WHERE owner IN ('$Q1_CAROL_ID', '$Q1_ERIN_ID', '$Q1_GINA_ID') AND status = 'CANCELED'")"
[[ "$Q1_ENDED" == "$Q1_CANCELLED" && "$Q1_CANCELLED" == "$((Q1_LIMIT + 2 + Q1_OK))" ]] || q1_bad "(d): $Q1_CANCELLED runs were cancelled and $Q1_ENDED are CANCELED"
echo "PASS: PATH Q1d — at her limit carol cancelled one run through the Workspace (CANCELED, $((Q1_LIMIT - 1)) active) and her next one, $Q1_AGAIN, was accepted; all $Q1_CANCELLED runs of the path (carol, erin, gina) were cancelled, 0 are active"
