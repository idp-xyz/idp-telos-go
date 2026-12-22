"""PATH X1 (H6: deleting a conversation and erasing a person; docs/adr/h6-erasure-design.md section 9; idp-host D102-D121, idp-cmi D82, idp-workspace D37, idp-mcp D55).

    python3 -I deploy/compose/x1_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_x1.sh (tokens, ids, the psql command of the compose database, the compose logs command). Every step prints `ID<TAB>what it proved` (path_x1.sh turns each into the PASS
line of that id) and the first failure prints `FAIL: PATH X1x ...` to stderr and exits 1. The person erased is frank; gina is a member who must be untouched; mia is an eraser of another tenant.
The secret phrases never go to a log of this script: a hit is reported by table or service and a count, never by the line.
"""
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.parse
import http.client

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
WS, CMI, HOST, REG = CFG['ws'], CFG['cmi'], CFG['host'], CFG['registry']
T = CFG['tokens']
R = CFG['r']
STEP = ['X1']


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def call(base, method, path, token, body=None, headers=None, timeout=60):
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


def sql(db, q):
    out = subprocess.run(CFG['psql'] + [CFG['dbs'][db], '-Atc', q], capture_output=True, text=True, timeout=120)
    need(out.returncode == 0, f'psql {db} failed: {out.stderr[:200]}')
    return out.stdout.strip()


def count(db, q):
    return int(sql(db, q))


def ids_in(xs):
    return ','.join("'" + x + "'" for x in xs) or "''"


FRANK, GINA = CFG['ids']['frank'], CFG['ids']['gina']
S1, S2, S3, G1 = CFG['phrases']          # frank's three secrets (the deleted conversation, the file, the other conversation) and gina's
Q, TQ = CFG['q'], CFG['tq']

# ---------------------------------------------------------------------------------------------------------------------------------- setup
STEP[0] = 'X1a'
HA, HP = T['hostadmin'], T['hostapprover']
ctx = {'cmi': True, 'purpose': 'assist', 'maxItems': 5, 'kinds': ['knowledge'], 'tools': ['knowledge__search', 'knowledge__read', 'knowledge__find']}
model = {'provider': 'local', 'model': 'fake-1'}


def agent(name, definition):
    want(201, call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': definition}), f'agent {name}')
    rel = want(201, call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA, None), f'release of {name}')['releaseId']
    want(200, call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP, None), f'approval of {name}')


KID, LEAD = f'x1-kid-{R}', f'x1-lead-{R}'
agent(KID, {'instructions': 'Read the web and cite each source as [n].', 'model': model, 'tools': {'gateway': 'edge', 'allow': ['web__web_search', 'web__web_fetch']},
            'confirmation': {'default': 'auto', 'tools': {'web__web_fetch': 'confirm'}}, 'limits': {'confirmationTimeoutSeconds': 900}})
agent(LEAD, {'instructions': 'Answer from the knowledge base, delegate web reading, cite as [n].', 'model': model, 'tools': {'gateway': 'edge', 'allow': ['web__web_search']},
             'confirmation': {'default': 'auto'}, 'subagents': [{'name': KID, 'description': 'Reads the web.'}], 'context': ctx})
