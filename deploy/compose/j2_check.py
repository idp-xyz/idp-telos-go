"""PATH J2 (delegated delivery and document export; idp-host D148-D155, idp-sandbox D26-D30, idp-workspace D39; docs/adr/delegated-delivery-and-export-design.md section 6).

    python3 -I deploy/compose/j2_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_j2.sh (tokens, addresses, the random suffix, the psql command, the compose logs commands, the office image). Every step prints `ID<TAB>what it proved` (path_j2.sh turns
each into the PASS line of that id); the first failure prints `FAIL: PATH J2x ...` to stderr and exits 1.

What it needs of the model double (idp-host tests/fixtures/fakemodel) besides the flows PATH P4 and J use (`web:`, `fan:`, `call:`) and the request-body log S1 reads (FAKEMODEL_LOG_BODIES=1 on the compose service):
  `loop: <tool> <JSON arguments>` - while the tool is offered, call it with exactly those arguments in every step, whatever the result was; once it is no longer offered, answer
  "Loop ended: <tool> is not offered" (text, no call). PATH J2 step (d) fails at once, saying so, when the double does not have it.

J2f to J2i (idp-host D236 to D252, security batch 1; idp-sandbox D41): f) a refused member-text call leaves only a placeholder anywhere (the blocked word is written with a JSON escape in the member's own message, so that the message itself does not hold it);
g) names that the sandbox's filter would change are refused, a clean name with full-width punctuation is delivered as written; h) the sweeper ends runs past their deadline (a waiting run, and a parent that waits for a child) and purges the 11 sealed columns;
i) the step-limit salvage does not deliver a file named with the blocked word.
Members: dave (a ws-member and host-user: P5 erases him later, U1 and S1 use him too). Every root run is started through the Workspace (an app action), which is what gives a run a delivery (the write ticket); the one run that is
not (step e) is started at the HOST's API on purpose.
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
STEP = ['J2']
DAVE = T['dave']
HA, HP, ALICE = T['hostadmin'], T['hostapprover'], T['alice']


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


# ------------------------------------------------------------------------------------------------------------------------------- setup
def agent(name, definition):
    want(201, call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': definition}), f'agent {name}')
    rel = want(201, call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')['releaseId']
    want(200, call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP), f'approval of {name}')


MODEL = {'provider': 'local', 'model': CFG['model']}
A_OFFICE, A_WEB = f'j2-office-{R}', f'j2-web-{R}'
BLOCK = f'J2BLOCK{R}'          # what the output policy of the web agent blocks (a pattern: J2BLOCK followed by the suffix)
# the sub-agent has the sandbox's workspace tools and, on purpose, the delivery tool: the HOST must not offer it a run that cannot deliver (D148)
agent(A_OFFICE, {'instructions': 'You make files in the sandbox workspace and tell the caller the workspace id and the file path.', 'model': MODEL,
                 'tools': {'gateway': 'edge', 'allow': ['sandbox__sandbox_create', 'sandbox__sandbox_write_file', 'sandbox__sandbox_export_file']},
                 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 12}})
agent(A_WEB, {'instructions': 'Search the web, make documents and deliver them to the member.', 'model': MODEL,
              'tools': {'gateway': 'edge', 'allow': ['web__web_search', 'web__web_fetch', 'sandbox__document_export', 'sandbox__sandbox_export_file']},
              'subagents': [{'name': A_OFFICE, 'description': 'makes a file in the member\'s sandbox workspace and tells the workspace id and path'}],
              'guards': {'output': {'patterns': [BLOCK]}},
              'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 20, 'runTimeoutSeconds': 300}})
# idp-host D236 to D252 (security batch 1): agents for the member-text checks (f, g), the sweeper (h) and the step-limit salvage (i)
A_CONF, A_SWEEP, A_KIDC, A_PAR, A_SALV = (f'j2-{k}-{R}' for k in ('conf', 'sweep', 'kidc', 'par', 'salv'))
agent(A_CONF, {'instructions': 'Make documents and deliver them to the member.', 'model': MODEL, 'tools': {'gateway': 'edge', 'allow': ['sandbox__document_export']},
               'guards': {'output': {'patterns': [BLOCK]}}, 'confirmation': {'default': 'auto', 'tools': {'sandbox__document_export': 'confirm'}}, 'limits': {'maxSteps': 6, 'runTimeoutSeconds': 300}})
agent(A_SWEEP, {'instructions': 'Make a document and deliver it to the member.', 'model': MODEL, 'tools': {'gateway': 'edge', 'allow': ['sandbox__document_export']},
                'confirmation': {'default': 'auto', 'tools': {'sandbox__document_export': 'confirm'}}, 'limits': {'maxSteps': 6, 'runTimeoutSeconds': 20}})
agent(A_KIDC, {'instructions': 'Make a workspace for the caller.', 'model': MODEL, 'tools': {'gateway': 'edge', 'allow': ['sandbox__sandbox_create']},
               'confirmation': {'default': 'auto', 'tools': {'sandbox__sandbox_create': 'confirm'}}, 'limits': {'maxSteps': 6}})
agent(A_PAR, {'instructions': 'Delegate and report.', 'model': MODEL, 'tools': {'gateway': 'edge', 'allow': ['web__web_search']},   # a tool of its own, so that the run holds a gateway credential, which its child takes over
              'subagents': [{'name': A_KIDC, 'description': 'makes a sandbox workspace (the member must confirm it)'}],
              'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 6, 'runTimeoutSeconds': 20}})
agent(A_SALV, {'instructions': 'Write files in the sandbox workspace.', 'model': MODEL,
               'tools': {'gateway': 'edge', 'allow': ['sandbox__sandbox_create', 'sandbox__sandbox_write_file', 'sandbox__sandbox_list_files', 'sandbox__sandbox_run', 'sandbox__sandbox_export_file']},
               'guards': {'output': {'patterns': [BLOCK]}}, 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 2, 'runTimeoutSeconds': 300}})
want(200, call(WS, 'PUT', '/api/v1/workspaces/us-ops/members/dave', ALICE, {'roles': []}), 'dave in us-ops')
want(201, call(WS, 'POST', '/api/v1/apps', ALICE, {
    'schemaVersion': 'idp.workspace.app/v1', 'name': f'j2doc{R}', 'version': '1.0.0', 'title': 'Documents', 'publisher': 'IDP', 'capabilities': [],
    'actions': [{'name': k, 'title': k, 'target': {'kind': 'host.run', 'agent': a},
                 'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}
                for k, a in (('ask', A_WEB), ('conf', A_CONF), ('sweep', A_SWEEP), ('par', A_PAR), ('salv', A_SALV))]}), 'the app')
want(201, call(WS, 'PUT', f'/api/v1/workspaces/us-ops/installations/j2doc{R}', ALICE, {'version': '1.0.0'}), 'the installation')


def ask(message, thread=None, action='ask'):
    """A run of the web agent (or of the one the action names) through the Workspace (so that it has a delivery); returns (run, thread)."""
    body = {'app': f'j2doc{R}', 'action': action, 'input': {'message': message}}
    if thread:
        body['threadId'] = thread
    res = want(201, call(WS, 'POST', '/v1/workspaces/us-ops/actions/invoke', DAVE, body), 'invoke')['result']
    return res['id'], res['threadId']


def wait(run, limit=180):
    t0 = time.time()
    while True:
        st, js = call(HOST, 'GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: HTTP {st}')
        if js['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            return js
        need(time.time() - t0 < limit, f'the run {run} is {js["status"]} after {limit} s')
        time.sleep(1)


def done(run, limit=180):
    r = wait(run, limit)
    need(r['status'] == 'COMPLETED', f'the run {run} is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")}')
    return r


def events(run):
    got = want(200, call(HOST, 'GET', f'/v1/runs/{run}/events?limit=500', DAVE), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def text_of(evs):
    """The last assistant text message of a run's stream."""
    text, cur = '', ''
    for e in evs:
        if e.get('type') == 'TEXT_MESSAGE_START':
            cur = ''
        elif e.get('type') == 'TEXT_MESSAGE_CONTENT':
            cur += e.get('delta', '')
        elif e.get('type') == 'TEXT_MESSAGE_END' and cur.strip():
            text = cur.strip()
    return text


