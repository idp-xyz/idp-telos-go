"""Provision idp-mcp for the platform acceptance (DEV ONLY, driven by deploy/compose/e2e.sh): register the
sandbox, and idp-web when its endpoint is given, as upstreams that receive the verified caller (identity=forward),
have them discovered and reviewed, grant their tools to the role the HOST's delegated tokens carry, compile, review
and deploy a release, and wait until the gateway attests it.

Usage: python3 -I deploy/compose/mcp_setup.py REGISTRY_URL GATEWAY_ID ADMIN_TOKEN OPERATOR_TOKEN REVIEWER_TOKEN ROLE [SANDBOX_ENDPOINT [WEB_ENDPOINT [DATA_ENDPOINT [BROWSER_ENDPOINT]]]]
(SANDBOX_ENDPOINT defaults to the compose service; tests/kind/full.sh passes the sandbox's Service URL. Without
WEB_ENDPOINT nothing is done for idp-web. DATA_ENDPOINT is the data tool double of PATH S3, compose only: target `fin`,
both of its tools granted to ROLE; which of them may be a data tool is the HOST's `gateways[].dataTools`; '' for none.
BROWSER_ENDPOINT is idp-browser's session manager: target `browser`. The endpoint is the audience of the caller the gateway
signs, so it is the manager's IDP_BROWSER_SESSIONS_CALLER_AUDIENCE character for character.)

The web tools are granted only to ROLE, the role of calls that come through the HOST, never to a role of members who
call the gateway themselves: the confirmation of web_open_url, the sensitivity ceiling and the marking of what a page
says as untrusted all live in the HOST (idp-mcp interop gaps, section 7; platform ADR-0003 D7, D8). The same holds for the
browser tools, whose rule for a run that has read internal data is the HOST's too (docs/adr/browser-layer2-design.md 6.2, 8c.4).
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

reg, gateway_id, admin, operator, reviewer, role = sys.argv[1:7]
sandbox = sys.argv[7] if len(sys.argv) > 7 else 'http://sandbox:8570/mcp'
web = sys.argv[8] if len(sys.argv) > 8 else ''
data_tool = sys.argv[9] if len(sys.argv) > 9 else ''
browser = sys.argv[10] if len(sys.argv) > 10 else ''
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def api(token, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(reg + path, data=data, method=method,
                                 headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Accept': 'application/json'})
    try:
        with opener.open(req, timeout=120) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, (json.loads(raw) if raw else {})


def must(token, method, path, body=None, want=(200, 201)):
    status, out = api(token, method, path, body)
    if status not in want:
        print(f'{method} {path}: HTTP {status} {out}', file=sys.stderr)
        sys.exit(2)
    return out


s = must(operator, 'POST', '/api/v1/servers', {'displayName': 'sandbox', 'targetName': 'sandbox', 'endpoint': sandbox, 'identity': 'forward'})
sid = s['serverId']
found = set(must(operator, 'POST', f'/api/v1/servers/{sid}/discover').get('toolNames') or [])
must(reviewer, 'POST', f'/api/v1/servers/{sid}/approve')
tools = ['sandbox_create', 'sandbox_run', 'sandbox_write_file', 'sandbox_read_file', 'sandbox_list_files', 'sandbox_delete']
# a member's files (idp-sandbox D15): offered only where the sandbox has the Workspace's file endpoint (compose), not on kind
tools += [t for t in ('sandbox_import_file', 'sandbox_export_file') if t in found]
# document_export (idp-sandbox D26): offered only with IDP_SANDBOX_DOCUMENT_EXPORT=1 (compose sets it; kind does not). Granted by its exact name, in this same window as the other tools: the gateway blocks a target whose catalog
# differs from the approved one (driftAction block), so a sandbox that gains a tool is discovered, reviewed and granted again before its release, never granted by a wildcard. EXPECT_DOCUMENT_EXPORT=1 (the compose script) says the
# sandbox was started with the flag: a sandbox that does not offer the tool then stops the setup instead of leaving the paths that need it to fail later.
if os.environ.get('EXPECT_DOCUMENT_EXPORT') == '1' and 'document_export' not in found:
    print('the sandbox did not offer document_export although IDP_SANDBOX_DOCUMENT_EXPORT=1 was expected', file=sys.stderr)
    sys.exit(2)
tools += [t for t in ('document_export',) if t in found]
# idp-sandbox D44 (delivered-files design v2 sections 2.3, 9): with IDP_SANDBOX_STAGED_DELIVERY=1 the catalogue has two more tools, which only the HOST calls (a file is staged by sandbox_export_file / document_export, checked, then committed or
# discarded by the HOST). Granted by their exact names to the HOST's role in the same window as the others, never by a wildcard; the gateway's hostOnlyTools (sandbox__sandbox_delivery_*) keeps every other client from them, and no release
# allow-list names them. EXPECT_STAGED_DELIVERY=1 (the compose script) says the sandbox was started with the flag: a sandbox that does not offer them stops the setup here. Without it, a catalogue that has them is still granted, because
# the HOST offers a delivery tool only when its gateway lists the commit tool (fail closed)
delivery = ('sandbox_delivery_commit', 'sandbox_delivery_discard')
if os.environ.get('EXPECT_STAGED_DELIVERY') == '1' and not set(delivery) <= found:
    print(f'the sandbox did not offer {sorted(set(delivery) - found)} although IDP_SANDBOX_STAGED_DELIVERY=1 was expected', file=sys.stderr)
    sys.exit(2)
tools += [t for t in delivery if t in found]
g = must(operator, 'POST', '/api/v1/grants', {'serverId': sid, 'roles': [role], 'tools': tools})
must(reviewer, 'POST', f"/api/v1/grants/{g['grantId']}/approve")
if web:
    w = must(operator, 'POST', '/api/v1/servers', {'displayName': 'web', 'targetName': 'web', 'endpoint': web, 'identity': 'forward'})
    wtools = ['web_search', 'web_fetch', 'web_open_url']
    missing = set(wtools) - set(must(operator, 'POST', f"/api/v1/servers/{w['serverId']}/discover").get('toolNames') or [])
    if missing:
        print(f'idp-web did not offer {sorted(missing)}', file=sys.stderr)
        sys.exit(2)
    must(reviewer, 'POST', f"/api/v1/servers/{w['serverId']}/approve")
    g = must(operator, 'POST', '/api/v1/grants', {'serverId': w['serverId'], 'roles': [role], 'tools': wtools})
    must(reviewer, 'POST', f"/api/v1/grants/{g['grantId']}/approve")
if data_tool:
    d = must(operator, 'POST', '/api/v1/servers', {'displayName': 'fin', 'targetName': 'fin', 'endpoint': data_tool, 'identity': 'forward'})
    dtools = ['shipment_profit', 'shipment_profit_unlisted']
    missing = set(dtools) - set(must(operator, 'POST', f"/api/v1/servers/{d['serverId']}/discover").get('toolNames') or [])
    if missing:
        print(f'the data tool double did not offer {sorted(missing)}', file=sys.stderr)
        sys.exit(2)
    must(reviewer, 'POST', f"/api/v1/servers/{d['serverId']}/approve")
    g = must(operator, 'POST', '/api/v1/grants', {'serverId': d['serverId'], 'roles': [role], 'tools': dtools})
    must(reviewer, 'POST', f"/api/v1/grants/{g['grantId']}/approve")
if browser:
    b = must(operator, 'POST', '/api/v1/servers', {'displayName': 'browser', 'targetName': 'browser', 'endpoint': browser, 'identity': 'forward'})
    # by name and not by wildcard: a tool that a later version of the manager adds is granted when somebody has decided it
    btools = ['browser_open', 'browser_navigate', 'browser_follow', 'browser_scroll', 'browser_back', 'browser_snapshot', 'browser_link', 'browser_extract', 'browser_form', 'browser_submit', 'browser_close']
    missing = set(btools) - set(must(operator, 'POST', f"/api/v1/servers/{b['serverId']}/discover").get('toolNames') or [])
    if missing:
        print(f'the session manager of idp-browser did not offer {sorted(missing)}', file=sys.stderr)
        sys.exit(2)
    must(reviewer, 'POST', f"/api/v1/servers/{b['serverId']}/approve")
    g = must(operator, 'POST', '/api/v1/grants', {'serverId': b['serverId'], 'roles': [role], 'tools': btools})
    must(reviewer, 'POST', f"/api/v1/grants/{g['grantId']}/approve")
rel = must(operator, 'POST', '/api/v1/releases', {'gatewayId': gateway_id})
must(reviewer, 'POST', f"/api/v1/releases/{rel['releaseId']}/approve")
must(admin, 'POST', f"/api/v1/releases/{rel['releaseId']}/deploy")
for _ in range(60):
    if must(reviewer, 'GET', f"/api/v1/releases/{rel['releaseId']}")['status'] == 'GOOD':
        break
    time.sleep(1)
else:
    print('release never became GOOD', file=sys.stderr)
    sys.exit(2)
print('OK: release', rel['releaseId'], 'GOOD')
