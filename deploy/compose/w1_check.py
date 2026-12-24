"""PATH W1 (a member's message to a run in progress; idp-host ADR-0001 D400 to D406, idp-workspace D120 to D122; docs/adr/host-steering-delegation-design.md section 1).

    python3 -I deploy/compose/w1_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_w1.sh: tokens, addresses, the random suffix, the psql and log commands, the tool that asks for a confirmation, the names of the agents and the app. Every step prints `ID<TAB>what it
proved`; the first failure prints `FAIL: PATH W1x ...` to stderr and exits 1. The page (W1g) is deploy/compose/browser_steering.mjs, which uses the agent and the app this script makes.

The model is the double (provider `local`): `call:` and `loop:` make it call a tool, any other last message of a user is answered "Echo: ...", and it answers 400, like the real API, to a request in which a tool call has no answer.
What a model read is taken from its `request-body` log. The tool is the data tool double's (read-only, no quota, no sandbox); whether a call was really made is read from that double's own log of calls. The member is erin; dave is
the other member, hostadmin the HOST's administrator, alice the workspace's. Every conversation made here is deleted at the end (W1h).
"""
import http.client
import json
import random
import subprocess
import sys
import threading
import time
import urllib.parse

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, WS, R, T, TOOL = CFG['host'], CFG['ws'], CFG['r'], CFG['tokens'], CFG['tool']
STEP = ['W1']
ERIN, DAVE, HA, HP, ALICE = T['erin'], T['dave'], T['hostadmin'], T['hostapprover'], T['alice']
SPACE = '/v1/workspaces/us-ops'
ENDED = ('COMPLETED', 'FAILED', 'CANCELED')
FILLER = 'No result: this call was never answered.'


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def dump(v, n=600):
    return json.dumps(v, ensure_ascii=False)[:n]


