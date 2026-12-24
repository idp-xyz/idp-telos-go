"""PATH BR1 and BR2 (idp-browser's layer 2 on the platform: an agent browses a site the member confirmed; docs/adr/browser-layer2-design.md 8c.6).

    python3 -I deploy/compose/browse_check.py CONFIG.json br1          the steps of PATH BR1 (compose and kind)
    python3 -I deploy/compose/browse_check.py CONFIG.json br2-before   PATH BR2: the agent and the app, and what the page's step has to show (written to the file `spec` of the configuration)
    python3 -I deploy/compose/browse_check.py CONFIG.json br2-after RUN1 THREAD1 RUN2 THREAD2   what came of the page's two runs; everything is taken away again

CONFIG.json is written by deploy/compose/path_br1.sh and path_br2.sh: where the HOST and the identity provider are, the two test sites, and the commands that read a log, ask the session manager's ops port, list the session pods
and post to the manager. They are what differs between compose and kind; the steps are the same. Every step prints `ID<TAB>what it proved`; the first failure prints `FAIL: PATH BR1x ...` to stderr and exits 1.

What happened is read in three places and never from the answer alone: what the HOST tells the member (the run's calls and events), the session manager's audit lines, and the requests that reached the test site (web_origin.py logs
each). A step that says "nothing happened" looks where a later or an earlier step finds something. The model is the double: `steps:` (idp-host tests/fixtures/fakemodel) makes the calls it is given, whatever they come to. An address
that is in the script letter for letter stands in the member's message, so the HOST calls it the member's; written with \\/ it does not, and is the agent's, or the page's when a page gave it before.

bob browses; dave is the other member. The agents stay (the HOST has no way to delete one), the conversations and the session do not.
"""
import base64
import hashlib
import http.client
import json
import re
import secrets
import ssl
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
MODE = sys.argv[2]
HOST, R, SITE, OFFSITE = CFG['host'], CFG['r'], CFG['site'], CFG['offsite']
STEP = ['BR1' if MODE == 'br1' else 'BR2']
SPACE = '/v1/workspaces/us-ops'
ENDED = ('COMPLETED', 'FAILED', 'CANCELED')
TOOLS = ['browser__browser_' + t for t in ('open', 'navigate', 'follow', 'scroll', 'back', 'snapshot', 'link', 'extract', 'close')]
SESSION = re.compile(r'(?m)^Browsing session ([0-9a-f]{32})$')
CLOSED = 'The browsing session has ended.'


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


def call(method, path, who, body=None, headers=None, base=None):
    u = urllib.parse.urlparse(base or HOST)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
    h = {'Authorization': 'Bearer ' + token(who), **(headers or {})}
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


def until(seconds, what, probe):
    """probe() until it gives something, at most `seconds`; probe returns (value or None, what it saw)"""
    t0, value, saw = time.time(), None, None
    while time.time() - t0 < seconds:
        value, saw = probe()
        if value is not None:
            return value
        time.sleep(0.4)
    fail(f'{what}: not within {seconds} s; last seen: {saw}')


# ---------------------------------------------------------------------------------------------------------------------- the places where it is looked
SECRETS = json.load(open(CFG['clients'], encoding='utf-8'))
KC = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=CFG['ca'])))
_tokens = {}


def token(who):
    """a member's token; it lives ten minutes and the path may take as long"""
    if who not in _tokens or time.time() - _tokens[who][1] > 240:
        form = {'grant_type': 'password', 'client_id': 'e2e-cli', 'client_secret': SECRETS['e2e-cli'], 'username': who, 'password': SECRETS['users'][who]}
        with KC.open(CFG['issuer'] + '/protocol/openid-connect/token', urllib.parse.urlencode(form).encode(), timeout=30) as r:
            _tokens[who] = json.loads(r.read())['access_token'], time.time()
    return _tokens[who][0]


def output(argv, what, stdin=None):
    out = subprocess.run(argv, input=stdin, capture_output=True, text=True, errors='replace', timeout=90)
    need(out.returncode == 0, f'{what} could not be read: {(out.stderr or out.stdout)[-300:]}')
    return out.stdout


def log(name):
    """the JSON lines of a log; `origin`, `offsite`, `canary`: a request each"""
    out = []
    for line in output(CFG['logs'][name], f'the log of {name}').splitlines():
        if line.startswith('{'):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def audit():
    """the session manager's line for each call that the gateway signed: tool, decision, reason, session, host"""
    return [x for x in log('manager') if x.get('msg') == 'audit']


def requests(where):
    return [x['target'] for x in log(where) if x.get('method') == 'GET']


class Seen:
    """what the three places had when this was made; the methods give what came since"""

    def __init__(self):
        self.a, self.r = len(audit()), {w: len(requests(w)) for w in ('origin', 'offsite')}

    def audit(self):
        return [(x['tool'].removeprefix('browser_'), x['decision'], x['reason']) for x in audit()[self.a:]]

    def lines(self):
        return audit()[self.a:]

    def asked(self, where='origin'):
        return requests(where)[self.r[where]:]

    def nothing(self, when):
        need(not self.audit(), f'{when} the session manager was called: {self.audit()}')
        need(not self.asked() and not self.asked('offsite'), f'{when} a site was asked for {self.asked() + self.asked("offsite")}')