want(201, call(WS, 'POST', '/api/v1/apps', T['alice'], {'schemaVersion': 'idp.workspace.app/v1', 'name': 'x1ask', 'version': '1.0.0', 'title': 'X1 questions', 'publisher': 'IDP', 'capabilities': [],
      'actions': [{'name': 'ask', 'title': 'Ask', 'target': {'kind': 'host.run', 'agent': LEAD}, 'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}), 'app x1ask')
want(201, call(WS, 'PUT', '/api/v1/workspaces/us-ops/installations/x1ask', T['alice'], {'version': '1.0.0'}), 'install x1ask')
for m in ('frank', 'gina'):
    want(200, call(WS, 'PUT', f'/api/v1/workspaces/us-ops/members/{m}', T['alice'], {'roles': []}), f'{m} joins us-ops')
# the knowledge the questions are asked about: an enterprise document about the pickup slot, so that the first package of a question is not empty
want(201, call(CMI, 'POST', '/api/v1/knowledge/documents', T['alice'], {'source': CFG['src_doc'], 'knowledgeBase': CFG['kb_ent'], 'uri': f'kb://{CFG["kb_ent"]}/x1.md', 'title': 'X1 notes',
      'text': '# X1 notes\n\nThe notes keep the pickup slot at nine. The slot is the same every day.\n'}), 'the knowledge document')   # no secret in it: the secrets are in the questions only, so that a package that holds one is a package of that question


def ask(who, message, thread=None, app='x1ask', action='ask', extra=None):
    body = {'app': app, 'action': action, 'input': dict({'message': message}, **(extra or {}))}
    if thread:
        body['threadId'] = thread
    js = want(201, call(WS, 'POST', '/v1/workspaces/us-ops/actions/invoke', T[who], body), f'{who} asks {message[:30]!r}')
    return js['result']['id'], js['result']['threadId']


def run_of(who, run):
    st, js = call(HOST, 'GET', f'/v1/runs/{run}', T[who])
    return js if st == 200 else {'status': f'HTTP {st}'}


def wait_run(who, run, seconds=120):
    t0 = time.time()
    while True:
        r = run_of(who, run)
        if r.get('status') in ('COMPLETED', 'FAILED', 'CANCELLED'):
            need(r['status'] == 'COMPLETED', f'run {run} ended {r["status"]}')
            return r
        need(time.time() - t0 < seconds, f'run {run} is {r.get("status")} after {seconds} s')
        time.sleep(1)


# C1: the conversation that will be deleted: a question with the secret (knowledge tools, a package, a remembered memory), then a delegation to two sub-agents whose page reads wait for the member
R1, T1 = ask('frank', f'know: {S1} what is the pickup slot', None)
wait_run('frank', R1)
R2, _ = ask('frank', f'fan: web: {Q} ;; web: {TQ}', T1)
kids = []
t0 = time.time()
while True:
    st, js = call(HOST, 'GET', f'/v1/runs/{R2}/subruns', T['frank'])
    kids = [r['runId'] for r in (js or {}).get('runs', [])] if st == 200 else []
    pend = []
    for k in kids:
        _, c = call(HOST, 'GET', f'/v1/runs/{k}/tool-calls', T['frank'])
        pend += [(k, x['toolCallId']) for x in (c or {}).get('toolCalls', []) if x['state'] == 'PENDING_CONFIRMATION']
    if len(kids) == 2 and len(pend) == 2:
        break
    need(time.time() - t0 < 120, f'the sub-agents of {R2} are {kids}, {len(pend)} wait for confirmation')
    time.sleep(1)
TREE = [R1, R2] + kids
# C2: frank's file conversation: an uploaded Word file with the secret, edited by the office agent and delivered back (path J's flow)
data = open(CFG['docx'], 'rb').read()
u = urllib.parse.urlparse(WS)
conn = http.client.HTTPConnection(u.hostname, u.port, timeout=60)
conn.request('POST', '/v1/workspaces/us-ops/files?name=secret.docx', body=data, headers={'Authorization': 'Bearer ' + T['frank'], 'Content-Type': 'application/octet-stream'})
r = conn.getresponse(); fb = r.read(); conn.close()
need(r.status == 201, f'frank could not upload the file: HTTP {r.status}')
FILE_ID = json.loads(fb)['id']
code = f'officecli set in.docx "/body/p[1]" --prop text={S2}-edited && officecli validate in.docx && cp in.docx out.docx && officecli view out.docx text'
R_FILE, T_FILE = ask('frank', 'edit office: ' + code, None, app='office', action='office.run', extra={'files': [FILE_ID]})
t0 = time.time()
while True:
    st, js = call(WS, 'GET', '/v1/workspaces/us-ops/files?source=run:' + R_FILE, T['frank'])
    delivered = (js or {}).get('files') or [] if st == 200 else []
    if delivered:
        break
    need(time.time() - t0 < 180, 'the office run delivered no file')
    time.sleep(1)
# C3: frank's other conversation (it must survive the deletion of C1) and gina's own
R3, T3 = ask('frank', f'know: {S3} and the slot', None)
wait_run('frank', R3)
R4, T4 = ask('gina', f'know: {G1} and the slot', None)
wait_run('gina', R4)
need(count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id IN ('{T1}', {ids_in(kids)})") > 0, 'the conversation to delete has no messages in the HOST')
need(count('cmi', f"SELECT count(*) FROM context_packages WHERE document ILIKE '%{S1}%'") >= 1, 'no package of the CMI has the first question: the check would prove nothing')
need(count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R1}%'") >= 1, 'the CMI has no memory of the first run (the HOST remembers a turn): the check would prove nothing')
need(count('workspace', f"SELECT count(*) FROM action_invocations WHERE result->>'threadId' = '{T1}'") >= 2, 'the Workspace has no invocation of the conversation')
GW0 = len([x for x in want(200, call(REG, 'GET', '/api/v1/invocations', T['mcp_operator']), 'gateway invocations').get('invocations', []) if 'web_fetch' in json.dumps(x)])
BEFORE = {'T3msgs': count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T3}'"), 'T4msgs': count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T4}'"),
          'mem3': count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R3}%'"), 'mem4': count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R4}%'")}
need(BEFORE['T3msgs'] > 0 and BEFORE['T4msgs'] > 0 and BEFORE['mem3'] > 0 and BEFORE['mem4'] > 0, f'the other conversations are not seeded: {BEFORE}')
ok('X1a', f'frank seeded three conversations through the Workspace: C1 (a question with the secret phrase, the HOST\'s knowledge tools and a package, a remembered memory, then a delegation to two sub-agents ({len(kids)}) '
          f'whose page reads wait for his confirmation), C2 (an uploaded Word file and the file the office agent delivered back), C3 (another question); gina has a conversation of her own')

# ---------------------------------------------------------------------------------------------------------------------------------- deletion of one conversation
STEP[0] = 'X1b'
st, js = call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{T1}', T['frank'])
need(st in (200, 202), f'frank deleting his conversation: HTTP {st} {json.dumps(js)[:200]}')
need(call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{T4}', T['frank'])[0] == 404, 'frank can delete gina\'s conversation (want 404, whatever the reason)')
need(call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{T3}', T['gina'])[0] == 404, 'gina can delete frank\'s conversation')
t0 = time.time()
while True:   # the list shows a deletion only while it is not done (idp-workspace D37-5): the job is done when it is no longer listed, and the HOST's content is then gone
    st, js = call(WS, 'GET', '/v1/workspaces/us-ops/conversations', T['frank'])
    need(st == 200, f'the conversation list: HTTP {st}')
    rows = [d for d in (js or {}).get('deletions') or [] if d.get('threadId') == T1]
    need(T1 not in {c.get('threadId') for c in (js or {}).get('conversations') or []}, 'the deleted conversation is still listed')
    if not rows or rows[0].get('status') == 'done':
        if count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id IN ('{T1}', {ids_in(kids)})") == 0:
            break
    need(time.time() - t0 < 120, f'the deletion of {T1} is {rows[0].get("status") if rows else "no longer listed"} after 120 s and its messages are still in the HOST')
    time.sleep(1)
CHILD_THREADS = kids
need(count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id IN ('{T1}', {ids_in(kids)})") == 0, 'messages of the deleted conversation tree are left in the HOST')
for tbl in ('run_events', 'tool_calls', 'run_sources'):
    need(count('host', f"SELECT count(*) FROM {tbl} WHERE run_id IN ({ids_in(TREE)})") == 0, f'{tbl} of the deleted tree are left in the HOST')
need(count('host', f"SELECT count(*) FROM citation_counters WHERE thread_id = '{T1}'") == 0, 'the citation counter of the deleted conversation is left')
need(count('host', f"SELECT count(*) FROM runs WHERE id IN ({ids_in(TREE)}) AND erased_at IS NULL") == 0, 'a run of the deleted tree is not a tombstone')
need(count('host', f"SELECT count(*) FROM run_steps WHERE run_id IN ({ids_in(TREE)})") >= 1, 'the usage record (run_steps) of the tree was deleted: deleting a conversation must not return quota')
# the HOST tells the CMI itself, from a durable outbox with retries (idp-host D106: one batch at once and one after the settle time, 60 s, for memory writes in flight): wait for it, bounded
CMI_LEFT = lambda: (count('cmi', f"SELECT count(*) FROM context_packages WHERE document ILIKE '%{S1}%'"),
                    count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R1}%' AND content NOT LIKE '[erased]%'") + count('cmi', f"SELECT count(*) FROM memory_records WHERE content ILIKE '%{S1}%'"))
t0 = time.time()
while CMI_LEFT() != (0, 0):
    need(time.time() - t0 < 150, f'150 s after the deletion the CMI still has (packages with the first question, memories of the deleted runs) = {CMI_LEFT()}; the HOST\'s outbox holds {count("host", "SELECT count(*) FROM cmi_redaction_outbox WHERE done_at IS NULL")} row(s)')
    time.sleep(2)
CMI_WAIT = round(time.time() - t0)
need(count('cmi', f"SELECT count(*) FROM context_packages WHERE document ILIKE '%{S1}%'") == 0, 'a package of the CMI still holds the first question')
need(count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R1}%' AND content NOT LIKE '[erased]%'") == 0 and count('cmi', f"SELECT count(*) FROM memory_records WHERE content ILIKE '%{S1}%'") == 0,
     'a memory of the deleted conversation is left in the CMI')
need(count('workspace', f"SELECT count(*) FROM inbox_items WHERE external_ref IN ({ids_in(['run:' + r for r in TREE])})") == 0, 'inbox items of the deleted conversation are left in the Workspace')
need(count('workspace', f"SELECT count(*) FROM action_invocations WHERE result->>'threadId' = '{T1}'") == 0, 'the invocations of the deleted conversation still name its thread')
AFTER = {'T3msgs': count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T3}'"), 'T4msgs': count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T4}'"),
         'mem3': count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R3}%'"), 'mem4': count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R4}%'")}
need(AFTER == BEFORE, f'the other conversations changed: {BEFORE} -> {AFTER}')
need(call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T3}/messages', T['frank'])[0] == 200 and call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T4}/messages', T['gina'])[0] == 200, 'an untouched conversation is not readable')
ok('X1b', f'frank deleted conversation C1 ({len(TREE)} runs with its two sub-agents) through the Workspace: nothing of it is left in the HOST (no messages, events, tool calls, sources, counter; the runs are tombstones, run_steps stay), '
          f'in the Workspace (no inbox item, the invocations no longer name the thread) or in the CMI (no package with his question, no memory with run:{R1}); his other conversation and gina\'s are untouched ({AFTER})')

# ---------------------------------------------------------------------------------------------------------------------------------- what a deleted conversation answers, and the confirmation that comes too late
STEP[0] = 'X1c'
need(call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T1}/messages', T['frank'])[0] == 410, 'reading the deleted conversation is not 410')
need(call(WS, 'GET', f'/v1/workspaces/us-ops/runs/{R1}/events', T['frank'])[0] == 410, 'resuming the stream of a deleted run through the Workspace is not 410')
need(call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T1}/messages', T['gina'])[0] == 404, 'another member gets something else than 404 for the deleted conversation')
st, _ = call(HOST, 'GET', f'/v1/runs/{R1}/events', T['frank'])
need(st in (404, 410), f'the stream of a deleted run at the HOST: HTTP {st} (want 404 or 410)')
need(call(HOST, 'GET', f'/v1/runs/{R1}', T['frank'])[0] == 404, 'a deleted run is still readable at the HOST')
body = {'threadId': T1, 'runId': R1, 'messages': [{'id': 'm-replay-' + R, 'role': 'user', 'content': f'know: {S1}'}], 'tools': [], 'context': []}
need(call(HOST, 'POST', f'/v1/agents/{LEAD}/runs', T['frank'], body)[0] == 410, 'the replay of the create of a deleted conversation is not 410')
need(call(WS, 'POST', '/v1/workspaces/us-ops/actions/invoke', T['frank'], {'app': 'x1ask', 'action': 'ask', 'input': {'message': 'again'}, 'threadId': T1})[0] == 410, 'a new turn in the deleted conversation is not 410')
statuses = []
for k, c in [(k, c) for k, c in pend]:
    st, js = call(HOST, 'POST', f'/v1/runs/{k}/tool-calls/{c}/decide', T['frank'], {'decision': 'confirm'})
    statuses.append(st)
need(all(s in (404, 409, 410) for s in statuses), f'a confirmation after the deletion was answered {statuses} (want a refusal)')
time.sleep(6)
GW1 = len([x for x in want(200, call(REG, 'GET', '/api/v1/invocations', T['mcp_operator']), 'gateway invocations').get('invocations', []) if 'web_fetch' in json.dumps(x)])
need(GW1 == GW0, f'a page read waited for the member, he confirmed it after the deletion and it still ran: {GW0} -> {GW1} web_fetch records at the gateway')
ok('X1c', f'the deleted conversation answers 410 to its member (messages, the stream of its runs, a new turn, the replay of its create at the HOST) and 404 to another member; a confirmation sent after the deletion was refused '
          f'({statuses}) and the page read did not run (web_fetch records at the gateway: {GW0} before, {GW1} after)')

# ---------------------------------------------------------------------------------------------------------------------------------- the account first, then the erasure with two erasers (tools/erase_subject.py)
STEP[0] = 'X1d'
kc = urllib.parse.urlparse(CFG['kc'])
kctx = ssl.create_default_context(cafile=CFG['kc_ca'])


def kcall(method, path, body=None):
    c = http.client.HTTPSConnection(kc.hostname, kc.port, context=kctx, timeout=30)
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers={'Authorization': 'Bearer ' + CFG['kc_admin'], 'Content-Type': 'application/json'})
    r = c.getresponse(); b = r.read(); c.close()
    return r.status, b


# what the bridge and the third party have of frank right before his account is disabled (X1g): without it, "nothing is left" would prove nothing
STEP[0] = 'X1g'
FAILS, REVOKES = 'thirdparty-pre', 'thirdparty'   # the connection whose revocations the third party refuses (path_x1.sh sets revoke_fail), and the one it accepts
RESOURCE = {REVOKES: CFG['tp_base'] + '/mcp', FAILS: CFG['tp_base'] + '/pre/mcp'}
FRANK_HASH = hashlib.sha256(f'{CFG["tenant"]}/{FRANK}'.encode()).hexdigest()[:8]


def third(path):
    return want(200, call(CFG['tp'], 'GET', path, ''), 'the third party\'s ' + path.split('?')[0])


def newest(user, resource):
    """The newest access and refresh token the third party issued to the user for the resource: what the bridge holds."""
    mine = [t for t in third('/_test/tokens') if t['user'] == user and t['resource'] == resource]
    out = [[t for t in mine if t['kind'] == k][-1:] for k in ('access', 'refresh')]
    need(all(out), f'the third party issued no access and refresh token to {user} for {resource}')
    return [x[0] for x in out]


def bridge_rows(member):
    return tuple(count('bridge', f"SELECT count(*) FROM {t} WHERE member = '{member}'") for t in ('grants', 'pending_states', 'unconfirmed_revocations'))


def offboard_lines():
    r = subprocess.run(CFG['bridge_logs'], capture_output=True, text=True, timeout=60)
    need(r.returncode == 0, f'the bridge\'s log could not be read: {r.stderr[:200]}')
    out = []
    for line in r.stdout.splitlines():
        if line.startswith('{') and '"offboard"' in line:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get('event') == 'offboard' and d.get('member') == FRANK_HASH:
                out.append(d)
    return out


need(bridge_rows(FRANK) == (2, 1, 1), f'the bridge has {bridge_rows(FRANK)} rows of frank in grants, pending_states and unconfirmed_revocations, want (2, 1, 1): the check would prove nothing')
need(bridge_rows(GINA) == (1, 0, 0), f'the bridge has {bridge_rows(GINA)} rows of gina, want (1, 0, 0)')
HELD = {c: newest('frank', r) for c, r in RESOURCE.items()}
need(not any(t['revoked'] for ts in HELD.values() for t in ts), 'a token of frank\'s was revoked at the third party before his account was disabled')
OFF0 = len(offboard_lines())
TP0 = max([r['n'] for r in third('/_test/requests')] or [0])
STEP[0] = 'X1d'
# offboarding (RUNBOOK step 0): the Workspace memberships go through the Workspace's admin route (the Workspace names its members by preferred_username)
need(call(WS, 'DELETE', '/api/v1/workspaces/us-ops/members/frank', T['alice'])[0] in (200, 204), 'frank\'s membership of us-ops was not removed through the Workspace admin route')
st, b = kcall('GET', '/admin/realms/idp/users?username=frank&exact=true')
need(st == 200 and json.loads(b), f'the account of frank is not found in Keycloak: HTTP {st}')
kid = json.loads(b)[0]['id']
need(kcall('PUT', f'/admin/realms/idp/users/{kid}', {'enabled': False})[0] == 204, 'the account of frank was not deactivated')
need(kcall('POST', f'/admin/realms/idp/users/{kid}/logout')[0] in (200, 204), 'the sessions of frank were not revoked')
tok_url = f'{CFG["kc"]}/realms/idp/protocol/openid-connect/token'
need(subprocess.run(['curl', '-s', '--noproxy', '*', '--cacert', CFG['kc_ca'], '-o', '/dev/null', '-w', '%{http_code}', tok_url, '-d', 'grant_type=password', '-d', 'client_id=e2e-cli', '-d', f'client_secret={CFG["cli_secret"]}',
                    '-d', 'username=frank', '-d', f'password={CFG["frank_password"]}'], capture_output=True, text=True).stdout.strip() in ('400', '401'), 'frank can still sign in after the deactivation')
# an eraser's token reads no content: with eli's token (the four eraser roles and nothing else) one content route per component is 403
PKG = sql('cmi', "SELECT id FROM context_packages LIMIT 1")
reads = [('host', 'GET', HOST, f'/v1/threads/{T3}/runs', T['eli'], None), ('host', 'GET', HOST, f'/v1/runs/{R3}', T['eli'], None),
         ('cmi', 'POST', CMI, '/v1/context/find', T['eli'], {'query': S3, 'purpose': 'assist'}), ('cmi', 'GET', CMI, f'/v1/context/packages/{PKG}', T['eli'], None),
         ('workspace', 'GET', WS, '/v1/workspaces/us-ops/conversations', T['eli'], None), ('workspace', 'GET', WS, '/v1/workspaces/us-ops/inbox', T['eli'], None),
         ('mcp', 'GET', REG, '/api/v1/invocations', T['mcp_eli'], None), ('mcp', 'GET', REG, '/api/v1/audit-events', T['mcp_eli'], None)]
denied = {}
for comp, method, base, path, tok, body in reads:
    code_ = call(base, method, path, tok, body)[0]
    need(code_ == 403, f'an eraser\'s token reading content at {comp} ({method} {path.split("?")[0][:40]}): HTTP {code_} (want 403)')
    denied.setdefault(comp, []).append(code_)
# the registry's call records of frank: their ids, so that the arguments' digest can be checked after the erasure
INV_IDS = [x for x in sql('mcp', f"SELECT id FROM invocations WHERE subject = '{FRANK}'").split('\n') if x]
need(INV_IDS, 'the gateway has no call record of frank: the digest check would prove nothing')
tmp = tempfile.mkdtemp(prefix='x1-')
os.chmod(tmp, 0o700)


def tool_config(who):
    cfg = {'endpoints': {'host': HOST, 'cmi': CMI, 'workspace': WS, 'mcp': REG},
           'tenants': [{'tenant': CFG['tenant'], 'tokens': {'host': T[who], 'cmi': T[who], 'workspace': T[who], 'mcp': T['mcp_' + who]}}]}
    path = os.path.join(tmp, f'{who}.json')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(cfg, f)
    return path


TOOL = [sys.executable, '-I', CFG['tool']]
state = os.path.join(tmp, 'state.json')
req = subprocess.run(TOOL + ['--config', tool_config('eli'), '--state', state], input=f'default={FRANK}\nworkspace=frank\n', capture_output=True, text=True, timeout=300)
need(req.returncode == 0, f'the coordinator\'s request step: exit {req.returncode}: {req.stdout[-600:]} {req.stderr[-300:]}')
st_doc = json.load(open(state))
need(FRANK not in json.dumps(st_doc) and FRANK not in req.stdout, 'the coordinator wrote the subject to its state or output')
comps = st_doc['tenants'][CFG['tenant']]
need(sorted(comps) == ['cmi', 'host', 'mcp', 'workspace'] and all(c.get('erasureId') for c in comps.values()), f'the state file: {sorted(comps)}')
same = subprocess.run(TOOL + ['--config', tool_config('eli'), '--approve', state], capture_output=True, text=True, timeout=120)
need(same.returncode == 2 and 'REFUSED' in same.stdout, 'the requester was allowed to approve his own request')
app = subprocess.run(TOOL + ['--config', tool_config('eva'), '--approve', state, '--timeout', '240'], capture_output=True, text=True, timeout=400)
need(app.returncode == 0, f'the coordinator did not end with all four verified: exit {app.returncode}: {app.stdout[-900:]} {app.stderr[-300:]}')
need(all(json.load(open(state))['tenants'][CFG['tenant']][c]['status'] == 'verified' for c in comps), 'the state file does not say verified for every component')
# the other tenant's eraser has no existence oracle: for a real erasure id and for a random one the answer is the same non-2xx (status and the shape of the body), at every component
import uuid
other = {}
for c, base in (('host', HOST), ('cmi', CMI), ('workspace', WS), ('mcp', REG)):
    tok = T['mcp_mia'] if c == 'mcp' else T['mia']
    real = call(base, 'GET', f'/api/v1/erasures/{comps[c]["erasureId"]}', tok)
    rand = call(base, 'GET', f'/api/v1/erasures/{uuid.uuid4()}', tok)
    shape = lambda js: sorted(js) if isinstance(js, dict) else type(js).__name__
    need(not (200 <= real[0] < 300) and real[0] == rand[0], f'the eraser of another tenant at {c}: a real erasure id is HTTP {real[0]}, a random one {rand[0]} (want the same non-2xx: no existence oracle)')
    need(shape(real[1]) == shape(rand[1]), f'the eraser of another tenant at {c}: the body of a real id has {shape(real[1])}, of a random one {shape(rand[1])}')
    other[c] = real[0]
ok('X1d', f'the account of frank was deactivated in Keycloak first (his sessions revoked, a new sign-in refused); tools/erase_subject.py, fed the subject on its standard input, requested the erasure in the HOST, the CMI, the Workspace and idp-mcp '
          f'with eli\'s tokens (state file without the subject, nothing took effect), eli\'s own approval was refused, eva approved and all four reached verified; the eraser of another tenant (mia) is answered the same non-2xx for a real erasure id and a random one at every component ({other}: no existence oracle); an eraser\'s token reads no content (403 at the HOST, the CMI, the Workspace and the registry)')

# ---------------------------------------------------------------------------------------------------------------------------------- the third-party authorizations: the bridge's reconciliation found the disabled account by itself
STEP[0] = 'X1g'
# the state it ends in, not what one call answered: nobody called the bridge, its reconciliation (every 5 s here) runs beside the steps above
t0 = time.time()
while True:
    left, lines = bridge_rows(FRANK), offboard_lines()[OFF0:]
    if left == (0, 0, 0) and lines:
        break
    need(time.time() - t0 < 30, f'30 s after the erasure the bridge still has {left} rows of frank (grants, pending_states, unconfirmed_revocations) and wrote {len(lines)} audit line(s) of his offboarding')
    time.sleep(1)
said = {k: sorted({c for d in lines for c in d.get(k) or []}) for k in ('failedConnections', 'notRevocableConnections', 'previouslyUnconfirmedConnections')}
need(said == {'failedConnections': [FAILS], 'notRevocableConnections': [], 'previouslyUnconfirmedConnections': ['x1-earlier']}, f'the bridge\'s audit of frank\'s offboarding names {said}')
need(all(d.get('reason') == 'user_disabled' for d in lines), f'the reasons of the offboarding: {[d.get("reason") for d in lines]}')
answers = {}
for q in third(f'/_test/requests?since={TP0}'):
    if q['path'] == '/revoke':
        answers.setdefault((urllib.parse.parse_qs(q['body']).get('token') or [''])[0], []).append(q['status'])
for c, status in ((REVOKES, 200), (FAILS, 503)):
    got = [answers.get(t['value'], []) for t in HELD[c]]
    need(all(status in g for g in got), f'the revocations of frank\'s access and refresh token of {c} were answered {got} by the third party (want {status} for each)')
    need(all(t['revoked'] == (status == 200) for t in newest('frank', RESOURCE[c])), f'at the third party frank\'s tokens of {c} are {"live" if status == 200 else "revoked"}')
need(bridge_rows(GINA) == (1, 0, 0) and not any(t['revoked'] for t in newest('gina', RESOURCE[REVOKES])), f'gina\'s authorization was touched: rows {bridge_rows(GINA)}')
ok('X1g', f'frank held authorizations of {REVOKES} and {FAILS} at the third party, one he had not finished and an earlier revocation never confirmed (that row was seeded in SQL); after his account was disabled the bridge offboarded him by itself '
          f'({lines[0].get("source")}, user_disabled): no row of his in grants, pending_states or unconfirmed_revocations; the third party revoked his access and refresh token of {REVOKES} and refused those of {FAILS} (503), and the bridge\'s audit line for the '
          f'hashed member {FRANK_HASH} says so: failedConnections {said["failedConnections"]}, previouslyUnconfirmedConnections {said["previouslyUnconfirmedConnections"]}; gina\'s grant is still there and her tokens are live')

# ---------------------------------------------------------------------------------------------------------------------------------- scans
STEP[0] = 'X1e'
RUN_IDS = TREE + [R_FILE, R3]
NEEDLES = [FRANK, S1, S2, S3]
# the declared exclusions per component (the RUNBOOK lists them): the erasure records are retained processing records that hold the subject only as a keyed HMAC; (the workspace membership is removed in step 0 and is no longer excluded)
# the HOST's accountability records (releases, policies, evaluations, the audit of administrators' decisions) are retained by decision and hold no free text of his
EXCLUDE = {'host': {'erasures', 'schema_migrations'}, 'cmi': {'erasures', 'schema_migrations'}, 'workspace': {'erasures', 'schema_migrations'}, 'mcp': {'erasures', 'schema_migrations'}}


def scan(db, exclude, needles):
    """(the tables looked at, {table: rows that hold a needle}) of a database."""
    tables = [t for t in sql(db, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1").split('\n') if t and t not in exclude]
    pat = ' OR '.join(f"x::text LIKE '%{n}%'" for n in needles)
    found = {t: count(db, f'SELECT count(*) FROM "{t}" AS x WHERE {pat}') for t in tables}
    return tables, {t: n for t, n in found.items() if n}


hits = {}
for db in ('host', 'cmi', 'workspace', 'mcp'):
    _, in_db = scan(db, EXCLUDE[db], NEEDLES + (['frank'] if db == 'workspace' else []))   # the Workspace's subject is the username
    if in_db:
        hits[db] = in_db
need(not hits, f'the subject id or a secret phrase is still in a table (database: table: rows): {hits}')
need(count('mcp', f"SELECT count(*) FROM invocations WHERE id IN ({ids_in(INV_IDS)}) AND args_digest IS NOT NULL") == 0, 'args_digest is not NULL on frank\'s call records of the gateway')
# the tombstones keep ids by design; what must not remain is content under them
for tbl in ('thread_messages', 'run_events', 'tool_calls', 'run_sources'):
    col = 'thread_id' if tbl == 'thread_messages' else 'run_id'
    ids = [T1, T3, T_FILE] + kids if col == 'thread_id' else RUN_IDS
    need(count('host', f"SELECT count(*) FROM {tbl} WHERE {col} IN ({ids_in(ids)})") == 0, f'{tbl} of frank\'s conversations are left in the HOST')
need(count('cmi', f"SELECT count(*) FROM memory_records WHERE content NOT LIKE '[erased]%' AND ({' OR '.join(f'prov_ref LIKE ' + chr(39) + 'run:' + r + '%' + chr(39) for r in RUN_IDS)})") == 0, 'a memory of frank\'s runs is left in the CMI')
need(count('host', "SELECT count(*) FROM cmi_redaction_outbox WHERE done_at IS NULL") == 0, 'the HOST\'s outbox (CMI redactions, token revocations) is not drained')
logs = subprocess.run(CFG['logs'], capture_output=True, text=True, timeout=180)
found = {}
for svc_line in (logs.stdout + logs.stderr).splitlines():
    for n, name in ((S1, 'secret 1'), (S2, 'secret 2'), (S3, 'secret 3')):
        if n in svc_line:
            found[name] = found.get(name, 0) + 1
need(not found, f'a secret phrase is in the logs of HOST, Workspace, CMI, gateway or registry: {found} lines (the lines are not printed)')
ok('X1e', f'after the erasure none of the {len(EXCLUDE)} databases (every table of idp_host, idp_cmi, idp_workspace, idp_mcp; excluded: the erasure records and the migrations table; the Workspace membership was removed in step 0) holds frank\'s subject id or any of his '
          f'three secret phrases, the HOST has no message, event, tool call or source of his runs, the CMI no memory of them, the HOST\'s outbox is drained, and the logs of the HOST (API and worker), the Workspace, the CMI, the gateway and '
          f'the registry hold none of the phrases (compose has no trace collector; subject ids in logs are allowed by design, with the logs\' retention)')

# ---------------------------------------------------------------------------------------------------------------------------------- the bridge's database, nothing excluded
STEP[0] = 'X1h'
tables, left = scan('bridge', set(), NEEDLES + ['frank'])
need({'grants', 'pending_states', 'unconfirmed_revocations', 'client_registrations'} <= set(tables), f'the tables of idp_bridge are {tables}: the scan did not see what it is for')
need(not left, f'frank\'s subject id, his name or a secret phrase is still in idp_bridge (table: rows): {left}')
_, others = scan('bridge', set(), [GINA])
need(others.get('grants') == 1, f'the same scan does not find gina, who still has a grant: {others}')
ok('X1h', f'no table of idp_bridge ({len(tables)}, none excluded) holds frank\'s subject id, his name or any of his three secret phrases; the same scan finds gina\'s grant')

# ---------------------------------------------------------------------------------------------------------------------------------- the others
STEP[0] = 'X1f'
need(call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T4}/messages', T['gina'])[0] == 200, 'gina can no longer read her conversation')
need(count('host', f"SELECT count(*) FROM thread_messages WHERE thread_id = '{T4}'") == BEFORE['T4msgs'], 'gina\'s messages changed')
need(count('cmi', f"SELECT count(*) FROM memory_records WHERE prov_ref LIKE 'run:{R4}%'") == BEFORE['mem4'], 'gina\'s memories changed')
need(count('workspace', f"SELECT count(*) FROM inbox_items WHERE external_ref = 'run:{R4}'") >= 1, 'gina\'s inbox item is gone')
need(call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T3}/messages', T['gina'])[0] in (404, 410), 'gina reads frank\'s conversation')
ok('X1f', 'another member (gina) is unaffected by the deletion and by the erasure: her conversation reads (200), her messages, memories and inbox item are as they were; frank\'s erased conversations are not hers to read')