def call(method, path, token, body=None, headers=None, base=None):
    u = urllib.parse.urlparse(base or HOST)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    h = {'Authorization': 'Bearer ' + token, **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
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
    need(status == code, f'{what}: HTTP {status} (want {code}): {dump(js, 300)}')
    return js


def refused(got, status, code, what, words=''):
    """an answer of the error shape with this code: `words` must be in its message"""
    st, js = got
    e = (js or {}).get('error') or {}
    need(st == status and e.get('code') == code and words in (e.get('message') or ''), f'{what}: HTTP {st} {dump(js, 300)} (want {status} {code}{": " + words if words else ""})')


def until(seconds, what, probe):
    """probe() until it gives something, at most `seconds`; probe returns (value or None, what it saw)"""
    t0, value, saw = time.time(), None, None
    while time.time() - t0 < seconds:
        value, saw = probe()
        if value is not None:
            return value
        time.sleep(0.2)
    fail(f'{what}: not within {seconds} s; last seen: {saw}')


def sql(db, q):
    out = subprocess.run(CFG['psql'] + [CFG['db'][db], '-Atc', q], capture_output=True, text=True, timeout=60)
    need(out.returncode == 0, f'psql failed: {out.stderr[:200]}')
    return out.stdout.strip()


def log_of(name):
    out = subprocess.run(CFG['logs'][name], capture_output=True, text=True, errors='replace', timeout=60)
    need(out.returncode == 0, f'the log of {name} could not be read: {out.stderr[:200]}')
    return out.stdout + out.stderr


def requests(marker):
    """the requests to the model that carry the marker, in order"""
    lines = [l.split('request-body ', 1)[1] for l in log_of('model').splitlines() if 'request-body ' in l]
    need(lines, 'the model double logged no `request-body` line (FAKEMODEL_LOG_BODIES=1 of the service fakemodel)')
    return [json.loads(l) for l in lines if marker in l]


def tool_ran(marker):
    """how many calls of the data tool double carry the marker"""
    u = urllib.parse.urlparse(CFG['datatool'])
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    conn.request('GET', '/_test/calls')
    got = json.loads(conn.getresponse().read())
    conn.close()
    return sum(1 for c in got if marker in json.dumps(c))


# ----------------------------------------------------------------------------------------------------------------------- what the steps are made of
def agent(name, extra):
    d = {'instructions': 'Answer.', 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {'gateway': 'edge', 'allow': [TOOL]}, 'confirmation': {'default': 'auto'}, 'limits': {}, **extra}
    want(201, call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d}), f'agent {name}')
    rel = want(201, call('POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')
    want(200, call('POST', f'/api/v1/releases/{rel["releaseId"]}/approve', HP), f'approval of {name}')


THREADS, RUNS = [], []   # what is deleted at the end: (thread, made through the Workspace)


def start(name, key, text, thread=None):
    """erin's run of an agent, asked of the HOST"""
    rid = f'w1-{key}-{R}'
    thread = thread or 't-' + rid
    js = want(202, call('POST', f'/v1/agents/{name}/runs', ERIN, {'threadId': thread, 'runId': rid, 'messages': [{'id': 'm-' + rid, 'role': 'user', 'content': text}], 'tools': [], 'context': []},
                        {'Idempotency-Key': 'k-' + rid}), f'run {rid}')
    if (thread, False) not in THREADS:
        THREADS.append((thread, False))
    RUNS.append(js.get('runId', rid))
    return RUNS[-1], thread


def invoke(text):
    """erin's run of the app's action, asked of the Workspace: it has an item in the inbox"""
    res = want(201, call('POST', f'{SPACE}/actions/invoke', ERIN, {'app': CFG['app'], 'action': 'ask', 'input': {'message': text}}, base=WS), 'the action of the app')['result']
    THREADS.append((res['threadId'], True))
    RUNS.append(res['id'])
    return res['id'], res['threadId']


def run(rid):
    return want(200, call('GET', f'/v1/runs/{rid}', ERIN), f'run {rid}')


def reach(rid, states, seconds=40):
    def probe():
        r = run(rid)
        need(r['status'] in states or r['status'] not in ENDED, f'the run {rid} is {how(r)} (want {" or ".join(states)})')
        return (r if r['status'] in states else None), r['status']
    return until(seconds, f'the run {rid} to be {" or ".join(states)}', probe)


def how(r):
    return f'{r["status"]} {r.get("failureCode") or ""} {r.get("failureMessage") or ""}'.strip()


def events(rid, name=None):
    evs = [e.get('event', e) for e in want(200, call('GET', f'/v1/runs/{rid}/events?limit=500', ERIN), f'events of {rid}')['events']]
    return [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == name] if name else evs


def thread_of(thread):
    return want(200, call('GET', f'/v1/threads/{thread}/messages', ERIN), f'the thread {thread}')['messages']


def pending(rid):
    """the one call of the run that waits for its owner"""
    reach(rid, ('AWAITING_INPUT',))
    cs = want(200, call('GET', f'/v1/runs/{rid}/tool-calls', ERIN), f'the calls of {rid}')['toolCalls'] or []
    need(len(cs) == 1 and cs[0]['state'] == 'PENDING_CONFIRMATION', f'the calls of the waiting run are {dump(cs)} (want one, PENDING_CONFIRMATION)')
    return cs[0]


def confirm(rid, c):
    want(200, call('POST', f'/v1/runs/{rid}/tool-calls/{c["toolCallId"]}/decide', ERIN, {'decision': 'confirm'}), 'the confirmation')


def say(rid, key, text, token=None):
    return call('POST', f'/v1/runs/{rid}/messages', token or ERIN, {'content': text}, {'Idempotency-Key': key})


def ask_tool(marker):
    return f'call: {TOOL} ' + json.dumps({'target': 7, 'jobId': marker})


ASK, FREE, LEAD, FORM = CFG['agent'], f'w1-free-{R}', f'w1-lead-{R}', f'w1-form-{R}'
agent(ASK, {'confirmation': {'default': 'auto', 'tools': {TOOL: 'confirm'}}})
agent(FREE, {'limits': {'maxSteps': 60}})
agent(LEAD, {'subagents': [{'name': ASK, 'description': 'asks the tool'}]})
agent(FORM, {'model': {'provider': 'local-so', 'model': 'fake-1', 'effort': 'off'}, 'tools': {'allow': []},
             'output': {'format': 'json', 'delivery': 'message', 'schema': {'type': 'object', 'properties': {'n': {'type': 'integer'}}, 'required': ['n'], 'additionalProperties': False}}})
want(201, call('POST', '/api/v1/apps', ALICE, {'schemaVersion': 'idp.workspace.app/v1', 'name': CFG['app'], 'version': '1.0.0', 'title': CFG['appTitle'], 'publisher': 'IDP', 'capabilities': [], 'actions': [
    {'name': 'ask', 'title': CFG['actionTitle'], 'target': {'kind': 'host.run', 'agent': ASK},
     'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}, base=WS), 'the app')
want(201, call('PUT', f'/api/v1/workspaces/us-ops/installations/{CFG["app"]}', ALICE, {'version': '1.0.0'}, base=WS), 'the app\'s installation')
for who in ('erin', 'dave'):
    want(200, call('PUT', f'/api/v1/workspaces/us-ops/members/{who}', ALICE, {'roles': []}, base=WS), f'{who} in us-ops')

# ----------------------------------------------------------------------------------------------------------------------- (a) a message to a run that waits for a confirmation; (b) somebody else's
# (a) is red when: the message is refused or taken twice; it answers, cancels or changes the call, or wakes the run (the tool runs, the model is asked) before the member decided; the inbox item says that the run is running while it
# waits; the words are missing from the next request, stand before the call's result, or are not marked in the thread and the events; a repeat after the delivery is taken as a new message.
# (b) is red when: another member or the administrator is let in, can tell the run from one that does not exist, or leaves a trace in the run (a row, an event, a word in the thread or in the model's request).
STEP[0] = 'W1a'
CALL, WORDS, KEY = f'w1-job-{R}', f'only the rail shipments please {R}', f'w1-key-{R}'
rid, thread = invoke(ask_tool(CALL))
c = pending(rid)


def item():
    got = sql('workspace', f"SELECT version || ' ' || title FROM inbox_items WHERE producer = 'idp-workspace' AND external_ref = 'run:{rid}'")
    version, _, title = got.partition(' ')
    return version, title


waiting = until(20, 'the inbox item of the waiting run to say so', lambda: (lambda i: (i if i[1].endswith(' — awaiting confirmation') else None, i))(item()))
first = want(202, say(rid, KEY, WORDS), 'the message to the waiting run')
need(sorted(first) == ['createdAt', 'messageId', 'runId', 'state'] and first['state'] == 'waiting' and first['runId'] == rid, f'the answer to the message is {dump(first)} (want messageId, runId, state waiting, createdAt)')
again = want(200, say(rid, KEY, WORDS), 'the same message again')
need(again['messageId'] == first['messageId'] and again['state'] == 'waiting', f'the repeat is {dump(again)} (want the message {first["messageId"]}, waiting)')
refused(say(rid, KEY, WORDS + '!'), 409, 'CONFLICT', 'another message with the same key')

STEP[0] = 'W1b'
ALIEN = f'w1-stranger-{R}'
seen = len(events(rid))
nobody = say(f'w1-none-{R}', 'k1', ALIEN)
need(nobody[0] == 404, f'a message to a run that does not exist: HTTP {nobody[0]}')
for who, token in (('dave', DAVE), ('hostadmin', HA)):
    got = say(rid, f'{ALIEN}-{who}', f'{ALIEN} says {who}', token)
    refused(got, 404, 'NOT_FOUND', f'{who}\'s message to erin\'s run')
    need(dump(got[1]).replace(rid, '') == dump(nobody[1]).replace(f'w1-none-{R}', ''), f'{who} is told {dump(got[1])}, and of a run that does not exist {dump(nobody[1])}: the answer says that the run exists')
need(sql('host', f"SELECT count(*) FROM run_messages WHERE run_id = '{rid}'") == '1', 'run_messages has more than erin\'s message')
need(len(events(rid)) == seen, 'the refused messages left an event in the run')

STEP[0] = 'W1a'
for _ in range(8):   # two seconds, in which a follower of the run's events would have changed the item
    need(item() == waiting, f'the inbox item changed from {waiting} to {item()} while the run waits')
    time.sleep(0.25)
now = pending(rid)
need(now == c, f'the call changed while it waited: {dump(c)} -> {dump(now)}')
need(tool_ran(CALL) == 0 and len(requests(CALL)) == 1, f'before the confirmation the tool ran {tool_ran(CALL)} time(s) and the model was asked {len(requests(CALL))} time(s) (want 0 and 1)')
confirm(rid, c)
r = reach(rid, ENDED)
need(r['status'] == 'COMPLETED' and not r.get('undeliveredMessages'), f'the confirmed run is {how(r)}, undelivered {dump(r.get("undeliveredMessages"))}')
need(tool_ran(CALL) == 1, f'the confirmed call ran {tool_ran(CALL)} time(s) (want 1)')
bs = requests(CALL)
need(len(bs) == 2, f'the model was asked {len(bs)} times (want 2)')
read = [(m['role'], m.get('content') or '') for m in bs[1]['messages']]
at = [i for i, m in enumerate(read) if m == ('user', WORDS)]
result = [i for i, m in enumerate(read) if m[0] == 'tool']
need(len(at) == 1 and len(result) == 1 and at[0] == result[0] + 1, f'the request after the confirmation has the words at {at} and the call\'s result at {result} (want the words once, right after the result): {dump(read)}')
got, sent = events(rid, 'idp.host/message.delivered'), events(rid, 'idp.host/message.received')
need([(e['messageId'], e['content']) for e in sent] == [(first['messageId'], WORDS)], f'message.received is {dump(sent)}')
need(got == [{'messageId': first['messageId'], 'step': 2}], f'message.delivered is {dump(got)} (want the message at step 2, whose request has it)')
said = [m for m in thread_of(thread) if m.get('kind') == 'interjection']
need([(m['role'], m['id'], m['content']) for m in said] == [('user', first['messageId'], WORDS)], f'the interjections of the thread are {dump(said)} (want erin\'s, once)')
late = want(200, say(rid, KEY, WORDS), 'the same message after the run')
need((late['messageId'], late['state'], late.get('step')) == (first['messageId'], 'delivered', 2), f'the repeat after the run is {dump(late)} (want delivered, step 2)')
until(30, 'the inbox item of the finished run to say so', lambda: (lambda i: (i if i[1].endswith(' — finished') else None, i))(item()))
ok('W1a', 'erin\'s message to a run that waits for her confirmation: 202 waiting, 200 with the same messageId for a repeat, 409 CONFLICT for other words with the key; the call, the run and the inbox item still wait and nothing ran; after the '
          'confirmation the next model request has her words right after the call\'s result, message.delivered says step 2, the thread has them as an interjection, and a repeat says delivered')
STEP[0] = 'W1b'
need(not requests(ALIEN), 'a stranger\'s words reached the model')
need(ALIEN not in dump(thread_of(thread), 10 ** 7) and ALIEN not in dump(events(rid), 10 ** 7), 'a stranger\'s words are in the thread or the events of the run')
need(sql('host', f"SELECT count(*) FROM run_messages WHERE content LIKE '%{ALIEN}%'") == '0', 'a stranger\'s words are in run_messages')
ok('W1b', 'dave and the HOST\'s administrator get the 404 of a run that does not exist for a message to erin\'s waiting run; no row, no event, nothing in the thread and nothing in what the model then read')

# ----------------------------------------------------------------------------------------------------------------------- (c) a message to a run that ended, and one that comes as it ends
# Red when: a run that ended takes a message; a message that was answered 202 is neither delivered nor given back (lost), is both, or is delivered twice; one that was refused is stored; "delivered at step n" is said of a message that
# is not in the request of step n; a run that has its answer ends although a message waits for it. Each round sends messages from two sides, a little apart, for as long as the run takes them, and the run ends in the middle of that, in one of three ways: `answer` (every message is answered, and the
# run ends at the first answer that finds none waiting), `limit` (the model goes on calling the tool, to the last step the release allows), `stop` (the member stops it right after one more message).
STEP[0] = 'W1c'
refused(say(rid, f'{KEY}-late', 'too late'), 409, 'RUN_ENDED', 'a message to a run that ended')
SHORT = f'w1-short-{R}'
agent(SHORT, {'limits': {'maxSteps': 4}})
tally = {'delivered': 0, 'undelivered': 0, 'RUN_ENDED': 0, 'RUN_ENDING': 0, 'MESSAGE_LIMIT': 0}


def race(i, end):
    mark = f'w1-race{i}-{R}'
    rid, thread = start(SHORT if end == 'limit' else FREE, f'race{i}', f'loop: {TOOL} ' + json.dumps({'target': 7, 'jobId': mark}))
    taken, answers, stop = {}, [], time.time() + 30
    rnd = random.Random(i)

    def send(lane):
        n = 0
        while time.time() < stop:
            if one(f'{mark}-{lane}-{n}') not in (None, 'RUN_ENDING'):   # RUN_ENDING: go on, until the run has ended
                return
            n += 1
            time.sleep(max(0.02, rnd.uniform(0.3, 2) * PACE) if end == 'answer' else rnd.uniform(0.02, 0.25))

    def one(key):
        text = f'note {key}' if end == 'answer' else f'loop: {TOOL} ' + json.dumps({'target': 8, 'jobId': key})
        st, js = say(rid, key, text)
        answers.append((st, ((js or {}).get('error') or {}).get('code')))
        if st == 202:
            taken[key] = (js['messageId'], text)
        return answers[-1][1]
    lanes = [threading.Thread(target=send, args=(k,), daemon=True) for k in ('x', 'y')]
    for t in lanes:
        t.start()
    if end == 'stop':
        time.sleep(rnd.uniform(0.3, 0.9))
        one(f'{mark}-last')
        st, js = call('POST', f'/v1/runs/{rid}/cancel', ERIN)
        need(st in (200, 409), f'round {i}: stopping the run: HTTP {st} {dump(js, 200)}')   # 409: it had ended by itself
    for t in lanes:
        t.join(45)
    need(not any(t.is_alive() for t in lanes), f'round {i}: the messages are not answered')
    odd = [a for a in answers if a[0] != 202 and not (a[0] == 409 and a[1] in ('RUN_ENDED', 'RUN_ENDING', 'MESSAGE_LIMIT'))]
    need(not odd, f'round {i}: a message was answered {odd[:3]} (want 202 or 409 RUN_ENDED, RUN_ENDING, MESSAGE_LIMIT)')
    r = reach(rid, ENDED)
    need({'answer': r['status'] == 'COMPLETED', 'limit': r['status'] == 'COMPLETED' or r.get('failureCode') == 'STEP_LIMIT', 'stop': r['status'] in ('CANCELED', 'COMPLETED')}[end], f'round {i} ({end}): the run is {how(r)}')
    back = {m['messageId']: m['content'] for m in r.get('undeliveredMessages') or []}
    need(len(back) == len(r.get('undeliveredMessages') or []), f'round {i}: a message is given back twice')
    need(end != 'answer' or not back, f'round {i}: the run ended with an answer and most of its steps left, and gave back {len(back)} message(s) that it could have read: {dump(back)}')
    steps = {}
    for e in events(rid, 'idp.host/message.delivered'):
        need(e['messageId'] not in steps, f'round {i}: the message {e["messageId"]} was delivered twice')
        steps[e['messageId']] = e['step']
    said = [m['id'] for m in thread_of(thread) if m.get('kind') == 'interjection']
    bodies = requests(mark)
    for key, (mid, text) in taken.items():
        need((mid in steps) != (mid in back), f'round {i}: the message {key}, answered 202, is {"both delivered and given back" if mid in steps else "neither delivered nor given back: it is lost"} (run {how(r)}, delivered {len(steps)}, given back {len(back)})')
        state = want(200, say(rid, key, text), f'round {i}: the repeat of {key}')
        if mid in steps:
            n = steps[mid]
            need((state['state'], state.get('step')) == ('delivered', n) and said.count(mid) == 1, f'round {i}: the delivered message {key} is {dump(state)}, {said.count(mid)} time(s) in the thread')
            unsent = end == 'stop' and n == len(bodies) + 1   # stopped between the start of the step and its request
            need(unsent or n <= len(bodies) and any(m['role'] == 'user' and m.get('content') == text for m in bodies[n - 1]['messages']), f'round {i}: {key} is said to be delivered at step {n}, and the request of that step (of {len(bodies)}) does not have it')
        else:
            need(state['state'] == 'undelivered' and back[mid] == text and mid not in said, f'round {i}: the message given back {key} is {dump(state)}, with the words {back[mid]!r}, {said.count(mid)} time(s) in the thread')
    ids = {mid for mid, _ in taken.values()}
    need(set(steps) | set(back) == ids, f'round {i}: messages that nobody was told of: {(set(steps) | set(back)) - ids}')
    rows = int(sql('host', f"SELECT count(*) FROM run_messages WHERE run_id = '{rid}'"))
    need(rows == len(taken), f'round {i}: {len(taken)} messages were answered 202 and run_messages has {rows}')
    tally['delivered'] += len(steps)
    tally['undelivered'] += len(back)
    for _, code in answers:
        if code:
            tally[code] += 1


# how long a step takes here: in the `answer` rounds the messages come at that pace, so that sooner or later an answer finds none waiting (faster, and the run would only end once it has taken all the messages it takes)
t0 = time.time()
rid, _ = start(FREE, 'pace', f'loop: {TOOL} ' + json.dumps({'target': 7, 'jobId': f'w1-pace-{R}'}))
reach(rid, ('COMPLETED',))
PACE = (time.time() - t0) / 13   # twelve calls and the answer
ROUNDS = ['answer', 'stop', 'limit', 'answer', 'stop', 'answer', 'stop']
for i, end in enumerate(ROUNDS):
    race(i, end)
while not tally['undelivered'] and len(ROUNDS) < 12:   # the message before the stop was read in time in every round so far: rare, and once more settles it
    ROUNDS.append('stop')
    race(len(ROUNDS) - 1, 'stop')
need(tally['delivered'] and tally['undelivered'] and tally['RUN_ENDED'], f'in {len(ROUNDS)} rounds {tally}: no message was delivered, none was given back or none met the end of its run, so the rounds prove nothing')
ok('W1c', f'a run that ended answers 409 RUN_ENDED; in {len(ROUNDS)} rounds of messages sent while a run of many steps works and ends (by an answer, at its limit of steps, stopped), every message answered 202 was delivered ({tally["delivered"]}; each is in the request of the step it is said to be '
          f'delivered at) or is in undeliveredMessages ({tally["undelivered"]}), never both and never neither; the refused ones (RUN_ENDED {tally["RUN_ENDED"]}, RUN_ENDING {tally["RUN_ENDING"]}, MESSAGE_LIMIT {tally["MESSAGE_LIMIT"]}) left no row')

# ----------------------------------------------------------------------------------------------------------------------- (d) stopped while it waits
# Red when: the message is lost, or is written into the thread although no model read it; the next run of the conversation fails with MODEL_ERROR status_400 (the call that was never answered goes to the model without an answer: what
# happened to every later run before the correction).
STEP[0] = 'W1d'
CALL2, WORDS2, NEXT = f'w1-stop-{R}', f'never mind the sea freight {R}', f'w1-next-{R}'
rid, thread = start(ASK, 'stop', ask_tool(CALL2))
c = pending(rid)
sent = want(202, say(rid, KEY, WORDS2), 'the message to the waiting run')
want(200, call('POST', f'/v1/runs/{rid}/cancel', ERIN), 'stopping the run')
r = reach(rid, ENDED)
need(r['status'] == 'CANCELED', f'the stopped run is {how(r)}')
back = r.get('undeliveredMessages') or []
need([(m['messageId'], m['content']) for m in back] == [(sent['messageId'], WORDS2)], f'undeliveredMessages of the stopped run is {dump(back)} (want erin\'s message)')
need(want(200, say(rid, KEY, WORDS2), 'the repeat')['state'] == 'undelivered', 'the repeat of a message that was given back does not say undelivered')
nxt, _ = start(ASK, 'next', f'hello again {NEXT}', thread)
r = reach(nxt, ENDED)
need(r['status'] == 'COMPLETED', f'the next run of the conversation is {how(r)} (want COMPLETED)')
bs = requests(NEXT)
need(len(bs) == 1, f'the model was asked {len(bs)} times in the next run (want 1)')
msgs = bs[0]['messages']
calls = [(i, k['id']) for i, m in enumerate(msgs) for k in m.get('tool_calls') or []]
need(len(calls) == 1, f'the request of the next run has the calls {calls} (want the one that was not answered): {dump(msgs)}')
after = msgs[calls[0][0] + 1]
need(after['role'] == 'tool' and after.get('tool_call_id') == calls[0][1] and after['content'].startswith(FILLER), f'after the call that was not answered the next request has {dump(after)} (want a tool message for {calls[0][1]}: {FILLER} ...)')
need(WORDS2 not in dump(msgs, 10 ** 7) and WORDS2 not in dump(thread_of(thread), 10 ** 7), 'words that were given back are in the conversation')
need(tool_ran(CALL2) == 0, 'the call of the stopped run was made')
ok('W1d', 'a run stopped while it waits: the message is in undeliveredMessages and not in the conversation, its repeat says undelivered; the next run of the conversation is COMPLETED, and in its request the call that was never answered is followed by '
          f'"{FILLER}"')
STOPPED, STOPPED_THREAD = rid, thread

# ----------------------------------------------------------------------------------------------------------------------- (e) runs that take no message
# Red when: either takes a message (it would never be read), or is refused with a reason that does not say why. The sub-agent's run waits for a confirmation, so it is certainly in progress; the run with a structured answer has one
# step, so it is caught by asking while it is new, several times over: none may take the message, and at least one must be refused for what it is and not because it ended.
STEP[0] = 'W1e'
rid, _ = start(LEAD, 'lead', f'call: agent__{ASK} ' + json.dumps({'input': ask_tool(f'w1-kid-{R}')}))
kid = until(30, 'the sub-agent run to start', lambda: (lambda ks: (ks[0]['runId'] if ks else None, ks))(want(200, call('GET', f'/v1/runs/{rid}/subruns', ERIN), 'the sub-agent runs')['runs'] or []))
RUNS.append(kid)
pending(kid)
refused(say(kid, KEY, 'to the sub-agent'), 409, 'MESSAGE_NOT_TAKEN', 'a message to a sub-agent run', 'sub-agent run')
want(200, call('POST', f'/v1/runs/{rid}/cancel', ERIN), 'stopping the lead')
reach(rid, ENDED)
seen = []
for i in range(12):
    rid, _ = start(FORM, f'form{i}', 'json: {"n":1}')
    st, js = say(rid, KEY, 'to the form')
    seen.append((st, ((js or {}).get('error') or {}).get('code')))
    need(st == 409 and seen[-1][1] in ('MESSAGE_NOT_TAKEN', 'RUN_ENDED'), f'a message to a run with a structured answer: HTTP {st} {dump(js, 300)} (want 409 MESSAGE_NOT_TAKEN)')
    r = reach(rid, ENDED)
    need(r['status'] == 'COMPLETED', f'the run with a structured answer is {how(r)}')
    if seen[-1][1] == 'MESSAGE_NOT_TAKEN':
        need('structured output' in js['error']['message'], f'the refusal does not say why: {dump(js)}')
        break
need(seen[-1][1] == 'MESSAGE_NOT_TAKEN', f'{len(seen)} runs with a structured answer had all ended before the message came: {seen}')
need(sql('host', f"SELECT count(*) FROM run_messages WHERE run_id IN ('{kid}', '{rid}')") == '0', 'a message that was not taken is stored')
ok('W1e', 'a sub-agent\'s run that waits for a confirmation and a run whose answer is structured each refuse a message with 409 MESSAGE_NOT_TAKEN and say why; nothing is stored')

# ----------------------------------------------------------------------------------------------------------------------- (f) through the Workspace
# Red when: the route is missing or lets another member or the workspace's administrator reach erin's run; the words are in a log of the Workspace, the HOST or its worker. Each of the three must have logged its own line about this very
# run (otherwise the search would find nothing because it read nothing), and the words must have reached the model.
STEP[0] = 'W1f'
CALL3, SECRET = f'w1-ws-{R}', f'zebrafish{R}{random.SystemRandom().randrange(10 ** 9)}'
rid, thread = invoke(ask_tool(CALL3))
c = pending(rid)
path = f'{SPACE}/runs/{rid}/messages'
sent = want(202, call('POST', path, ERIN, {'content': f'mind the {SECRET}'}, {'Idempotency-Key': KEY}, base=WS), 'erin\'s message through the Workspace')
need(sent['state'] == 'waiting' and sent['runId'] == rid, f'the Workspace answers {dump(sent)}')
need(want(200, call('POST', path, ERIN, {'content': f'mind the {SECRET}'}, {'Idempotency-Key': KEY}, base=WS), 'the repeat')['messageId'] == sent['messageId'], 'the repeat through the Workspace is another message')
for who, token in (('dave', DAVE), ('alice', ALICE)):
    refused(call('POST', path, token, {'content': f'{SECRET} by {who}'}, {'Idempotency-Key': f'{KEY}-{who}'}, base=WS), 404, 'NOT_FOUND', f'{who}\'s message to erin\'s run through the Workspace')
want(200, call('POST', f'{SPACE}/runs/{rid}/tool-calls/{c["toolCallId"]}/decide', ERIN, {'decision': 'confirm'}, base=WS), 'the confirmation through the Workspace')
r = reach(rid, ENDED)
need(r['status'] == 'COMPLETED', f'the run is {how(r)}')
got = [m for m in want(200, call('GET', f'{SPACE}/threads/{thread}/messages', ERIN, base=WS), 'the conversation through the Workspace')['messages'] if m.get('kind') == 'interjection']
need([m['id'] for m in got] == [sent['messageId']], f'the interjections the Workspace shows are {dump(got)}')
need(any(f'mind the {SECRET}' == m.get('content') for b in requests(CALL3) for m in b['messages']), 'the words did not reach the model')
for name, line in (('workspace', 'message to a run relayed'), ('host', 'run message received'), ('host-worker', 'run message delivered')):
    log = log_of(name)
    need(any(line in l and rid in l for l in log.splitlines()), f'the log of {name} ({len(log)} characters) has no line "{line}" for the run {rid}: it was not read, or the line is gone')
    hit = [l for l in log.splitlines() if SECRET in l]
    need(not hit, f'the words of the message are in the log of {name}: {hit[0][:400] if hit else ""}')
ok('W1f', 'through the Workspace erin\'s message is taken (202; 200 for a repeat) and read by the model; dave and the workspace\'s administrator get 404; the logs of workspace, host and host-worker have their line about the message and not its words')

# ----------------------------------------------------------------------------------------------------------------------- (h) nothing is left of a deleted conversation
# Red when: a row of run_messages outlives its conversation (the words of a message that was never delivered are in no other place, so nobody would find them); the rows are counted before the deletion, so that none is not the
# proof of nothing. Every conversation of this script goes, the ones made through the Workspace by its route.
STEP[0] = 'W1h'
IDS = ', '.join(f"'{x}'" for x in RUNS)
before = int(sql('host', f'SELECT count(*) FROM run_messages WHERE run_id IN ({IDS})'))
kept = sql('host', f"SELECT content FROM run_messages WHERE run_id = '{STOPPED}'")
need(before > 3 and kept == WORDS2, f'before the deletion run_messages has {before} rows of these runs, and of the stopped one {kept!r} (want its words)')
for thread, ours in THREADS:
    st, js = call('DELETE', f'{SPACE}/conversations/{thread}', ERIN, base=WS) if ours else call('DELETE', f'/v1/threads/{thread}', ERIN)
    need(st in ((200, 202) if ours else (204,)), f'deleting the conversation {thread}: HTTP {st} {dump(js, 200)}')
until(60, 'run_messages to be empty for the deleted conversations', lambda: (lambda n: (True if n == '0' else None, f'{n} rows'))(sql('host', f'SELECT count(*) FROM run_messages WHERE run_id IN ({IDS})')))
need(sql('host', f"SELECT count(*) FROM run_messages WHERE content LIKE '%{R}%'") == '0', 'words of this path are left in run_messages')
need(call('GET', f'/v1/threads/{STOPPED_THREAD}/messages', ERIN)[0] in (404, 410), 'the deleted conversation can still be read')
ok('W1h', f'the {len(THREADS)} conversations of these steps are deleted ({sum(1 for t in THREADS if t[1])} through the Workspace), and with them all {before} rows of run_messages, the undelivered words among them')
