"""PATH V1 (images a member attaches go to the models that can see them, and are shown to them again in the later questions of the conversation; idp-host ADR-0001 D202-D214 and D339-D342, contracts idp.telos.host 1.17.0 and 1.23.0; idp-workspace D40 and D101;
docs/adr/image-input-design.md sections 8, 14.5 and 15, docs/adr/vision-followups-design.md sections 2 and 7).

    python3 -I deploy/compose/v1_check.py CONFIG.json

CONFIG.json is written by deploy/compose/path_v1.sh (tokens, addresses, the random suffix, the psql command, the compose logs commands, the directory the model double writes the images it receives to). Every step prints `ID<TAB>what it
proved` (path_v1.sh turns each into the PASS line of that id); the first failure prints `FAIL: PATH V1x ...` to stderr and exits 1.

The images are made here with the Python standard library only (nothing binary in the repository):
  gps-blocks.jpg      64x64 baseline JPEG (a constant, made once with Go's encoder: four colour blocks) with the metadata spliced in: JFIF, JFXX thumbnail, APP1 Exif with GPS, APP1 XMP with the author and a position, APP13 (IPTC) and COM
  author-blocks.png   64x64 PNG (zlib + struct): tEXt Author, iTXt XMP, eXIf with GPS
  internal-blocks.png, secret-blocks.png   plain four-block PNGs with a tEXt Author (the second is uploaded as confidential)
  giant.png           6000x6000 (36 million pixels: over images.maxPixels) of about 100 KB; side.png 8200x400 (over images.maxSide); thin.png 8200x8 (a shortest side under 16: shape); big.jpg over 5 MiB (images.maxBytes)
The model double (idp-host tests/fixtures/fakemodel, vision mode) can see only with the model `vision-double`; it decodes what it is given, holds it to what the HOST promises to send (a broken promise is a 400 `vision_assert:<rule>` and a line `strict-400` in its log),
answers `seen N: <type> <w>x<h> sha256:<12> meta:none` and writes each image it receives to its image directory. An image of an earlier message it takes only when the HOST's note declares it as earlier:N, and says so apart: `seen 0; earlier 2: ...`.

What this path needs of the double that its vision mode does not do today (it answers `seen N: ...` to the FIRST request of any run that has images, so a run with images never calls a tool): when the last user message starts with `edit ` or `call:` the
double must run its flow as usual (the image checks still hold for every request) instead of answering `seen`. V1a (the sandbox import after image.shown) and V1i (a confirmation, then the resume) need it; V1d does not (its images are all refused: no image part).
Member: dave. The one confirmation of V1i is dave's own.
V1j (idp-host D226 to D229, independent of images): a run with attachments is always told of them: an agent with no tool gets a PDF and a PNG and a files note that says no tool can open them and not to guess, with one
idp.host/attachments.unopenable (refs and count only); an agent with the sandbox tools gets the same files and a note that says how to open them, and no event.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import struct
import subprocess
import sys
import time
import urllib.parse
import zlib

CFG = json.load(open(sys.argv[1], encoding='utf-8'))
HOST, WS, R, T = CFG['host'], CFG['ws'], CFG['r'], CFG['tokens']
STEP = ['V1']
DAVE, HA, HP, ALICE = T['dave'], T['hostadmin'], T['hostapprover'], T['alice']
IMGDIR = CFG['imgdir']
AUTHOR = f'Zorbaq{R}Quill'                      # a name nobody else has
GPS = f'GPS-51.5007N-0.1246W-{R}'               # a position as text, in the XMP, the comment and the PNG text


def fail(msg):
    print(f'FAIL: PATH {STEP[0]} {msg}', file=sys.stderr)
    sys.exit(1)


def need(cond, msg):
    if not cond:
        fail(msg)


def ok(step, text):
    print(f'{step}\t{text}', flush=True)


def call(base, method, path, token, body=None, headers=None, raw=False, data=None, timeout=120):
    u = urllib.parse.urlparse(base)
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=timeout)
    h = {'Authorization': 'Bearer ' + token}
    if body is not None:
        data = json.dumps(body).encode()
        h['Content-Type'] = 'application/json'
    elif data is not None:
        h['Content-Type'] = 'application/octet-stream'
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
    out = subprocess.run(CFG['logs'][which], capture_output=True, text=True, timeout=300)
    need(out.returncode == 0, f'the log of {which} could not be read: {out.stderr[:200]}')
    return out.stdout


# ------------------------------------------------------------------------------------------------------------------------------- the images
# a 64x64 baseline JPEG (YCbCr 4:2:0, quality 90) of four colour blocks: red, green / blue, yellow; made once with Go's image/jpeg and kept as a constant
JPEG_HEX = (
    'ffd8ffdb0084000302020302020303030304030304050805050404050a070706080c0a0c0c0b0a0b0b0d0e12100d0e11'
    '0e0b0b1016101113141515150c0f1718161418121415140103040405040509050509140d0b0d14141414141414141414'
    '14141414141414141414141414141414141414141414141414141414141414141414141414141414ffc0001108004000'
    '4003012200021101031101ffc401a20000010501010101010100000000000000000102030405060708090a0b10000201'
    '0303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f0243362'
    '7282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a7374'
    '75767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8'
    'c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9fa0100030101010101010101010000000000'
    '000102030405060708090a0b110002010204040304070504040001027700010203110405213106124151076171132232'
    '8108144291a1b1c109233352f0156272d10a162434e125f11718191a262728292a35363738393a434445464748494a53'
    '5455565758595a636465666768696a737475767778797a82838485868788898a92939495969798999aa2a3a4a5a6a7a8'
    'a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae2e3e4e5e6e7e8e9eaf2f3f4f5f6f7f8f9faff'
    'da000c03010002110311003f00f12a28a2bf2a3fbf428a28a00f72a28a2bf3f3fc450a28a2803c368a28afd00ff6e828'
    'a28a00f72a28a2bf3f3fc450a28a2803e2fa28a2bfd923fa5428a28a00fd8ea28a2bfe7fcfd7428a28a00fc71a28a2bf'
    'e800fc8828a28a00fd8ea28a2bfe7fcfd7428a28a00fffd9'
)


def blocks_rgb(n=64, palette=((220, 30, 30), (30, 200, 30), (30, 30, 220), (230, 220, 30))):
    rows = []
    for y in range(n):
        row = b''
        for x in range(n):
            row += bytes(palette[(y // (n // 2)) * 2 + x // (n // 2)])
        rows.append(b'\x00' + row)
    return b''.join(rows)


def chunk(typ, data):
    return struct.pack('>I', len(data)) + typ + data + struct.pack('>I', zlib.crc32(typ + data) & 0xffffffff)


def png(width, height, raw_idat, extra_before=()):
    out = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
    for typ, data in extra_before:
        out += chunk(typ, data)
    return out + chunk(b'IDAT', raw_idat) + chunk(b'IEND', b'')


def exif_tiff(big=True):
    """A TIFF block with one GPS IFD (latitude, longitude): what an Exif APP1 and a PNG eXIf carry."""
    e = '>' if big else '<'
    head = (b'MM\x00*' if big else b'II*\x00') + struct.pack(e + 'I', 8)
    ifd0 = struct.pack(e + 'H', 1) + struct.pack(e + 'HHII', 0x8825, 4, 1, 26) + struct.pack(e + 'I', 0)    # GPSInfo -> the GPS IFD at 26
    nent = 4
    data_at = 26 + 2 + 12 * nent + 4
    gps = struct.pack(e + 'H', nent)
    gps += struct.pack(e + 'HHI', 1, 2, 2) + b'N\x00\x00\x00'
    gps += struct.pack(e + 'HHII', 2, 5, 3, data_at)
    gps += struct.pack(e + 'HHI', 3, 2, 2) + b'W\x00\x00\x00'
    gps += struct.pack(e + 'HHII', 4, 5, 3, data_at + 24)
    gps += struct.pack(e + 'I', 0)
    rat = lambda *pairs: b''.join(struct.pack(e + 'II', a, b) for a, b in pairs)
    return head + ifd0 + gps + rat((51, 1), (30, 1), (252, 100)) + rat((0, 1), (7, 1), (4560, 100))


def jpeg_with_metadata(base):
    def seg(marker, payload):
        return b'\xff' + bytes([marker]) + struct.pack('>H', len(payload) + 2) + payload
    xmp = (f'<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           f'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:exif="http://ns.adobe.com/exif/1.0/" exif:GPSLatitude="{GPS}"><dc:creator><rdf:Seq><rdf:li>{AUTHOR}</rdf:li></rdf:Seq></dc:creator>'
           f'</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>').encode()
    iptc = b'\x1c\x02\x50' + struct.pack('>H', len(AUTHOR)) + AUTHOR.encode()      # record 2, dataset 80: By-line
    bim = b'8BIM\x04\x04\x00\x00' + struct.pack('>I', len(iptc)) + iptc + (b'\x00' if len(iptc) % 2 else b'')
    thumb = base                                                                       # a whole JPEG as the JFXX thumbnail
    parts = [seg(0xe0, b'JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'), seg(0xe0, b'JFXX\x00\x10' + thumb[:60000]),
             seg(0xe1, b'Exif\x00\x00' + exif_tiff()), seg(0xe1, b'http://ns.adobe.com/xap/1.0/\x00' + xmp),
             seg(0xed, b'Photoshop 3.0\x00' + bim), seg(0xfe, f'{GPS} {AUTHOR}'.encode())]
    return base[:2] + b''.join(parts) + base[2:]


def make_images():
    base = bytes.fromhex(JPEG_HEX)
    raw = zlib.compress(blocks_rgb(), 9)
    author = png(64, 64, raw, [(b'tEXt', b'Author\x00' + AUTHOR.encode()),
                               (b'iTXt', b'XML:com.adobe.xmp\x00\x00\x00\x00\x00' + f'<x:xmpmeta><dc:creator>{AUTHOR}</dc:creator><exif:GPSLatitude>{GPS}</exif:GPSLatitude></x:xmpmeta>'.encode()),
                               (b'eXIf', exif_tiff())])
    plain = lambda who: png(64, 64, raw, [(b'tEXt', b'Author\x00' + who.encode())])
    z = zlib.compressobj(6)
    out = bytearray()
    row = b'\x00' * (1 + 6000 * 3)
    for _ in range(6000):
        out += z.compress(row)
    out += z.flush()
    giant = png(6000, 6000, bytes(out))
    z = zlib.compressobj(6)
    side = png(8200, 400, z.compress(b'\x00' * (1 + 8200 * 3) * 400) + z.flush())        # a side over images.maxSide (8192), an aspect ratio of about 20
    z = zlib.compressobj(6)
    thin = png(8200, 8, z.compress(b'\x00' * (1 + 8200 * 3) * 8) + z.flush())          # a shortest side under 16: refused as `shape` before it is decoded (idp-host D220)
    big = base[:2] + b''.join(b'\xff\xfe' + struct.pack('>H', 65535) + b'x' * 65533 for _ in range(100)) + base[2:]
    pdf = b'%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n'      # what the platform keeps of a PDF is its magic; a model with no tool cannot open it
    return {'doc.pdf': pdf, 'gps-blocks.jpg': jpeg_with_metadata(base), 'author-blocks.png': author, 'internal-blocks.png': plain(f'internal-{R}'),
            'secret-blocks.png': plain(f'secret-{R}'), 'giant.png': giant, 'side.png': side, 'thin.png': thin, 'big.jpg': big}


IMAGES = make_images()
SHA = {n: hashlib.sha256(b).hexdigest() for n, b in IMAGES.items()}


def upload(name, sensitivity=None):
    q = f'/v1/workspaces/us-ops/files?name={urllib.parse.quote(name)}' + (f'&sensitivity={sensitivity}' if sensitivity else '')
    js = want(201, call(WS, 'POST', q, DAVE, data=IMAGES[name]), f'upload {name}')
    return js['id']


# ------------------------------------------------------------------------------------------------------------------------------- setup
def agent(name, definition):
    want(201, call(HOST, 'POST', '/api/v1/agents', HA, {'name': name, 'displayName': name, 'definition': definition}), f'agent {name}')
    rel = want(201, call(HOST, 'POST', f'/api/v1/agents/{name}/releases', HA), f'release of {name}')['releaseId']
    want(200, call(HOST, 'POST', f'/api/v1/releases/{rel}/approve', HP), f'approval of {name}')


TOOLS = {'gateway': 'edge', 'allow': ['sandbox__sandbox_create', 'sandbox__sandbox_import_file', 'sandbox__sandbox_run', 'sandbox__sandbox_export_file']}
VIS, CONF, TEXT, EXT, CLAIM, BARE, BAREV = (f'v1-{k}-{R}' for k in ('vision', 'conf', 'text', 'ext', 'claim', 'bare', 'barev'))


def definition(provider, model, extra_tools=None, fallbacks=None):
    d = {'instructions': 'Look at what the member attached and answer.', 'model': {'provider': provider, 'model': model},
         'tools': TOOLS, 'confirmation': {'default': 'auto', **({'tools': extra_tools} if extra_tools else {})}, 'limits': {'maxSteps': 12, 'runTimeoutSeconds': 300}}
    if fallbacks:
        d['model']['fallbacks'] = fallbacks
    return d


agent(VIS, definition('local-vision', 'vision-double'))
agent(CONF, definition('local-vision', 'vision-double', {'sandbox__sandbox_run': 'confirm'}))
agent(TEXT, definition('local', CFG['model']))
agent(EXT, definition('local-vision', 'vision-double', fallbacks=[{'provider': 'local-ext', 'model': CFG['model']}]))
agent(CLAIM, definition('local-vision', 'vision-claimed'))
agent(BAREV, {'instructions': 'Answer what the member asks.', 'model': {'provider': 'local-vision', 'model': 'vision-double'}, 'tools': {'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 4, 'runTimeoutSeconds': 300}})   # no tool, a model that can see
agent(BARE, {'instructions': 'Answer what the member asks.', 'model': {'provider': 'local', 'model': CFG['model']}, 'tools': {'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {'maxSteps': 4, 'runTimeoutSeconds': 300}})   # no tool at all (idp-host D226)
want(200, call(WS, 'PUT', '/api/v1/workspaces/us-ops/members/dave', ALICE, {'roles': []}), 'dave in us-ops')
INPUT = {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}, 'files': {'type': 'array', 'maxItems': 10, 'items': {'type': 'string', 'format': 'idp-file'}}}, 'additionalProperties': False}
want(201, call(WS, 'POST', '/api/v1/apps', ALICE, {
    'schemaVersion': 'idp.workspace.app/v1', 'name': f'v1look{R}', 'version': '1.0.0', 'title': 'Look', 'publisher': 'IDP', 'capabilities': [],
    'actions': [{'name': k, 'title': k, 'target': {'kind': 'host.run', 'agent': a}, 'input': INPUT} for k, a in (('vision', VIS), ('conf', CONF), ('text', TEXT), ('ext', EXT), ('claim', CLAIM), ('bare', BARE), ('barev', BAREV))]}), 'the app')
want(201, call(WS, 'PUT', f'/api/v1/workspaces/us-ops/installations/v1look{R}', ALICE, {'version': '1.0.0'}), 'the installation')
RUNS, THREADS = [], []


def ask(action, message, files=(), thread=None):
    body = {'app': f'v1look{R}', 'action': action, 'input': dict({'message': message}, **({'files': list(files)} if files else {}))}
    if thread:
        body['threadId'] = thread
    res = want(201, call(WS, 'POST', '/v1/workspaces/us-ops/actions/invoke', DAVE, body), f'invoke {action}')['result']
    RUNS.append(res['id'])
    if res['threadId'] not in THREADS:
        THREADS.append(res['threadId'])
    return res['id'], res['threadId']


def wait_status(run, accept, limit=180):
    t0 = time.time()
    while True:
        st, js = call(HOST, 'GET', f'/v1/runs/{run}', DAVE)
        need(st == 200, f'GET run {run}: HTTP {st}')
        if js['status'] in accept:
            return js
        need(js['status'] not in ('FAILED', 'CANCELLED') or js['status'] in accept, f'the run {run} is {js["status"]} {js.get("failureCode")} {js.get("failureMessage")}')
        need(time.time() - t0 < limit, f'the run {run} is {js["status"]} after {limit} s')
        time.sleep(1)


def done(run, limit=180):
    return wait_status(run, ('COMPLETED',), limit)


def events(run):
    got = want(200, call(HOST, 'GET', f'/v1/runs/{run}/events?limit=500', DAVE), f'events of {run}')
    return [e.get('event', e) for e in got.get('events', [])]


def custom(evs, name):
    return [e['value'] for e in evs if e.get('type') == 'CUSTOM' and e.get('name') == name]


def answer(evs):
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
    names, out = {}, []
    for e in evs:
        if e.get('type') == 'TOOL_CALL_START':
            names[e.get('toolCallId')] = e.get('toolCallName', '')
        elif e.get('type') == 'TOOL_CALL_RESULT' and name_part in names.get(e.get('toolCallId'), ''):
            out.append(e.get('content', ''))
    return out


def bodies(which, marker):
    lines = [l.split('request-body ', 1)[1] for l in logs(which).splitlines() if 'request-body ' in l]
    need(lines, f'the double logged no `request-body` line ({which})')
    return [json.loads(l) for l in lines if marker in l]


def strict400s():
    return len([l for l in logs('fakemodel').splitlines() if l.startswith('strict-400 ')])


def views_of(file_id):
    return len([l for l in logs('workspace').splitlines() if 'file.viewed' in l and file_id in l])


def received():
    return {f: open(os.path.join(IMGDIR, f), 'rb').read() for f in sorted(os.listdir(IMGDIR))}


def image_parts(body):
    """How many image parts a logged request body holds (the double replaces each data URL with `[<n> bytes sha256:<12>]`)."""
    return json.dumps(body).count(' bytes sha256:')


def png_chunks(b):
    p, out = 8, []
    while p + 12 <= len(b):
        n = struct.unpack('>I', b[p:p + 4])[0]
        out.append(b[p + 4:p + 8].decode('latin1'))
        p += 12 + n
    return out


def jpeg_markers(b):
    p, out = 2, []
    while p + 4 <= len(b) and b[p] == 0xff:
        m = b[p + 1]
        out.append(m)
        if m == 0xd9:
            break
        p += 2 + struct.unpack('>H', b[p + 2:p + 4])[0]
        if m == 0xda:
            while p + 1 < len(b) and not (b[p] == 0xff and b[p + 1] not in (0, *range(0xd0, 0xd8))):
                p += 1
    return out


SEEN = re.compile(r'(image/(?:png|jpeg)) (\d+)x(\d+) sha256:([0-9a-f]{12}) meta:none')
JPG, PNG, INT, SEC = 'gps-blocks.jpg', 'author-blocks.png', 'internal-blocks.png', 'secret-blocks.png'

# ------------------------------------------------------------------------------------------------------------------------------- V1a, V1b
STEP[0] = 'V1a'
f_jpg, f_png = upload(JPG), upload(PNG)
before = set(received())
run_a, T_A = ask('vision', f'what is in the pictures? v1a{R}', [f_jpg, f_png])
done(run_a)
evs_a = events(run_a)
shown = custom(evs_a, 'idp.host/image.shown')
need(len(shown) == 2 and {s['ref'] for s in shown} == {'attachment:1', 'attachment:2'} and not any(s.get('resumed') for s in shown), f'image.shown events: {shown}')   # ref is the attachment's reference in the run (attachment:N, in the order the files were attached)
by = {{'attachment:1': f_jpg, 'attachment:2': f_png}[s['ref']]: s for s in shown}
need(not custom(evs_a, 'idp.host/image.refused') and not custom(evs_a, 'idp.host/image.unsupported'), 'an image was refused or the model was said not to see')
reply = answer(evs_a)
seen = SEEN.findall(reply)
need(reply.startswith('seen 2:') and len(seen) == 2, f'the double\'s reply is {reply!r}')
for (mt, w, h, sha12), ref, want_mt in zip(seen, (f_jpg, f_png), ('image/jpeg', 'image/png')):
    s = by[ref]
    need(mt == want_mt and (int(w), int(h)) == (s['width'], s['height']) and (s['origWidth'], s['origHeight']) == (64, 64), f'sizes: the double saw {mt} {w}x{h}, the event says {s}')
need(strict400s() == 0, 'the double refused an image (strict-400 in its log): the HOST broke a promise')
need(views_of(f_jpg) == 1 and views_of(f_png) == 1, f'file.viewed in the Workspace log: {views_of(f_jpg)}, {views_of(f_png)} (want one each)')
new_imgs = {k: v for k, v in received().items() if k not in before}
need(len(new_imgs) == 2, f'the double wrote {len(new_imgs)} images')
# the sandbox import still works after image.shown (a view ticket is not a read ticket), in the same run
run_a2, T_A2 = ask('vision', 'edit office: cp in.jpg out.jpg', [f_jpg, f_png])
done(run_a2)
evs_a2 = events(run_a2)
need(len(custom(evs_a2, 'idp.host/image.shown')) >= 1, 'no image.shown in the file run')
imp = tool_results(evs_a2, 'sandbox_import_file')
need(len(imp) == 1 and not imp[0].startswith('error'), f'the sandbox import of attachment:1 after image.shown: {imp} (the run called {[e.get("toolCallName") for e in evs_a2 if e.get("type") == "TOOL_CALL_START"]}, answered {answer(evs_a2)[:200]!r})')
need(any(e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/file.delivered' for e in evs_a2), 'the file run delivered nothing')
ok('V1a', f'{VIS} (provider local-vision, model vision-double) was shown a JPEG and a PNG (two image.shown, sizes sent = the double\'s {[(m, w + "x" + h) for m, w, h, _ in seen]}, original 64x64), the double\'s strict rules held (no strict-400), '
          f'one file.viewed each in the Workspace log; in a second run with both attached the sandbox import of attachment:1 after image.shown worked (read ticket intact) and the edited file was delivered')

STEP[0] = 'V1b'
removed = set()
for s in shown:
    removed |= set(s.get('removed') or [])
need({'exif', 'xmp', 'iptc', 'text'} <= removed, f'removed[] of the two images: {sorted(removed)} (want exif, xmp, iptc and text among them)')
need({'exif', 'xmp', 'iptc'} <= set(by[f_jpg].get('removed') or []) and 'text' in set(by[f_png].get('removed') or []), f'removed[] per image: {[(s["mediaType"], s.get("removed")) for s in shown]}')
for sha12 in (x[3] for x in seen):
    got = [v for k, v in new_imgs.items() if k.endswith(sha12)]
    need(len(got) == 1, f'no image of the double with the digest {sha12}')
    data = got[0]
    need(sha12 not in (SHA[JPG][:12], SHA[PNG][:12]), 'the double got the original bytes')
    for needle in (b'Exif', b'xap/1.0', b'Photoshop', b'JFXX', b'JFIF', b'XML:com', AUTHOR.encode(), GPS.encode(), b'tEXt', b'iTXt', b'eXIf', b'zTXt', b'iCCP', b'tIME'):
        need(needle not in data, f'the image the double decoded still has {needle!r}')
    if data[:2] == b'\xff\xd8':
        need(not [m for m in jpeg_markers(data) if 0xe0 <= m <= 0xef or m == 0xfe], f'the JPEG the double decoded has APPn or COM markers: {[hex(m) for m in jpeg_markers(data)]}')
    else:
        need(set(png_chunks(data)) <= {'IHDR', 'IDAT', 'IEND'}, f'the PNG the double decoded has chunks {png_chunks(data)}')
for name, fid in ((JPG, f_jpg), (PNG, f_png)):
    st, blob = call(WS, 'GET', f'/v1/workspaces/us-ops/files/{fid}/content', DAVE, raw=True)
    need(st == 200 and hashlib.sha256(blob).hexdigest() == SHA[name], f'the original {name} the Workspace keeps changed: HTTP {st}')
need(AUTHOR.encode() in IMAGES[JPG] and GPS.encode() in IMAGES[JPG] and AUTHOR.encode() in IMAGES[PNG], 'the fixtures do not carry what the scan looks for (the positive control)')
ok('V1b', f'removed[] of the two images holds {sorted(removed)} (the JPEG: exif, xmp, iptc...; the PNG: text...); the two images the double decoded have no Exif, XMP, IPTC, JFIF/JFXX, comment, text or time chunk, no author name and no position, '
          f'and are not the original bytes (JPEG markers and PNG chunks checked); the originals in the Workspace are unchanged (SHA-256 of the download)')

# ------------------------------------------------------------------------------------------------------------------------------- V1c
STEP[0] = 'V1c'
f_c = upload(JPG)
run_c, T_C = ask('text', f'what is in the picture? v1c{R}', [f_c])
done(run_c)
evs_c = events(run_c)
need(custom(evs_c, 'idp.host/image.unsupported') and not custom(evs_c, 'idp.host/image.shown'), f'events of the text-only run: {[e["name"] for e in evs_c if e.get("type") == "CUSTOM"]}')
bc = bodies('fakemodel', f'v1c{R}')
need(bc and all('image_url' not in json.dumps(b) and image_parts(b) == 0 for b in bc), 'a request to the model that cannot see has an image part')
need(any('cannot see images' in json.dumps(b) for b in bc), 'no request to the model that cannot see carries the note that it cannot see images')
need(views_of(f_c) == 0, 'the Workspace served the image of a run whose model cannot see')
ok('V1c', f'{TEXT} (provider local, no vision) was told "cannot see images" in its request, no image part in any request, one image.unsupported, no image.shown, and no file.viewed in the Workspace log for the file')

# ------------------------------------------------------------------------------------------------------------------------------- V1d
STEP[0] = 'V1d'
f_giant, f_side, f_big, f_thin = upload('giant.png'), upload('side.png'), upload('big.jpg'), upload('thin.png')
run_d, T_D = ask('vision', 'edit office: cp in.png out.png', [f_giant, f_side, f_big, f_thin])
done(run_d)
evs_d = events(run_d)
refused = {r['ref']: r['reason'] for r in custom(evs_d, 'idp.host/image.refused')}
need(refused == {'attachment:1': 'pixels', 'attachment:2': 'side', 'attachment:3': 'bytes', 'attachment:4': 'shape'}, f'image.refused: {refused} (want pixels, side, bytes, shape for attachment 1 to 4)')
need(not custom(evs_d, 'idp.host/image.shown'), 'an over-limit image was shown')
imp_d = tool_results(evs_d, 'sandbox_import_file')
need(len(imp_d) == 1 and not imp_d[0].startswith('error'), f'the sandbox import of attachment:1 in the run whose images were all refused: {imp_d}')
ok('V1d', 'over the limits and not shown: a 6000x6000 PNG (pixels), an 8200x400 PNG (side), a 6 MiB JPEG (bytes) and an 8200x8 PNG (shape: a shortest side under 16) each got one image.refused with that reason and no image.shown; in the same run the sandbox import of attachment:1 worked')

# ------------------------------------------------------------------------------------------------------------------------------- V1e
STEP[0] = 'V1e'
f_int, f_sec = upload(INT, 'internal'), upload(SEC, 'confidential')
before_e = set(received())
run_e, T_E = ask('ext', f'what are these? v1e{R}', [f_int, f_sec])
done(run_e)
evs_e = events(run_e)
wh = custom(evs_e, 'idp.host/attachment.withheld')
need(len(wh) == 1 and wh[0].get('name') == SEC and wh[0].get('sensitivity') == 'confidential', f'attachment.withheld: {wh}')
sh_e = custom(evs_e, 'idp.host/image.shown')
need(len(sh_e) == 1 and sh_e[0]['mediaType'] == 'image/png' and (sh_e[0]['origWidth'], sh_e[0]['origHeight']) == (64, 64), f'the positive control: image.shown {sh_e} (the internal image must be shown)')
need(views_of(f_sec) == 0 and views_of(f_int) == 1, f'file.viewed: secret {views_of(f_sec)}, internal {views_of(f_int)} (want 0 and 1)')
need(answer(evs_e).startswith('seen 1:'), f'the double saw {answer(evs_e)!r} (want one image)')
be = bodies('fakemodel', f'v1e{R}')
need(be and sum(image_parts(b) for b in be) >= 1 and all(image_parts(b) <= 1 for b in be), f'image parts in the requests of the run: {[image_parts(b) for b in be]}')
need(len([k for k in received() if k not in before_e]) == 1, 'the double received an image other than the internal one')
ok('V1e', f'{EXT} (local-vision, with the external local-ext as fallback; tenant ceiling internal): the confidential image was withheld (attachment.withheld, no file.viewed, never in a request) and, as the positive control in the same run, the internal image was shown (image.shown, one file.viewed, "seen 1")')

# ------------------------------------------------------------------------------------------------------------------------------- V1g
STEP[0] = 'V1g'
HINT = 'you cannot see it now'
EARLIER = re.compile(r'earlier:\d')      # how the note on images names an image of an earlier message


def user_digests(body):
    """The images of each user message of a logged request, oldest first: the first 12 characters of the digest of each (the double logs `[<n> bytes sha256:<12>]` in place of a data URL)."""
    return [re.findall(r' bytes sha256:([0-9a-f]{12})\]', json.dumps(m.get('content'))) for m in body['messages'] if m.get('role') == 'user']


def hints(body):
    return json.dumps(body, ensure_ascii=False).count(HINT)


def follow_up(action, marker, thread=None):
    """A question without files; returns its events and the requests it made of the double (a later question of the same conversation has the marker in its history: read them now)."""
    run, _ = ask(action, f'and what was in them? {marker}{R}', thread=thread)
    done(run)
    bs = bodies('fakemodel', f'{marker}{R}')
    need(bs, f'the double logged no request of {marker}')
    return run, events(run), bs


v_before, s_before = (views_of(f_jpg), views_of(f_png)), strict400s()
run_g, evs_g, bg = follow_up('vision', 'v1g', T_A)
was = [x[3] for x in seen]      # what the double was given in V1a: the JPEG, the PNG
for b in bg:
    got = user_digests(b)
    need(len(got) == 2 and got[0] == was and got[1] == [], f'the images of the user messages of the follow-up: {got} (want {was} on the first message, as in the first run, and none on the last)')
    need(hints(b) == 0, 'the follow-up says that an image it is shown cannot be seen')
sh_g = custom(evs_g, 'idp.host/image.shown')
need([x['ref'] for x in sh_g] == ['earlier:1', 'earlier:2'] and [x['mediaType'] for x in sh_g] == ['image/jpeg', 'image/png'], f'image.shown of the follow-up: {sh_g}')
need(not custom(evs_g, 'idp.host/image.refused') and not custom(evs_g, 'idp.host/image.earlier_ignored') and not custom(evs_g, 'idp.host/image.unsupported'), 'an earlier image was refused, ignored or not supported')
need((views_of(f_jpg), views_of(f_png)) == (v_before[0] + 1, v_before[1] + 1), f'file.viewed after the follow-up: {(views_of(f_jpg), views_of(f_png))}, before it {v_before} (want one more each)')
need(answer(evs_g).startswith('seen 0; earlier 2:') and [x[3] for x in SEEN.findall(answer(evs_g))] == was, f'the double saw {answer(evs_g)!r}')
need(strict400s() == s_before, 'the double refused the follow-up (strict-400): an image that the note does not declare, or one that it declares and that is not there')
need(sql('idp_host', f"SELECT count(*) FROM runs WHERE id = '{run_g}' AND input ? 'earlierImages' AND input::text NOT LIKE '%eyJ%' AND file_tickets IS NULL") == '1', 'the run keeps a ticket, or does not say which earlier images it was offered')
ok('V1g', 'a follow-up question in the conversation of V1a, without a file (idp-workspace D101, idp-host D339 to D342): the two images are in the user message they came with, byte for byte what the first run sent (the double\'s digests), and none is in the new message; '
          'image.shown for earlier:1 and earlier:2, one more file.viewed each, no line saying they cannot be seen, no strict-400, no ticket in what is kept of the run')

# ------------------------------------------------------------------------------------------------------------------------------- V1h
STEP[0] = 'V1h'
f_h = upload(JPG)
s400 = strict400s()
run_h, T_H = ask('claim', f'what is in the picture? v1h{R}', [f_h])
done(run_h)
evs_h = events(run_h)
rf = [r for r in custom(evs_h, 'idp.host/image.refused') if r.get('reason') == 'provider']
need(len(rf) == 1 and rf[0].get('model') == 'vision-claimed' and rf[0].get('ref') == 'attachment:1', f'image.refused: {custom(evs_h, "idp.host/image.refused")}')
need(any(e.get('outcome') == 'retry_images_off' for e in custom(evs_h, 'idp.host/model.error')), f'no model.error with outcome retry_images_off: {custom(evs_h, "idp.host/model.error")}')
bh = bodies('fakemodel', f'v1h{R}')
need(len(bh) >= 2 and image_parts(bh[0]) == 1 and all(image_parts(b) == 0 for b in bh[1:]), f'image parts in the requests of the run: {[image_parts(b) for b in bh]} (the first goes with the image, the retry without)')
need(strict400s() == s400, 'the 400 of a model that cannot see counted as a strict-400')
need(views_of(f_h) == 1, 'the image was fetched more than once')
ok('V1h', f'400 net: {CLAIM} (vision: true for a model that cannot see) was sent the image, answered 400 image_input_not_supported, the HOST asked again without it (image.refused reason provider, model.error retry_images_off), the run COMPLETED; not a strict-400, one file.viewed')

# ------------------------------------------------------------------------------------------------------------------------------- V1k, V1l
STEP[0] = 'V1k'
v_before = (views_of(f_jpg), views_of(f_png), views_of(f_c))
_, evs_k, bk = follow_up('vision', 'v1ka')      # a new conversation
need(all(image_parts(b) == 0 and hints(b) == 0 and not EARLIER.search(json.dumps(b)) for b in bk) and not custom(evs_k, 'idp.host/image.shown') and not custom(evs_k, 'idp.host/image.earlier_ignored'), 'a new conversation knows of the images of another one')
_, evs_k, bk = follow_up('text', 'v1kb', T_C)      # the model that cannot see
need(all(image_parts(b) == 0 and hints(b) == 1 and 'cannot see images' not in json.dumps(b) and not EARLIER.search(json.dumps(b)) for b in bk), f'the follow-up of the text-only agent: image parts {[image_parts(b) for b in bk]}, lines {[hints(b) for b in bk]} (want the one line about the earlier image and no apology)')
need(not [e for e in evs_k if e.get('type') == 'CUSTOM' and str(e.get('name', '')).startswith('idp.host/image.')], 'an image event in the follow-up of the text-only agent')
need((views_of(f_jpg), views_of(f_png), views_of(f_c)) == v_before, 'an image was fetched for a run that shows none')
st, js = call(WS, 'DELETE', f'/v1/workspaces/us-ops/files/{f_png}', DAVE)
need(st == 204, f'dave deleting a file: HTTP {st} {js}')
_, evs_k, bk = follow_up('vision', 'v1kc', T_A)      # one of the two images of V1a is gone
for b in bk:
    got = user_digests(b)
    need(len(got) == 3 and got[0] == was[:1] and got[1:] == [[], []] and hints(b) == 1, f'after a file was deleted: images {got}, {hints(b)} lines (want the JPEG alone on the first message and one line)')
    line = next(m['content'] for m in b['messages'] if isinstance(m.get('content'), str) and HINT in m['content'])
    need(PNG in line and JPG not in line, f'the line is about another image: {line}')
need([x['ref'] for x in custom(evs_k, 'idp.host/image.shown')] == ['earlier:1'] and views_of(f_png) == v_before[1], 'the deleted image was shown or fetched')
ok('V1k', f'what a follow-up is not shown: in a new conversation nothing of the images of another; for {TEXT}, whose model cannot see, one line about the earlier image, no "cannot see images", no image event and no file.viewed; after dave deleted the PNG, the JPEG alone on its message and '
          'one line, about the PNG')

STEP[0] = 'V1l'
v_before, sh_was = (views_of(f_int), views_of(f_sec), views_of(f_h)), [x[3] for x in SEEN.findall(answer(evs_e))]
_, evs_l, bl = follow_up('ext', 'v1la', T_E)      # one image was withheld from the first run
need(all(user_digests(b) == [sh_was, []] and SEC not in json.dumps(b) for b in bl), f'the follow-up of the run with a withheld image: {[user_digests(b) for b in bl]} (want the internal image alone, {sh_was}, and no word of {SEC})')
need([x['ref'] for x in custom(evs_l, 'idp.host/image.shown')] == ['earlier:1'] and (views_of(f_int), views_of(f_sec)) == (v_before[0] + 1, 0), f'file.viewed: internal {views_of(f_int)}, secret {views_of(f_sec)}')
s400 = strict400s()
_, evs_l, bl = follow_up('claim', 'v1lb', T_H)      # the image the provider refused in V1h
need(len(bl) == 1 and image_parts(bl[0]) == 0 and hints(bl[0]) == 1, f'the follow-up after a refusal: {len(bl)} requests, image parts {[image_parts(b) for b in bl]} (want one request without the image, and its line)')
rl = custom(evs_l, 'idp.host/image.refused')
need([(r.get('ref'), r.get('reason')) for r in rl] == [('earlier:1', 'refused_before')] and not custom(evs_l, 'idp.host/image.shown') and not custom(evs_l, 'idp.host/model.error'), f'the events of the follow-up after a refusal: {rl}')
need(views_of(f_h) == v_before[2] and strict400s() == s400, 'the refused image was fetched again')
ok('V1l', f'what is never sent again: in the conversation of V1e the internal image is shown again and the confidential one, withheld then, is not fetched, sent or named; in that of V1h the image the provider refused is not fetched or sent (image.refused earlier:1 refused_before), and the run needs one request, not two')

# ------------------------------------------------------------------------------------------------------------------------------- V1i
STEP[0] = 'V1i'
f_i = upload(JPG)
run_i, T_I = ask('conf', 'edit office: cp in.jpg out.jpg', [f_i])
t0 = time.time()
pending = None
while pending is None:
    st, js = call(HOST, 'GET', f'/v1/runs/{run_i}/tool-calls', DAVE)
    need(st == 200, f'tool-calls of {run_i}: HTTP {st}')
    pending = next((c['toolCallId'] for c in js['toolCalls'] if c['state'] == 'PENDING_CONFIRMATION'), None)
    need(pending is not None or time.time() - t0 < 120, f'the run {run_i} never waits for the confirmation')
    time.sleep(1)
need(views_of(f_i) == 1, f'before the confirmation the Workspace served the image {views_of(f_i)} times (want 1)')
need(len(custom(events(run_i), 'idp.host/image.shown')) == 1, 'image.shown before the confirmation')
want(200, call(HOST, 'POST', f'/v1/runs/{run_i}/tool-calls/{pending}/decide', DAVE, {'decision': 'confirm'}), 'the confirmation')
done(run_i)
evs_i = events(run_i)
sh_i = custom(evs_i, 'idp.host/image.shown')
need(len(sh_i) == 2 and [bool(s.get('resumed')) for s in sh_i] == [False, True], f'image.shown events of the run: {sh_i}')
need(views_of(f_i) == 2, f'file.viewed in the Workspace log for the file: {views_of(f_i)} (want 2: the first claim and the resume)')
need(any(e.get('type') == 'CUSTOM' and e.get('name') == 'idp.host/file.delivered' for e in evs_i), 'the resumed run delivered nothing')
ok('V1i', f'{CONF}: the run waited for dave\'s confirmation of sandbox_run with the image already shown (one image.shown, one file.viewed), and after he confirmed the resumed claim fetched it again: image.shown {{resumed: true}}, two file.viewed in the Workspace log, the file delivered')

# ------------------------------------------------------------------------------------------------------------------------------- V1j
STEP[0] = 'V1j'
f_pdf, f_png2 = upload('doc.pdf'), upload(INT, 'internal')
NOPE = 'no tool available to you can open it'


def files_note(run_marker):
    """The files note of the requests of a run: the system or developer message that begins "The user attached these files" (the double logs the bodies; V1c reads them the same way)."""
    bs = bodies('fakemodel', run_marker)
    need(bs, f'the double logged no request of {run_marker}')
    notes = {m['content'] for b in bs for m in b['messages'] if m.get('role') in ('system', 'developer') and isinstance(m.get('content'), str) and 'The user attached these files' in m['content']}
    need(len(notes) == 1, f'{len(notes)} different files notes in the requests of {run_marker} (want one)')
    return notes.pop()


def note_lines(note):
    return {int(m.group(1)): m.group(0) for m in re.finditer(r'(?m)^attachment:(\d+)  .*$', note)}


run_j, T_J = ask('bare', f'what do the attached files say? v1j{R}', [f_pdf, f_png2])
done(run_j)
note = files_note(f'v1j{R}')
lines = note_lines(note)
SUFFIX = ' (an image: the note on images says whether you can see it)'      # idp-host D230: the files note does not judge whether an image is seen
need(set(lines) == {1, 2} and 'doc.pdf' in lines[1] and INT in lines[2], f'the files note lists {lines}')
need(all(NOPE in l and 'open it with' not in l and 'shown to you as an image' not in l for l in lines.values()), f'a line of the note says it can be opened: {lines}')
need(not lines[1].endswith(SUFFIX) and lines[2].endswith(SUFFIX), f'the image suffix is on the PDF line or missing from the PNG line: {lines}')
need('do not guess' in note, f'the note does not tell the model not to guess about the PDF: {note[-200:]!r}')
evs_j = events(run_j)
un = custom(evs_j, 'idp.host/attachments.unopenable')
need(len(un) == 1 and un[0].get('count') == 2 and un[0].get('refs') == ['attachment:1', 'attachment:2'], f'idp.host/attachments.unopenable: {un}')
need(set(un[0]) <= {'refs', 'count'} and 'doc.pdf' not in json.dumps(un) and INT not in json.dumps(un), f'the event names a file or carries more than refs and count: {un}')
run_j2, T_J2 = ask('text', f'what do the attached files say? v1k{R}', [f_pdf, f_png2])    # the same files, an agent with the sandbox tools
done(run_j2)
note2 = files_note(f'v1k{R}')
lines2 = note_lines(note2)
need(set(lines2) == {1, 2} and all('open it with' in l and 'sandbox__sandbox_import_file' in l and NOPE not in l and ', and ' not in l for l in lines2.values()), f'the files note of the agent with tools: {lines2}')
need(lines2[2].endswith(SUFFIX) and not lines2[1].endswith(SUFFIX), f'the image suffix of the agent with tools: {lines2}')
need('do not guess' not in note2, 'the note of an agent that can open the files tells it not to guess')
need(not custom(events(run_j2), 'idp.host/attachments.unopenable'), 'attachments.unopenable for an agent that has a tool that opens the files')
# what the Workspace shows when the conversation is opened again (idp-workspace D41): the files each run was sent and the positions the assistant could not open, from the run_files it recorded and the follower marked
WANT_FILES = [(1, 'doc.pdf', 'application/pdf'), (2, INT, 'image/png')]


def thread_entry(token, th, run, until, limit=90):
    """The entry of a run in the thread's runs listing (GET /v1/workspaces/us-ops/threads/{th}/runs); waits until until(entry) holds: the follower marks the positions in the background."""
    t0 = time.time()
    while True:
        js = want(200, call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{th}/runs', token), f'the runs of thread {th}')
        mine = [e for e in js.get('runs') or [] if e.get('runId') == run or e.get('id') == run]
        if len(mine) == 1 and until(mine[0]):
            return mine[0]
        need(time.time() - t0 < limit, f'the thread {th} lists {len(mine)} entries of run {run} and not what is expected after {limit} s: {json.dumps(mine)[:400]}')
        time.sleep(1)


def shown_files(e):
    need(all(set(a) <= {'position', 'name', 'mediaType', 'withheld'} and not a.get('withheld') for a in e.get('attachments') or []), f'an attachment entry has more than position, name and mediaType (or is withheld): {e.get("attachments")}')
    return [(a['position'], a['name'], a['mediaType']) for a in e.get('attachments') or []]


e_j = thread_entry(DAVE, T_J, run_j, lambda e: e.get('unopenable') == [1, 2])
need(shown_files(e_j) == WANT_FILES, f'the thread lists the files of the tool-less run as {e_j.get("attachments")}')
e_j2 = thread_entry(DAVE, T_J2, run_j2, lambda e: bool(e.get('attachments')))
need(shown_files(e_j2) == WANT_FILES and not e_j2.get('unopenable'), f'the thread lists the run of the agent with tools as {e_j2.get("attachments")}, unopenable {e_j2.get("unopenable")}')
for who, tok in (('alice (the administrator)', ALICE),):    # another member, the owner of nothing here: 404, whatever the reason
    st, _ = call(WS, 'GET', f'/v1/workspaces/us-ops/threads/{T_J}/runs', tok)
    need(st == 404, f'{who} listing the runs of dave\'s thread: HTTP {st} (want 404)')
rows_j = int(sql('idp_workspace', f"SELECT count(*) FROM run_files WHERE run IN ('{run_j}', '{run_j2}')"))
need(rows_j == 4, f'{rows_j} run_files rows for the two runs (want 4: two files each)')
# a tool-less agent on a model that can see, given only an image: it is not called unopenable, because the model is shown it
f_png3 = upload(INT, 'internal')
run_j3, T_J3 = ask('barev', f'what is in the picture? v1m{R}', [f_png3])
done(run_j3)
note3 = files_note(f'v1m{R}')
lines3 = note_lines(note3)
need(set(lines3) == {1} and INT in lines3[1] and NOPE in lines3[1] and lines3[1].endswith(SUFFIX), f'the files line of the image for the model that can see: {lines3}')
need('do not guess' not in note3 and 'Tell the user plainly' not in note3, f'the files note has a closing sentence although only an image is attached: {note3!r}')
img_notes = {m['content'] for b in bodies('fakemodel', f'v1m{R}') for m in b['messages'] if m.get('role') in ('system', 'developer') and isinstance(m.get('content'), str) and 'The user attached these images' in m['content']}
need(len(img_notes) == 1 and 'are shown to you' in next(iter(img_notes)), f'the note on images: {img_notes}')
evs_j3 = events(run_j3)
need(len(custom(evs_j3, 'idp.host/image.shown')) == 1 and not custom(evs_j3, 'idp.host/attachments.unopenable'), f'events of the run with the image: image.shown {len(custom(evs_j3, "idp.host/image.shown"))}, unopenable {custom(evs_j3, "idp.host/attachments.unopenable")}')
need(answer(evs_j3).startswith('seen 1:'), f'the double saw {answer(evs_j3)!r}')
V1J_TEXT = (f'{BARE} (provider local, no tool) was given a PDF and a PNG: its request carries a files note that lists both ("{NOPE}"; the PNG line ends with the image suffix), tells it not to guess (the PDF), exactly one idp.host/attachments.unopenable with count 2 and the references only; '
          f'{TEXT}, with the sandbox tools, was given the same files: "open it with sandbox__sandbox_import_file" for both, no "do not guess", no unopenable event; {BAREV} (no tool, local-vision/vision-double) was given only the PNG: the image suffix, no closing sentence, the note on images says it is shown '
          f'(image.shown, "seen 1"), and no unopenable event')

# ------------------------------------------------------------------------------------------------------------------------------- V1f
STEP[0] = 'V1f'


def b64_fragments(data, n=3, width=48):
    """n fragments of the base64 text of data, from its last third (the image data, after the metadata of a header), each with some variety in it."""
    text = base64.b64encode(data).decode()
    lo = int(len(text) * 0.67) // 4 * 4
    out = []
    for i in range(n):
        for a in range(lo + i * 40 // 4 * 4, len(text) - width, 4):
            frag = text[a:a + width]
            if len(set(frag)) >= 14 and frag not in out and all(abs(a - text.index(o)) >= width for o in out):
                out.append(frag)
                break
    return out


originals = {n: IMAGES[n] for n in (JPG, PNG, INT, SEC)}
all_received = received()
need(all_received, 'the double received no image: the scan has nothing to be afraid of')
fragments, labels = [], []
for n, data in list(originals.items()) + [(f'received {k}', v) for k, v in all_received.items()]:
    fr = b64_fragments(data)
    need(len(fr) >= 1, f'no usable base64 fragment of {n}')
    fragments += fr
    labels += [n] * len(fr)
terms = fragments + [AUTHOR, GPS]
surfaces = {'the logs of every service': logs('all')}
for rid in RUNS:
    surfaces[f'the events of run {rid}'] = json.dumps(events(rid))
for th in THREADS:
    surfaces[f'the messages of thread {th}'] = json.dumps(want(200, call(HOST, 'GET', f'/v1/threads/{th}/messages', DAVE), f'messages of {th}'))
surfaces['the Workspace inbox'] = json.dumps(want(200, call(WS, 'GET', '/v1/workspaces/us-ops/inbox?kind=run&status=all', DAVE), 'the inbox'))
for label, text in surfaces.items():
    need(len(text) > 100, f'{label} came back empty: the scan would be vacuous')
    for term in terms:
        need(term not in text, f'{"a base64 fragment of " + labels[fragments.index(term)] if term in fragments else repr(term)} is in {label}')
likes = ','.join("'%" + t.replace("'", "''") + "%'" for t in terms)
ids = ','.join(repr(r) for r in RUNS)
tids = ','.join(repr(t) for t in THREADS)
for tbl, cond in (('run_events', f'e.run_id IN ({ids})'), ('thread_messages', f'e.thread_id IN ({tids})'), ('runs', f'e.id IN ({ids})'), ('tool_calls', f'e.run_id IN ({ids})')):
    n = sql('idp_host', f"SELECT count(*) FROM {tbl} e WHERE {cond} AND e::text LIKE ANY (ARRAY[{likes}])")
    need(n == '0', f'{n} rows of {tbl} hold image bytes, an author name or a position')
for k, v in all_received.items():
    need(AUTHOR.encode() not in v and GPS.encode() not in v, f'the image {k} the double received has an author name or a position')
ok('V1f', f'no image byte and no metadata text outside the Workspace\'s file store and the double\'s image directory: {len(fragments)} base64 fragments (48 characters each, of the originals and of the {len(all_received)} images the double received), the author name and the position '
          f'are in no log of any service, no event or message of the {len(RUNS)} runs, no inbox item, no row of run_events, thread_messages, runs or tool_calls; the originals do carry them (the positive control)')

# V1j, the last of it: deleting the conversations deletes what the Workspace kept of the files each run was sent (idp-workspace D41-7)
STEP[0] = 'V1j'
for th in (T_J, T_J2):
    st, js = call(WS, 'DELETE', f'/v1/workspaces/us-ops/conversations/{th}', DAVE)
    need(st in (200, 202), f'dave deleting conversation {th}: HTTP {st} {json.dumps(js)[:200]}')
t0 = time.time()
while True:
    left = int(sql('idp_workspace', f"SELECT count(*) FROM run_files WHERE run IN ('{run_j}', '{run_j2}')"))
    if left == 0:
        break
    need(time.time() - t0 < 120, f'{left} run_files rows of the deleted conversations are left after 120 s')
    time.sleep(1)
ok('V1j', V1J_TEXT + '; through the Workspace as dave the thread lists the tool-less run with attachments (1 doc.pdf application/pdf, 2 internal-blocks.png image/png) and unopenable [1, 2], and the sandbox-tools run with the same attachments and no unopenable; '
          'alice (the administrator) gets 404 for the same thread; the four run_files rows of the two runs are gone after dave deleted the conversations')