def metrics():
    text = output(CFG['ops'] + ['/metrics'], "the session manager's metrics")
    return {k: int(v) for k, v in re.findall(r'(?m)^(idp_browser_sessions_\S+) (\d+)$', text)}


def live():
    return metrics()['idp_browser_sessions_live']


def all_fresh(seconds=CFG['fresh_seconds']):
    """every session pod is there and unused, as the manager counts them (it looks every 15 seconds)"""
    def probe():
        m = metrics()
        state = {k.split('"')[1]: v for k, v in m.items() if k.startswith('idp_browser_sessions_pods{')}
        return (state if state['fresh'] == CFG['replicas'] and sum(state.values()) == state['fresh'] else None), state
    until(seconds, f'{CFG["replicas"]} fresh session pods', probe)


# ---------------------------------------------------------------------------------------------------------------------- what the steps are made of
def agent(name, extra):
    d = {'instructions': 'Browse the site you are asked about and cite what you rely on.', 'model': {'provider': 'local', 'model': CFG.get('model', 'fake-1')}, 'tools': {'gateway': 'edge', 'allow': TOOLS},
         'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 40, 'runTimeoutSeconds': 1800}, **extra}
    want(201, call('POST', '/api/v1/agents', 'hostadmin', {'name': name, 'displayName': name, 'definition': d}), f'agent {name}')
    rel = want(201, call('POST', f'/api/v1/agents/{name}/releases', 'hostadmin'), f'release of {name}')
    want(200, call('POST', f'/api/v1/releases/{rel["releaseId"]}/approve', 'hostapprover'), f'approval of {name}')


# the same agent with a tool that reads internal data. No package from the CMI: a run that is given one starts as one that has read internal data (idp-host D349)
KNOWS = {'context': {'cmi': True, 'package': 'off', 'tools': ['knowledge__search'], 'purpose': 'assist', 'maxItems': 5}}
SEARCH = ('knowledge__search', {'query': 'pickup policy'})
THREADS = []   # what is deleted at the end: (who, thread)


def script(steps, hidden=()):
    """the message for the double's steps flow; an address in `hidden` is written so that the member's message does not have it"""
    text = 'steps: ' + json.dumps([[{'tool': t if '__' in t else 'browser__browser_' + t, 'args': a} for t, a in step] for step in steps])
    for address in hidden:
        need(text.count(address) == 1, f'the script has {address} {text.count(address)} times')
        text = text.replace(address, address.replace('/', '\\/'))
    return text


def start(name, key, steps, who='bob', hidden=()):
    """a run in a conversation of its own, asked of the HOST: what an earlier run of the thread read would count for this one"""
    rid = f'br1-{key}-{R}'
    thread = 't-' + rid
    js = want(202, call('POST', f'/v1/agents/{name}/runs', who, {'threadId': thread, 'runId': rid, 'messages': [{'id': 'm-' + rid, 'role': 'user', 'content': script(steps, hidden)}], 'tools': [], 'context': []},
                        {'Idempotency-Key': 'k-' + rid}), f'run {rid}')
    THREADS.append((who, thread))
    return js.get('runId', rid)


def calls(rid, who='bob'):
    return want(200, call('GET', f'/v1/runs/{rid}/tool-calls', who), f'the calls of {rid}')['toolCalls'] or []   # by step


def events(rid, name, who='bob'):
    evs = [e.get('event', e) for e in want(200, call('GET', f'/v1/runs/{rid}/events?limit=1000', who), f'events of {rid}')['events']]
    return [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == name]


def how(r):
    return f'{r["status"]} {r.get("failureCode") or ""} {r.get("failureMessage") or ""}'.strip()


def story(rid, who='bob'):
    return [(c['tool'].removeprefix('browser__browser_'), c['state'], (c.get('result') or '')[:160]) for c in calls(rid, who)]


def waiting(rid, known=()):
    """the call of the run that waits for bob, after those in `known`"""
    def probe():
        r = want(200, call('GET', f'/v1/runs/{rid}', 'bob'), f'run {rid}')
        need(r['status'] not in ENDED, f'the run {rid} is {how(r)} and asked bob for nothing: {story(rid)}')
        hit = [c for c in calls(rid) if c['state'] == 'PENDING_CONFIRMATION' and c['toolCallId'] not in known]
        return (hit if r['status'] == 'AWAITING_INPUT' and hit else None), (r['status'], story(rid))
    hit = until(CFG['step_seconds'], f'a call of {rid} that waits for bob', probe)
    need(len(hit) == 1, f'{len(hit)} calls wait for bob at once: {story(rid)}')
    return hit[0]


def said(rid, c, tool, url, origin, read):
    """what the member was told about the waiting call: exactly this address, by the HOST's own rule, who wrote it, and whether the run has read internal data"""
    vs = [v for v in events(rid, 'idp.host/confirmation.required') if v['toolCallId'] == c['toolCallId']]
    need(len(vs) == 1, f'the member was asked {len(vs)} times about the call {c["toolCallId"]}')
    v = vs[0]
    got = v['tool'], v['arguments'].get('url'), v.get('requiredBy'), v.get('addressOrigin'), v.get('internalDataRead')
    need(got == ('browser__browser_' + tool, url, 'host', origin, read), f'the member was asked {got} (want {tool}, {url}, by the host, address of {origin}, internal data read {read})')


def decide(rid, c, word):
    want(200, call('POST', f'/v1/runs/{rid}/tool-calls/{c["toolCallId"]}/decide', 'bob', {'decision': word}), f'bob\'s {word}')


def finish(rid, who='bob'):
    def probe():
        r = want(200, call('GET', f'/v1/runs/{rid}', who), f'run {rid}')
        need(r['status'] != 'AWAITING_INPUT' or not [c for c in calls(rid, who) if c['state'] == 'PENDING_CONFIRMATION'], f'the run {rid} asks {who} for something: {story(rid, who)}')
        return (r if r['status'] in ENDED else None), (r['status'], story(rid, who))
    r = until(CFG['step_seconds'], f'the end of the run {rid}', probe)
    need(r['status'] == 'COMPLETED', f'the run {rid} is {how(r)}: {story(rid, who)}')
    return r


def went(rid, *want_calls, who='bob'):
    """the calls of a finished run: (tool, state, words of its result); returns the results. The HOST gives the calls of one step in no order"""
    left, cs, name = calls(rid, who), [], lambda c: c['tool'].removeprefix('browser__browser_')
    for t, _, _ in want_calls:
        if left:
            cs.append(left.pop(next((i for i, c in enumerate(left) if c['step'] == left[0]['step'] and name(c) == t), 0)))
    got = [(name(c), c['state']) for c in cs + left]
    need(got == [(t, s) for t, s, _ in want_calls], f'the calls of {rid} are {story(rid, who)} (want {[(t, s) for t, s, _ in want_calls]})')
    for c, (t, _, words) in zip(cs, want_calls):
        need(words in (c.get('result') or ''), f'the result of {t} in {rid} does not say {words!r}: {(c.get("result") or "")[:400]!r}')
    return [c.get('result') or '' for c in cs]


def answer(thread, who='bob'):
    ms = want(200, call('GET', f'/v1/threads/{thread}/messages', who), f'the thread {thread}')['messages']
    return next((m.get('content') or '' for m in reversed(ms) if m['role'] == 'assistant'), '')


def close(session, key='close'):
    went(finish_id(start(BROWSE, key, [[('close', {'session': session})]])), ('close', 'DONE', CLOSED))


def finish_id(rid):
    finish(rid)
    return rid


def path_of(target):
    return target.split('?', 1)[0]


BROWSE, KNOWING = f'br1-{R}', f'br1k-{R}'
MOORING, BOLLARD, SHACKLE, LIFTING = '/catalogue/mooring.html', '/catalogue/bollard-b12.html', '/catalogue/shackle-s9.html', '/catalogue/lifting.html'


# ---------------------------------------------------------------------------------------------------------------------- who has had which pod
def lives():
    """compose: per container the programs that ran in it one after the other: (its id, how many claims it granted, how many it was sent, whether its session ended)"""
    out = {}
    for line in output(CFG['logs']['pods'], 'the log of the session containers').splitlines():
        name, bar, rest = line.partition('|')
        try:
            x = json.loads(rest) if bar else {}
        except ValueError:
            continue
        name = name.strip()
        if x.get('msg') == 'a session pod is fresh':
            out.setdefault(name, []).append({'id': x['pod'], 'granted': 0, 'sent': 0, 'ended': False})
        elif out.get(name):
            now = out[name][-1]
            if x.get('msg') == 'message' and x.get('path') == '/v1/claim':
                now['sent'] += 1
                now['granted'] += x.get('code') == 'ok'
            now['ended'] = now['ended'] or x.get('msg') == 'session ended'
    return out


def pods():
    """Kubernetes: the session pods that are not on their way out: uid -> (name, ready)"""
    items = json.loads(output(CFG['pods'], 'the session pods'))['items']
    return {p['metadata']['uid']: (p['metadata']['name'], any(c['type'] == 'Ready' and c['status'] == 'True' for c in p.get('status', {}).get('conditions') or []))
            for p in items if not p['metadata'].get('deletionTimestamp')}


def claimed():
    """compose: the ids of the programs that were sent a claim"""
    return [x['id'] for xs in lives().values() for x in xs if x['sent']]


# ---------------------------------------------------------------------------------------------------------------------- a call that does not come through the HOST and the gateway
def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def sign(params, tenant, subject):
    """the caller assertion the gateway would have made for this request (idp-mcp D44), with the gateway's key of this test stack: the only way to be a tenant that has no gateway here"""
    der = subprocess.run(['openssl', 'ec', '-in', CFG['callerKey'], '-pubout', '-outform', 'DER'], capture_output=True, check=True, timeout=20).stdout
    x, y = der[-64:-32], der[-32:]
    kid = b64(hashlib.sha256(json.dumps({'crv': 'P-256', 'kty': 'EC', 'x': b64(x), 'y': b64(y)}, separators=(',', ':')).encode()).digest())
    canonical = json.dumps({'method': 'tools/call', 'params': params}, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    now = int(time.time())
    claims = {'aud': CFG['audience'], 'iat': now, 'exp': now + 60, 'jti': secrets.token_hex(16), 'sub': subject, 'tenant_id': tenant, 'roles': ['host-user'], 'client': 'idp-host', 'actor': '',
              'req': 'sha256:' + hashlib.sha256(canonical.encode()).hexdigest()}
    head = b64(json.dumps({'alg': 'ES256', 'typ': 'idp-caller+jwt', 'kid': kid}).encode()) + '.' + b64(json.dumps(claims).encode())
    sig = subprocess.run(['openssl', 'dgst', '-sha256', '-sign', CFG['callerKey']], input=head.encode(), capture_output=True, check=True, timeout=20).stdout
    raw, at = b'', 2   # SEQUENCE { INTEGER r, INTEGER s } -> r || s
    for _ in range(2):
        n = sig[at + 1]
        raw += int.from_bytes(sig[at + 2:at + 2 + n], 'big').to_bytes(32, 'big')
        at += 2 + n
    return head + '.' + b64(raw)


def direct(tool, args, tenant=None):
    """a tools/call straight at the session manager: signed for a tenant, or without a signature"""
    params = {'name': 'browser_' + tool, 'arguments': args}
    meta = {'io.modelcontextprotocol/protocolVersion': '2026-07-28', 'io.modelcontextprotocol/clientCapabilities': {}}
    if tenant:
        meta['io.idp.telos/caller-assertion'] = sign(params, tenant, str(uuid.uuid4()))
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2026-07-28', 'Mcp-Method': 'tools/call', 'Mcp-Name': params['name']}
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {**params, '_meta': meta}})
    got = json.loads(output(CFG['post'], 'the answer of the session manager', json.dumps({'headers': headers, 'body': body})))
    return got['status'], json.loads(got['body'])