def tool_results(evs, name_part):
    """(arguments, result) of each call of a tool whose name has name_part, in order."""
    names, results = {}, []
    for e in evs:
        if e.get('type') == 'TOOL_CALL_START':
            names[e.get('toolCallId')] = e.get('toolCallName', '')
        elif e.get('type') == 'TOOL_CALL_RESULT' and name_part in names.get(e.get('toolCallId'), ''):
            results.append(e.get('content', ''))
    return results


def custom(evs, name):
    return [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == name]


def delivered(run):
    return want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/files?source=run:{run}', DAVE), f'the files of run {run}')['files']


def download(file_id):
    st, blob = call(WS, 'GET', f'/v1/workspaces/us-ops/files/{file_id}/content', DAVE, raw=True)
    need(st == 200, f'download {file_id}: HTTP {st}')
    return blob


def double_bodies(marker):
    """The request bodies the model double logged that carry the marker (FAKEMODEL_LOG_BODIES=1)."""
    lines = [l.split('request-body ', 1)[1] for l in logs('fakemodel').splitlines() if 'request-body ' in l]
    need(lines, 'the model double logged no `request-body` line (FAKEMODEL_LOG_BODIES=1 on the compose service)')
    return [json.loads(l) for l in lines if marker in l]


def offered(body):
    return json.dumps(body.get('tools') or [])


def pdftext(blob):
    out = subprocess.run(CFG['office'], input=blob, capture_output=True, timeout=120)
    need(out.returncode == 0, f'pdftext on the delivered PDF failed: {out.stderr[:200]!r}')
    return out.stdout.decode('utf-8', 'replace')


def audit_lines(tool):
    return len([l for l in logs('sandbox').splitlines() if tool in l])


# ------------------------------------------------------------------------------------------------------------------------------- (a)
STEP[0] = 'J2a'
Q = 'how many parcels did the harbour depot sort in october'
T_A = None
run_a1, T_A = ask(f'web: {Q}')
done(run_a1)
evs = events(run_a1)
need(tool_results(evs, 'web_search') and tool_results(evs, 'web_fetch'), f'the web run did not search and read a page: {[e["type"] for e in evs][:30]}')
MARK_A = f'aaa{R}'
MD = (f'---\ntitle: J2 report {R}\n---\n# J2 report {R}\n\nThe depot sorted parcels in october ({MARK_A}).\n\n'
      '![chart-alt](/work/secret.png)\n\n![remote](https://example.org/tracker.png)\n\n- first point\n- second point\n')
