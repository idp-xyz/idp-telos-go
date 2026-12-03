"""PATH P5 (KB5, platform plan knowledge-base-plan.md section 8; idp-cmi ADR-0001 D81 with its supplements, idp-workspace D35 and D36, idp-host 1.14.0): the knowledge base as members use it,
through the WORKSPACE's browser-facing routes (/v1/knowledge/...: the member's own token goes on to the CMI; the page of the shell is what the browser path U1 drives).

    python3 -I deploy/compose/kb5_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_p5.sh: the base URLs, the members' tokens (dave: manager of the department's base; erin: a member of no department; alice: administrator), the names the
path made, the psql command of the CMI's database. Every step prints `ID<TAB>what it proved` (path_p5.sh prints the PASS lines); the first failure prints `FAIL: PATH P5x ...` to stderr and exits 1. The steps share state
(the documents of the first ones are read, reported and withdrawn by the later ones), which is why they run in one process. Nothing here sends more than a few KiB except the burst of imports of (d).
"""
import hashlib
import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import zipfile
import io

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
WS, CMI, HOST = CFG['ws'], CFG['cmi'], CFG['host']
T = CFG['tokens']
R = CFG['r']
STEP = ['P5']


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)   # path_p5.sh turns each line into the PASS line of that id


def need(cond, msg):
    if not cond:
        fail(msg)