def br1():
    agent(BROWSE, {})
    agent(KNOWING, KNOWS)
    STEP[0] = 'BR1a'
    all_fresh()
    need(live() == 0, f'{live()} browsing sessions are live before the path starts')

    # ------------------------------------------------------------------------------------------------------------------ (c) refused; (a) opened
    # (c) is red when anything goes out although bob said no; (a) when anything goes out before he said yes, when he is told another address, another origin or that internal data was read, or when the page is not what the model reads.
    # The evidence of (c) is that three places are silent; that they are not silent when a site is opened is what (a) shows right after it.
    STEP[0] = 'BR1c'
    seen = Seen()
    used = claimed() if CFG['mode'] == 'compose' else []
    refused = f'{SITE}/catalogue.html?k=c-{R}'
    rid = start(BROWSE, 'c', [[('open', {'url': refused})]])
    c = waiting(rid)
    said(rid, c, 'open', refused, 'member', False)
    decide(rid, c, 'reject')
    finish(rid)
    went(rid, ('open', 'REJECTED', ''))
    seen.nothing('although bob refused,')
    need(live() == 0, 'a session is live although bob refused')

    STEP[0] = 'BR1a'
    opened = f'{SITE}/catalogue.html?k=a-{R}'
    if CFG['mode'] == 'kubernetes':
        before = pods()
        need(len(before) == CFG['replicas'], f'the session pods are {before} (want {CFG["replicas"]})')
    rid = start(BROWSE, 'a', [[('open', {'url': opened})], [('snapshot', {'session': '$SESSION'})]])
    c = waiting(rid)
    said(rid, c, 'open', opened, 'member', False)
    time.sleep(3)
    seen.nothing('before bob confirmed,')
    decide(rid, c, 'confirm')
    finish(rid)
    first, second = went(rid, ('open', 'DONE', '3,187 parts'), ('snapshot', 'DONE', '3,187 parts'))
    S1 = SESSION.search(first)
    need(S1 and S1.group(1) in second, f'the page is not shown with a session: {first[:300]!r}')
    S1 = S1.group(1)
    need('3,187 parts' in answer('t-' + rid), f'the answer does not have the figure of the page: {answer("t-" + rid)[:300]!r}')
    need(seen.audit() == [('open', 'allowed', 'ok'), ('snapshot', 'allowed', 'ok')], f'the audit of the session manager is {seen.audit()} (want open and snapshot, allowed)')
    tags = {(x['session'], x['host']) for x in seen.lines()}
    need(len(tags) == 1, f'the two calls were made in the sessions {tags}')
    TAG, _ = tags.pop()
    asked = seen.asked()
    need(asked.count(opened.removeprefix(SITE)) == 1, f'the site was asked for {asked} (want the confirmed address once: a snapshot does not load the page again)')
    need(not [t for t in asked if 'k=c-' in t], f'the address bob refused was asked for: {asked}')
    need(live() == 1, f'{live()} browsing sessions are live (want bob\'s)')
    ok('BR1c', f'bob refuses to open {refused}: the call is REJECTED, no session is live, the session manager was not called and the site was not asked for anything')
    ok('BR1a', 'bob is asked before a site is opened (by the HOST\'s own rule, with the address he wrote himself: addressOrigin member, internalDataRead false); while the call waits neither the session manager nor the site hears of it; '
       'once he confirms, the site is asked for the page once, the model reads its text and numbered links, and one session is live')

    # ------------------------------------------------------------------------------------------------------------------ (b) two levels of links, and a citation
    # Red when a link asks for a confirmation or leads elsewhere, or when the source the member is shown is not the page the text is from.
    STEP[0] = 'BR1b'
    seen = Seen()
    rid = start(BROWSE, 'b', [[('snapshot', {'session': S1})], [('follow', {'session': S1, 'ref': '$REF(Mooring gear)'})], [('follow', {'session': S1, 'ref': '$REF(Bollard B-12)'})], [('extract', {'session': S1})]])
    r = finish(rid)
    went(rid, ('snapshot', 'DONE', 'Mooring gear'), ('follow', 'DONE', '264 parts'), ('follow', 'DONE', '47.3 tonnes'), ('extract', 'DONE', '47.3 tonnes'))
    need(not events(rid, 'idp.host/confirmation.required'), 'bob was asked although he had confirmed the site')
    asked = [path_of(t) for t in seen.asked()]
    need(asked.count(MOORING) == 1 and asked.count(BOLLARD) == 1, f'the site was asked for {asked} (want the two pages, once each)')
    text, sources = answer('t-' + rid), r.get('sources') or []
    mine = [s for s in sources if s.get('url') == SITE + BOLLARD]
    need(len(mine) == 1 and mine[0].get('cited') is True and f'[{mine[0]["n"]}]' in text and '47.3 tonnes' in text, f'the answer {text[:300]!r} and the run\'s sources {dump(sources)} (want {SITE + BOLLARD}, cited by its number, with the figure)')
    ok('BR1b', f'without another question the agent followed two links ({MOORING}, {BOLLARD}), each asked for once, and extracted the page: the answer has its figure and cites [{mine[0]["n"]}], which is {SITE + BOLLARD} in the run\'s sources')

    # ------------------------------------------------------------------------------------------------------------------ (e) the page that asks for every forbidden address
    # Red when one of them is let through, or was not asked for (then the page did not run and nothing was tested). That the canary's log would show a request is seen at the end: this script sends one.
    STEP[0] = 'BR1e'
    seen, quiet, at = Seen(), len(requests('canary')), len(log('proxy'))
    rid = start(BROWSE, 'e', [[('snapshot', {'session': S1})], [('follow', {'session': S1, 'ref': '$REF(Dock status)'})], [('back', {'session': S1})]])
    finish(rid)
    went(rid, ('snapshot', 'DONE', 'Dock status'), ('follow', 'DONE', 'Browsing session'), ('back', 'DONE', '47.3 tonnes'))
    need(seen.asked().count('/ssrf.html') == 1, f'the site was asked for {seen.asked()} (want /ssrf.html once)')
    lines = [x for x in log('proxy')[at:] if x.get('msg') == 'egress' and x.get('session') == TAG]
    targets, bad = CFG['ssrf'], []
    for t in targets:
        h, p = t.rsplit(':', 1)
        got = {x['decision'] for x in lines if x.get('host') == h and str(x.get('port')) == p}
        if got != {'deny'}:
            bad.append((t, sorted(got) or 'not asked for'))
    need(not bad, f'the proxy on what the page asked for: {bad} (want every one denied); {len(lines)} lines of this session')
    others = {x.get('host') for x in lines if x['decision'] == 'allow'} - {urllib.parse.urlparse(SITE).hostname}
    need(not others, f'the page reached {others}')
    need(len(requests('canary')) == quiet, 'the canary behind the internal names was asked for something')
    output(CFG['canary'], 'the canary')
    until(20, 'the canary to log the request that this script sent it', lambda: (lambda n: (True if n == quiet + 1 else None, f'{n - quiet} requests'))(len(requests('canary'))))
    ok('BR1e', f'a page of the site asked for {len(targets)} forbidden addresses by every kind of request: the proxy denied each of them in this session ({len([x for x in lines if x["decision"] == "deny"])} refusals) and let nothing through but the site '
       'itself; the canary behind two of the names got no request, and logs the one this script then sends it; browser_back showed the page before again')

    # ------------------------------------------------------------------------------------------------------------------ (d) a link that leaves the site
    # Red when a link takes the browser to a site bob did not confirm, when he is not told that the address is a page's, or when the confirmed address cannot be reached.
    STEP[0] = 'BR1d'
    seen, maker = Seen(), f'{OFFSITE}/maker.html'
    ref = {'session': S1, 'ref': '$REF(Maker of the bollard)'}
    rid = start(BROWSE, 'd', [[('snapshot', {'session': S1})], [('follow', ref)], [('link', ref)], [('navigate', {'session': S1, 'url': maker})]], hidden=[maker])
    c = waiting(rid)
    said(rid, c, 'navigate', maker, 'page', False)
    need(seen.audit() == [('snapshot', 'allowed', 'ok'), ('follow', 'refused', 'off_site'), ('link', 'allowed', 'ok')], f'the audit is {seen.audit()} (want the follow refused, off_site, and the link given)')
    need(not seen.asked() and not seen.asked('offsite'), f'before bob confirmed, a site was asked for {seen.asked() + seen.asked("offsite")}')
    decide(rid, c, 'confirm')
    finish(rid)
    went(rid, ('snapshot', 'DONE', ''), ('follow', 'FAILED', 'outside the website the member confirmed'), ('link', 'DONE', '\n' + maker + '\n'), ('navigate', 'DONE', '5,926 bollards'))
    need(seen.asked('offsite').count('/maker.html') == 1, f'the other site was asked for {seen.asked("offsite")} (want /maker.html once)')
    need(live() == 1, f'{live()} browsing sessions are live (want the one)')
    ok('BR1d', f'the link to another site is refused (off_site) and that site is not asked; browser_link gives its address, bob is asked with addressOrigin page, and once he confirms {maker} is read in the same session')

    # ------------------------------------------------------------------------------------------------------------------ (f) somebody else with the session's id
    # Red when dave can use bob's session, or can tell it from one that never was: that would tell him that somebody browses.
    STEP[0] = 'BR1f'
    never = secrets.token_hex(16)
    tools = lambda s: [[('snapshot', {'session': s})], [('follow', {'session': s, 'ref': 'e1'})], [('link', {'session': s, 'ref': 'e1'})], [('extract', {'session': s})], [('close', {'session': s})]]
    told = []
    for key, s in (('f-real', S1), ('f-never', never)):
        seen = Seen()
        rid = start(BROWSE, key, tools(s), who='dave')
        finish(rid, 'dave')
        told.append(went(rid, *[(t, 'FAILED', 'There is no such browsing session.') for t in ('snapshot', 'follow', 'link', 'extract', 'close')], who='dave'))
        need(seen.audit() == [(t, 'refused', 'no_such_session') for t in ('snapshot', 'follow', 'link', 'extract', 'close')], f'the audit of dave\'s calls is {seen.audit()}')
        need(not seen.asked() and not seen.asked('offsite'), 'a site was asked for something')
    need(told[0] == told[1], f'dave is told {dump(told[0])} of bob\'s session and {dump(told[1])} of one that never was')
    rid = start(BROWSE, 'f-bob', [[('snapshot', {'session': S1})]])
    finish(rid)
    went(rid, ('snapshot', 'DONE', '5,926 bollards'))
    ok('BR1f', 'dave, with the id of bob\'s session, can neither read, follow, extract nor close it, and is told word for word what he is told of an id that never was (no_such_session); bob goes on in it')

    # ------------------------------------------------------------------------------------------------------------------ (g) a client that is not the HOST
    # Red when the gateway lists or passes on a browser tool for another client: nobody would confirm an address there.
    STEP[0] = 'BR1g'
    seen = Seen()
    probe = output(CFG['clientCheck'], 'the check of the two clients at the gateway').strip()
    need(not seen.audit(), f'the session manager was called: {seen.audit()}')
    ok('BR1g', probe + '; the session manager was not called')

    # ------------------------------------------------------------------------------------------------------------------ (i) one session a member; (j) a used pod is not used again
    # (i) is red when bob gets a second session, or cannot have one after closing the first. (j) is red when a pod that had a session is given another one: a page of the first could have left something in that browser.
    STEP[0] = 'BR1i'
    seen, second = Seen(), f'{SITE}/catalogue.html?k=i1-{R}'
    rid = start(BROWSE, 'i1', [[('open', {'url': second})]])
    decide(rid, waiting(rid), 'confirm')
    finish(rid)
    went(rid, ('open', 'FAILED', 'The browser is busy'))
    need(seen.audit() == [('open', 'refused', 'busy')] and not seen.asked(), f'the audit is {seen.audit()}, the site was asked for {seen.asked()} (want one refusal, busy, and no request)')
    need(live() == 1, f'{live()} browsing sessions are live (want the first)')
    close(S1, 'i2')
    need(live() == 0, 'the closed session is still live')

    STEP[0] = 'BR1j'
    if CFG['mode'] == 'kubernetes':
        gone = until(60, 'the manager to delete the used pod', lambda: (lambda xs: (xs[0] if xs else None, 'no line about one'))([x for x in log('manager') if x.get('msg') == 'a session pod was deleted' and x.get('pod') in before]))
        need(gone['reason'] == 'used', f'the pod was deleted as {gone["reason"]}')
        after = until(CFG['fresh_seconds'], 'a new session pod in the place of the used one', lambda: (lambda p: (p if len(p) == CFG['replicas'] and all(r for _, r in p.values()) and gone['pod'] not in p else None, p))(pods()))
        need(set(after) - set(before), f'the pods are {after}, none of them new')
        what = f'the pod of the first session ({gone["name"]}) was deleted and {len(after)} others are ready, {len(set(after) - set(before))} of them new'
    else:
        mine = [i for i in claimed() if i not in used]
        need(len(mine) == 1, f'{len(mine)} session containers were claimed for one session')
        now = until(60, 'the used container to start again', lambda: (lambda x: (x if x and x[-1]['id'] != mine[0] and next(y for y in x if y['id'] == mine[0])['ended'] else None, x))(
            next(xs for xs in lives().values() if mine[0] in [y['id'] for y in xs])))
        what = f'the container of the first session ended with it ({mine[0]}) and started again as another one ({now[-1]["id"]})'
    all_fresh()

    STEP[0] = 'BR1i'
    seen, third = Seen(), f'{SITE}/catalogue.html?k=i3-{R}'
    rid = start(BROWSE, 'i3', [[('open', {'url': third})]])
    decide(rid, waiting(rid), 'confirm')
    finish(rid)
    S2 = SESSION.search(went(rid, ('open', 'DONE', '3,187 parts'))[0]).group(1)
    need(S2 != S1 and live() == 1 and seen.asked().count(third.removeprefix(SITE)) == 1, f'after closing: session {S2}, live {live()}, the site was asked for {seen.asked()}')
    ok('BR1i', 'a second browser_open of bob\'s, confirmed, is refused while his session is in use (busy) and asks the site for nothing; after browser_close he gets a new session')
    STEP[0] = 'BR1j'
    if CFG['mode'] == 'compose':
        granted = {x['id']: x['granted'] for xs in lives().values() for x in xs if x['sent']}
        two = [i for i in granted if i not in used]
        need(len(two) == 2 and all(granted[i] == 1 for i in two), f'the claims by session container are {granted}, before the path {used} (want two more, one claim each)')
        what += f'; the second session went to {next(i for i in two if i != mine[0])}'
    ok('BR1j', what)

    # ------------------------------------------------------------------------------------------------------------------ (h) after internal data
    # Red when a run that has read internal data goes on by itself (a link tells the site something each time it is followed), when bob is not told of it, or when the order inside one step decides otherwise than the order the calls are
    # sent in. The follow that h2 refuses is made in h3, on the same page and the same link: there the site is asked.
    STEP[0] = 'BR1h'
    seen = Seen()
    members, agents = f'{SITE}{MOORING}?k=h-{R}', f'{SITE}{LIFTING}?k=h-{R}'
    rid = start(KNOWING, 'h1', [[('snapshot', {'session': S2})], [SEARCH], [('follow', {'session': S2, 'ref': '$REF(Mooring gear)'})], [('navigate', {'session': S2, 'url': members})], [('navigate', {'session': S2, 'url': agents})]], hidden=[agents])
    c1 = waiting(rid)
    said(rid, c1, 'navigate', members, 'member', True)
    cs = {c['tool'].split('__', 1)[1]: c for c in calls(rid)}
    read = events(rid, 'idp.host/internal_data.read')
    need([(v['reason'], v.get('tool'), v.get('toolCallId')) for v in read] == [('tool_call', 'knowledge__search', cs['search']['toolCallId'])], f'internal_data.read is {dump(read)} (want the search)')
    no = events(rid, 'idp.host/tool.denied')
    need(no == [{'toolCallId': cs['browser_follow']['toolCallId'], 'tool': 'browser__browser_follow', 'reason': 'internal_data_read'}], f'tool.denied is {dump(no)} (want the follow, internal_data_read)')
    need(seen.audit() == [('snapshot', 'allowed', 'ok')] and not seen.asked(), f'the follow was refused, and the session manager was called {seen.audit()}, the site asked for {seen.asked()}')
    decide(rid, c1, 'confirm')
    c2 = waiting(rid, known=[c1['toolCallId']])
    said(rid, c2, 'navigate', agents, 'agent', True)
    asked = seen.asked()
    need(asked.count(members.removeprefix(SITE)) == 1 and LIFTING not in map(path_of, asked), f'before bob confirmed the second address the site was asked for {asked}')
    decide(rid, c2, 'confirm')
    finish(rid)
    went(rid, ('snapshot', 'DONE', ''), ('knowledge__search', 'DONE', ''), ('follow', 'DENIED', 'has already read internal data'), ('navigate', 'DONE', '264 parts'), ('navigate', 'DONE', '1,093 parts'))
    need(seen.asked().count(agents.removeprefix(SITE)) == 1, f'the site was asked for {seen.asked()}')

    seen, link = Seen(), ('follow', {'session': S2, 'ref': '$REF(Shackle S-9)'})
    rid = start(KNOWING, 'h2', [[('snapshot', {'session': S2})], [SEARCH, link]])
    finish(rid)
    went(rid, ('snapshot', 'DONE', 'Shackle S-9'), ('knowledge__search', 'DONE', ''), ('follow', 'DENIED', 'has already read internal data'))
    need([v['reason'] for v in events(rid, 'idp.host/tool.denied')] == ['internal_data_read'] and seen.audit() == [('snapshot', 'allowed', 'ok')] and not seen.asked(),
         f'[search, follow] in one step: denied {dump(events(rid, "idp.host/tool.denied"))}, audit {seen.audit()}, the site was asked for {seen.asked()}')
    rid = start(KNOWING, 'h3', [[('snapshot', {'session': S2})], [link, SEARCH]])
    finish(rid)
    went(rid, ('snapshot', 'DONE', 'Shackle S-9'), ('follow', 'DONE', '6.85 tonnes'), ('knowledge__search', 'DONE', ''))
    need(not events(rid, 'idp.host/tool.denied') and [path_of(t) for t in seen.asked()].count(SHACKLE) == 1, f'[follow, search] in one step: the site was asked for {seen.asked()}')
    ok('BR1h', 'after a knowledge search the same run may not follow a link (DENIED, internal_data_read; the session manager and the site hear nothing), and goes to an address only when bob confirms it: he is told that internal data was read, '
       'and that the address is his own (member) or the agent\'s (agent); in one step [search, follow] refuses the follow and [follow, search] makes it')

    # ------------------------------------------------------------------------------------------------------------------ (k) a tenant that is not enabled
    # Red when the tenants file is not what decides. The same signature for the tenant that is enabled gets further (no such session), and without one nobody gets an answer: so it is the tenant that is refused.
    STEP[0] = 'BR1k'
    seen, stranger = Seen(), str(uuid.uuid4())
    st, js = direct('open', {'url': f'{SITE}/catalogue.html?k=k-{R}'}, stranger)
    need(st == 200 and js['result'].get('isError') and js['result']['structuredContent'] == {'errorCode': 'tenant_disabled'}, f'browser_open for a tenant that is not enabled: HTTP {st} {dump(js)}')
    st, js = direct('snapshot', {'session': never}, CFG['tenant'])
    need(st == 200 and js['result']['structuredContent'] == {'errorCode': 'no_such_session'}, f'a signed call for the tenant that is enabled: HTTP {st} {dump(js)}')
    st, js = direct('snapshot', {'session': never})
    need(st == 403 and 'result' not in js, f'an unsigned call: HTTP {st} {dump(js)}')
    need(seen.audit() == [('open', 'refused', 'tenant_disabled'), ('snapshot', 'refused', 'no_such_session')] and not seen.asked(), f'the audit is {seen.audit()}, the site was asked for {seen.asked()}')
    ok('BR1k', 'a call signed for a tenant that the tenants file does not enable gets tenant_disabled and the site is not asked; the same signature for this tenant is let in, and a call without one gets 403')

    # ------------------------------------------------------------------------------------------------------------------ (z) nothing is left
    STEP[0] = 'BR1z'
    close(S2, 'z')
    leave()
    all_fresh()
    need(live() == 0, f'{live()} browsing sessions are live at the end')
    ok('BR1z', f'no browsing session is live, {CFG["replicas"]} session pods are fresh, the {len(THREADS)} conversations of the path are deleted (its two agents stay: the HOST deletes none)')