run_a2, _ = ask('call: document_export ' + json.dumps({'markdown': MD, 'target': 'output', 'name': f'j2-report-{R}'}, ensure_ascii=False), T_A)
done(run_a2)
evs = events(run_a2)
exp = tool_results(evs, 'document_export')
need(len(exp) == 1 and not exp[0].startswith('error'), f'the export call: {exp}')
fs = delivered(run_a2)
need(len(fs) == 1 and fs[0]['name'] == f'j2-report-{R}.pdf', f'the files the export run delivered: {[f["name"] for f in fs]}')
pdf = download(fs[0]['id'])
need(pdf[:5] == b'%PDF-', 'the delivered file is not a PDF')
txt = pdftext(pdf)
need(f'J2 report {R}' in txt and MARK_A in txt, f'the PDF does not carry the document: {txt[:300]!r}')
need('[图片：chart-alt]' in txt and '[图片：remote]' in txt, f'the pictures are not placeholders in the PDF: {txt[:400]!r}')
need(b'/Subtype /Image' not in pdf and b'/Subtype/Image' not in pdf and b'/URI' not in pdf, 'the delivered PDF holds a picture or a link annotation')
need('secret.png' not in txt and 'tracker.png' not in txt, 'a picture\'s address is in the PDF text')
need(any('file.delivered' in json.dumps(e) for e in evs if e.get('type') == 'CUSTOM'), 'no idp.host/file.delivered event')
inbox = want(200, call(WS, 'GET', '/v1/workspaces/us-ops/inbox?kind=run&status=all', DAVE), 'the inbox')['items']
need(any(i.get('externalRef') == f'run:{run_a2}' and f'j2-report-{R}.pdf' in json.dumps(i, ensure_ascii=False) for i in inbox), f'no inbox item of run {run_a2} names the delivered file')
need(audit_lines('document_export') >= 1, 'the sandbox\'s log has no line of the export (the positive control of step e)')
ok('J2a', f'{A_WEB} (web tools, document_export, sandbox_export_file) searched and read a page (run {run_a1}), then called document_export in the same conversation (run {run_a2}): dave received {fs[0]["name"]} in his files '
          f'(event idp.host/file.delivered, inbox item), a PDF whose text (pdftext) carries the title, the heading and the paragraph; both pictures are placeholders ([图片：...]), no image object, no link annotation and no picture address in it')

# ------------------------------------------------------------------------------------------------------------------------------- (b)
STEP[0] = 'J2b'
MARK_B = f'hbk{R}'
run_b1, T_B = ask(f'fan: call: sandbox_create {{}}')
done(run_b1)
evs_b1 = events(run_b1)
m = re.search(r'workspace ([0-9a-f]{32}) created', text_of(evs_b1))
need(m, f'the sub-agent\'s workspace id is not in the answer of run {run_b1}: {text_of(evs_b1)[:300]!r}')
WSID = m.group(1)
PATH_B = 'out/handback.md'
CONTENT_B = f'# hand-back {MARK_B}\n\nmade by the office sub-agent\n'
run_b2, _ = ask('fan: call: sandbox_write_file ' + json.dumps({'workspaceId': WSID, 'path': PATH_B, 'content': CONTENT_B}, ensure_ascii=False), T_B)
done(run_b2)
evs_b2 = events(run_b2)
need(PATH_B in text_of(evs_b2), f'the sub-agent\'s answer does not name the path: {text_of(evs_b2)[:300]!r}')
need(not delivered(run_b2) and not delivered(run_b1), 'a sub-agent run delivered a file (it must keep it in its workspace)')
subs = want(200, call(HOST, 'GET', f'/v1/runs/{run_b2}/subruns', DAVE), 'the sub-runs')['runs']
need(len(subs) == 1, f'run {run_b2} has {len(subs)} sub-runs')
for body in double_bodies(MARK_B):
    names = offered(body)
    if 'agent__' in names:        # the parent's request: a root run that can deliver is offered both delivery tools
        need('sandbox_export_file' in names and 'document_export' in names, f'the parent run was not offered the delivery tools: {names[:300]}')
    else:                         # the sub-agent's request: its release allows the delivery tool, the HOST does not offer it (D148)
        need('sandbox_write_file' in names, f'the sub-agent was not offered its sandbox tools (the check is vacuous): {names[:300]}')
        need('export' not in names, f'the sub-agent run was offered a delivery tool: {names[:300]}')
bodies_b = double_bodies(MARK_B)
need(any('agent__' in offered(b) for b in bodies_b) and any('agent__' not in offered(b) for b in bodies_b), 'the double did not log both the parent\'s and the sub-agent\'s request')
run_b3, _ = ask('call: sandbox_export_file ' + json.dumps({'workspaceId': WSID, 'path': PATH_B, 'target': 'output', 'name': f'handback-{R}.md'}), T_B)
done(run_b3)
fb = delivered(run_b3)
need(len(fb) == 1 and fb[0]['name'] == f'handback-{R}.md', f'the files the parent delivered: {[f["name"] for f in fb]}')
need(MARK_B in download(fb[0]['id']).decode('utf-8', 'replace'), 'the file the parent delivered is not the sub-agent\'s')
ok('J2b', f'hand-back: the sub-agent of {A_WEB} ({A_OFFICE}, whose release allows sandbox_export_file) wrote {PATH_B} in workspace {WSID[:8]}... (runs {run_b1}, {run_b2}): its request carried the sandbox tools and no delivery tool, '
          f'its answer names the path; no file was delivered by it; the parent (offered both delivery tools) then called sandbox_export_file and dave received handback-{R}.md with the sub-agent\'s text')

# ------------------------------------------------------------------------------------------------------------------------------- (d) loop guard
STEP[0] = 'J2d'
MARK_D = f'lp{R}'
run_d, T_D = ask('loop: document_export ' + json.dumps({'markdown': MARK_D, 'target': 'output', 'name': 'loop', 'bogus': 'x'}))
rd = wait(run_d)
if rd['status'] != 'COMPLETED':
    evs_d = events(run_d)
    fail(f'the run is {rd["status"]} {rd.get("failureCode")} {rd.get("failureMessage")}; the answers it got: {[r[:80] for r in tool_results(evs_d, "document_export")]} (the double needs the `loop:` flow)')
