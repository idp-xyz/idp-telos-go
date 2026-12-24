"""PATH W2 (delegation: the token ceiling over a whole tree of runs, with a member's message that waits for its closing step, and the structured brief; idp-host ADR-0001 D410 to D412 and D420 to D422; docs/adr/host-steering-delegation-design.md sections 2 and 3).

    python3 -I deploy/compose/w2_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_w2.sh: tokens, the HOST address, the random suffix, the command that reads the double's log, the tool the agents may call. Every step prints `ID<TAB>what it proved`; the first failure
prints `FAIL: PATH W2x ...` to stderr and exits 1.

The model is the double (provider `local`). What a model was asked is read from the double's `request-body` log, by a marker in the task and by the agent's instructions (a lead and its sub-agent share the marker). The double's usage is
exact (ten tokens a message of the request, seven for the answer), so the ceilings are not guessed: a run without a ceiling is made first, what its first step used is read from its events, and every ceiling is that and a little
(CAP below): more than the lead's first step, less than that step and its sub-agent's.
"""
import http.client
import json
import signal
import subprocess
import sys
import time
import urllib.parse

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, R, T, TOOL = CFG['host'], CFG['r'], CFG['tokens'], CFG['tool']
STEP = ['W2']
WAIT = 40   # the longest a run of this path may take, in seconds; each has at most four steps of the double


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


def call(method, path, token, body=None, headers=None):
    u = urllib.parse.urlparse(HOST)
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


HA, HP, ERIN = T['hostadmin'], T['hostapprover'], T['erin']


