"""PATH S2 (DeepSeek's reasoning_content given back; idp-host ADR-0001 D174 to D189; docs/adr/deepseek-adapter-design.md section 7).

    python3 -I deploy/compose/s2_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_s2.sh (tokens, addresses, the random suffix, the psql command, the compose logs commands). Every step prints `ID<TAB>what it proved` (path_s2.sh turns each into the PASS line
of that id); the first failure prints `FAIL: PATH S2x ...` to stderr and exits 1.

The provider `deepseek` of the compose HOST is the second model double (fakemodel-deepseek) in its DeepSeek mode (FAKEMODEL_DEEPSEEK=1): thinking is on unless the request says otherwise; a request that has thinking on and carries tools is refused with a
400 unless every earlier assistant message carries the reasoning_content the double emitted for it, byte for byte; the reasoning text it emits ends in the marker `[rsn:rN]`. The double's request-body log (one line `request-body <json>` for each
request, FAKEMODEL_LOG_BODIES=1) is what the checker reads to see what the HOST sent. The double logs one line `strict-400 <reason>` for each request it refuses: there must be none, and the HOST's safety net (a 400 retried with thinking off, idp.host/reasoning.rejected) must not have fired.

The double's reasoning text is what the leak scan (S2b) looks for: its marker and the words its flows give as reasoning. The double's own log is the one place that holds them (it is the model's side) and is never scanned.
Member: dave. The one web search of the path counts against the tenant's three a day (path_s2.sh zeroes the count before and after).
"""
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.parse

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, WS, R, T = CFG['host'], CFG['ws'], CFG['r'], CFG['tokens']
STEP = ['S2']
DAVE, HA, HP, ALICE = T['dave'], T['hostadmin'], T['hostapprover'], T['alice']
# what the double's reasoning says (its marker, and the words its flows give as reasoning); never in anything but the double's own log
LEAK_TERMS = ['[rsn:', 'Thinking it over before answering', 'next step of the web request', 'the call the user asked for']


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def call(base, method, path, token, body=None, headers=None, raw=False, timeout=60):
    u = urllib.parse.urlparse(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {'Authorization': 'Bearer ' + token}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
    h.update(headers or {})
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    blob = r.read()
    conn.close()
    if raw:
        return r.status, blob
    try:
        return r.status, (json.loads(blob) if blob else None)
    except ValueError:
        return r.status, {'_raw': blob[:200].decode('utf-8', 'replace')}


def want(code, got, what):
    status, js = got
    need(status == code, f'{what}: HTTP {status} (want {code}): {json.dumps(js, ensure_ascii=False)[:300]}')
    return js


def sql(db, q):
    out = subprocess.run(CFG['psql'] + [db, '-Atc', q], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'psql {db} failed: {out.stderr[:200]}')
    return out.stdout.strip()


def logs(which):
    out = subprocess.run(CFG['logs'][which], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'the log of {which} could not be read: {out.stderr[:200]}')
    return out.stdout


def bodies(which):
    """The request bodies a double logged, in order (FAKEMODEL_LOG_BODIES=1)."""
    lines = [l.split('request-body ', 1)[1] for l in logs(which).splitlines() if 'request-body ' in l]
    return [json.loads(l) for l in lines]


def scan(label, text):
    for term in LEAK_TERMS:
        need(term not in text, f'the double\'s reasoning ({term!r}) is in {label}')


# ------------------------------------------------------------------------------------------------------------------------------- setup
def agent(name, definition):
    want(201, call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': definition}), f'agent {name}')
    rel = want(201, call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')['releaseId']
    want(200, call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP), f'approval of {name}')


TOOLS = {'gateway': 'edge', 'allow': ['web__web_search', 'web__web_fetch', 'sandbox__sandbox_create']}
A_DEEP, A_LOCAL = f's2-deep-{R}', f's2-local-{R}'
DEEP = {'provider': 'deepseek', 'model': 'deepseek-flash', 'effort': 'high'}
agent(A_DEEP, {'instructions': 'Use the tools and answer.', 'model': DEEP, 'tools': TOOLS, 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 12}})
agent(A_LOCAL, {'instructions': 'Use the tools and answer.', 'model': {'provider': 'local', 'model': CFG['model']}, 'tools': TOOLS, 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 12}})
want(200, call(WS, 'PUT', '/api/v1/workspaces/us-ops/members/dave', ALICE, {'roles': []}), 'dave in us-ops')
want(201, call(WS, 'POST', '/api/v1/apps', ALICE, {
    'schemaVersion': 'idp.workspace.app/v1', 'name': f's2ask{R}', 'version': '1.0.0', 'title': 'Ask', 'publisher': 'IDP', 'capabilities': [],
    'actions': [{'name': 'ask', 'title': 'Ask', 'target': {'kind': 'host.run', 'agent': A_DEEP},
                 'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}), 'the app')
want(201, call(WS, 'PUT', f'/api/v1/workspaces/us-ops/installations/s2ask{R}', ALICE, {'version': '1.0.0'}), 'the installation')


RUN_N = [0]


def start(agent_name, thread, text):
    RUN_N[0] += 1
    run = f'r-{thread}-{RUN_N[0]}'
    body = {'threadId': thread, 'runId': run, 'messages': [{'id': 'm-' + run, 'role': 'user', 'content': text}], 'tools': [], 'context': []}
    want(202, call(HOST, 'POST', f'/v1/agents/{agent_name}/runs', DAVE, body, {'Idempotency-Key': 'k-' + run}), f'run {run}')
    return run


def ask_ws(message):
    res = want(201, call(WS, 'POST', '/v1/workspaces/us-ops/actions/invoke', DAVE, {'app': f's2ask{R}', 'action': 'ask', 'input': {'message': message}}), 'invoke')['result']
    return res['id'], res['threadId']


def done(run, limit=180):
    t0 = time.time()
    while True:
        st, js = call(HOST, 'GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: HTTP {st}')
        if js['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            need(js['status'] == 'COMPLETED', f'the run {run} is {js["status"]} {js.get("failureCode")} {js.get("failureMessage")}')
            return js
        need(time.time() - t0 < limit, f'the run {run} is {js["status"]} after {limit} s')
        time.sleep(1)


def events(run):
    got = want(200, call(HOST, 'GET', f'/v1/runs/{run}/events?limit=500', DAVE), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def custom(evs, name):
    return [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == name]


def names_of_tools(evs):
    return [e.get('toolCallName', '') for e in evs if e.get('type') == 'TOOL_CALL_START']


def thinking_on(b):
    return not ((b.get('thinking') or {}).get('type') == 'disabled' or b.get('reasoning_effort') == 'none')


MARKER = re.compile(r'\[rsn:r[0-9]+\]')


def strict400s():
    """How many requests the DeepSeek double refused: it logs one line `strict-400 <reason>` for each (idp-host D189)."""
    return len([l for l in logs('deepseek').splitlines() if l.startswith('strict-400 ')])


def assistants(b):
    return [m for m in b.get('messages') or [] if m.get('role') == 'assistant']


# ------------------------------------------------------------------------------------------------------------------------------- (a) and (f)
STEP[0] = 'S2a'
Q = 'how many parcels did the harbour depot sort in october'
T_A = f's2-a-{R}'
n0 = len(bodies('deepseek'))
run_a = start(A_DEEP, T_A, f'web: {Q}')
done(run_a)
evs_a = events(run_a)
tl = names_of_tools(evs_a)
need(any('web_search' in n for n in tl) and any('web_fetch' in n for n in tl), f'the run did not search and read a page: {tl}')
need(not custom(evs_a, 'idp.host/reasoning.rejected') and not custom(evs_a, 'idp.host/reasoning.unavailable'), 'the HOST had to fall back to thinking off or to its safety net on a thread that has all its reasoning')
bs_a = bodies('deepseek')[n0:]
need(len(bs_a) >= 3, f'the double saw {len(bs_a)} requests of the run (want 3: the search, the page, the answer)')
need(all(thinking_on(b) and b.get('tools') for b in bs_a), 'a request of the run is not a thinking request with tools')
need(all((b.get('thinking') or {}).get('type') == 'enabled' and b.get('reasoning_effort') == 'high' for b in bs_a), f'the effort fragment of high is not in every request: {[(b.get("thinking"), b.get("reasoning_effort")) for b in bs_a]}')
last = bs_a[-1]
need(len(assistants(last)) >= 2, f'the last request has {len(assistants(last))} earlier assistant messages (want at least 2: a multi-step run)')
need(all(MARKER.search(m.get('reasoning_content') or '') for m in assistants(last)), 'an earlier assistant message of the last request has no reasoning_content')
for prev, nxt in zip(bs_a, bs_a[1:]):  # byte for byte: what was given back before is given back again
    need([m.get('reasoning_content') for m in assistants(prev)] == [m.get('reasoning_content') for m in assistants(nxt)][:len(assistants(prev))], 'the reasoning given back changed between two requests')
need(strict400s() == 0, 'the double refused a request of the run with a 400 (strict-400 in its log)')
st_rows = sql('idp_host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T_A}' AND provider_state IS NOT NULL")
need(int(st_rows) >= 2, f'the HOST kept the reasoning of {st_rows} assistant messages (want at least 2; IDP_HOST_CREDENTIAL_KEY set?)')
need('fakemodel-deepseek' in sql('idp_host', f"SELECT string_agg(DISTINCT state_endpoint, ',') FROM thread_messages WHERE thread_id = '{T_A}' AND provider_state IS NOT NULL"), 'the state is not bound to the double\'s endpoint')
ok('S2a', f'{A_DEEP} (provider deepseek, model deepseek-flash, effort high, tools) searched, read a page and answered on a thread of its own: {len(bs_a)} requests, each thinking-on with tools and the high fragment; the last carried the reasoning_content of its '
          f'{len(assistants(last))} earlier assistant messages (byte-identical across requests); no `strict-400` line in the log of the double (it logs one for each request it refuses), no idp.host/reasoning.rejected or '
          f'reasoning.unavailable; the HOST kept the reasoning of {st_rows} messages sealed (provider_state, state_endpoint of the double)')
usage = custom(evs_a, 'idp.host/model.usage')
need(len(usage) >= 3, f'{len(usage)} usage events')
need(all(isinstance(u.get('cachedTokens'), int) and isinstance(u.get('reasoningTokens'), int) for u in usage), f'a usage event lacks cachedTokens or reasoningTokens: {usage}')
need(all(u['cachedTokens'] > 0 and u['reasoningTokens'] > 0 for u in usage), f'cachedTokens or reasoningTokens is zero in a usage event: {[(u["cachedTokens"], u["reasoningTokens"]) for u in usage]}')
ok('S2f', f'the {len(usage)} model.usage events of the run carry cachedTokens ({[u["cachedTokens"] for u in usage]}) and reasoningTokens ({[u["reasoningTokens"] for u in usage]}), both from the provider\'s usage (cached_tokens, completion_tokens_details.reasoning_tokens)')

# ------------------------------------------------------------------------------------------------------------------------------- (b) the reasoning goes nowhere
STEP[0] = 'S2b'
run_w, T_W = ask_ws('call: sandbox_create {}')     # through the Workspace: its run, thread, events and inbox item
done(run_w)
evs_w = events(run_w)
t0 = time.time()
while True:
    inbox = want(200, call(WS, 'GET', '/v1/workspaces/us-ops/inbox?kind=run&status=all', DAVE), 'the inbox')['items']
    if any(i.get('externalRef') == f'run:{run_w}' and i.get('title', '').endswith('— finished') for i in inbox):
        break
    need(time.time() - t0 < 60, f'no finished inbox item for run {run_w}')
    time.sleep(1)
need(any(i.get('externalRef') == f'run:{run_w}' for i in inbox), 'no inbox item')
# A2A: the same agent over A2A (a task; the caller's own history is not the HOST's)
A2A_CTX = f's2-a2a-{R}'
msg = {'kind': 'message', 'role': 'user', 'messageId': f'a2a-{R}', 'contextId': A2A_CTX, 'parts': [{'kind': 'text', 'text': 'call: sandbox_create {}'}]}
res = want(200, call(HOST, 'POST', f'/a2a/agents/{A_DEEP}', DAVE, {'jsonrpc': '2.0', 'id': '1', 'method': 'message/send', 'params': {'message': msg, 'configuration': {'blocking': False}}}), 'A2A message/send')
need(not res.get('error'), f'A2A refused the tools agent: {res.get("error")}')
task_id = res['result']['id']
t0 = time.time()
while True:
    task = want(200, call(HOST, 'POST', f'/a2a/agents/{A_DEEP}', DAVE, {'jsonrpc': '2.0', 'id': '2', 'method': 'tasks/get', 'params': {'id': task_id}}), 'A2A tasks/get')
    state = ((task.get('result') or {}).get('status') or {}).get('state')
    if state in ('completed', 'failed', 'canceled', 'rejected'):
        break
    need(time.time() - t0 < 120, f'the A2A task is {state} after 120 s')
    time.sleep(1)
need(state == 'completed', f'the A2A task ended {state}: {json.dumps(task)[:300]}')
seen = {'the events of the web run': json.dumps(events(run_a)), 'the events of the Workspace run': json.dumps(evs_w), 'the A2A message/send answer': json.dumps(res), 'the A2A task': json.dumps(task)}
for rid, label in ((run_a, 'the web run'), (run_w, 'the Workspace run')):
    st, sse = call(HOST, 'GET', f'/v1/runs/{rid}/events', DAVE, headers={'Accept': 'text/event-stream'}, raw=True, timeout=40)
    need(st == 200 and b'RUN_FINISHED' in sse, f'the SSE replay of {label}: HTTP {st}, {sse[:120]!r}')
    seen[f'the SSE replay of {label}'] = sse.decode('utf-8', 'replace')
for th in (T_A, T_W):
    seen[f'GET /v1/threads/{th}/messages'] = json.dumps(want(200, call(HOST, 'GET', f'/v1/threads/{th}/messages', DAVE), 'thread messages'))
seen['the Workspace run'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/runs/{run_w}', DAVE), 'the Workspace run'))
seen['the Workspace events'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/runs/{run_w}/events', DAVE), 'the Workspace events'))
seen['the Workspace thread runs'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T_W}/runs', DAVE), 'the Workspace thread runs'))
seen['the Workspace inbox'] = json.dumps(inbox)
for label, text in seen.items():
    need(len(text) > 50, f'{label} came back empty: the scan would be vacuous')
    scan(label, text)
# the stored rows and the logs of the HOST and the Workspace (not the double's: it is the model's side)
for tbl, cond in (('run_events', f"e.run_id IN ('{run_a}', '{run_w}')"), ('thread_messages', f"e.thread_id IN ('{T_A}', '{T_W}')"), ('runs', f"e.id IN ('{run_a}', '{run_w}')"), ('run_steps', f"e.run_id IN ('{run_a}', '{run_w}')")):
    n = sql('idp_host', f"SELECT count(*) FROM {tbl} e WHERE {cond} AND e::text LIKE '%[rsn:%'")
    need(n == '0', f'{n} rows of {tbl} hold the double\'s reasoning (in the clear)')
need(sql('idp_workspace', "SELECT count(*) FROM inbox_items i WHERE i::text LIKE '%[rsn:%'") == '0', 'the Workspace\'s inbox holds the double\'s reasoning')
log_text = logs('hostws')
need(len(log_text) > 1000, 'the logs of the HOST and the Workspace are nearly empty: the scan would be vacuous')
scan('a log of the HOST or the Workspace', log_text)
need(any('[rsn:' in json.dumps(b) for b in bodies('deepseek')), 'the double\'s own log does not hold the reasoning: the scan has nothing to be afraid of (the positive control)')
ok('S2b', f'the double\'s reasoning (its [rsn:] marker and the words of its flows) is in none of: the events and the SSE replay of the HOST run and of a Workspace run, the two threads\' messages, the Workspace run, events, thread runs and inbox, '
          f'the A2A answer and task, the rows of run_events, thread_messages, runs, run_steps and inbox_items, the logs of the HOST, its worker and the Workspace; the double\'s own log (not scanned) holds it')

# ------------------------------------------------------------------------------------------------------------------------------- (e) a gap
STEP[0] = 'S2e'
T_E = f's2-e-{R}'
nl0, nd0 = len(bodies('local')), len(bodies('deepseek'))
run_e1 = start(A_LOCAL, f's2-l-{R}', 'call: sandbox_create {}')   # a provider that does not give its reasoning back is never sent any (its own thread: a thread is bound to one agent)
done(run_e1)
bl = bodies('local')[nl0:]
need(bl and not any('reasoning_content' in json.dumps(b) for b in bl), 'the local double was sent reasoning_content (only a provider that declares reasoningRoundTrip may be)')
# the gap: the caller brings an assistant message of its own (the HOST has no state for it), then asks for a tool: the request goes with thinking off
RUN_N[0] += 1
run_e2 = f'r-{T_E}-{RUN_N[0]}'
hist = [{'id': f'u0-{R}', 'role': 'user', 'content': 'hello'}, {'id': f'a0-{R}', 'role': 'assistant', 'content': 'Hello, how can I help?'}, {'id': f'u1-{R}', 'role': 'user', 'content': 'call: sandbox_create {}'}]
want(202, call(HOST, 'POST', f'/v1/agents/{A_DEEP}/runs', DAVE, {'threadId': T_E, 'runId': run_e2, 'messages': hist, 'tools': [], 'context': []}, {'Idempotency-Key': 'k-' + run_e2}), f'run {run_e2}')
done(run_e2)
evs_e2 = events(run_e2)
gap = custom(evs_e2, 'idp.host/reasoning.unavailable')
need(len(gap) == 1 and gap[0].get('reason') == 'no_state', f'the gap events of the run: {gap}')
bd = bodies('deepseek')[nd0:]
need(len(bd) >= 2, f'the double saw {len(bd)} requests of the run on the gap')
need(all(not thinking_on(b) and b.get('tools') for b in bd), f'a request after the gap is not a tools request with thinking off: {[(b.get("thinking"), b.get("reasoning_effort")) for b in bd]}')
need(all('reasoning_content' not in json.dumps(b) for b in bd), 'a request after the gap carries reasoning_content')
need(strict400s() == 0 and not custom(evs_e2, 'idp.host/reasoning.rejected'), 'a request after the gap was refused with a 400, or the safety net fired')
run_e3 = start(A_DEEP, T_E, 'call: sandbox_create {}')        # the gap is noted once per thread
done(run_e3)
evs_e3 = events(run_e3)
need(not custom(evs_e3, 'idp.host/reasoning.unavailable'), 'reasoning.unavailable was emitted again on the same thread')
need(all(not thinking_on(b) for b in bodies('deepseek')[nd0 + len(bd):]), 'the third run sent thinking on to a thread that has an answer without state')
ok('S2e', f'gap: a thread with an assistant message the caller wrote (the HOST has no reasoning for it; the provider local, a thread of its own, was never sent any reasoning_content) went on with {A_DEEP} and tools: {len(bd)} requests with thinking off (the explicit off fragment) and no reasoning_content, no 400, '
          f'one idp.host/reasoning.unavailable (reason no_state) in the first run after the gap and none in the next run of the thread')

# ------------------------------------------------------------------------------------------------------------------------------- (d) compile
STEP[0] = 'S2d'
SCHEMA = {'type': 'object', 'properties': {'a': {'type': 'string'}}, 'required': ['a'], 'additionalProperties': False}


def try_release(name, d, codes=(409, 422)):
    """('draft'|'release', status, text) of the refusal, or ('created', 201, '') when the release was made (it is not approved)."""
    st, js = call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d})
    if st in codes:
        return 'draft', st, json.dumps(js, ensure_ascii=False)
    need(st == 201, f'{name}: draft HTTP {st} {json.dumps(js, ensure_ascii=False)[:200]}')
    st, js = call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA)
    if st in codes:
        return 'release', st, json.dumps(js, ensure_ascii=False)
    need(st == 201, f'{name}: release HTTP {st} {json.dumps(js, ensure_ascii=False)[:200]}')
    return 'created', 201, ''


base = {'instructions': 'x.', 'tools': TOOLS, 'confirmation': {'default': 'auto'}, 'limits': {}}
LOCAL_REF = {'provider': 'local', 'model': CFG['model']}
where, st, text = try_release(f's2-fb-{R}', {**base, 'model': {**DEEP, 'fallbacks': [LOCAL_REF]}})
need(where in ('draft', 'release') and 'local' in text and CFG['model'] in text, f'a tools release with effort high and a candidate that does not give its reasoning back: {where} {st} {text[:300]}')
where2, st2, text2 = try_release(f's2-st-{R}', {'instructions': 'x.', 'model': {'provider': 'deepseek', 'model': 'deepseek-flash'}, 'tools': {'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {},
                                                'output': {'format': 'json', 'schema': SCHEMA}})
need(where2 in ('draft', 'release') and 'effort' in text2 and 'deepseek' in text2, f'a structured release on deepseek without effort off: {where2} {st2} {text2[:300]}')
# the controls: the same releases are made with the permitted settings (not approved)
c1 = try_release(f's2-fbok-{R}', {**base, 'model': {'provider': 'deepseek', 'model': 'deepseek-flash', 'effort': 'off', 'fallbacks': [LOCAL_REF]}})
c2 = try_release(f's2-stok-{R}', {'instructions': 'x.', 'model': {'provider': 'deepseek', 'model': 'deepseek-flash', 'effort': 'off'}, 'tools': {'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {},
                                  'output': {'format': 'json', 'schema': SCHEMA}})
need(c1[0] == 'created' and c2[0] == 'created', f'the permitted releases were refused: {c1} {c2}')
ok('S2d', f'compile: a tools release with effort high and the candidate local/{CFG["model"]} (no reasoningRoundTrip) was refused at the {where} ({st}) and the error names the candidate; a structured release on deepseek without effort off was refused at the '
          f'{where2} ({st2}); the same releases with effort off were made')

# ------------------------------------------------------------------------------------------------------------------------------- (c) deletion
STEP[0] = 'S2c'
THREADS = [T_A, T_W, T_E]
for th in THREADS:
    n = int(sql('idp_host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{th}' AND provider_state IS NOT NULL"))
    if th != T_E:
        need(n >= 1, f'thread {th} has no stored reasoning before the deletion: the check would be vacuous')
st, _ = call(HOST, 'DELETE', f'/v1/threads/{T_A}', DAVE)
need(st == 204, f'DELETE thread {T_A}: HTTP {st}')
st, _ = call(HOST, 'DELETE', f'/v1/threads/{T_E}', DAVE)
need(st == 204, f'DELETE thread {T_E}: HTTP {st}')
st, js = call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{T_W}', DAVE)    # through the Workspace (H6)
need(st in (200, 202), f'the Workspace deleting {T_W}: HTTP {st} {json.dumps(js)[:200]}')
t0 = time.time()
while True:
    left = sql('idp_host', f"SELECT count(*) FROM thread_messages WHERE thread_id IN ({','.join(repr(t) for t in THREADS)})")
    if left == '0':
        break
    need(time.time() - t0 < 120, f'{left} messages of the deleted conversations are still in the HOST after 120 s')
    time.sleep(1)
n = sql('idp_host', f"SELECT count(*) FROM thread_messages WHERE provider_state IS NOT NULL AND thread_id IN ({','.join(repr(t) for t in THREADS)})")
need(n == '0', f'{n} provider_state rows are left after the deletion')
ok('S2c', 'dave deleted the three conversations (two at the HOST, one through the Workspace; H6): the stored reasoning (provider_state) of each went with its messages, no row is left')

need(strict400s() == 0, 'the double refused a request during the path (strict-400 in its log)')