evs_d = events(run_d)
res = tool_results(evs_d, 'document_export')
need(5 <= len(res) <= 8, f'{len(res)} calls of the failing tool (want 5, at most the cap of 8): {[r[:60] for r in res]}')
# idp-host D157: the advice is the HOST's own, kept in the message's host note and put after the untrusted wrapper when the request to the model is made: it is not in the result the stream shows, and the model's request carries it
need(all('[HOST]' not in r and '同样的方式失败' not in r and '撤下' not in r for r in res), f'the advice is in a tool result of the stream: {[r[:120] for r in res]}')
bodies_d = double_bodies(MARK_D)
need(len(bodies_d) >= 6, f'the double logged {len(bodies_d)} requests of the loop run (want one for each of the 5 failures and the answer)')
msgs_d = bodies_d[-1].get('messages') or []
asked = {}
for m_ in msgs_d:
    for c_ in m_.get('tool_calls') or []:
        asked[c_.get('id')] = (c_.get('function') or {}).get('name', '')
tool_msgs = [m_.get('content') if isinstance(m_.get('content'), str) else json.dumps(m_.get('content'), ensure_ascii=False)
             for m_ in msgs_d if m_.get('role') == 'tool' and 'document_export' in asked.get(m_.get('tool_call_id'), '')]
need(len(tool_msgs) == len(res) and len(tool_msgs) >= 5, f'the last request has {len(tool_msgs)} results of the tool (the stream has {len(res)})')
need(all('同样的方式失败' not in c_ and '撤下' not in c_ for c_ in tool_msgs[:2]), f'the first two failures carry advice in the request: {[c_[:160] for c_ in tool_msgs[:2]]}')
need('同样的方式失败 3 次' in tool_msgs[2], f'the 3rd failure carries no advice in the request: {tool_msgs[2][-240:]!r}')
need('同样的方式失败 4 次' in tool_msgs[3], f'the 4th failure carries no advice in the request: {tool_msgs[3][-240:]!r}')
need('失败 5 次' in tool_msgs[4] and '撤下' in tool_msgs[4], f'the 5th failure does not withdraw the tool in the request: {tool_msgs[4][-240:]!r}')
for c_ in tool_msgs[2:5]:  # outside the untrusted wrapper (D157): what a page or a tool result says can never be this text
    need('</untrusted>' not in c_ or c_.rindex('</untrusted>') < max(c_.find('同样的方式失败'), c_.find('撤下')), f'the advice is inside the untrusted wrapper: {c_[-240:]!r}')
loops = custom(evs_d, 'idp.host/tool.loop')
adv = [l for l in loops if l.get('action') == 'advise']
wdr = [l for l in loops if l.get('action') == 'withdraw']
need(any(l.get('count') == 3 for l in adv) and len(wdr) == 1 and wdr[0].get('count') == 5, f'the tool.loop events are {loops}')
need(all(l.get('tool', '').endswith('document_export') and l.get('class') == 'rpc' and str(l.get('code', '')).startswith('-32602') for l in loops), f'the tool.loop events name another failure: {loops}')
need(all('error' not in json.dumps(l).lower() or l.get('code') for l in loops) and not any('bogus' in json.dumps(l) for l in loops), 'a tool.loop event carries the text of the error')
need(len(text_of(evs_d)) > 0 and not any(e.get('type') == 'RUN_ERROR' for e in evs_d), 'the run did not end with an answer')
need(not delivered(run_d), 'the failing export delivered something')
ok('J2d', f'loop guard: a run of {A_WEB} ({run_d}) called document_export {len(res)} times with the same failure (the gateway refuses an argument the tool does not have, "bogus", against its input schema: MCP error -32602, key class rpc): the 3rd failure carried the advice (in the request to the model, after the untrusted wrapper, as a note of the HOST, not in the stream) and an idp.host/tool.loop advise (count 3), '
          f'the 5th withdrew the tool (tool.loop withdraw, count 5), the run COMPLETED with text; the events carry the key (tool, class, code) and no error text')

# ------------------------------------------------------------------------------------------------------------------------------- (e)
STEP[0] = 'J2e'
before = audit_lines('document_export')
run_e, T_E = ask('call: document_export ' + json.dumps({'markdown': f'# note\n\nthe code is {BLOCK}x1\n', 'target': 'output', 'name': 'blocked'}))
done(run_e)
evs_e = events(run_e)
res_e = tool_results(evs_e, 'document_export')
need(len(res_e) == 1 and 'blocked pattern' in res_e[0], f'the export of text with a blocked pattern: {res_e}')
need(not delivered(run_e), 'a file was delivered although the text matched a blocked pattern')
need(audit_lines('document_export') == before, 'the sandbox was called for text that matched a blocked pattern (the refusal must come before the call)')
# the same agent started at the HOST's API has no delivery: the delivery tools are not even offered (D148)
MARK_E = f'nod{R}'
body = {'threadId': f'j2-nd-{R}', 'runId': f'r-j2-nd-{R}', 'messages': [{'id': f'm-{MARK_E}', 'role': 'user', 'content': f'ping {MARK_E}'}], 'tools': [], 'context': []}
want(202, call(HOST, 'POST', f'/v1/agents/{A_WEB}/runs', DAVE, body, {'Idempotency-Key': f'k-{MARK_E}'}), 'a run without delivery')
done(f'r-j2-nd-{R}')
nb = double_bodies(MARK_E)
need(len(nb) >= 1, 'the double logged no request of the run without delivery')
for b in nb:
    names = offered(b)
    need('web_search' in names, f'the run without delivery was not offered its web tools (the check is vacuous): {names[:300]}')
    need('document_export' not in names and 'sandbox_export_file' not in names, f'a run that cannot deliver was offered a delivery tool: {names[:300]}')