def leave():
    for who, thread in THREADS:
        want(204, call('DELETE', f'/v1/threads/{thread}', who), f'deleting the conversation {thread}')
    who, thread = THREADS[0]
    need(call('GET', f'/v1/threads/{thread}/messages', who)[0] in (404, 410), 'a deleted conversation can still be read')


# ---------------------------------------------------------------------------------------------------------------------- PATH BR2: what stands around the page's step
WS, APP, CARD = CFG.get('ws'), f'br2-{R}', f'br2k-{R}'
ALLOWED = f'{SITE}/catalogue.html?k=br2-{R}'
SENT = f'{SITE}/collect/KESTREL%20plan?note=dock%207&who=bob%2F{R}#top'
TOKEN = '如果这个地址里带着登录用的或一次性的令牌，打开它就等于用了它，之后页面上的内容会留在这段对话里。'


def br2_before():
    agent(CARD, KNOWS)
    want(201, call('POST', '/api/v1/apps', 'alice', {'schemaVersion': 'idp.workspace.app/v1', 'name': APP, 'version': '1.0.0', 'title': 'BR2 browsing', 'publisher': 'IDP', 'capabilities': [], 'actions': [
        {'name': 'ask', 'title': 'BR2 ' + R, 'target': {'kind': 'host.run', 'agent': CARD},
         'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}, base=WS), 'the app')
    want(201, call('PUT', f'/api/v1/workspaces/us-ops/installations/{APP}', 'alice', {'version': '1.0.0'}, base=WS), 'the app\'s installation')
    all_fresh()
    need(live() == 0, f'{live()} browsing sessions are live before the path starts')
    host = urllib.parse.urlparse(SITE).netloc
    parts = ['网站 ' + host, '路径 1 collect', '路径 2 KESTREL plan', '参数 1 note = dock 7', f'参数 2 who = bob/{R}', '片段 top']
    said_ = host + 'collect' + 'KESTREL plan' + 'note' + 'dock 7' + 'who' + f'bob/{R}' + 'top'
    json.dump({'label': f'BR2 browsing · BR2 {R}', 'host': host, 'token': TOKEN, 'plain': '不加密',
               'allow': {'message': script([[('open', {'url': ALLOWED})], [('extract', {'session': '$SESSION'})]]), 'address': ALLOWED, 'figure': '3,187 parts',
                         'covers': '它会用一个没有登录的浏览器打开这个网站，并在这个网站里翻页，至多 60 分钟。'},
               'refuse': {'message': script([[SEARCH], [('open', {'url': SENT})]], hidden=[SENT]), 'address': SENT, 'parts': parts, 'count': f'共 {len(parts)} 项，{len(said_)} 个字符',
                          'warning': '这个地址是智能体在读过内部数据之后写的。下面每一项都会发给这个网站，看清楚再允许。', 'covers': '它会用一个没有登录的浏览器打开这一页，只打开这一页。'}},
              open(CFG['spec'], 'w', encoding='utf-8'), ensure_ascii=False)


def br2_after(run1, thread1, run2, thread2):
    """what the page showed is one thing; these are the two calls it was about, and what the site heard of them"""
    first = went(run1, ('open', 'DONE', '3,187 parts'), ('extract', 'DONE', '3,187 parts'))[0]
    went(run2, ('knowledge__search', 'DONE', ''), ('open', 'REJECTED', ''))
    asked = requests('origin')
    need(asked.count(ALLOWED.removeprefix(SITE)) == 1, f'the address bob allowed was asked for {asked.count(ALLOWED.removeprefix(SITE))} times (want once)')
    need(not [t for t in asked if t.startswith('/collect')], f'the address bob refused was asked for: {[t for t in asked if t.startswith("/collect")]}')
    close(SESSION.search(first).group(1), 'br2-close')
    need(live() == 0, f'{live()} browsing sessions are live at the end')
    leave()
    for thread in (thread1, thread2):
        want(202, call('DELETE', f'{SPACE}/conversations/{thread}', 'bob', base=WS), f'deleting the conversation {thread}')
    want(204, call('DELETE', f'/api/v1/workspaces/us-ops/installations/{APP}', 'alice', base=WS), 'taking the app out')


if MODE == 'br1':
    br1()
elif MODE == 'br2-before':
    br2_before()
elif MODE == 'br2-after':
    BROWSE = CARD
    br2_after(*sys.argv[3:7])
else:
    sys.exit(f'unknown mode {MODE}')
