"""PATH J3k (kind only; the Kubernetes backend of the extractor of two-stage delivery; idp-sandbox D44 to D50, delivered-files design v2 section 2.5, second review S5).

    python3 -I deploy/compose/j3k_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_j3k.sh, which tests/kind/full.sh sources. Every step prints `ID<TAB>what it proved`; the first failure prints `FAIL: PATH J3kx ...` to stderr and exits 1.

What this path is for: the compose acceptance (PATH J3) runs the extractor in a Docker container; on Kubernetes it is a Job under the extractor's RuntimeClass whose input is the pieces of ConfigMaps, run by a wrapper that sets ulimits and
keeps stderr in a pipe, and whose Job and ConfigMaps are deleted when the output is read. Nothing else of the kind acceptance stages a file. The cluster of tests/kind/full.sh has no Workspace file store that the sandbox can reach (the
overlay gives it a files address that nothing answers on, deploy/kubernetes/full/kustomization.yaml), so no commit can succeed: the HOST stages, checks and commits, and the commit fails. That is what the path uses: a file that the check passed
ends in a commit failure, a file that the check refused ends in that refusal, and what each ended in tells how far it got. The Workspace does issue the run its write ticket (IDP_WORKSPACE_INTERNAL_LISTEN is set in the overlay), so the HOST offers the
delivery tools. Every step goes through the HOST, the gateway and the model double (the `call:` flow), as PATH J3 does.

  J3ka  (a) an ordinary docx and a PNG: the sandbox's own log line of the staging call says verdict=ok (and, for the docx, the digest of its bytes), and the HOST's file.withheld says the commit failed (commit_failed, commit_refused or
        delivery_unknown), never active_content or a check_* reason: the file was checked in the pod and only the commit failed
  J3kb  (b) a docx with a DDEAUTO field: the Go rules of the service do not know it (it is in internal/filecheck/details_py.txt), so it is refused only by the Python extractor in the pod: file.withheld {active_content}, and a check pod existed for it
  J3kc  (c) a CSV of about 1.8 MB, more than the 1,000,000 bytes of one ConfigMap piece: its check pod mounted the file as two or more projected ConfigMap sources, the extractor put them together and echoed the hash the service computed
        (a different hash is check_failed), and the sandbox's log says verdict=ok with the digest of those bytes
  J3kd  (d) afterwards no Job, pod or ConfigMap labelled idp.sandbox/role=check is left in the runs namespace (a bounded wait)
  J3ke  (e) the specification of every check pod, seen as it was created (a watch started before the first file): the RuntimeClass of the extractor (gVisor when the cluster has it), no service account token (automountServiceAccountToken false,
        no kube-api-access volume), the role label check, the input mounted read only, a read only root file system, no capability, no privilege escalation
"""
import base64
import http.client
import io
import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
import zlib
import hashlib

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, WS, R, T = CFG['host'], CFG['ws'], CFG['r'], CFG['tokens']
KUBECTL, NS, SBX = CFG['kubectl'], CFG['runs_namespace'], CFG['sandbox']
STEP = ['J3k']
BOB, HA, HP, ALICE = T['bob'], T['hostadmin'], T['hostapprover'], T['alice']
WS_NAME = 'us-ops'


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def call(base, method, path, token, body=None, headers=None, timeout=90):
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
    try:
        return r.status, (json.loads(blob) if blob else None)
    except ValueError:
        return r.status, {'_raw': blob[:200].decode('utf-8', 'replace')}


def want(code, got, what):
    status, js = got
    need(status == code, f'{what}: HTTP {status} (want {code}): {json.dumps(js, ensure_ascii=False)[:300]}')
    return js


def kubectl(*args, timeout=60):
    out = subprocess.run(KUBECTL + list(args), capture_output=True, text=True, timeout=timeout)
    need(out.returncode == 0, f'kubectl {" ".join(args)[:100]} failed: {out.stderr[:300]}')
    return out.stdout