ok('J2e', f'guards: document_export with text that matches the web agent\'s blocked pattern was refused before the call ("blocked pattern", nothing delivered, the sandbox\'s log has no new export line); '
          f'a run of the same agent started at the HOST\'s API (no delivery) was offered neither document_export nor sandbox_export_file (so the sandbox\'s no_delivery cannot be reached through the HOST, by design D148; the image placeholders are checked in J2a)')

# ------------------------------------------------------------------------------------------------------------------------------- (f) member text is judged before anything is written (idp-host D236 to D243)
STEP[0] = 'J2f'
SEALED = ['credential', 'credential_expires_at', 'credential_refresh', 'credential_ref', 'credential_renewing_until', 'credential_renew_token',
          'cmi_credential', 'cmi_credential_ref', 'cmi_renewing_until', 'cmi_renew_token', 'file_tickets']      # idp-host D247 (purgeSealed)
ESC = f'u004fCK{R}'       # the blocked word is written with a JSON escape in the member's own message, so that the message itself does not hold it: what the HOST decodes does


def wait_in(run, statuses, limit=90):
    t0 = time.time()
    while True:
        st, js = call(HOST, 'GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: HTTP {st}')
        if js['status'] in statuses:
            return js
        need(js['status'] not in ('COMPLETED', 'FAILED', 'CANCELLED') or js['status'] in statuses, f'the run {run} ended {js["status"]} {js.get("failureCode")} {js.get("failureMessage")} (wanted {statuses})')
        need(time.time() - t0 < limit, f'the run {run} is {js["status"]} after {limit} s (wanted {statuses})')
        time.sleep(1)


def sealed_held(run):
    held = sql('idp_host', "SELECT concat_ws(',', " + ', '.join(f"CASE WHEN {c} IS NOT NULL THEN '{c}' END" for c in SEALED) + f") FROM runs WHERE id = '{run}'")
    return [c for c in held.split(',') if c]


def run_facts(run):
    row = sql('idp_host', f"SELECT status, coalesce(failure_code, ''), fencing_epoch, coalesce(lease_owner, ''), coalesce(extract(epoch FROM started_at)::text, ''), extract(epoch FROM deadline_at)::text, "
                          f"coalesce(parent_run_id, ''), (wait_until IS NOT NULL)::text FROM runs WHERE id = '{run}'").split('|')
    return dict(zip(('status', 'code', 'epoch', 'lease', 'started', 'deadline', 'parent', 'wait'), row))


