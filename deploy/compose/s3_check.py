"""PATH S3 (HOST's surface result handler; idp-host ADR-0001 D297-D310, contract idp.telos.host 1.20.0; docs/adr/host-surface-handler-design.md section 4).

    python3 -I deploy/compose/s3_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_s3.sh. Every step prints `ID<TAB>what it proved` (path_s3.sh turns each into the PASS line of that id); the first failure prints `FAIL: PATH S3x ...` to stderr
and exits 1.

The model is the model double (provider `local`): its `json: <text>` flow answers with exactly <text>, so a step chooses the component graph and the data requests the "model" writes. The data tool is
deploy/compose/datatool_double.py, behind the gateway as fin__shipment_profit (in the HOST's gateways[].dataTools) and fin__shipment_profit_unlisted (not there). The numbers below are worked out here, from
the double's six shipments, and not asked from the double.
"""
import base64
import hashlib
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.parse

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, R, T, CATALOG = CFG['host'], CFG['r'], CFG['tokens'], CFG['catalog']
MINOR_DIGITS = json.load(open(CFG['currencies'], encoding='utf-8'))['minorDigits']   # EII's table (the copy in idp-host)
STEP = ['S3']
TOOL, UNLISTED = 'fin__shipment_profit', 'fin__shipment_profit_unlisted'
ENDPOINT = 'http://datatool:8591/mcp'
LEGAL_ENTITY = 'LE-S3-' + R
FETCH_WORDS = 'the data for this view could not be loaded'
SOURCE_WORDS = 'a data source of this view cannot be used on this host'

# lossOnly true, order profit_asc, limit 3: the three biggest losses (S3Q-1003, -1001, -1004), the totals of those rows, the target of 22 (the Spec's default)
ROWS = [{'id': 'S3Q-1003', 'route': 'NGB-RTM-Q3', 'revenueCents': 18774533, 'costCents': 27660947},
        {'id': 'S3Q-1001', 'route': 'PVG-HAM-Q1', 'revenueCents': 41337219, 'costCents': 45912883},
        {'id': 'S3Q-1004', 'route': 'TAO-DXB-Q4', 'revenueCents': 55019861, 'costCents': 58131277}]
DATA = {'revenueCents': 115131613, 'costCents': 131705107, 'profitCents': -16573494, 'marginPct': -14.3953, 'targetPct': 22,
        'requiredRevenueCents': 168852702, 'gapCents': 53721089, 'shipments': ROWS}
# what would show that data reached a place it must not: every identifier, route and amount of the six shipments and of the totals above
SECRETS = ['S3Q-100', '-Q1', '-Q2', '-Q3', '-Q4', '-Q5', '-Q6', '41337219', '45912883', '72553907', '61204111', '18774533', '27660947', '55019861', '58131277', '10912347', '12083551',
           '33445669', '29871013', '115131613', '131705107', '16573494', '-14.3953', '168852702', '53721089']


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def claims(token):
    p = token.split('.')[1]
    return json.loads(base64.urlsafe_b64decode(p + '=' * (-len(p) % 4)))


HA, HP, DAVE = T['hostadmin'], T['hostapprover'], T['dave']
ME = claims(DAVE)


def call(method, path, token=None, body=None, headers=None, base=None, timeout=60):
    u = urllib.parse.urlparse(base or HOST)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {'Authorization': 'Bearer ' + token} if token else {}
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


def tool_calls():
    return want(200, call('GET', '/_test/calls', base=CFG['datatool']), 'the data tool\'s call log')


def switch(fail_mode, marker=None):
    want(200, call('POST', '/_test/config', base=CFG['datatool'], body={'fail': fail_mode, 'marker': marker}), 'the data tool\'s switches')


def surface(tool=TOOL, **over):
    out = {'format': 'json', 'delivery': 'activity',
           'surface': {'catalog': CATALOG, 'spec': 'profit-lab', 'currency': 'CNY', 'sources': {'shipment_profit': {'tool': tool}}, 'session': {'legalEntity': LEGAL_ENTITY}}}
    out.update(over)
    return out


def definition(output, allow=()):
    return {'instructions': 'Lay out the profit of the shipments.', 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {'gateway': 'edge', 'allow': list(allow)},
            'confirmation': {'default': 'auto'}, 'limits': {}, 'output': output}