# ------------------------------------------------------------------------------------------------------------------------------- setup
def agent(name, definition):
    want(201, call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': definition}), f'agent {name}')
    rel = want(201, call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')['releaseId']
    want(200, call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP), f'approval of {name}')


A = f'j3k-{R}'
agent(A, {'instructions': 'Make files in the sandbox workspace and deliver them to the member.', 'model': {'provider': 'local', 'model': CFG['model']},
          'tools': {'gateway': 'edge', 'allow': ['sandbox__sandbox_create', 'sandbox__sandbox_run', 'sandbox__sandbox_export_file']},
          'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 6, 'runTimeoutSeconds': 300}})
want(201, call(WS, 'POST', '/api/v1/apps', ALICE, {
    'schemaVersion': 'idp.workspace.app/v1', 'name': f'j3k{R}', 'version': '1.0.0', 'title': 'Files', 'publisher': 'IDP', 'capabilities': [],
    'actions': [{'name': 'ask', 'title': 'ask', 'target': {'kind': 'host.run', 'agent': A},
                 'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}), 'the app')
want(201, call(WS, 'PUT', f'/api/v1/workspaces/{WS_NAME}/installations/j3k{R}', ALICE, {'version': '1.0.0'}), 'the installation')


def ask(message):
    res = want(201, call(WS, 'POST', f'/v1/workspaces/{WS_NAME}/actions/invoke', BOB, {'app': f'j3k{R}', 'action': 'ask', 'input': {'message': message}}), 'invoke')['result']
    return res['id']


def wait(run, limit=240):
    t0 = time.time()
    while True:
        st, js = call(HOST, 'GET', f'/v1/runs/{run}', BOB)
        need(st == 200, f'GET run {run}: HTTP {st}')
        if js['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            return js
        need(time.time() - t0 < limit, f'the run {run} is {js["status"]} after {limit} s')
        time.sleep(0.5)


def events(run):
    got = want(200, call(HOST, 'GET', f'/v1/runs/{run}/events?limit=500', BOB), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def tool_results(evs, name_part):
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
    return want(200, call(WS, 'GET', f'/v1/workspaces/{WS_NAME}/files?source=run:{run}', BOB), f'the files of run {run}')['files']


# ------------------------------------------------------------------------------------------------------------------------------- the files (minimal and valid; the same builders as PATH J3's)
CT = 'http://schemas.openxmlformats.org/package/2006/content-types'
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
ODR = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def docx(body):
    parts = {
        '[Content_Types].xml': f'{XML}<Types xmlns="{CT}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                               '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        '_rels/.rels': f'{XML}<Relationships xmlns="{REL}"><Relationship Id="rId1" Type="{ODR}/officeDocument" Target="word/document.xml"/></Relationships>',
        'word/document.xml': f'{XML}<w:document xmlns:w="{W}" xmlns:r="{ODR}"><w:body>{body}<w:sectPr/></w:body></w:document>',
        'word/_rels/document.xml.rels': f'{XML}<Relationships xmlns="{REL}"></Relationships>',
    }
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, 'w', zipfile.ZIP_DEFLATED) as z:
        for k, v in parts.items():
            z.writestr(zipfile.ZipInfo(k, (2026, 12, 16, 0, 0, 0)), v.encode('utf-8'), zipfile.ZIP_DEFLATED)
    return bio.getvalue()


def png():
    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0)) + chunk(b'tEXt', b'Comment\x00' + f'secret-author-{R}'.encode())
            + chunk(b'IDAT', zlib.compress(b'\x00\xff\x00\x00')) + chunk(b'IEND', b''))


DOCX = docx(f'<w:p><w:r><w:t xml:space="preserve">季度报告 Quarterly report {R}</w:t></w:r></w:p>')
DDE = docx('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> DDEAUTO c:\\\\windows\\\\system32\\\\cmd.exe "/k calc" </w:instrText></w:r>'
           '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>!</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
PNG = png()
BIG_ROWS = 90000
BIG = ''.join(f'{i},{i * 7},row-{i}\n' for i in range(BIG_ROWS)).encode()
need(len(BIG) > 1000 * 1000, f'the test CSV is {len(BIG)} bytes: not more than one ConfigMap piece (1,000,000)')
BIG_CODE = (f"import os\nos.makedirs('out',exist_ok=True)\nwith open('out/big.csv','w') as f:\n    for i in range({BIG_ROWS}):\n        f.write(f'{{i}},{{i*7}},row-{{i}}\\n')\nprint('size',os.path.getsize('out/big.csv'))\n")


def write_code(files):
    blob = base64.b64encode(json.dumps({p: base64.b64encode(b).decode() for p, b in files.items()}).encode()).decode()
    return ("import base64,json,os\nF=json.loads(base64.b64decode('" + blob + "'))\nfor p,b in F.items():\n    os.makedirs(os.path.dirname(p) or '.',exist_ok=True)\n"
            "    open(p,'wb').write(base64.b64decode(b))\nprint('wrote',len(F))\n")


def sha8(b):
    """What the sandbox's audit log writes for a digest: the first 8 hex of the SHA-256 of the digest's own text (its `short`, so that a log never holds a digest a file could be looked up by)."""
    return hashlib.sha256(hashlib.sha256(b).hexdigest().encode()).hexdigest()[:8]


# ------------------------------------------------------------------------------------------------------------------------------- a watch on the check pods (started before the first file, stopped after the last)
class Watch(threading.Thread):
    """kubectl get pods -w for the check role: the first object of every pod as it was created (the spec does not change; the pod is gone a moment after its output is read)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.last = {}
        self.pods, self.proc = {}, subprocess.Popen(KUBECTL + ['-n', NS, 'get', 'pods', '-l', 'idp.sandbox/role=check', '-w', '--output-watch-events', '-o', 'json'],
                                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def run(self):
        dec, buf = json.JSONDecoder(), ''
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                return
            buf += chunk.decode('utf-8', 'replace')
            while True:
                s = buf.lstrip()
                if not s:
                    buf = ''
                    break
                try:
                    obj, end = dec.raw_decode(s)
                except ValueError:
                    buf = s
                    break
                buf = s[end:]
                o = obj.get('object', obj)
                if o.get('kind') == 'Pod':
                    self.pods.setdefault(o['metadata']['name'], o)
                    self.last[o['metadata']['name']] = o

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def sandbox_log_lines():
    return kubectl('-n', SBX['namespace'], 'logs', f'deploy/{SBX["deployment"]}', '--tail=-1', timeout=120).splitlines()


def verdicts(lines):
    """[(verdict, sha8)] of the staging calls (sandbox_export_file) in the sandbox's audit log, in order."""
    out = []
    for l in lines:
        try:
            j = json.loads(l)
        except ValueError:
            continue
        if j.get('msg') == 'tool' and j.get('tool') == 'sandbox_export_file':
            m = re.search(r'verdict=(\w+) sha256=([0-9a-f]{8})', j.get('detail', ''))
            if m:
                out.append((m.group(1), m.group(2)))
    return out


def check_ms(lines):
    """The `ms` of the sandbox's own log line of each check (msg=check, idp-sandbox D51 on): from the staging call's start to its verdict."""
    out = []
    for l in lines:
        try:
            j = json.loads(l)
        except ValueError:
            continue
        if j.get('msg') == 'check' and 'ms' in j:
            out.append((j.get('verdict'), j.get('size'), j['ms']))
    return out


def pod_seconds(last):
    """Job creation to completion of a check pod: the pod's creation to the end of its container, as the last event of the watch shows it."""
    from datetime import datetime
    out = {}
    for name, o in last.items():
        try:
            t0 = datetime.fromisoformat(o['metadata']['creationTimestamp'].replace('Z', '+00:00'))
            t1 = datetime.fromisoformat(o['status']['containerStatuses'][0]['state']['terminated']['finishedAt'].replace('Z', '+00:00'))
            out[name] = round((t1 - t0).total_seconds(), 1)
        except (KeyError, IndexError, ValueError):
            pass
    return out


COMMIT_FAILED = {'commit_failed', 'commit_refused', 'delivery_unknown'}
STEP[0] = 'J3ka'
log_before = len(sandbox_log_lines())
watch = Watch()
watch.start()
time.sleep(3)   # the watch is established before the first Job exists
try:
    run0 = ask('call: sandbox_create {}')
    need(wait(run0)['status'] == 'COMPLETED', 'the run that makes the workspace did not complete')
    m = re.search(r'workspace ([0-9a-f]{32}) created', ' '.join(tool_results(events(run0), 'sandbox_create')))
    need(m, 'the sandbox workspace was not made')
    WSID = m.group(1)

    def sandbox_run(code):
        run = ask('call: sandbox_run ' + json.dumps({'workspaceId': WSID, 'language': 'python', 'code': code}))
        need(wait(run)['status'] == 'COMPLETED', f'the run {run} did not complete')
        res = tool_results(events(run), 'sandbox_run')
        need(len(res) == 1 and 'exit code 0' in res[0], f'sandbox_run: {res}')
        return res[0]

    sandbox_run(write_code({'out/report.docx': DOCX, 'out/photo.png': PNG, 'out/dde.docx': DDE}))
    res = sandbox_run(BIG_CODE)
    need(f'size {len(BIG)}' in res, f'the sandbox wrote another CSV than the one this script hashes: {res!r}')

    def stage(path, name):
        run = ask('call: sandbox_export_file ' + json.dumps({'workspaceId': WSID, 'path': path, 'target': 'output', 'name': name}))
        r = wait(run)
        need(r['status'] == 'COMPLETED', f'the run of {name} is {r["status"]} {r.get("failureCode")} {r.get("failureMessage")}')
        evs = events(run)
        return {'withheld': [w.get('reason') for w in custom(evs, 'idp.host/file.withheld')], 'delivered': custom(evs, 'idp.host/file.delivered'), 'files': delivered(run),
                'res': (tool_results(evs, 'sandbox_export_file') or [None])[0]}

    s_docx = stage('out/report.docx', f'j3k-{R}-report.docx')
    s_png = stage('out/photo.png', f'j3k-{R}-photo.png')
    s_dde = stage('out/dde.docx', f'j3k-{R}-dde.docx')
    # a member holds two unfinished stages at most, and a third replaces one only when it is a minute old (v2 section 2.6): the CSV is tried again after a wait, within a bound
    for attempt in range(4):
        s_big = stage('out/big.csv', f'j3k-{R}-big.csv')
        if s_big['withheld'] != ['capacity'] and s_big['withheld'] != ['busy']:
            break
        time.sleep(30)
    time.sleep(3)
    lines = sandbox_log_lines()[log_before:]
    got = verdicts(lines)
finally:
    watch.stop()

for label, s in (('the docx', s_docx), ('the PNG', s_png), ('the CSV', s_big)):
    need(len(s['withheld']) == 1 and s['withheld'][0] in COMMIT_FAILED and not s['delivered'] and not s['files'],
         f'{label}: file.withheld {s["withheld"]}, delivered {len(s["delivered"])}, files {len(s["files"])}: a file the check passed ends in a commit failure {sorted(COMMIT_FAILED)}; the answer {s["res"]!r}')
cms = check_ms(lines)
need(cms and all(ms < 48000 for _, _, ms in cms), f'a check took 48 s or more (the staging deadline of idp-sandbox D52): {cms}')
secs = pod_seconds(watch.last)
print(f'TIMING check msg=check (verdict, size, ms): {cms}; check pods, creation to the end of the container (s): {secs}', file=sys.stderr)
oks = [x for x in got if x[0] == 'ok']
need((('ok', sha8(DOCX)) in got) and (('ok', sha8(BIG)) in got) and len(oks) >= 3, f'the sandbox\'s log says {got} (want verdict=ok for the docx {sha8(DOCX)}, the CSV {sha8(BIG)} and the PNG)')
ok('J3ka', f'an ordinary docx and a PNG were staged: the sandbox\'s audit log line of each staging call (tool sandbox_export_file, detail "verdict=… sha256=…") says verdict=ok (the docx with the digest of its bytes {sha8(DOCX)}), '
           f'and the HOST\'s idp.host/file.withheld says {s_docx["withheld"][0]} / {s_png["withheld"][0]} (the Workspace is not reachable from the sandbox on this cluster): never active_content or a check_ reason, nothing delivered; every check took less than 48 s from the start of the staging call to its verdict (msg=check ms: {[ms for _, _, ms in cms]}, the check pods {sorted(secs.values())} s from creation to the end of the container)')

STEP[0] = 'J3kb'
need(s_dde['withheld'] == ['active_content'] and not s_dde['files'], f'the DDEAUTO docx: withheld {s_dde["withheld"]}, files {len(s_dde["files"])}; the answer {s_dde["res"]!r}')
need(any(v == 'active_content' for v, _ in got) and ('active_content', sha8(DDE)) in got, f'the sandbox\'s log does not say verdict=active_content for the DDEAUTO docx ({sha8(DDE)}): {got}')
ok('J3kb', f'a docx with a DDEAUTO field was refused with idp.host/file.withheld {{active_content}} (the sandbox\'s log: verdict=active_content, digest {sha8(DDE)}); the service\'s own Go rules do not know the field (it is a detail of the Python extractor), '
           f'so the verdict came from the extractor in the pod; the watch saw {len(watch.pods)} check pods for the {len(got)} files that reached one')

STEP[0] = 'J3kc'
pieces = math.ceil(len(BIG) / 1000000)


def sources(pod):
    for v in pod['spec'].get('volumes', []):
        if v.get('name') == 'in':
            return len((v.get('projected') or {}).get('sources') or [])
    return 0


widest = max((sources(p) for p in watch.pods.values()), default=0)
need(widest >= pieces, f'the widest input of a check pod is {widest} ConfigMap sources; a file of {len(BIG)} bytes needs {pieces}')
need(sum(1 for p in watch.pods.values() if sources(p) >= 2) >= 1 and all(sources(p) == 1 for p in watch.pods.values() if sources(p) < 2), 'the check pods do not tell the big file from the small ones')
ok('J3kc', f'a CSV of {len(BIG)} bytes (more than one ConfigMap piece of 1,000,000) was checked: its check pod mounted the input as {widest} projected ConfigMap sources, the sandbox\'s log says verdict=ok with the digest of those bytes '
           f'({sha8(BIG)}: the extractor put the pieces together and echoed the hash the service had computed, or the verdict would be check_failed), and only the commit failed ({s_big["withheld"][0]})')

# ------------------------------------------------------------------------------------------------------------------------------- (d) nothing is left
STEP[0] = 'J3kd'
t0 = time.time()
left = ''
while True:
    left = kubectl('-n', NS, 'get', 'jobs,pods,configmaps', '-l', 'idp.sandbox/role=check', '-o', 'name').strip()
    if not left or time.time() - t0 > 90:
        break
    time.sleep(3)
need(not left, f'after 90 s the runs namespace still has {left.splitlines()[:6]}')
ok('J3kd', f'{int(time.time() - t0)} s after the last file no Job, pod or ConfigMap labelled idp.sandbox/role=check is left in {NS} (kubectl get jobs,pods,configmaps)')

# ------------------------------------------------------------------------------------------------------------------------------- (e) the pod specification
STEP[0] = 'J3ke'
need(len(watch.pods) >= 4, f'the watch saw {len(watch.pods)} check pods; four files reached the extractor (docx, PNG, DDEAUTO docx, CSV): the watch did not see them (a pod that is gone before the watch has it is not seen)')
rc = CFG.get('runtime_class') or ''
for name, pod in watch.pods.items():
    sp, md = pod['spec'], pod['metadata']
    need(md.get('labels', {}).get('idp.sandbox/role') == 'check', f'{name}: labels {md.get("labels")}')
    need(sp.get('runtimeClassName', '') == rc, f'{name}: runtimeClassName {sp.get("runtimeClassName")!r}, want {rc!r}')
    need(sp.get('automountServiceAccountToken') is False and not [v for v in sp.get('volumes', []) if v.get('name', '').startswith('kube-api-access')], f'{name}: the pod gets a service account token')
    c = sp['containers'][0]
    mounts = [m_ for m_ in c.get('volumeMounts', []) if m_.get('name') == 'in']
    need(len(mounts) == 1 and mounts[0].get('readOnly') is True and mounts[0].get('mountPath') == '/in', f'{name}: the input mount is {mounts}')
    sc = c.get('securityContext', {})
    need(sc.get('readOnlyRootFilesystem') is True and sc.get('allowPrivilegeEscalation') is False and sc.get('privileged') is False and (sc.get('capabilities') or {}).get('drop') == ['ALL'], f'{name}: securityContext {sc}')
    need(not sp.get('hostNetwork') and not sp.get('hostPID') and not sp.get('hostIPC'), f'{name}: host namespaces')
    need(not [v for v in sp.get('volumes', []) if 'persistentVolumeClaim' in v], f'{name}: the pod mounts a workspace')
ok('J3ke', f'the specification of each of the {len(watch.pods)} check pods the watch saw, as created: role label check, runtimeClassName {rc or "(none: the cluster has no RuntimeClass for the extractor)"}, automountServiceAccountToken false and no kube-api-access volume, '
           f'the input mounted at /in read only (a projected volume of ConfigMaps), no workspace volume, read only root file system, no privilege escalation, all capabilities dropped, no host namespaces')
