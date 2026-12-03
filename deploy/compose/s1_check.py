"""PATH S1 (HOST structured output, thinking effort and ACTIVITY_SNAPSHOT; idp-host ADR-0001 D127-D135, contract idp.telos.host 1.16.0; docs/adr/host-structured-output-design.md section 9).

    python3 -I deploy/compose/s1_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_s1.sh (tokens, the HOST address, the random suffix, the psql command, the compose logs command of the model double). Every step prints `ID<TAB>what it
proved` (path_s1.sh turns each into the PASS line of that id); the first failure prints `FAIL: PATH S1x ...` to stderr and exits 1.

The provider `local-so` of the compose HOST is the model double configured as a constrained provider (structuredOutput json_schema strict, a view that drops maxLength; effort fragments off and low,
chat_template_kwargs). What the double was sent is read from its log: one line `request-body <json>` for each OpenAI-wire request (the double records the bodies; a double that does not makes step S1a
fail at once). The double's `json: <text>` flow answers with exactly <text>, so a step chooses what the "model" says: valid JSON, JSON in a code fence, schema-invalid JSON, a duplicate key.
The text of an invalid answer is a marker; it is looked for in every event, thread message and run row of the run: the HOST must not keep or send an answer that did not hold.
"""
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.parse

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, R, T = CFG['host'], CFG['r'], CFG['tokens']
STEP = ['S1']


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def call(method, path, token, body=None, headers=None, base=None, timeout=60):
    u = urllib.parse.urlparse(base or HOST)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {'Authorization': 'Bearer ' + token}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
    h.update(headers or {})
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    try:
        return r.status, (json.loads(raw) if raw else None)
    except ValueError:
        return r.status, {'_raw': raw[:200].decode('utf-8', 'replace')}


def want(code, got, what):
    status, js = got
    need(status == code, f'{what}: HTTP {status} (want {code}): {json.dumps(js, ensure_ascii=False)[:300]}')
    return js


def sql(q):
    out = subprocess.run(CFG['psql'] + ['idp_host', '-Atc', q], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'psql failed: {out.stderr[:200]}')
    return out.stdout.strip()


def count(q):
    return int(sql(q))


HA, HP, DAVE = T['hostadmin'], T['hostapprover'], T['dave']
SCHEMA = ('{"type":"object","properties":{"summary":{"type":"string","description":"the summary","maxLength":10},'
          '"id":{"type":"integer","minimum":1,"maximum":200}},"required":["summary","id"],"additionalProperties":false}')


def definition(delivery, effort, extra=None):
    out = {'format': 'json', 'schema': json.loads(SCHEMA), 'delivery': delivery}
    if delivery == 'activity':
        out['activityType'] = 'example/plan'
    d = {'instructions': 'Plan.', 'model': {'provider': 'local-so', 'model': 'fake-1', 'effort': effort}, 'tools': {'allow': []},
         'confirmation': {'default': 'auto'}, 'limits': {}, 'output': out}
    d.update(extra or {})
    return d