def publish(name, d):
    want(201, call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d}), f'agent {name}')
    rel = want(201, call('POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')
    want(200, call('POST', f'/api/v1/releases/{rel["releaseId"]}/approve', HP), f'approval of {name}')
    return rel


def refused(name, d):
    """422 when the draft is made or when the release is compiled."""
    st, js = call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d})
    if st == 201:
        st, js = call('POST', f'/api/v1/agents/{name}/releases', HA)
        where = 'release'
    else:
        where = 'draft'
    need(st == 422, f'{name}: not refused with 422: {where} HTTP {st} {json.dumps(js, ensure_ascii=False)[:300]}')
    return where


# the component graph: every path of the Spec that the catalog can show. {"@path": p} is all a model writes of the data
def graph(marker, without=()):
    nodes = [{'id': 'margin', 'component': 'MarginMetric', 'label': '毛利率', 'value': {'@path': '/marginPct'}},
             {'id': 'target', 'component': 'MarginSlider', 'label': '目标', 'value': {'@path': '/targetPct'}},
             {'id': 'required', 'component': 'MoneyMetric', 'label': '目标收入', 'value': {'@path': '/requiredRevenueCents'}},
             {'id': 'gap', 'component': 'MoneyMetric', 'label': '差额', 'value': {'@path': '/gapCents'}},
             {'id': 'rev', 'component': 'MoneyMetric', 'label': '收入 ' + marker, 'value': {'@path': '/revenueCents'}},
             {'id': 'cost', 'component': 'MoneyMetric', 'label': '成本', 'value': {'@path': '/costCents'}},
             {'id': 'profit', 'component': 'MoneyMetric', 'label': '毛利', 'value': {'@path': '/profitCents'}},
             {'id': 'table', 'component': 'ShipmentTable', 'label': '运单明细', 'rows': {'@path': '/shipments'}, 'filter': 'all'}]
    nodes = [n for n in nodes if n['id'] not in without]
    return [{'id': 'root', 'component': 'Column', 'children': [n['id'] for n in nodes]}] + nodes


def request(params=None, bind=('/shipments', '/profitCents')):
    p = {'target': None, 'limit': None, 'order': None, 'lossOnly': None, 'jobId': None}
    p.update(params or {})
    return {'id': 'q1', 'source': 'shipment_profit', 'params': p, 'bind': list(bind)}


def answer(nodes, requests):
    return 'json: ' + json.dumps({'components': nodes, 'dataRequests': requests}, ensure_ascii=False, separators=(',', ':'))


def start(agent, thread, text):
    run = f'r-{thread}'
    body = {'threadId': thread, 'runId': run, 'messages': [{'id': 'm-' + run, 'role': 'user', 'content': text}], 'tools': [], 'context': []}
    js = want(202, call('POST', f'/v1/agents/{agent}/runs', DAVE, body, {'Idempotency-Key': 'k-' + run}), f'run {run}')
    return (js or {}).get('runId', run)