def agent(name, role, limits=None, subagents=None, confirm=False):
    """publishes an agent whose instructions are `role`: the word by which its requests are found in the double's log"""
    d = {'instructions': role, 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {'gateway': 'edge', 'allow': [TOOL]}, 'confirmation': {'default': 'auto'}, 'limits': limits or {}}
    if subagents:
        d['subagents'] = subagents
    if confirm:
        d['confirmation']['tools'] = {TOOL: 'confirm'}
    want(201, call('POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': d}), f'agent {name}')
    rel = want(201, call('POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')
    want(200, call('POST', f'/api/v1/releases/{rel["releaseId"]}/approve', HP), f'approval of {name}')


def begin(name, key, text):
    """starts erin's run of `name`: its id; the conversation is t-<id>"""
    rid = f'w2-{key}-{R}'
    js = want(202, call('POST', f'/v1/agents/{name}/runs', ERIN, {'threadId': 't-' + rid, 'runId': rid, 'messages': [{'id': 'm-' + rid, 'role': 'user', 'content': text}], 'tools': [], 'context': []},
                        {'Idempotency-Key': 'k-' + rid}), f'run {rid}')
    return js.get('runId', rid)


def run(name, key, text):
    """erin's run of `name`, waited for: (the run, its events)"""
    return ended(begin(name, key, text))


def ended(rid):
    t0 = time.time()
    while True:
        r = want(200, call('GET', f'/v1/runs/{rid}', ERIN), f'run {rid}')
        if r['status'] in ('COMPLETED', 'FAILED', 'CANCELED'):
            break
        need(time.time() - t0 < WAIT, f'the run {rid} is {r["status"]} after {WAIT} s')
        time.sleep(0.3)
    r['runId'] = rid
    return r, [e.get('event', e) for e in want(200, call('GET', f'/v1/runs/{rid}/events?limit=500', ERIN), f'events of {rid}')['events']]


def kids(r):
    return want(200, call('GET', f'/v1/runs/{r["runId"]}/subruns', ERIN), 'the sub-agent runs')['runs'] or []


def tool_calls(r):
    return want(200, call('GET', f'/v1/runs/{r["runId"]}/tool-calls', ERIN), 'the tool calls')['toolCalls'] or []


def how(r):
    return f'{r["status"]} {r.get("failureCode") or ""} {r.get("failureMessage") or ""}'.strip()


def answer(r):
    msgs = want(200, call('GET', f'/v1/threads/t-{r["runId"]}/messages', ERIN), 'the thread')['messages']
    last = msgs[-1]
    return last.get('content') or '' if last['role'] == 'assistant' and not last.get('toolCalls') else ''


def requests(role, marker):
    """the requests of the agent whose instructions are `role` in the run whose task carries `marker`, in order"""
    out = subprocess.run(CFG['logs'], capture_output=True, text=True, timeout=60)
    need(out.returncode == 0, f'the double\'s log could not be read: {out.stderr[:200]}')
    lines = [l.split('request-body ', 1)[1] for l in out.stdout.splitlines() if 'request-body ' in l]
    need(lines, 'the model double logged no `request-body` line (FAKEMODEL_LOG_BODIES=1 of the service fakemodel)')
    bodies = [json.loads(l) for l in lines if marker in l]
    return [b for b in bodies if role in (b['messages'][0].get('content') or '')]


def offered(body):
    return {t['function']['name']: t['function'] for t in body.get('tools') or []}


def tool_message(body):
    """the text of the last tool result of a request"""
    got = [m for m in body['messages'] if m['role'] == 'tool']
    need(got, f'the request has no tool result: {dump(body["messages"])}')
    return got[-1]['content']


signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so that the `finally` below puts the policy back when the path is stopped too

HELPER, STUCK = f'w2-helper-{R}', f'w2-stuck-{R}'
R_HELPER, R_STUCK = f'ROLE-HELPER-{R}', f'ROLE-STUCK-{R}'
ASK = 'agent__' + HELPER
TEXT_REF = [{'name': HELPER, 'description': 'answers one question'}]
agent(HELPER, R_HELPER)
agent(STUCK, R_STUCK, {'maxSteps': 1})


def loop(marker):
    """the task of a lead that goes on delegating for as long as it is let (the double's loop: flow, twelve calls)"""
    return f'loop: {ASK} ' + json.dumps({'input': 'question ' + marker})


# ------------------------------------------------------------------------------------------------------------- (f) a release without the new fields
# First, because the ceilings are worked out from this run. Red when: the parameters of a sub-agent without `brief` change in any way (a new optional field, another description); a run with no ceiling anywhere is told to
# close; the note of the structured brief reaches a result of a text brief.
STEP[0] = 'W2f'
PLAIN, R_PLAIN, M = f'w2-plain-{R}', f'ROLE-PLAIN-{R}', f'mark-plain-{R}'
agent(PLAIN, R_PLAIN, None, TEXT_REF)
r, evs = run(PLAIN, 'plain', f'call: {ASK} ' + json.dumps({'input': 'question ' + M}))
need(r['status'] == 'COMPLETED' and len(kids(r)) == 1, f'the run without a ceiling is {how(r)} with {len(kids(r))} sub-agent run(s) (want COMPLETED with one)')
bs = requests(R_PLAIN, M)
need(len(bs) == 2, f'the double saw {len(bs)} requests of the lead (want 2)')
INPUT_ONLY = {'type': 'object', 'properties': {'input': {'type': 'string', 'description': 'The task for the agent, with everything it needs to know.'}}, 'required': ['input'], 'additionalProperties': False}
got = offered(bs[0]).get(ASK)
need(got is not None, f'the sub-agent is not offered to the model as {ASK}: {sorted(offered(bs[0]))}')
need(got['parameters'] == INPUT_ONLY, f'the parameters of a sub-agent without `brief` are {dump(got["parameters"])} (want {dump(INPUT_ONLY)})')
need(all(b.get('tool_choice') != 'none' for b in bs), 'a run without a ceiling was asked for an answer without tools')
back = tool_message(bs[1])
need(f'Echo: question {M}' in back and '[HOST]' not in back, f'the result of a text brief is read as {back[:400]!r} (want the sub-agent\'s answer, and no note of the HOST)')
asked = [m['content'] for m in requests(R_HELPER, M)[0]['messages'] if m['role'] == 'user']
need(asked == [f'question {M}'], f'the sub-agent of a text brief was asked {asked} (want the input as it is)')


def first_step(evs):
    usage = [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/model.usage']
    need(usage and usage[0]['promptTokens'] > 0, f'the run has no usage of its first step: {usage}')
    return usage[0]['promptTokens'] + usage[0]['completionTokens']


FIRST, KID_FIRST = first_step(evs), first_step(ended(kids(r)[0]['runId'])[1])
CAP = FIRST + 12   # above the lead's first step, also with one more message of the HOST in it (10); under that step and the smallest first step of a sub-agent (two messages and the answer: 27)
ok('W2f', f'a release without the two new fields offers its sub-agent with one parameter, input, exactly as before; the sub-agent reads the input as it is and the lead its answer with no note; without a ceiling the run is not asked to close '
          f'(the lead\'s first step used {FIRST} tokens: the ceilings below are {CAP})')


def closed(r, role, marker, what):
    """the run delegated once, met the ceiling, and was given one step without tools, in which it wrote its answer"""
    need(r['status'] == 'COMPLETED', f'{what}: the run is {how(r)} (want COMPLETED: a run that delegated writes its answer in a closing step)')
    need(len(kids(r)) == 1, f'{what}: the run made {len(kids(r))} sub-agent runs (want 1: the loop goes on delegating when nothing stops it)')
    bs = requests(role, marker)
    need(len(bs) == 2, f'{what}: the double saw {len(bs)} requests of the lead (want 2: the delegation and the closing step)')
    need(marker in tool_message(bs[1]), f'{what}: the closing request does not hold what the sub-agent brought back: {tool_message(bs[1])[:300]!r}')
    need(bs[0].get('tool_choice') != 'none' and bs[1].get('tool_choice') == 'none', f'{what}: tool_choice of the requests is {[b.get("tool_choice") for b in bs]} (want none in the second alone)')
    need('The token budget of the whole task, sub-agents included, is used up' in dump(bs[1]['messages'], 10 ** 6), f'{what}: the closing request does not say that the budget of the task is used up: {dump(bs[1]["messages"][-2:])}')
    text = answer(r)
    need(text == f'Loop ended: {ASK} is not offered', f'{what}: the answer of the run is {text[:300]!r} (want the text the double writes when its loop may call nothing any more)')


# ------------------------------------------------------------------------------------------------------------- (a) the ceiling of the release, after a delegation
# Red when: the ceiling is not read from the release or the sub-agent's tokens are not counted (the loop goes on: more sub-agent runs and requests); the run fails instead of closing; the closing request may call tools.
STEP[0] = 'W2a'
CAPPED, R_CAPPED, M = f'w2-capped-{R}', f'ROLE-CAPPED-{R}', f'mark-capped-{R}'
agent(CAPPED, R_CAPPED, {'maxTokensPerTree': CAP}, TEXT_REF)
r, _ = run(CAPPED, 'capped', loop(M))
closed(r, R_CAPPED, M, f'limits.maxTokensPerTree {CAP}')
ok('W2a', f'with limits.maxTokensPerTree {CAP} in its release a lead that would delegate twelve times delegated once: its tokens and its sub-agent\'s reached the ceiling, the next request had tool_choice none and said that the budget of the '
          'whole task is used up, and the run is COMPLETED with an answer')

# ------------------------------------------------------------------------------------------------------------- (b) the same release, without a delegation
# Red when: a run that never delegated is given a closing step too, goes on past the ceiling, or fails with another code or another reason (the run's own cap, the tenant's day).
STEP[0] = 'W2b'
M = f'mark-alone-{R}'
r, _ = run(CAPPED, 'alone', f'loop: {TOOL} ' + json.dumps({'target': 7, 'jobId': M}))
need((r['status'], r.get('failureCode'), r.get('failureMessage')) == ('FAILED', 'BUDGET_EXCEEDED', "the task's token cap is reached"), f'the run that did not delegate is {how(r)} (want FAILED BUDGET_EXCEEDED: the task\'s token cap is reached)')
bs = requests(R_CAPPED, M)
need(len(bs) == 2 and all(b.get('tool_choice') != 'none' for b in bs), f'the double saw {len(bs)} requests with tool_choice {[b.get("tool_choice") for b in bs]} (want 2 ordinary ones: the third step is not made)')
need(not kids(r), 'the run has sub-agent runs: the step proves nothing')
ok('W2b', 'the same release, a run that calls a tool and never delegates: at the ceiling it is FAILED, BUDGET_EXCEEDED, "the task\'s token cap is reached", after two model requests, none of them a closing one')

# ------------------------------------------------------------------------------------------------------------- (c) the ceiling of the tenant's policy
# The policy is the whole tenant's and PUT replaces it whole: it is read first, written with one field changed, and put back in `finally`, which runs on a failed check and on SIGTERM too.
# Red when: the policy's ceiling is not applied to a release that sets none; it overrides the ceiling a release does set; the policy is not what it was at the end (then this path has done harm, and says so).
STEP[0] = 'W2c'
WIDE, R_WIDE = f'w2-wide-{R}', f'ROLE-WIDE-{R}'
agent(WIDE, R_WIDE, {'maxTokensPerTree': 1000000}, TEXT_REF)


def policy():
    """the tenant's policy as a PUT takes it: without who wrote it and when, and without `default` (no policy was ever written; writing the default's own values ends that, and changes nothing a run sees)"""
    return {k: v for k, v in want(200, call('GET', '/api/v1/policy', HA), 'the tenant\'s policy').items() if k not in ('updatedAt', 'updatedBy', 'default')}


BEFORE = policy()
need(not BEFORE.get('maxTokensPerTree'), f'the tenant\'s policy has a ceiling over the tree already ({BEFORE.get("maxTokensPerTree")}): the steps above and below assume none')
try:
    want(200, call('PUT', '/api/v1/policy', HA, {**BEFORE, 'maxTokensPerTree': CAP}), 'the policy with a ceiling')
    M = f'mark-policy-{R}'
    r, _ = run(PLAIN, 'policy', loop(M))
    closed(r, R_PLAIN, M, f'maxTokensPerTree {CAP} in the policy, none in the release')
    M = f'mark-wide-{R}'
    r, _ = run(WIDE, 'wide', f'call: {ASK} ' + json.dumps({'input': 'question ' + M}))
    bs = requests(R_WIDE, M)
    need(r['status'] == 'COMPLETED' and len(bs) == 2 and all(b.get('tool_choice') != 'none' for b in bs), f'a release with a ceiling of its own (1000000) under the policy\'s {CAP}: {how(r)}, tool_choice {[b.get("tool_choice") for b in bs]} '
         '(want COMPLETED and no closing step: the release\'s ceiling counts)')
finally:
    st, js = call('PUT', '/api/v1/policy', HA, BEFORE)
    if st != 200:
        print(f'FAIL: PATH W2c the tenant\'s policy could NOT be put back (HTTP {st}: {dump(js, 200)}); it was {dump(BEFORE)}', file=sys.stderr)
AFTER = policy()
need(AFTER == BEFORE, f'the tenant\'s policy is not what it was: {dump(BEFORE)} -> {dump(AFTER)}')
M = f'mark-after-{R}'
r, _ = run(PLAIN, 'after', f'call: {ASK} ' + json.dumps({'input': 'question ' + M}))
need(r['status'] == 'COMPLETED' and all(b.get('tool_choice') != 'none' for b in requests(R_PLAIN, M)), f'with the policy put back the same agent is still held to a ceiling: {how(r)}')
ok('W2c', f'maxTokensPerTree {CAP} in the tenant\'s policy closes a run whose release sets none, and not one whose release sets a higher ceiling; the policy is back as it was, and the first agent runs without a ceiling again')

# ------------------------------------------------------------------------------------------------------------- (d) the structured brief
# Red when: the model is not offered goal and expected as required; the sub-agent's opening lacks a heading or a value; the note is missing, comes before the result or inside the wrapper of untrusted text (there the model is told
# not to follow it); a call without `expected` is run all the same, or fails without saying what is missing.
STEP[0] = 'W2d'
LEAD, R_LEAD, M = f'w2-lead-{R}', f'ROLE-LEAD-{R}', f'mark-brief-{R}'
agent(LEAD, R_LEAD, None, [{'name': HELPER, 'description': 'answers one question', 'brief': 'structured'}, {'name': STUCK, 'description': 'never gets there', 'brief': 'structured'}])
GOAL, EXPECTED = f'find the consignment {M}', 'one line with its number'
r, _ = run(LEAD, 'brief', f'call: {ASK} ' + json.dumps({'goal': GOAL, 'expected': EXPECTED}))
need(r['status'] == 'COMPLETED' and len(kids(r)) == 1, f'the run is {how(r)} with {len(kids(r))} sub-agent run(s)')
bs = requests(R_LEAD, M)
need(len(bs) == 2, f'the double saw {len(bs)} requests of the lead (want 2)')
params = offered(bs[0])[ASK]['parameters']
need(sorted(params['properties']) == ['boundaries', 'context', 'expected', 'goal'] and sorted(params['required']) == ['expected', 'goal'], f'the parameters of a structured brief are {dump(params)} (want goal, context, boundaries, expected; goal and expected required)')
opening = [m['content'] for m in requests(R_HELPER, M)[0]['messages'] if m['role'] == 'user']
need(len(opening) == 1 and opening[0].startswith(f'## Goal\n{GOAL}\n\n## Expected result\n{EXPECTED}\n\n'), f'the sub-agent was opened with {opening} (want ## Goal and ## Expected result with what the lead gave)')
back = tool_message(bs[1])
wrapped, _, note = back.rpartition('</untrusted>')
need(M in wrapped and wrapped.startswith('<untrusted '), f'the sub-agent\'s answer is not in the wrapper of untrusted text: {back[:400]!r}')
need(note.strip().startswith("[HOST] The sub-agent's run completed (1 step; 0 tool calls, 0 of them failed)."), f'after the result the lead reads {note[:300]!r} (want [HOST] The sub-agent\'s run completed ...)')
M = f'mark-short-{R}'
r, _ = run(LEAD, 'short', f'call: {ASK} ' + json.dumps({'goal': 'find ' + M}))
calls = [c for c in tool_calls(r) if c['tool'] == ASK]
need(len(calls) == 1 and calls[0]['state'] == 'FAILED', f'the call without `expected` is {dump(calls)} (want one, FAILED)')
need(not kids(r) and not requests(R_HELPER, M), 'the call without `expected` started the sub-agent')
back = tool_message(requests(R_LEAD, M)[1])
need('the expected argument is required' in back, f'the lead reads {back[:300]!r} for the call without `expected` (want: the expected argument is required)')
need(r['status'] == 'COMPLETED', f'the run whose call was refused is {how(r)} (want COMPLETED: the model reads the reason and goes on)')
ok('W2d', 'brief structured: the model is offered goal, context, boundaries and expected; the sub-agent opens with ## Goal and ## Expected result; after its answer, outside the wrapper of untrusted text, the lead reads "[HOST] The sub-agent\'s run '
          'completed (1 step; ...)"; a call without expected is FAILED, starts nothing, and the lead reads "the expected argument is required"')

# ------------------------------------------------------------------------------------------------------------- (e) a sub-agent that fails
# The sub-agent's release allows one step, and its task makes it call a tool in it, so there is no step for the answer: STEP_LIMIT, each time. The task goes in `input`, which a structured reference still takes, because the double
# acts on a message that begins with the trigger. Red when: the failure reads like an answer, the note says completed or is missing, or the reason is not named.
STEP[0] = 'W2e'
M = f'mark-stuck-{R}'
r, _ = run(LEAD, 'stuck', f'call: agent__{STUCK} ' + json.dumps({'input': f'call: {TOOL} ' + json.dumps({'target': 7, 'jobId': M})}))
ks = kids(r)
need(len(ks) == 1 and ks[0]['status'] == 'FAILED', f'the sub-agent runs are {dump(ks)} (want one, FAILED: the step proves nothing otherwise)')
bs = requests(R_LEAD, M)
need(len(bs) == 2, f'the double saw {len(bs)} requests of the lead (want 2): the run is {how(r)}')
back = tool_message(bs[1])
need("[HOST] The sub-agent's run did NOT complete (FAILED; STEP_LIMIT; 1 step; 1 tool call, 0 of them failed)." in back and "The sub-agent's run completed" not in back,
     f'the lead reads {back[:500]!r} for a sub-agent that failed (want [HOST] The sub-agent\'s run did NOT complete (FAILED; STEP_LIMIT; ...))')
need(r['status'] == 'COMPLETED', f'the lead whose sub-agent failed is {how(r)}')
ok('W2e', 'a sub-agent whose one step went into a tool call FAILED (STEP_LIMIT), and the lead reads "[HOST] The sub-agent\'s run did NOT complete (FAILED; STEP_LIMIT; 1 step; 1 tool call, 0 of them failed)", then goes on and completes')

# ------------------------------------------------------------------------------------------------------------- (g) a member's message and the closing step
# The sub-agent waits for a confirmation, so the lead is certainly between its first step and its closing one when erin's message comes; the ceiling is above the first steps of both, so the sub-agent still finishes (its second step is what
# goes over). Red when: the closing step does not read what waits for it (the message is given back, though a step was still to come), or the message brings the run another step after the closing one.
STEP[0] = 'W2g'
ASKER, TOLD, R_TOLD, M = f'w2-asker-{R}', f'w2-told-{R}', f'ROLE-TOLD-{R}', f'mark-told-{R}'
agent(ASKER, f'ROLE-ASKER-{R}', confirm=True)
agent(TOLD, R_TOLD, {'maxTokensPerTree': FIRST + KID_FIRST + 12}, [{'name': ASKER, 'description': 'asks the tool'}])
rid, t0 = begin(TOLD, 'told', f'call: agent__{ASKER} ' + json.dumps({'input': f'call: {TOOL} ' + json.dumps({'target': 7, 'jobId': M})})), time.time()
while True:
    ks = kids({'runId': rid})
    if ks and ks[0]['status'] == 'AWAITING_INPUT':
        break
    need(time.time() - t0 < WAIT, f'the sub-agent run does not wait for a confirmation after {WAIT} s: {dump(ks)}')
    time.sleep(0.2)
WORDS = f'and be brief about it {R}'
sent = want(202, call('POST', f'/v1/runs/{rid}/messages', ERIN, {'content': WORDS}, {'Idempotency-Key': 'k1'}), 'a message to the lead while its sub-agent waits')
kid = ks[0]['runId']
want(200, call('POST', f'/v1/runs/{kid}/tool-calls/{tool_calls({"runId": kid})[0]["toolCallId"]}/decide', ERIN, {'decision': 'confirm'}), 'the confirmation of the sub-agent\'s call')
r, evs = ended(rid)
need(r['status'] == 'COMPLETED' and not r.get('undeliveredMessages'), f'the lead is {how(r)}, undelivered {dump(r.get("undeliveredMessages"))} (want COMPLETED, and the message read)')
bs = requests(R_TOLD, M)
need([b.get('tool_choice') == 'none' for b in bs] == [False, True], f'tool_choice of the lead\'s requests is {[b.get("tool_choice") for b in bs]} (want two, none in the second)')
said = [(m['role'], m.get('content')) for m in bs[1]['messages'] if m['role'] != 'system']
need(said[-1] == ('user', WORDS) and said[-2][0] == 'tool', f'the closing request ends with {dump(said[-2:])} (want the sub-agent\'s result and erin\'s words)')
got = [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/message.delivered']
need(got == [{'messageId': sent['messageId'], 'step': 2}], f'message.delivered is {dump(got)} (want step 2, the closing one)')
need(answer(r) == f'Echo: {WORDS}', f'the answer of the run is {answer(r)[:300]!r} (want the answer to erin\'s words)')
ok('W2g', 'a message erin sends while the sub-agent works, in a run whose ceiling is then reached: the closing step (tool_choice none) reads it after the sub-agent\'s result and answers it, and the run is COMPLETED with nothing given back')