def publish(name, d):
    want(201, call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d}), f'agent {name}')
    rel = want(201, call('POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')
    want(200, call('POST', f'/api/v1/releases/{rel["releaseId"]}/approve', HP), f'approval of {name}')
    return rel


def start(agent, thread, text, extra=None, token=None, code=202):
    run = f'r-{thread}'
    body = {'threadId': thread, 'runId': run, 'messages': [{'id': 'm-' + run, 'role': 'user', 'content': text}], 'tools': [], 'context': []}
    body.update(extra or {})
    js = want(code, call('POST', f'/v1/agents/{agent}/runs', token or DAVE, body, {'Idempotency-Key': 'k-' + run}), f'run {run}')
    return (js or {}).get('runId', run)


def wait(run):
    t0 = time.time()
    while True:
        st, js = call('GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: {st}')
        if js['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            return js
        need(time.time() - t0 < 120, f'the run {run} is {js["status"]} after 120 s')
        time.sleep(1)


def events(run):
    got = want(200, call('GET', f'/v1/runs/{run}/events?limit=500', DAVE), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def of(evs, typ):
    return [e for e in evs if e.get('type') == typ]


def messages(thread):
    return want(200, call('GET', f'/v1/threads/{thread}/messages', DAVE), f'messages of {thread}')['messages']


def bodies_with(marker):
    """The request bodies the double logged that carry the marker (a unique word of the user's message)."""
    out = subprocess.run(CFG['logs'], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'the double\'s log could not be read: {out.stderr[:200]}')
    lines = [l.split('request-body ', 1)[1] for l in out.stdout.splitlines() if 'request-body ' in l]
    need(lines, 'the model double logged no `request-body` line: it does not record request bodies (a component change of idp-host tests/fixtures/fakemodel)')
    return [json.loads(l) for l in lines if marker in l]


def final_text(evs):
    return ''.join(e.get('delta', '') for e in of(evs, 'TEXT_MESSAGE_CONTENT'))


# ----------------------------------------------------------------------------------------------------------------------- agents
A_MSG, A_ACT = f's1-msg-{R}', f's1-act-{R}'
publish(A_MSG, definition('message', 'low'))
publish(A_ACT, definition('activity', 'off'))

# ----------------------------------------------------------------------------------------------------------------------- (a) message
STEP[0] = 'S1a'
MA = f'ok-{R}'
T_A = f's1-a-{R}'
run = start(A_MSG, T_A, 'json: {"summary":"' + MA + '","id":5.0}')
r = wait(run)
need(r['status'] == 'COMPLETED', f'the message run is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")}')
evs = events(run)
want_text = '{"summary":"' + MA + '","id":5}'
need(len(of(evs, 'TEXT_MESSAGE_START')) == 1 and final_text(evs) == want_text,
     f'the message is {final_text(evs)!r} (want {want_text!r}: the number 5.0 re-encoded as 5, one message); events {[e["type"] for e in evs]}')
need(not of(evs, 'ACTIVITY_SNAPSHOT'), 'a message delivery has an ACTIVITY_SNAPSHOT')
msgs = messages(T_A)
last = msgs[-1]
need(last['role'] == 'assistant' and last['content'] == want_text and not last.get('kind'), f'the thread\'s last message is {last}')
usage = [e for e in of(evs, 'CUSTOM') if e.get('name') == 'idp.host/model.usage']
need(usage and all(u['value'].get('effortRequested') == 'low' and u['value'].get('effortApplied') == 'low' for u in usage), f'usage events: {[u["value"] for u in usage]}')
bs = bodies_with(MA)
need(len(bs) == 1, f'the double saw {len(bs)} requests of this run (want 1)')
b = bs[0]
rf = b.get('response_format') or {}
js = rf.get('json_schema') or {}
need(rf.get('type') == 'json_schema' and js.get('strict') is True and js.get('name'), f'response_format is {json.dumps(rf)[:300]}')
raw_schema = json.dumps(js.get('schema'))
need('maxLength' not in raw_schema, f'the provider view still has maxLength: {raw_schema}')
need('"description": "the summary"' in raw_schema, f'the provider view lost the description: {raw_schema}')
need(raw_schema.index('"summary"') < raw_schema.index('"id"'), f'the provider view changed the order of the fields: {raw_schema}')
need((b.get('chat_template_kwargs') or {}) == {'enable_thinking': True}, f'the effort low fragment is not in the request: {[k for k in b]}')
need('reasoning_effort' not in b, 'the request has reasoning_effort: local-so has an effort fragment, not the OpenAI parameter')
ok('S1a', f'{A_MSG} (provider local-so, effort low, output.delivery message) answered a model text with 5.0 as one message of the validated JSON re-encoded ({want_text}: TEXT_MESSAGE_START, one content, no activity), '
          f'stored the same text in the thread; the double was sent response_format json_schema strict with the provider view of the schema (maxLength dropped, description and field order kept) and chat_template_kwargs '
          f'enable_thinking true (effort low), no reasoning_effort; model.usage says effortRequested low, effortApplied low')

# ----------------------------------------------------------------------------------------------------------------------- (b) activity
STEP[0] = 'S1b'
MB = f'act-{R}'
T_B = f's1-b-{R}'
run_b = start(A_ACT, T_B, 'json: {"summary":"' + MB + '","id":7}')
r = wait(run_b)
need(r['status'] == 'COMPLETED', f'the activity run is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")}')
first = None
for rnd in range(2):  # the stream is replayed from the stored events
    evs = events(run_b)
    acts = of(evs, 'ACTIVITY_SNAPSHOT')
    need(len(acts) == 1, f'round {rnd}: {len(acts)} ACTIVITY_SNAPSHOT events: {[e["type"] for e in evs]}')
    a = acts[0]
    need(a.get('messageId') == f'act_{run_b}' and a.get('activityType') == 'example/plan' and a.get('replace') is True, f'the activity event is {a}')
    need(a.get('content') == {'summary': MB, 'id': 7}, f'the activity content is {a.get("content")}')
    need(not of(evs, 'TEXT_MESSAGE_START') and not of(evs, 'TEXT_MESSAGE_CONTENT'), 'an activity delivery has TEXT_MESSAGE events')
    first = first or json.dumps(evs, sort_keys=True)
    need(json.dumps(evs, sort_keys=True) == first, 'the replayed stream differs from the first read')
msgs = messages(T_B)
m = msgs[-1]
need(m.get('kind') == 'activity' and m.get('activityType') == 'example/plan' and m.get('id') == f'act_{run_b}' and m.get('role') == 'assistant'
     and m.get('content') == '{"summary":"' + MB + '","id":7}', f'the thread\'s last message is {m}')
bs = bodies_with(MB)
need(len(bs) == 1 and (bs[0].get('chat_template_kwargs') or {}) == {'enable_thinking': False}, f'the effort off fragment: {[b.get("chat_template_kwargs") for b in bs]}')
need((bs[0].get('response_format') or {}).get('type') == 'json_schema', 'the activity run was not asked with response_format json_schema')
ok('S1b', f'{A_ACT} (output.delivery activity, activityType example/plan, effort off) delivered one ACTIVITY_SNAPSHOT (messageId act_<run>, replace true, content the validated object) and no TEXT_MESSAGE; '
          f'the stream replays identically; the thread keeps a message marked kind activity with the activity type and the JSON text; the double was sent chat_template_kwargs enable_thinking false')

# ----------------------------------------------------------------------------------------------------------------------- (c) invalid output
STEP[0] = 'S1c'
ALLOWED = {'step', 'attempt', 'provider', 'model', 'stage', 'instanceLocation', 'keywordLocation'}
cases = [  # name, agent, marker, the model's text, the stage the event names
    ('fence', A_MSG, f'fnc{R}', '```json\n{"summary":"fnc' + R + '","id":5}\n```', 'parse'),
    ('toolong', A_ACT, f'long{R}xxxx', '{"summary":"long' + R + 'xxxx","id":5}', 'schema'),
    ('duplicate', A_MSG, f'dup{R}', '{"summary":"a","summary":"dup' + R + '","id":5}', 'parse'),
    ('extra', A_ACT, f'ext{R}', '{"summary":"ext' + R + '","id":5,"x":1}', 'schema'),
    ('text', A_MSG, f'nj{R}', 'plain words nj' + R, 'parse'),
]
stages = []
for name, agent, marker, text, stage in cases:
    th = f's1-c-{name}-{R}'
    rid = start(agent, th, 'json: ' + text)
    r = wait(rid)
    need(r['status'] == 'FAILED' and r.get('failureCode') == 'OUTPUT_INVALID', f'{name}: the run is {r["status"]} {r.get("failureCode")}')
    evs = events(rid)
    bad = [e for e in evs if str(e.get('type', '')).startswith(('TEXT_MESSAGE', 'ACTIVITY'))]
    need(not bad, f'{name}: content events of an answer that did not hold: {[e["type"] for e in bad]}')
    need(len(of(evs, 'RUN_ERROR')) == 1, f'{name}: {len(of(evs, "RUN_ERROR"))} RUN_ERROR events')
    inv = [e for e in of(evs, 'CUSTOM') if e.get('name') == 'idp.host/output.invalid']
    need(len(inv) >= 1, f'{name}: no idp.host/output.invalid event')
    for e in inv:
        need(set(e['value']) <= ALLOWED, f'{name}: the event carries {sorted(set(e["value"]) - ALLOWED)} besides stage and locations')
        need(e['value'].get('stage') == stage, f'{name}: the stage is {e["value"].get("stage")} (want {stage})')
    need(marker not in json.dumps(evs), f'{name}: the model\'s answer is in an event')
    # the member's own message holds the text (the double answers what the user wrote), so the thread's user message and the run's input are not the model's answer: look at the events, the assistant's messages and the other columns of the run
    held = {'run_events': count(f"SELECT count(*) FROM run_events e WHERE e.run_id = '{rid}' AND e::text LIKE '%{marker}%'"),
            'thread_messages(assistant)': count(f"SELECT count(*) FROM thread_messages m WHERE m.thread_id = '{th}' AND m.message->>'role' = 'assistant' AND m::text LIKE '%{marker}%'"),
            'run_steps': count(f"SELECT count(*) FROM run_steps s WHERE s.run_id = '{rid}' AND s::text LIKE '%{marker}%'")}
    need(not any(held.values()), f'{name}: rows of the HOST\'s database hold the model\'s answer: {held}')
    asst = [m for m in messages(th) if m['role'] == 'assistant']
    need(not asst, f'{name}: the thread keeps an assistant message of an answer that did not hold')
    if name == 'toolong':  # the provider view left maxLength out: only the HOST's validation against the full schema can have refused it
        need('maxLength' not in json.dumps(bodies_with(marker)[0].get('response_format')), 'toolong: the provider view has maxLength')
    stages.append(f'{name} -> {stage}')
ok('S1c', 'answers that did not hold (' + '; '.join(stages) + ': JSON in a code fence, a summary over the full schema\'s maxLength that the provider view had dropped, a duplicate key, an extra property, plain words) '
          'ended the run FAILED with OUTPUT_INVALID, one RUN_ERROR, no TEXT_MESSAGE or ACTIVITY event, only stage and locations in idp.host/output.invalid, no assistant message in the thread, and the model\'s text in no event, no assistant message and no run step of the HOST\'s database')

# ----------------------------------------------------------------------------------------------------------------------- (d) refusals
STEP[0] = 'S1d'
tools = [{'name': 't', 'description': 'd', 'parameters': {'type': 'object'}}]
good = 'json: {"summary":"rf-' + R + '","id":9}'
for i, (what, extra) in enumerate((('frontend tools', {'tools': tools}), ('toolExecution caller', {'forwardedProps': {'idp.host/toolExecution': 'caller'}}),
                    ('a member\'s idp.host/effort', {'forwardedProps': {'idp.host/effort': 'high'}}),
                    ('a member\'s idp.host/reasoningEffort', {'forwardedProps': {'idp.host/reasoningEffort': 'high'}}))):
    start(A_ACT, f's1-d-{i}-{R}', good, extra, code=422)
EFF = start(A_ACT, f's1-d-own-{R}', good, {'forwardedProps': {'effort': 'high'}})  # the caller's own key: not ours, not read
wait(EFF)
for b in bodies_with(f'rf-{R}'):
    need('"high"' not in json.dumps(b), 'a member\'s effort reached the provider')


def refused(name, d, codes=(409, 422)):
    """The definition is refused when the draft is made or when the release is compiled: either is a refusal; the agent must not become a release."""
    st, js = call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d})
    if st in codes:
        return f'draft {st}'
    need(st == 201, f'{name}: draft HTTP {st} {json.dumps(js)[:200]}')
    st, js = call('POST', f'/api/v1/agents/{name}/releases', HA)
    need(st in codes, f'{name}: the release was not refused: HTTP {st} {json.dumps(js)[:200]}')
    return f'release {st}'


web = {'gateway': 'edge', 'allow': ['web__web_search']}
r1 = refused(f's1-tools-{R}', definition('message', 'low', {'tools': web}))
d_eff = definition('message', 'low')
d_eff.pop('output')
d_eff['tools'] = web
r2 = refused(f's1-efftools-{R}', d_eff)
parent = {'instructions': 'Delegate.', 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {},
          'subagents': [{'name': A_MSG, 'description': 'does the plan'}]}
r3 = refused(f's1-parent-{R}', parent, codes=(409,))
a2a = {'jsonrpc': '2.0', 'id': '1', 'method': 'message/send', 'params': {'message': {'kind': 'message', 'role': 'user', 'messageId': f'a2a-{R}', 'contextId': f's1-a2a-{R}',
                                                                              'parts': [{'kind': 'text', 'text': good}]}}}
st, res = call('POST', f'/a2a/agents/{A_ACT}', DAVE, a2a)
need(st == 200 and res and res.get('error'), f'an activity agent over A2A: HTTP {st} {json.dumps(res)[:200]}')
ok('S1d', f'refused: a run of the activity agent with frontend tools, with toolExecution caller, with a member\'s idp.host/effort or idp.host/reasoningEffort (422 each; the caller\'s own `effort` key is kept and not read: '
          f'no request carried "high"); a release with output and tools ({r1}), with model.effort and tools ({r2}), a structured agent as a sub-agent ({r3}); an activity agent over A2A (JSON-RPC error)')

# ----------------------------------------------------------------------------------------------------------------------- (e) deletion
STEP[0] = 'S1e'
for th, run_id, kind in ((T_B, run_b, 'activity'), (T_A, f'r-{T_A}', 'message')):
    need(count(f"SELECT count(*) FROM thread_messages WHERE thread_id = '{th}'") >= 2, f'{kind}: the thread has no messages to delete')
    if kind == 'activity':
        need(count(f"SELECT count(*) FROM run_events WHERE run_id = '{run_id}' AND type = 'ACTIVITY_SNAPSHOT'") == 1, 'the activity event is not stored')
    st, js = call('DELETE', f'/v1/threads/{th}', DAVE)
    need(st == 204, f'{kind}: DELETE thread HTTP {st} {json.dumps(js)[:200]}')
    n = count(f"SELECT count(*) FROM run_events WHERE run_id = '{run_id}'") + count(f"SELECT count(*) FROM thread_messages WHERE thread_id = '{th}'") \
        + count(f"SELECT count(*) FROM run_events e WHERE e::text LIKE '%{MB if kind == 'activity' else MA}%'")
    need(n == 0, f'{kind}: {n} rows of the deleted conversation are left')
ok('S1e', 'dave deleted the conversation of the activity run and the one of the message run (DELETE /v1/threads, H6): no run_events row (the ACTIVITY_SNAPSHOT included), no thread message and no row that holds the answer\'s text is left')