def http_call(base, method, path, token, body=None, headers=None, raw=False, ctype=None, timeout=60):
    u = urllib.parse.urlparse(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {'Authorization': 'Bearer ' + token}
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
            h['Content-Type'] = ctype or 'application/octet-stream'
        else:
            data = json.dumps(body).encode()
            h['Content-Type'] = 'application/json'
    h.update(headers or {})
    conn.request(method, path, body=data, headers=h)
    r = conn.getresponse()
    payload = r.read()
    hdrs = {k.lower(): v for k, v in r.getheaders()}
    conn.close()
    if raw:
        return r.status, hdrs, payload
    try:
        js = json.loads(payload) if payload else None
    except ValueError:
        js = {'_raw': payload[:300].decode('utf-8', 'replace')}
    return r.status, hdrs, js


def ws(method, path, who, body=None, **kw):
    return http_call(WS, method, path, T[who], body, **kw)


def code_of(js):
    e = (js or {}).get('error') if isinstance(js, dict) else None
    return (e or {}).get('code') if isinstance(e, dict) else (js or {}).get('code') if isinstance(js, dict) else None


def expect(status_want, got, what):
    status, _, js = got
    need(status == status_want, f'{what}: HTTP {status} (want {status_want}): {json.dumps(js, ensure_ascii=False)[:300]}')
    return js


def sql(q):
    out = subprocess.run(CFG['psql'] + [q], capture_output=True, text=True, timeout=60)
    need(out.returncode == 0, f'psql failed: {out.stderr[:200]}')
    return out.stdout.strip()


# ---- the way the Workspace's page uploads a file (idp-workspace apps/web/src/knowledge.ts uploadFiles) ----
def enc(path):
    segs = [s for s in unicodedata.normalize('NFC', path).split('/') if s not in ('', '.', '..')]
    return '/'.join(urllib.parse.quote(s, safe="-_.~!$&'()*+,;=:@") for s in segs)


def upload(who, path, data, media, base=None, meta=None, text=None):
    """create a version that waits for its original (text: the file's text for Markdown and plain text, a placeholder otherwise), then PUT the original; returns (documentId, put status, put answer)"""
    body = {'uri': f'kb://{base["name"] if base else "me"}/{enc(path)}', 'title': path.split('/')[-1], 'awaitsOriginal': True,
            'text': text if text is not None else 'placeholder'}
    if base:
        body['knowledgeBase'] = base['name']
        body['source'] = base['source']
    body.update(meta or {})
    doc = expect(201, ws('POST', '/v1/knowledge/documents', who, body), f'create {path}')
    st, _, js = ws('PUT', f'/v1/knowledge/documents/{doc["documentId"]}/original', who, data, ctype=media)
    return doc['documentId'], st, js, doc


def md(path, who, text, **kw):
    return upload(who, path, text.encode('utf-8'), 'text/markdown', text=text, **kw)


def get_doc(who, doc_id):
    return expect(200, ws('GET', f'/v1/knowledge/documents/{doc_id}', who), f'get document {doc_id}')


def wait_status(who, doc_id, want, seconds=240):
    t0 = time.time()
    while True:
        d = get_doc(who, doc_id)
        if d.get('status') == want:
            return d
        need(time.time() - t0 < seconds, f'document {doc_id} is {d.get("status")} (ingest {json.dumps(d.get("ingest"))}) after {seconds} s, want {want}')
        time.sleep(1)


def listing(who, query=''):
    js = expect(200, ws('GET', '/v1/knowledge/documents' + query, who), f'list documents {query}')
    return js.get('documents') or []


def zip_of(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def import_status(who, import_id, limit=None):
    """all entries of an import, read page by page (`limit`, then `after=<next>`), and the last page's answer. A page that repeats an earlier one fails: the Workspace must forward `after` and `limit`"""
    entries, after, seen_pages = [], None, set()
    while True:
        q = []
        if limit:
            q.append(f'limit={limit}')
        if after is not None:
            q.append(f'after={after}')
        js = expect(200, ws('GET', f'/v1/knowledge/imports/{import_id}' + ('?' + '&'.join(q) if q else ''), who), 'import status')
        page = js.get('entries') or []
        key = (after, tuple(e.get('path') for e in page[:3]))
        need(key not in seen_pages, f'the import status page after={after} repeats an earlier page: the Workspace does not forward after/limit')
        seen_pages.add(key)
        entries += page
        if js.get('next') in (None, ''):
            return js, entries
        after = js['next']


def wait_import(who, import_id, seconds=180, limit=100):
    t0 = time.time()
    while True:
        js, entries = import_status(who, import_id, limit=limit)
        if js['status'] in ('done', 'failed'):
            return js, entries
        need(time.time() - t0 < seconds, f'import {import_id} is {js["status"]} after {seconds} s')
        time.sleep(1)


who_id = CFG['ids']
BASE_DEPT = {'name': CFG['kb_dept'], 'source': CFG['src_doc']}
reports = []   # the report ids, for the erasure at the end
imports_of = {'dave': [], 'erin': []}

# ======================================================================================================================
# (a) uploads: a PDF, a Markdown file with the awaitsOriginal shape and a folder of three files with a Chinese name, as dave, into his personal base
STEP[0] = 'P5a'
W1, W2, W3 = CFG['w_pdf']
with tempfile.TemporaryDirectory() as td:
    pdf_path = os.path.join(td, 'rota.pdf')
    subprocess.run([sys.executable, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kb3_docs.py'), 'pdf3', pdf_path, W1, W2, W3], check=True)
    PDF = open(pdf_path, 'rb').read()
PDF_ID, st, js, _ = upload('dave', 'docs/rota.pdf', PDF, 'application/pdf')
need(st == 200 and 'duplicateOf' not in (js or {}), f'the PDF original was answered {st} {js}')
NOTE_TEXT = (f'# Dock notes {R}\n\nThe dock book keeps the {CFG["w_md"]} marker. A line with a literal <b>tag</b> and a [2] that is only text.\n\n## Second shift\n\nThe second shift starts at six.\n')
MD_ID, st, js, md_doc = md('docs/notes.md', 'dave', NOTE_TEXT)
need(st == 200 and js.get('status') == 'active' and js.get('original'), f'the Markdown original did not activate its version: {st} {json.dumps(js)[:300]}')
folder = [('folder/a.md', b'# Folder A\n\nThe folder file a says ' + CFG['w_dir'].encode() + b'.\n', 'text/markdown'),
          ('folder/b.txt', b'Folder file b is plain text.\n', 'text/plain'),
          ('folder/资料/说明.md', ('# 说明\n\n这是一个中文文件名的文件。\n').encode(), 'text/markdown')]
folder_ids = []
for path, data, media in folder:
    d, st, js, _ = upload('dave', path, data, media, text=data.decode())
    need(st == 200 and js.get('status') == 'active', f'folder file {path}: {st} {json.dumps(js)[:200]}')
    folder_ids.append(d)
cn = get_doc('dave', folder_ids[2])
need(cn['uri'].startswith('kb://') and '/' + urllib.parse.quote('资料') + '/' in cn['uri'] and cn['title'] == '说明.md', f'the Chinese path is not a percent-encoded uri: {cn["uri"]} {cn["title"]}')
PERSONAL = cn['knowledgeBase']
need(PERSONAL.startswith('personal-'), f'the personal base is {PERSONAL}')
pdf_doc = wait_status('dave', PDF_ID, 'active')
need((pdf_doc.get('ingest') or {}).get('state') in ('succeeded', 'truncated'), f'the PDF ended {pdf_doc.get("ingest")}')
mine = {d['documentId'] for d in listing('dave', '?knowledgeBase=me')}
need({PDF_ID, MD_ID, *folder_ids} <= mine, 'the member list of the personal base lacks one of the uploads')
ok('P5a', f'dave uploaded through the Workspace into his personal base {PERSONAL}: a PDF (conversion succeeded, active), a Markdown file (awaitsOriginal + its own text, the original activated it), a folder of three files '
          f'(one with a Chinese name: uri {cn["uri"]}); all five are in his list `?knowledgeBase=me`')

# ======================================================================================================================
# (b) the same bytes again: in the same base an alias (200 duplicateOf), in a different base a normal document
STEP[0] = 'P5b'
CP_ID, st, js, _ = md('copy/notes-copy.md', 'dave', NOTE_TEXT)
need(st == 200 and (js.get('duplicateOf') or {}).get('documentId') == MD_ID, f'the same bytes in the same base: {st} {json.dumps(js)[:300]} (want duplicateOf {MD_ID})')
canon = get_doc('dave', MD_ID)
need(any('notes-copy.md' in a for a in canon.get('aliases') or []), f'the canonical document lists no alias: {canon.get("aliases")}')
alias = get_doc('dave', CP_ID)
need(alias['status'] == 'duplicate' and (alias.get('duplicateOf') or {}).get('documentId') == MD_ID, f'the alias is {alias["status"]} {alias.get("duplicateOf")}')
DEPT_ID, st, js, _ = md('docs/notes.md', 'dave', NOTE_TEXT, base=BASE_DEPT)
need(st == 200 and 'duplicateOf' not in js and js.get('status') == 'active', f'the same bytes in another base must be a normal document: {st} {json.dumps(js)[:300]}')
ok('P5b', f'the same bytes in the same base (dave\'s personal base) were answered duplicateOf {MD_ID} and stored as an alias (status duplicate; the canonical document lists it under aliases); in another base '
          f'({BASE_DEPT["name"]}) they are a normal active document {DEPT_ID}')

# ======================================================================================================================
# (c) a zip of five entries: one duplicate, one refused name, a Chinese name; polled until done
STEP[0] = 'P5c'
one = b'# One\n\nThe first zip file says ' + CFG['w_zip'].encode() + b'.\n'
entries = [('zipdir/one.md', one), ('zipdir/two.md', one), ('zipdir/文档.md', '# 文档\n\n压缩包里的中文文件。\n'.encode()),
           ('zipdir/../evil.md', b'# Evil\n\nnot a clean name\n'), ('zipdir/plain.txt', b'The zip text file.\n')]
z = zip_of(entries)
st, _, js = ws('POST', '/v1/knowledge/imports?knowledgeBase=me&docType=policy', 'dave', z, ctype='application/zip')
imp = expect(202, (st, None, js), 'the zip import')['importId']
imports_of['dave'].append(imp)
done, ents = wait_import('dave', imp, limit=2)
need(done['status'] == 'done', f'the import is {done["status"]}: {done.get("error")}')
need(done['counts'] == {'total': 5, 'imported': 3, 'duplicates': 1, 'errors': 1}, f'the counts are {done["counts"]}')
by = {e['path']: e for e in ents}
need(len(ents) == 5 and len(by) == 5, f'{len(ents)} entries over the pages: {[e["path"] for e in ents]}')
dup = [e for e in ents if e.get('duplicateOf')]
err = [e for e in ents if e.get('error')]
imported = [e for e in ents if e.get('documentId') and not e.get('duplicateOf') and not e.get('error')]
need(len(dup) == 1 and len(err) == 1 and len(imported) >= 3, f'duplicate {len(dup)}, error {len(err)}, imported {len(imported)}')
need('..' in err[0]['path'] or 'evil' in err[0]['path'], f'the refused entry is {err[0]["path"]}')
need(dup[0]['duplicateOf']['documentId'] == by['zipdir/one.md']['documentId'], 'the duplicate entry does not name the first file\'s document')
need(any(e['path'] == 'zipdir/文档.md' and e.get('documentId') for e in ents), 'the Chinese entry has no document')
zdoc = get_doc('dave', by['zipdir/one.md']['documentId'])
need(zdoc.get('docType') == 'policy' and zdoc['status'] == 'active', f'the import default docType / status: {zdoc.get("docType")} {zdoc["status"]}')
ok('P5c', f'a zip of 5 entries into dave\'s personal base: polled to done, counts {done["counts"]}; entries show their documentId (3), the duplicate (two.md -> one.md) and the refused name '
          f'({err[0]["path"]}: {err[0]["error"][:60]}); the default docType policy reached the documents')

# ======================================================================================================================
# (d) import refusals: no Content-Length 411, a declared length over 128 MiB 413 before the body, a fourth import of one requester 429 IMPORT_LIMIT
STEP[0] = 'P5d'
u = urllib.parse.urlparse(WS)
conn = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
conn.putrequest('POST', '/v1/knowledge/imports?knowledgeBase=me')
conn.putheader('Authorization', 'Bearer ' + T['dave'])
conn.putheader('Content-Type', 'application/zip')
conn.putheader('Transfer-Encoding', 'chunked')
conn.endheaders()
conn.send(b'4\r\nPK\x03\x04\r\n0\r\n\r\n')
r = conn.getresponse()
body = r.read()
conn.close()
need(r.status == 411, f'an import without Content-Length: HTTP {r.status} {body[:200]!r} (want 411)')
conn = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
conn.putrequest('POST', '/v1/knowledge/imports?knowledgeBase=me')
conn.putheader('Authorization', 'Bearer ' + T['dave'])
conn.putheader('Content-Type', 'application/zip')
conn.putheader('Content-Length', str((128 << 20) + 1))
conn.endheaders()   # the body is never sent: the answer comes from the announced length
r = conn.getresponse()
body413 = r.read()
conn.close()
need(r.status == 413, f'an import that declares 128 MiB + 1 byte: HTTP {r.status} {body413[:200]!r} (want 413 before the body)')


def burst(n):
    """four imports of erin's one after the other, each of n entries: the first three are accepted (and wait or run), the fourth is the one over the limit"""
    zips = [zip_of([(f'burst{k}/f{i}.md', f'# Burst {k} {i}\n\nA file of burst {k}, number {i}, {R}.\n'.encode()) for i in range(n)]) for k in range(4)]
    got = []
    for blob in zips:
        got.append(ws('POST', '/v1/knowledge/imports?knowledgeBase=me', 'erin', blob, ctype='application/zip'))
    return got


tries, n = 0, 150   # a personal base holds 500 documents (idp-cmi D55): three archives of 150 entries; a retry sends the same archives, whose entries are then copies (aliases, which the quota gives back)
while True:
    tries += 1
    got = burst(n)
    ids = [g[2]['importId'] for g in got if g[0] == 202]
    imports_of['erin'] += ids
    statuses = [g[0] for g in got]
    if statuses == [202, 202, 202, 429]:
        need(code_of(got[3][2]) == 'IMPORT_LIMIT', f'the 429 is {json.dumps(got[3][2])[:200]} (want IMPORT_LIMIT)')
        break
    need(tries < 4 and all(s in (202, 429) for s in statuses), f'four imports of one requester answered {statuses}')
    for i in ids:   # the first three ended before the fourth arrived: again
        wait_import('erin', i, 240)
for i in ids:
    d, got = wait_import('erin', i, 300)
    errs = sorted({(e.get('error') or '')[:160] for e in got if e.get('error')})
    if errs:
        print(f'  burst import {i} entry errors on its first page: {errs}', file=sys.stderr)
    need(d['status'] == 'done' and d['counts']['imported'] + d['counts']['duplicates'] == n and d['counts']['errors'] == 0, f'burst import {i}: {d["status"]} {d["counts"]}')
# an import of more than 100 entries is read page by page through the Workspace: every entry once, with limit and after honoured; a bad cursor or limit is 422
js1, all_entries = import_status('erin', ids[0], limit=40)
paths = [e['path'] for e in all_entries]
need(len(paths) == n and len(set(paths)) == n, f'the {n}-entry import read in pages of 40 gave {len(paths)} entries, {len(set(paths))} distinct')
first_page = expect(200, ws('GET', f'/v1/knowledge/imports/{ids[0]}?limit=40', 'erin'), 'first page')
need(len(first_page['entries']) == 40 and first_page.get('next') not in (None, ''), f'limit=40 gave {len(first_page["entries"])} entries and next {first_page.get("next")}')
second = expect(200, ws('GET', f'/v1/knowledge/imports/{ids[0]}?limit=40&after={first_page["next"]}', 'erin'), 'second page')
need(second['entries'][0]['path'] != first_page['entries'][0]['path'], 'after was not honoured: the second page starts like the first')
for bad in ('?after=abc', '?limit=0', '?limit=-1', '?after=-1', '?limit=x', '?limit=1001', '?limit=07'):
    need(ws('GET', f'/v1/knowledge/imports/{ids[0]}{bad}', 'erin')[0] == 422, f'GET import status {bad} is not 422')
ok('P5d', f'refusals through the Workspace: an import without Content-Length is 411, one that declares 128 MiB + 1 byte is 413 before any body, a requester\'s fourth import while three wait or run is 429 IMPORT_LIMIT; an import of 150 entries reads page by page (limit 40: every entry once, after honoured) and a bad after or limit is 422 '
          f'(three archives of {n} entries, accepted 202 202 202 then 429; {tries} attempt(s)); the three accepted imports then finished done with every entry imported')

# ======================================================================================================================
# (e) metadata: entities, docType, validFrom, owner and reviewDue on upload; the member list filters owner=me and reviewOverdue=true
STEP[0] = 'P5e'
DAVE_ID, ERIN_ID = who_id['dave'], who_id['erin']
meta_old = {'entities': [{'type': 'customer', 'id': 'C1001'}], 'docType': 'contract', 'validFrom': '2026-01-01T00:00:00Z', 'owner': DAVE_ID, 'reviewDue': '2026-02-01T00:00:00Z'}
meta_new = dict(meta_old, reviewDue='2099-01-01T00:00:00Z')
OLD_ID, st, js, _ = md('meta/overdue.md', 'dave', f'# Overdue\n\nThe contract review of {R} is past due.\n', meta=meta_old)
NEW_ID, st2, js2, _ = md('meta/fresh.md', 'dave', f'# Fresh\n\nThe contract review of {R} is far off.\n', meta=meta_new)
need(st == 200 and st2 == 200, f'the documents with metadata: {st} {st2}')
d = get_doc('dave', OLD_ID)
need(d.get('docType') == 'contract' and d.get('owner') == DAVE_ID and d.get('validFrom', '').startswith('2026-01-01') and d.get('reviewDue', '').startswith('2026-02-01')
     and [(e['type'], e['id']) for e in d.get('entities') or []] == [('customer', 'C1001')], f'the metadata did not come back: {json.dumps(d)[:400]}')
mineids = {x['documentId'] for x in listing('dave', '?owner=me&limit=200')}
need({OLD_ID, NEW_ID} <= mineids, 'owner=me lacks the documents dave owns')
need(not ({OLD_ID, NEW_ID} & {x['documentId'] for x in listing('erin', '?owner=me&limit=200')}), 'owner=me lists documents of another member')
over = {x['documentId'] for x in listing('dave', '?reviewOverdue=true&limit=200')}
need(OLD_ID in over and NEW_ID not in over, f'reviewOverdue=true: overdue in {OLD_ID in over}, fresh in {NEW_ID in over}')
need(ws('GET', '/v1/knowledge/documents?owner=you', 'dave')[0] == 422, 'owner=you is not 422')
ok('P5e', 'a document uploaded with entities (customer:C1001), docType, validFrom, owner (dave) and reviewDue in the past keeps them; the member list filters owner=me (only the owner\'s) and reviewOverdue=true '
          '(the overdue one, not the one due in 2099); owner=you is 422')

# ======================================================================================================================
# (f) outline, reading one place as plain text, the original download with its headers
STEP[0] = 'P5f'
ol = expect(200, ws('GET', f'/v1/knowledge/documents/{MD_ID}/outline', 'dave'), 'outline')
need(ol.get('outline') and all('locator' in e and 'label' in e and 'text' not in e for e in ol['outline']), f'outline: {json.dumps(ol)[:300]}')
second = [e for e in ol['outline'] if 'Second' in e['label']]
need(second, f'no outline entry for the second heading: {[e["label"] for e in ol["outline"]]}')
read = expect(200, ws('POST', f'/v1/knowledge/documents/{MD_ID}/read', 'dave', {'locator': second[0]['locator']}), 'read a place')
excerpts = ' '.join(i.get('excerpt', '') for i in (read.get('package') or {}).get('items') or [])
need('second shift starts at six' in excerpts, f'the place read does not hold its text: {excerpts[:200]}')
whole = expect(200, ws('POST', f'/v1/knowledge/documents/{MD_ID}/read', 'dave', {'locator': ol['outline'][0]['locator']}), 'read the first place')
text0 = ' '.join(i.get('excerpt', '') for i in whole['package']['items'])
need('<b>tag</b>' in text0, f'a literal < is not text in the read: {text0[:200]}')
st, h, body = ws('GET', f'/v1/knowledge/documents/{MD_ID}/original', 'dave', raw=True)
need(st == 200 and body == NOTE_TEXT.encode(), f'the original download is {st}, {len(body)} bytes')
need(h.get('content-disposition', '').lower().startswith('attachment'), f'Content-Disposition {h.get("content-disposition")}')
need(h.get('x-content-type-options', '').lower() == 'nosniff', f'X-Content-Type-Options {h.get("x-content-type-options")}')
need('sandbox' in h.get('content-security-policy', ''), f'Content-Security-Policy {h.get("content-security-policy")}')
pol = expect(200, ws('GET', f'/v1/knowledge/documents/{PDF_ID}/outline', 'dave'), 'outline of the PDF')
need([e['locator'].get('page') for e in pol['outline']] == [1, 2, 3] or {e['locator'].get('page') for e in pol['outline']} >= {1, 2, 3}, f'the PDF outline: {pol["outline"]}')
ok('P5f', f'the outline of the Markdown file lists its places without their text ({[e["label"] for e in ol["outline"]]}); reading one place returns plain text (the literal <b>tag</b> arrives as characters); the PDF has '
          f'a page entry for each of its 3 pages; the original download is the exact bytes with Content-Disposition attachment, nosniff and a Content-Security-Policy with sandbox')

# ======================================================================================================================
# (g) the plan's acceptance case: a member who is not in the department gets 404 on a department base document's original and metadata
STEP[0] = 'P5g'
for what, got in (('metadata', ws('GET', f'/v1/knowledge/documents/{DEPT_ID}', 'erin')), ('original', ws('GET', f'/v1/knowledge/documents/{DEPT_ID}/original', 'erin', raw=True)),
                  ('outline', ws('GET', f'/v1/knowledge/documents/{DEPT_ID}/outline', 'erin')), ('read', ws('POST', f'/v1/knowledge/documents/{DEPT_ID}/read', 'erin', {})),
                  ('report', ws('POST', f'/v1/knowledge/documents/{DEPT_ID}/reports', 'erin', {'text': 'x'}))):
    need(got[0] == 404, f'erin (not in the department) on the department document\'s {what}: HTTP {got[0]} (want 404)')
need(DEPT_ID not in {x['documentId'] for x in listing('erin', f'?knowledgeBase={BASE_DEPT["name"]}&limit=200')}, 'the department document is in erin\'s list')
need(DEPT_ID not in {x['documentId'] for x in listing('erin', '?limit=200')}, 'the department document is in erin\'s unfiltered list')
bases_e = {b['name']: b for b in expect(200, ws('GET', '/v1/knowledge/bases', 'erin'), 'erin\'s bases')['knowledgeBases']}
bases_d = {b['name']: b for b in expect(200, ws('GET', '/v1/knowledge/bases', 'dave'), 'dave\'s bases')['knowledgeBases']}
need(BASE_DEPT['name'] not in bases_e, 'erin\'s list of bases names the department base')
need(bases_d.get(BASE_DEPT['name'], {}).get('canManage') is True and bases_d[BASE_DEPT['name']].get('canWrite') is True, f'dave\'s flags on the department base: {bases_d.get(BASE_DEPT["name"])}')
need(not any(b.get('canManage') for b in bases_e.values()), 'erin can manage a base')
st, _, body = ws('GET', f'/v1/knowledge/documents/{DEPT_ID}/original', 'dave', raw=True)
need(st == 200 and body == NOTE_TEXT.encode(), f'dave (a member of the department) cannot download its original: {st}')
ok('P5g', 'erin (a member of no department) gets 404 on the department base document\'s metadata, original, outline, read and a report, it is not in her lists, and its base is not in her list of bases; '
          'dave (a member and the base\'s manager) reads and downloads it and his list says canManage and canWrite for it, erin\'s says canManage for nothing')

# ======================================================================================================================
# (h) reports: erin reports on a document of the enterprise base owned by dave; dave sees and resolves it; erin cannot; the 21st report in an hour is 429
STEP[0] = 'P5h'
ENT = http_call(CMI, 'POST', '/api/v1/knowledge/documents', T['alice'], {
    'source': CFG['src_doc'], 'knowledgeBase': CFG['kb_ent'], 'uri': f'kb://{CFG["kb_ent"]}/handbook.md', 'title': 'Enterprise handbook', 'owner': DAVE_ID,
    'text': f'# Handbook\n\nThe enterprise handbook of {R} says the pickup slot is at nine.\n'})
ENT_ID = expect(201, ENT, 'the enterprise document (administrator)')['documentId']
need(get_doc('erin', ENT_ID)['documentId'] == ENT_ID, 'erin does not read the enterprise document')   # the member list is the member's own and managed documents; any member reads a document of the enterprise base by id
# reports of erin's from earlier paths (U1 files one through the page) count in the same hour
prior = len(expect(200, ws('GET', '/v1/knowledge/reports?limit=200', 'erin'), 'erin\'s earlier reports')['reports'])
rep = expect(201, ws('POST', f'/v1/knowledge/documents/{ENT_ID}/reports', 'erin', {'where': 'Handbook, page 1', 'text': 'The pickup slot is at ten, not nine.'}), 'report')
RID = rep['reportId']
reports.append(RID)
mine_r = expect(200, ws('GET', '/v1/knowledge/reports?assignedToMe=true&status=open', 'dave'), 'dave\'s reports')['reports']
hit = [x for x in mine_r if x['reportId'] == RID]
need(len(hit) == 1 and hit[0]['where'] == 'Handbook, page 1' and hit[0]['documentId'] == ENT_ID and hit[0]['status'] == 'open', f'the owner does not see the report: {json.dumps(mine_r)[:300]}')
need(RID not in {x['reportId'] for x in expect(200, ws('GET', '/v1/knowledge/reports?assignedToMe=true', 'erin'), 'erin\'s reports')['reports']}, 'erin has the report assigned to her')
rep2 = expect(201, ws('POST', f'/v1/knowledge/documents/{ENT_ID}/reports', 'erin', {'text': 'A second one, to resolve by the wrong person.'}), 'second report')['reportId']
reports.append(rep2)
st, _, js = ws('POST', f'/v1/knowledge/reports/{rep2}/resolve', 'erin', {'note': 'done'})
need(st == 403, f'the reporter resolving her own report: HTTP {st} (want 403)')
res = expect(200, ws('POST', f'/v1/knowledge/reports/{RID}/resolve', 'dave', {'note': 'Corrected in version 2.'}), 'resolve')
need(res.get('status') == 'resolved' and res.get('resolvedBy') == DAVE_ID, f'the resolved report: {json.dumps(res)[:300]}')
need(RID not in {x['reportId'] for x in expect(200, ws('GET', '/v1/knowledge/reports?assignedToMe=true&status=open', 'dave'), 'open reports')['reports']}, 'the resolved report is still open')
sent = 2
while True:
    st, _, js = ws('POST', f'/v1/knowledge/documents/{ENT_ID}/reports', 'erin', {'text': f'filler {sent}'})
    if st == 429:
        break
    need(st == 201 and sent < 25, f'report number {sent + 1}: HTTP {st} {json.dumps(js)[:200]}')
    reports.append(js['reportId'])
    sent += 1
need(sent + prior == 20, f'the report rate limit (20 an hour) answered 429 after {sent} reports of this step and {prior} earlier ones, want 20 accepted in the hour and the 21st refused')
ok('P5h', f'erin reported on {ENT_ID} (owner dave) with a place; dave sees it in `assignedToMe` (where kept) and resolves it (status resolved, resolvedBy him); erin\'s own resolve is 403; '
          f'{sent} reports of this step and {prior} earlier ones were accepted in the hour and the 21st is 429')

# ======================================================================================================================
# (j) a citation opens at its place: a run that used knowledge__read has the locator; the Workspace's outline and read with it reach the same place
STEP[0] = 'P5j'
HA, HP = T['hostadmin'], T['hostapprover']
AG = f'p5-reader-{R}'
definition = {'instructions': 'Answer from the passages and cite them as [n].', 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {}, 'confirmation': {'default': 'auto'},
              'context': {'cmi': True, 'purpose': 'assist', 'maxItems': 5, 'kinds': ['knowledge'], 'tools': ['knowledge__search', 'knowledge__read', 'knowledge__find']}}
expect(201, http_call(HOST, 'POST', '/api/v1/agents', HA, {'name': AG, 'displayName': AG, 'definition': definition}), 'agent')
rel = expect(201, http_call(HOST, 'POST', f'/api/v1/agents/{AG}/releases', HA, None), 'release')['releaseId']
expect(200, http_call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP, None), 'approve')
run_id = f'r5-{R}-read'
t0 = time.time()
src = None
while True:   # the PDF's words are searchable when the projection has gone over its chunks
    rid = run_id + str(int(time.time()))
    expect(202, http_call(HOST, 'POST', f'/v1/agents/{AG}/runs', T['dave'], {'threadId': 't' + rid, 'runId': rid, 'messages': [{'id': 'm' + rid, 'role': 'user', 'content': f'know-read: {W2} | 2'}], 'tools': [], 'context': []}), 'run')
    while True:
        st, _, run = http_call(HOST, 'GET', f'/v1/runs/{rid}', T['dave'])
        if st == 200 and run['status'] in ('COMPLETED', 'FAILED', 'CANCELLED'):
            break
        need(time.time() - t0 < 240, 'the run did not end')
        time.sleep(1)
    need(run['status'] == 'COMPLETED', f'the run ended {run["status"]}')
    src = [s for s in run.get('knowledgeSources') or [] if s['documentId'] == PDF_ID and s.get('locator')]
    if src:
        break
    need(time.time() - t0 < 120, f'no knowledgeSource of the PDF with a locator: {json.dumps(run.get("knowledgeSources"))[:400]}')
    time.sleep(2)
loc = src[0]['locator']
need(loc.get('page') == 2, f'the locator of the read of page 2 is {loc}')
pol = expect(200, ws('GET', f'/v1/knowledge/documents/{PDF_ID}/outline', 'dave'), 'outline')
hit = [e for e in pol['outline'] if e['locator'] == loc]
need(len(hit) == 1, f'the outline has no entry with the citation\'s locator {loc}: {[e["locator"] for e in pol["outline"]]}')
read = expect(200, ws('POST', f'/v1/knowledge/documents/{PDF_ID}/read', 'dave', {'locator': loc}), 'read by the citation\'s locator')
txt = ' '.join(i.get('excerpt', '') for i in read['package']['items'])
need(W2 in txt, f'the place read by the locator does not hold page 2\'s word: {txt[:200]}')
ok('P5j', f'a run of dave that used knowledge__read of page 2 has knowledgeSources[].locator {json.dumps(loc)} for the PDF; the Workspace\'s outline of the document has exactly that entry ({hit[0]["label"]}) and a read '
          f'with that locator returns page 2\'s text (its marker word)')

# ======================================================================================================================
# (i) orphaned alias: the canonical document is withdrawn
STEP[0] = 'P5i'
expect(200, ws('DELETE', f'/v1/knowledge/documents/{MD_ID}?reason=p5', 'dave'), 'withdraw the canonical document')
al = get_doc('dave', CP_ID)
need(al['status'] == 'orphaned' and (al.get('duplicateOf') or {}).get('reason') == 'withdrawn', f'the alias after the canonical was withdrawn: {al["status"]} {al.get("duplicateOf")}')
ok('P5i', f'after dave withdrew the canonical document the alias {CP_ID} shows status orphaned with duplicateOf.reason withdrawn')

# ======================================================================================================================
# (k) erasure of the importer and the reporter: the import entries, the archive object and the report text are cleared
STEP[0] = 'P5k'
ids_in = ','.join("'" + i + "'" for i in imports_of['dave'] + imports_of['erin'])
rid_in = ','.join("'" + i + "'" for i in reports)
need(int(sql(f"SELECT count(*) FROM knowledge_import_entries WHERE import_id IN ({ids_in})")) >= 5 + 3 * n, 'the imports left no entries to erase: the check would prove nothing')
need(int(sql(f"SELECT count(*) FROM knowledge_reports WHERE id IN ({rid_in}) AND text <> '[erased]'")) == len(reports), 'the reports are not all intact before the erasure')
EV = {}
for name in ('dave', 'erin'):
    # H6 (idp-cmi D82): an eraser (eli) requests with an Idempotency-Key, another (eva) approves; the administrator may only read the status
    need(http_call(CMI, 'POST', '/api/v1/erasures', T['alice'], {'subject': who_id[name], 'reason': 'x'}, headers={'Idempotency-Key': f'p5-{R}-admin-{name}'})[0] == 403, 'the administrator requested an erasure')
    er = expect(201, http_call(CMI, 'POST', '/api/v1/erasures', T['eli'], {'subject': who_id[name], 'reason': 'P5: the member left'}, headers={'Idempotency-Key': f'p5-{R}-{name}'}), f'erasure of {name}')
    need(er.get('status') == 'awaiting_approval', f'a new erasure is {er.get("status")}, want awaiting_approval')
    expect(200, http_call(CMI, 'POST', f'/api/v1/erasures/{er["erasureId"]}/approve', T['eva'], None), f'approval of the erasure of {name}')
    for _ in range(300):
        s = expect(200, http_call(CMI, 'GET', f'/api/v1/erasures/{er["erasureId"]}', T['alice']), 'erasure status')['status']
        if s in ('verified', 'failed'):
            break
        time.sleep(1)
    need(s == 'verified', f'the erasure of {name} is {s}')
open_entries = int(sql(f"SELECT count(*) FROM knowledge_import_entries WHERE import_id IN ({ids_in}) AND document_id IS NOT NULL AND (path <> '[erased]' OR uri <> '')"))
need(open_entries == 0, f'{open_entries} import entries of erased documents still hold their path or uri')
need(int(sql(f"SELECT count(*) FROM knowledge_imports WHERE id IN ({ids_in}) AND zip_key IS NOT NULL")) == 0, 'an import row still names its archive object')
keys = subprocess.run(['curl', '-sS', '--noproxy', '*', '--config', '-', '--aws-sigv4', 'aws:amz:us-east-1:s3', CFG['s3_list']], input=f'user = "{CFG["s3_user"]}"\n', capture_output=True, text=True, timeout=60)
need(keys.returncode == 0, f'listing the object store failed: {keys.stderr[:200]}')
left = [k for k in __import__('re').findall(r'<Key>([^<]*)</Key>', keys.stdout) if k.startswith('kb-import/')]
need(not left, f'archive objects are left under kb-import/: {left[:3]}')
bad = int(sql(f"SELECT count(*) FROM knowledge_reports WHERE id IN ({rid_in}) AND (text <> '[erased]' OR reported_by IN ('{DAVE_ID}', '{ERIN_ID}') OR where_text <> '')"))
need(bad == 0, f'{bad} reports still hold their text, place or reporter')
need(int(sql(f"SELECT count(*) FROM knowledge_reports WHERE id IN ({rid_in}) AND resolved_by = '{DAVE_ID}'")) == 0, 'a report still names dave as the one who resolved it')
ok('P5k', f'after the subject erasure of dave (importer, owner, resolver) and erin (reporter, burst importer): none of the {int(sql(f"SELECT count(*) FROM knowledge_import_entries WHERE import_id IN ({ids_in})"))} import entries of '
          f'their erased documents holds a path or uri, no import row names its archive and nothing is left under kb-import/ in the object store, and the {len(reports)} reports hold neither text, place nor reporter and do not name dave')