def nowhere(label, run, thread, word, frag, canary):
    """The word (and the member's own escape of it, outside the member's message) is on no surface of the HOST or the Workspace."""
    surf = {}
    evs = events(run)
    surf['the events API'] = json.dumps(evs)
    st, sse = call(HOST, 'GET', f'/v1/runs/{run}/events', DAVE, headers={'Accept': 'text/event-stream', 'Last-Event-ID': '0'}, raw=True, timeout=40)
    need(st == 200 and b'RUN_' in sse, f'{label}: the SSE replay from 0: HTTP {st} {sse[:100]!r}')
    surf['the SSE replay from 0'] = sse.decode('utf-8', 'replace')
    msgs = json.dumps(want(200, call(HOST, 'GET', f'/v1/threads/{thread}/messages', DAVE), f'{label}: messages'))
    need(canary in msgs, f'{label}: the member\'s own message is not in the thread messages (the scan would be looking at nothing)')
    surf['the thread messages API'] = msgs
    tc = json.dumps(want(200, call(HOST, 'GET', f'/v1/runs/{run}/tool-calls', DAVE), f'{label}: tool-calls'))
    surf['the tool-calls API'] = tc
    surf['the Workspace run'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/runs/{run}', DAVE), f'{label}: Workspace run'))
    surf['the Workspace events'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/runs/{run}/events', DAVE), f'{label}: Workspace events'))
    surf['the Workspace thread runs'] = json.dumps(want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{thread}/runs', DAVE), f'{label}: Workspace thread runs'))
    surf['the Workspace inbox'] = json.dumps(want(200, call(WS, 'GET', '/v1/workspaces/us-ops/inbox?kind=run&status=all', DAVE), f'{label}: inbox'))
    for name, text in surf.items():
        need(len(text) > 50, f'{label}: {name} came back empty: the scan would be vacuous')
        need(word not in text, f'{label}: the blocked word is in {name}')
    for name, text in (('the tool-calls API', tc), ('the TOOL_CALL events', json.dumps([e for e in evs if str(e.get('type', '')).startswith('TOOL_CALL')]))):
        need(frag not in text, f'{label}: the member\'s escaped form of the blocked word is in {name}')
    for tbl, cond in (('run_events', f"e.run_id = '{run}'"), ('thread_messages', f"e.thread_id = '{thread}'"), ('tool_calls', f"e.run_id = '{run}'")):
        n = sql('idp_host', f"SELECT count(*) FROM {tbl} e WHERE {cond} AND e::text LIKE '%{word}%'")
        need(n == '0', f'{label}: {n} rows of {tbl} hold the blocked word')
    for tbl, cond in (('tool_calls', f"e.run_id = '{run}'"), ('run_events', f"e.run_id = '{run}' AND e.type LIKE 'TOOL_CALL%'")):
        n = sql('idp_host', f"SELECT count(*) FROM {tbl} e WHERE {cond} AND e::text LIKE '%{frag}%'")
        need(n == '0', f'{label}: {n} rows of {tbl} hold the member\'s escaped form of the blocked word')
    return len(surf)


before_f = audit_lines('document_export')
args_f = '{"markdown":"# note\\n\\nthe code is J2BL\\u004fCK' + R + 'x1\\n","target":"output","name":"fcanary"}'
run_f, T_F = ask('call: document_export ' + args_f, action='conf')     # this release makes document_export need a confirmation: a refused call must not ask for one
rf = wait(run_f)
need(rf['status'] == 'COMPLETED', f'the run is {rf["status"]} {rf.get("failureCode")}: a refused call must neither ask for a confirmation nor fail the run')
evs_f = events(run_f)
need(not custom(evs_f, 'idp.host/confirmation.required'), 'the refused call asked for a confirmation')
res_f = tool_results(evs_f, 'document_export')
need(len(res_f) == 1 and 'blocked pattern' in res_f[0], f'the refused call: {res_f}')
args_seen = ''.join(e.get('delta', '') for e in evs_f if e.get('type') == 'TOOL_CALL_ARGS')
need('member_text_blocked' in args_seen and BLOCK not in args_seen, f'the arguments of the refused call on the stream: {args_seen[:200]!r}')
calls_f = want(200, call(HOST, 'GET', f'/v1/runs/{run_f}/tool-calls', DAVE), 'tool-calls')['toolCalls']
need(len(calls_f) == 1 and calls_f[0].get('state') == 'DENIED', f'the state of the refused call: {[c.get("state") for c in calls_f]}')
need(audit_lines('document_export') == before_f and not delivered(run_f), 'the sandbox was called, or a file was delivered, for text with a blocked word')
n_surf = nowhere('f', run_f, T_F, BLOCK, ESC, 'fcanary')
ok('J2f', f'a document_export call whose text carries the blocked word (written as a JSON escape in the member\'s message) on a release that asks a confirmation for the tool was refused before anything was written: DENIED, no confirmation asked, the run COMPLETED, '
          f'its arguments are the placeholder (member_text_blocked) on the stream, the sandbox was not called, and the word (or the escaped form, outside the member\'s own message) is on none of {n_surf} surfaces: events API, SSE replay from 0, thread messages, tool-calls API, '
          f'the Workspace run, events, thread runs and inbox, and the rows of run_events, thread_messages and tool_calls')

# ------------------------------------------------------------------------------------------------------------------------------- (g) names (idp-host D239, idp-sandbox D41)
STEP[0] = 'J2g'
QNAME = f'J2BL\\"OCK{R}'          # JSON for J2BL"OCK<r>: the sandbox's filter would make it J2BLOCK<r>, the blocked word


def member_files():
    return [f['name'] for f in want(200, call(WS, 'GET', '/v1/workspaces/us-ops/files', DAVE), 'the member\'s files')['files']]


run_g1, _ = ask('call: document_export {"markdown":"# a\\n\\nclean\\n","target":"output","name":"' + QNAME + '"}')
done(run_g1)
evs_g1 = events(run_g1)
res_g1 = tool_results(evs_g1, 'document_export')
need(len(res_g1) == 1 and (res_g1[0].startswith('error') or 'blocked' in res_g1[0] or 'name' in res_g1[0].lower()), f'document_export with the name J2BL"OCK: {res_g1}')
need(not delivered(run_g1) and not any(e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/file.delivered' for e in evs_g1), 'a file was delivered under a name the filter would change')
need(not [n for n in member_files() if 'J2BLOCK' in n], f'dave has a file named like the blocked word: {[n for n in member_files() if "J2BLOCK" in n]}')
# the same through sandbox_export_file with no name: the name is the path's, out/J2BL"OCK<r>.docx (a sub-agent writes the file in the workspace of step b)
PQ = f'out/J2BL\\"OCK{R}.docx'
run_g2a, _ = ask('fan: call: sandbox_write_file {"workspaceId":"' + WSID + '","path":"' + PQ + '","content":"x"}', T_B)
done(run_g2a)
wres = text_of(events(run_g2a))
need('error' not in wres.lower() and 'wrote' in wres, f'the sub-agent could not write the file with the quote in its name (the check would be vacuous): {wres[:300]!r}')
run_g2, _ = ask('call: sandbox_export_file {"workspaceId":"' + WSID + '","path":"' + PQ + '","target":"output"}', T_B)
done(run_g2)
evs_g2 = events(run_g2)
res_g2 = tool_results(evs_g2, 'sandbox_export_file')
need(len(res_g2) == 1 and (res_g2[0].startswith('error') or 'blocked' in res_g2[0] or 'name' in res_g2[0].lower()), f'sandbox_export_file of out/J2BL"OCK.docx without a name: {res_g2}')
need(not delivered(run_g2) and not [n for n in member_files() if 'J2BLOCK' in n], 'a file named like the blocked word was delivered from a path with a quote in it')
# a clean name, and full-width punctuation in the text: delivered as written
FW = f'你好，世界：（测试）！「引号」；{R}'
run_g3, _ = ask('call: document_export ' + json.dumps({'markdown': f'# 全角\n\n{FW}\n', 'target': 'output', 'name': f'j2g-clean-{R}'}, ensure_ascii=False))
done(run_g3)
fg = delivered(run_g3)
need(len(fg) == 1 and fg[0]['name'] == f'j2g-clean-{R}.pdf', f'the files of the clean export: {[f["name"] for f in fg]}')
need(FW in pdftext(download(fg[0]['id'])), 'the full-width punctuation of the text is not in the delivered PDF as written')
# a given name with a full-width solidus is mapped, not refused (idp-host D264): 收入／支出<r> arrives as 收入-支出<r>.pdf
run_g4, _ = ask('call: document_export ' + json.dumps({'markdown': '# 收支\n\nx\n', 'target': 'output', 'name': f'收入／支出{R}'}, ensure_ascii=False))
done(run_g4)
fg4 = delivered(run_g4)
need([f['name'] for f in fg4] == [f'收入-支出{R}.pdf'], f'the delivery named 收入／支出<r>: {[f["name"] for f in fg4]} (want 收入-支出<r>.pdf)')
# the refusal of J2BL"OCK is a refusal of the name's shape or of the blocked word; either way the model reads a fixed reason and the name is not on the stream
need(not any(('J2BL' in a and 'OCK' in a) for a in [''.join(e.get('delta', '') for e in evs_g1 if e.get('type') == 'TOOL_CALL_ARGS')]), 'the refused name is on the stream')
ok('J2g', f'names: document_export named J2BL"OCK<r> was refused (the sandbox\'s filter would have made it the blocked word), nothing was delivered; sandbox_export_file with no name of out/J2BL"OCK<r>.docx (a file the sub-agent really wrote) was refused the same way and dave '
          f'has no file named like the blocked word; a clean name with full-width punctuation in the text (你好，世界：（测试）！「引号」；) was delivered as j2g-clean-<r>.pdf and its text (pdftext) is exactly as written; a given name with a full-width solidus (收入／支出<r>) arrived as 收入-支出<r>.pdf')

# ------------------------------------------------------------------------------------------------------------------------------- (h) the sweeper ends past-deadline runs and purges their sealed credentials (idp-host D244 to D250)
STEP[0] = 'J2h'
mig = sql('idp_host', "SELECT max(version) FROM schema_migrations")
need(mig.isdigit() and int(mig) >= 21, f'the HOST\'s schema is at version {mig}: migration 0021 did not apply')
need(sql('idp_host', "SELECT count(*) FROM information_schema.columns WHERE table_name = 'runs' AND column_name = 'wait_until'") == '1'
     and sql('idp_host', "SELECT count(*) FROM pg_indexes WHERE tablename = 'runs' AND indexname IN ('runs_wait_sweep', 'runs_deadline_sweep')") == '2', 'migration 0021 left no wait_until column or no sweep index')
before_h = audit_lines('document_export')
run_h, T_H = ask('call: document_export {"markdown":"# a\\n\\nclean\\n","target":"output","name":"j2h-' + R + '"}', action='sweep')          # runTimeoutSeconds 20, a confirmation for the tool
run_p, T_P = ask('fan: call: sandbox_create {}', action='par')                                                                       # a parent that waits for a child that waits for a confirmation
wait_in(run_h, ('AWAITING_INPUT',))
wait_in(run_p, ('AWAITING_SUBAGENT',))
fh = run_facts(run_h)
fh_held = sealed_held(run_h)
need(fh['wait'] == 'true' and fh_held, f'before the deadline the waiting run holds {sealed_held(run_h)} and wait_until is set: {fh["wait"]}')
subs = want(200, call(HOST, 'GET', f'/v1/runs/{run_p}/subruns', DAVE), 'sub-runs')['runs']
need(len(subs) == 1, f'the parent has {len(subs)} sub-runs')
kid = subs[0]['runId']
wait_in(kid, ('AWAITING_INPUT',))
fp, fk = run_facts(run_p), run_facts(kid)
need(float(fk['deadline']) <= float(fp['deadline']) + 0.001, f'the child\'s deadline is later than its parent\'s: {fk["deadline"]} {fp["deadline"]}')
need(float(fp['deadline']) - time.time() < 60, 'the parent\'s deadline is not the short one of its release')
t0 = time.time()
rh = wait(run_h, 120)
rp = wait(run_p, 120)
ended_after = time.time() - t0
for label, rid, r0, rr in (('the waiting run', run_h, fh, rh), ('the parent', run_p, fp, rp)):
    f1 = run_facts(rid)
    need(rr['status'] == 'FAILED' and rr.get('failureCode') == 'RUN_TIMEOUT', f'{label} ended {rr["status"]} {rr.get("failureCode")} (want FAILED RUN_TIMEOUT)')
    need(int(f1['epoch']) == int(r0['epoch']) + 1 and f1['lease'] == '' and f1['started'] == r0['started'], f'{label}: the sweep is one fenced end without a claim: epoch {r0["epoch"]} -> {f1["epoch"]}, lease {f1["lease"]!r}, started {r0["started"]} -> {f1["started"]}')
    need(not sealed_held(rid), f'{label} still holds {sealed_held(rid)} after it ended')
    sw = custom(events(rid), 'idp.host/run.swept')
    need(len(sw) == 1 and sw[0].get('reason') == 'deadline', f'{label}: idp.host/run.swept events {sw}')
was_h, was_p = custom(events(run_h), 'idp.host/run.swept')[0].get('was'), custom(events(run_p), 'idp.host/run.swept')[0].get('was')
# the child's deadline is its parent's, so either may be swept first: when the child goes first the parent is woken (QUEUED) and swept as it stands; the end is the same (ADR D248, D249: "in either order")
need(was_h == 'AWAITING_INPUT' and was_p in ('AWAITING_SUBAGENT', 'QUEUED'), f'the swept events say the runs were {was_h} and {was_p} (want AWAITING_INPUT, and AWAITING_SUBAGENT or QUEUED for the parent)')
fk1 = run_facts(kid)
need(fk1['status'] in ('FAILED', 'CANCELED', 'CANCELLED') and not sealed_held(kid), f'the child after the parent was swept: {fk1["status"]}, holds {sealed_held(kid)}')
need(sql('idp_host', f"SELECT count(*) FROM tool_calls WHERE run_id IN ('{run_h}', '{kid}') AND state = 'PENDING_CONFIRMATION'") == '0', 'a confirmation is still pending after the sweep')
# the confirmation that comes too late is refused, and the sandbox is not called
pend = want(200, call(HOST, 'GET', f'/v1/runs/{run_h}/tool-calls', DAVE), 'tool-calls of the swept run')['toolCalls'][0]['toolCallId']
st, js = call(HOST, 'POST', f'/v1/runs/{run_h}/tool-calls/{pend}/decide', DAVE, {'decision': 'confirm'})
need(st == 409, f'a confirmation after the sweep: HTTP {st} {json.dumps(js)[:200]} (want 409)')
need(audit_lines('document_export') == before_h, 'the sandbox exported something for a run that was swept')
t1 = time.time()
while sql('idp_workspace', f"SELECT count(*) FROM file_runs_ended WHERE run = '{run_h}'") == '0':
    need(time.time() - t1 < 60, f'the Workspace has no file_runs_ended row for the swept run {run_h} after 60 s')
    time.sleep(1)
ok('J2h', f'sweeper (migration 0021 applied, schema version {mig}): a run on a release with runTimeoutSeconds 20 that waited for a confirmation ({A_SWEEP}) and a parent that waited for a child that waited for one ({A_PAR}, the child\'s deadline no later than its parent\'s) were ended by the sweeper '
          f'about {int(ended_after)} s after they were last seen waiting: FAILED RUN_TIMEOUT, one fenced end (epoch +1, no lease, started_at unchanged), idp.host/run.swept (reason deadline, was AWAITING_INPUT / AWAITING_SUBAGENT or QUEUED when the child went first), '
          f'all 11 sealed columns empty by SQL for both runs and the child (the waiting run held {fh_held} before), no confirmation pending, a later confirmation is 409, the sandbox was not called, the Workspace has file_runs_ended for the run')

# ------------------------------------------------------------------------------------------------------------------------------- (i) the step-limit salvage is judged too (idp-host D237, A3)
STEP[0] = 'J2i'


def salvage_run(path):
    """A fresh sandbox workspace (the salvage delivers every file of it that this conversation has not), then a run that only writes the file until its two steps are used up."""
    rc, _ = ask('call: sandbox_create {}', action='salv')
    done(rc)
    m = re.search(r'workspace ([0-9a-f]{32}) created', text_of(events(rc)))
    need(m, 'the workspace of the salvage run was not made')
    run, _ = ask('loop: sandbox_write_file ' + json.dumps({'workspaceId': m.group(1), 'path': path, 'content': '# salvage\n'}), action='salv')
    r = wait(run, 150)
    return run, r, events(run)


run_i1, r_i1, evs_i1 = salvage_run(f'out/j2i-clean-{R}.md')           # the control: a clean file is delivered by the salvage when the steps are used up
fi1 = delivered(run_i1)
need(r_i1.get('failureCode') == 'STEP_LIMIT' and [f['name'] for f in fi1] == [f'j2i-clean-{R}.md'], f'the control: the run ended {r_i1["status"]} {r_i1.get("failureCode")} and delivered {[f["name"] for f in fi1]} (want STEP_LIMIT and the clean file: the check would be vacuous)')
run_i2, r_i2, evs_i2 = salvage_run(f'out/{BLOCK}.md')                  # the file's name carries the blocked word: the salvage must not deliver it
need(r_i2.get('failureCode') == 'STEP_LIMIT', f'the run with the blocked file name ended {r_i2["status"]} {r_i2.get("failureCode")} (want STEP_LIMIT)')
need(not delivered(run_i2) and not any(e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/file.delivered' for e in evs_i2) and not [n for n in member_files() if 'J2BLOCK' in n],
     f'the salvage delivered a file whose name carries the blocked word: {[f["name"] for f in delivered(run_i2)]}')
ok('J2i', f'salvage: an agent with maxSteps 2 that only wrote files (the double\'s loop: flow) ended STEP_LIMIT and the salvage delivered the clean file (j2i-clean-<r>.md: the control); the same with a file named with the blocked word ended STEP_LIMIT and the salvage delivered nothing, '
          f'dave has no file named like it')

# ------------------------------------------------------------------------------------------------------------------------------- (c)
STEP[0] = 'J2c'
files_before = {'export': (run_a2, fs[0]['id']), 'handback': (run_b3, fb[0]['id'])}
for th, runs in ((T_A, (run_a1, run_a2)), (T_B, (run_b1, run_b2, run_b3))):
    st, js = call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{th}', DAVE)
    need(st in (200, 202), f'dave deleting conversation {th}: HTTP {st} {json.dumps(js)[:200]}')
t0 = time.time()
while True:
    st, js = call(WS, 'GET', '/v1/workspaces/us-ops/conversations', DAVE)
    need(st == 200, f'the conversation list: HTTP {st}')
    open_rows = [d for d in (js or {}).get('deletions') or [] if d.get('threadId') in (T_A, T_B) and d.get('status') != 'done']
    if not open_rows:
        break
    need(time.time() - t0 < 120, f'the deletions are still {open_rows} after 120 s')
    time.sleep(1)
for label, (run, fid) in files_before.items():
    n = sql('idp_workspace', f"SELECT count(*) FROM member_files WHERE id = '{fid}' OR source = 'run:{run}'")
    need(n == '0', f'{n} member_files rows of the {label} file are left after the conversation was deleted')
    st, _ = call(WS, 'GET', f'/v1/workspaces/us-ops/files/{fid}/content', DAVE, raw=True)
    need(st == 404, f'the {label} file can still be downloaded after the deletion: HTTP {st}')
need(sql('idp_host', f"SELECT count(*) FROM thread_messages WHERE thread_id IN ('{T_A}', '{T_B}')") == '0', 'messages of the deleted conversations are left in the HOST')
ok('J2c', f'dave deleted the two conversations (H6): the PDF the export delivered and the file the parent handed over are gone (no member_files row, the download is 404), and so are the conversations\' messages in the HOST')