def wait(run):
    t0 = time.time()
    while True:
        st, js = call('GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: {st}')
        if js['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            return js
        need(time.time() - t0 < 60, f'the run {run} is {js["status"]} after 60 s')
        time.sleep(0.5)


def events(run):
    got = want(200, call('GET', f'/v1/runs/{run}/events?limit=500', DAVE), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def of(evs, typ, name=None):
    return [e for e in evs if e.get('type') == typ and (name is None or e.get('name') == name)]


def messages(thread):
    return want(200, call('GET', f'/v1/threads/{thread}/messages', DAVE), f'messages of {thread}')['messages']


def logs(which):
    out = subprocess.run(CFG['logs'][which], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'the {which} log could not be read: {out.stderr[:200]}')
    return out.stdout + out.stderr


def bodies_with(marker):
    """The request bodies the model double logged that carry the marker (a word of the answer the member's message scripts)."""
    lines = [l.split('request-body ', 1)[1] for l in logs('model').splitlines() if 'request-body ' in l]
    need(lines, 'the model double logged no `request-body` line')
    return [json.loads(l) for l in lines if marker in l]


def leaked(text):
    return [s for s in SECRETS if s in text]


def dump(x):
    return json.dumps(x, ensure_ascii=False)


# ----------------------------------------------------------------------------------------------------------------------- (a) compile
STEP[0] = 'S3a'
need(re.match(r'^https://', CATALOG), f'the catalog id of the EII copy is {CATALOG!r}')
need('CNY' in MINOR_DIGITS and 'HUF' not in MINOR_DIGITS, 'EII\'s currency table has changed: this path uses CNY as a currency in it and HUF as one outside it')
switch(None)
AGENT = f's3-{R}'
rel = publish(AGENT, definition(surface()))
AGENT_UNLISTED = f's3-unlisted-{R}'
publish(AGENT_UNLISTED, definition(surface(UNLISTED)))
refusals = []
for name, d in (('activitytype', definition(surface(activityType='example/plan'))),
                ('schema', definition(surface(schema={'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False}))),
                ('allow', definition(surface(), allow=[TOOL])),
                ('nosource', definition(surface(surface={'catalog': CATALOG, 'spec': 'profit-lab', 'currency': 'CNY', 'sources': {}}))),
                ('catalog', definition(surface(surface={'catalog': CATALOG + '-other', 'spec': 'profit-lab', 'currency': 'CNY', 'sources': {'shipment_profit': {'tool': TOOL}}}))),
                ('currency', definition(surface(surface={'catalog': CATALOG, 'spec': 'profit-lab', 'currency': 'HUF', 'sources': {'shipment_profit': {'tool': TOOL}}})))):
    refusals.append(f'{name} ({refused(f"s3-bad-{name}-{R}", d)})')
ok('S3a', f'a surface release compiled and was approved (catalog {CATALOG} of the EII copy, spec profit-lab, currency CNY, shipment_profit -> {TOOL}, session legalEntity); refused with 422: '
          f'activityType written, schema written, tools.allow not empty, the source missing, another catalog id, a currency outside EII\'s table (HUF): {", ".join(refusals)}')

# ----------------------------------------------------------------------------------------------------------------------- (b) the surface
STEP[0] = 'S3b'
MARK = f'mk{R}b'
THREAD = f's3-b-{R}'
NODES = graph(MARK)
before = len(tool_calls())
run_b = start(AGENT, THREAD, answer(NODES, [request({'limit': 3, 'order': 'profit_asc', 'lossOnly': True})]))
r = wait(run_b)
need(r['status'] == 'COMPLETED', f'the run is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")}')
evs = events(run_b)
need(len(of(evs, 'RUN_FINISHED')) == 1 and not of(evs, 'RUN_ERROR'), f'events: {[e["type"] for e in evs]}')
need(not of(evs, 'TEXT_MESSAGE_START') and not of(evs, 'TEXT_MESSAGE_CONTENT'), 'a surface run has TEXT_MESSAGE events')
acts = of(evs, 'ACTIVITY_SNAPSHOT')
need(len(acts) == 1, f'{len(acts)} ACTIVITY_SNAPSHOT events (want the surface alone, no generic snapshot): {dump(acts)[:400]}')
a = acts[0]
surface_id = 'eii_' + hashlib.sha256((ME['tenant_id'] + '\x00' + run_b).encode()).hexdigest()[:32]
need(a.get('activityType') == 'a2ui-surface' and a.get('messageId') == surface_id and a.get('replace') is True, f'the snapshot is {dump(a)[:300]} (want messageId {surface_id})')
content = a['content']
need(set(content) == {'a2ui_operations', 'currency', 'minorDigits'}, f'the snapshot\'s content has the keys {sorted(content)} (want a2ui_operations, currency, minorDigits and no other)')
need(content['currency'] == 'CNY' and type(content['minorDigits']) is int and content['minorDigits'] == MINOR_DIGITS['CNY'],
     f'the snapshot names {content["currency"]!r} with minorDigits {content["minorDigits"]!r} (want CNY with {MINOR_DIGITS["CNY"]}, as EII\'s table says)')
content_digits, ops = content['minorDigits'], content['a2ui_operations']
need(len(ops) == 3 and ops[0]['createSurface'] == {'surfaceId': surface_id, 'catalogId': CATALOG}, f'createSurface: {dump(ops)[:300]}')
model = ops[1]['updateDataModel']
need(model['path'] == '/' and model['value'] == DATA, f'the data model is {dump(model)} (want {dump(DATA)})')
need(ops[2]['updateComponents'] == {'surfaceId': surface_id, 'components': NODES}, f'updateComponents differs from the graph the model wrote: {dump(ops[2])[:300]}')
bound = of(evs, 'CUSTOM', 'idp.host/surface.bound')
need(len(bound) == 1, f'{len(bound)} idp.host/surface.bound events')
v = bound[0]['value']
need(set(v) == {'sources', 'ms'} and v['sources'] == [{'source': 'shipment_profit', 'rows': 1,
     'params': {'target': 'default', 'limit': 'model', 'order': 'model', 'lossOnly': 'model', 'legalEntity': 'session'}}], f'surface.bound is {dump(v)}')
said = dump({'name': bound[0]['name'], 'sources': v['sources']})
need(not leaked(said) and not [p for p in ('profit_asc', LEGAL_ENTITY, 'true') if p in said], f'surface.bound carries a data or parameter value: {said}')
ok('S3b', f'dave\'s run (lossOnly true, order profit_asc, limit 3) completed with exactly one ACTIVITY_SNAPSHOT a2ui-surface ({surface_id}, no generic snapshot, no text; content exactly a2ui_operations, currency CNY, minorDigits {content_digits}) whose data model equals the data tool\'s rows '
          f'S3Q-1003, -1001, -1004 and their totals (revenue {DATA["revenueCents"]}, cost {DATA["costCents"]}, profit {DATA["profitCents"]}, margin {DATA["marginPct"]}, gap {DATA["gapCents"]}), one surface.bound with '
          f'names, origins and a row count only')

# ----------------------------------------------------------------------------------------------------------------------- (c) nothing anywhere else
STEP[0] = 'S3c'
msgs = messages(THREAD)
last = msgs[-1]
need(last.get('role') == 'assistant' and last.get('kind') == 'activity' and last.get('activityType') == 'a2ui-surface' and last.get('id') == f'act_{run_b}', f'the thread\'s last message is {dump(last)[:300]}')
need(json.loads(last['content'])['components'] == NODES, 'the thread\'s activity message does not hold the graph the model wrote')
need(not leaked(dump(msgs)) and LEGAL_ENTITY not in dump(msgs), f'the thread messages hold data: {leaked(dump(msgs))}')
rest = dump([e for e in evs if e.get('type') != 'ACTIVITY_SNAPSHOT'])
need(not leaked(rest), f'an event other than the snapshot holds data: {leaked(rest)}')
bs = bodies_with(MARK)
need(len(bs) == 1, f'the model double saw {len(bs)} requests of this run (want 1)')
b = dump(bs[0])
need(not bs[0].get('tools') and TOOL not in b, f'the model was offered tools: {dump(bs[0].get("tools"))[:200]}')
need(not leaked(b) and LEGAL_ENTITY not in b, f'the model request holds data or the session parameter: {leaked(b)}')
made = tool_calls()[before:]
need(len(made) == 1, f'the data tool was called {len(made)} times (want 1): {dump(made)[:400]}')
c = made[0]
want_args = {'target': 22, 'limit': 3, 'order': 'profit_asc', 'lossOnly': True, 'legalEntity': LEGAL_ENTITY}
need(c['tool'] == 'shipment_profit' and c['arguments'] == want_args, f'the call is {c["tool"]} {dump(c["arguments"])} (want {dump(want_args)})')
who, cl = c.get('caller') or {}, c.get('claims') or {}
need(who.get('subject') == ME['sub'] and who.get('tenant') == ME['tenant_id'] and who.get('client') == 'idp-host', f'the caller the gateway stated is {dump(who)} (want dave {ME["sub"]} through idp-host)')
need(cl.get('sub') == ME['sub'] and cl.get('tenant_id') == ME['tenant_id'] and cl.get('aud') == ENDPOINT, f'the caller assertion\'s claims are {dump(cl)}')
need(not leaked(logs('host')), f'the HOST\'s log holds data: {leaked(logs("host"))}')
ok('S3c', 'the thread\'s activity message holds the graph and no data value; no other event, the HOST\'s log and the one request the model double saw (no tools, not the session\'s legalEntity) hold none; '
          f'the data tool was called once with the checked parameters {dump(want_args)} by dave ({ME["sub"]}) through idp-host, in the gateway\'s caller and its assertion\'s claims')

# ----------------------------------------------------------------------------------------------------------------------- (d) outside the Spec
STEP[0] = 'S3d'
cases = [  # name, graph, request, stage, kind
    ('an undeclared parameter', graph, request({'warehouse': 'W1'}), 'graph', None),
    ('the session-only parameter', graph, request({'legalEntity': 'OTHER'}), 'graph', None),
    ('a binding of a path the graph does not show', lambda m: graph(m, without=('gap',)), request(bind=('/gapCents',)), 'bind', 'bad_request'),
]
before = len(tool_calls())
for i, (name, make, req, stage, kind) in enumerate(cases):
    mark = f'mk{R}d{i}'
    th = f's3-d{i}-{R}'
    rid = start(AGENT, th, answer(make(mark), [req]))
    r = wait(rid)
    need(r['status'] == 'FAILED' and r.get('failureCode') == 'OUTPUT_INVALID', f'{name}: the run is {r["status"]} {r.get("failureCode")}')
    evs = events(rid)
    need(not of(evs, 'ACTIVITY_SNAPSHOT'), f'{name}: a snapshot was sent')
    inv = of(evs, 'CUSTOM', 'idp.host/output.invalid')
    need(inv and all(e['value'].get('stage') == stage and e['value'].get('kind') == kind for e in inv), f'{name}: output.invalid is {dump([e["value"] for e in inv])} (want stage {stage}, kind {kind})')
    need(len(tool_calls()) == before, f'{name}: the data tool was called')
ok('S3d', 'an answer that names an undeclared parameter or the session-only legalEntity (output.invalid stage graph), or binds a path its graph does not show (stage bind, kind bad_request), ended the run FAILED '
          'with OUTPUT_INVALID, no snapshot, and the data tool\'s call log did not grow')

# ----------------------------------------------------------------------------------------------------------------------- (e) failures
STEP[0] = 'S3e'
try:
    for mode, what in (('tool', 'a result with isError'), ('rpc', 'a JSON-RPC error'), ('schema', 'a structuredContent that breaks the outputSchema')):
        marker = f'UPSTREAMSECRET-{mode}-{R}'
        switch(mode, marker)
        before = len(tool_calls())
        th = f's3-e-{mode}-{R}'
        rid = start(AGENT, th, answer(graph(f'mk{R}e{mode}'), []))
        r = wait(rid)
        need(r['status'] == 'FAILED' and r.get('failureCode') == 'surface.fetch_failed' and r.get('failureMessage') == FETCH_WORDS,
             f'{what}: the run is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")!r}')
        evs = events(rid)
        errs = of(evs, 'RUN_ERROR')
        need(len(errs) == 1 and errs[0].get('code') == 'surface.fetch_failed' and errs[0].get('message') == FETCH_WORDS, f'{what}: RUN_ERROR is {dump(errs)}')
        need(not of(evs, 'ACTIVITY_SNAPSHOT'), f'{what}: a snapshot was sent')
        msgs = messages(th)
        need(not [m for m in msgs if m['role'] == 'assistant'], f'{what}: the thread keeps an assistant message')
        need(len(tool_calls()) == before + 1, f'{what}: the data tool was called {len(tool_calls()) - before} times (want 1)')
        seen = dump(evs) + dump(msgs) + dump(r) + logs('host')
        need(marker not in seen, f'{what}: the upstream\'s text is in an event, a message, the run or the HOST\'s log')
finally:
    switch(None)
ok('S3e', f'a result with isError, a JSON-RPC error and a structuredContent that breaks its outputSchema each ended the run FAILED with surface.fetch_failed and "{FETCH_WORDS}", one call each, no snapshot, '
          'and the upstream\'s marker text in no event, no thread message, not in the run and not in the HOST\'s log')

# ----------------------------------------------------------------------------------------------------------------------- (f) the operator's switch
STEP[0] = 'S3f'
before = len(tool_calls())
MARK_F = f'mk{R}f'
rid = start(AGENT_UNLISTED, f's3-f-{R}', answer(graph(MARK_F), []))
r = wait(rid)
need(r['status'] == 'FAILED' and r.get('failureCode') == 'surface.source_unusable' and r.get('failureMessage') == SOURCE_WORDS,
     f'the run is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")!r}')
need(not of(events(rid), 'ACTIVITY_SNAPSHOT'), 'a snapshot was sent')
need(not bodies_with(MARK_F), 'the model double was called')
need(len(tool_calls()) == before, 'the data tool was called')
need('not_in_data_tools' in logs('host'), 'the HOST\'s log does not say not_in_data_tools: the tool was refused for another reason (is it listed at the gateway?)')
ok('S3f', f'the release wired to {UNLISTED} (listed and granted at the gateway, read-only, the same definition, but not in gateways[].dataTools) ended surface.source_unusable (not_in_data_tools) without a '
          'request to the model or a call of the tool')
