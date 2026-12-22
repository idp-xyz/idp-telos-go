"""TEST ONLY: the data tool of PATH S3 (deploy/compose/platform.yaml, service datatool): an MCP 2026-07-28 upstream of the idp-mcp gateway with two
read-only tools that return ProfitLab-shaped data (the source `shipment_profit` of idp-eii binding/profitlab.go) over six made-up shipments.

It is a double of its own because none of the doubles the stack already runs can be a data tool: the third party of PATH O is reached through the
bridge, so the gateway lists its tools as external (io.idp.telos/external) and HOST never takes an external tool as a data tool, and the other
upstreams of the gateway are real services.

  POST /mcp            server/discover, tools/list, tools/call. The gateway registers it with identity=forward; every tools/call is recorded with its
                       arguments and the caller the gateway stated: _meta["io.idp.telos/caller"] and the claims of its caller assertion. The signature
                       is NOT verified (the standard library has no ES256); idp-mcp's own tests and the sandbox verify it.
  tools                shipment_profit            the tool the HOST's `gateways[].dataTools` names
                       shipment_profit_unlisted   the same definition, not named there: PATH S3f
                       Both: annotations readOnlyHint true and openWorldHint false (written), an outputSchema, structuredContent that conforms to it.
                       The text content carries no data.
Test controls:
  GET  /_test/config           the switches
  POST /_test/config           {"fail": "tool" | "rpc" | "schema", "marker": "<text>"}; null puts a switch back. tool: a result with isError and the
                               marker in its text; rpc: a JSON-RPC error whose message holds the marker; schema: a structuredContent that breaks
                               the outputSchema, with the marker in it
  GET  /_test/calls?since=N    the tools/call received after number N: [{n, tool, arguments, caller, claims}]
  GET  /healthz

Standard library only. Its log never holds arguments, results or a header.

    python3 -I datatool_double.py [PORT]
"""
import base64
import http.server
import json
import re
import sys
import threading
import urllib.parse

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8591
PROTOCOL = '2026-07-28'
TOOLS = ('shipment_profit', 'shipment_profit_unlisted')
MAX_BODY = 1 << 20

# (id, route, revenueCents, costCents): made up, and unlike anything else in the stack, so that a search for a value finds only a leak
SHIPMENTS = [
    ('S3Q-1001', 'PVG-HAM-Q1', 41337219, 45912883),
    ('S3Q-1002', 'SZX-LAX-Q2', 72553907, 61204111),
    ('S3Q-1003', 'NGB-RTM-Q3', 18774533, 27660947),
    ('S3Q-1004', 'TAO-DXB-Q4', 55019861, 58131277),
    ('S3Q-1005', 'CAN-SIN-Q5', 10912347, 12083551),
    ('S3Q-1006', 'XMN-NRT-Q6', 33445669, 29871013),
]
ORDERS = {'job_id': lambda r: (r[0],), 'profit_asc': lambda r: (r[2] - r[3], r[0]), 'profit_desc': lambda r: (r[3] - r[2], r[0]),
          'revenue_desc': lambda r: (-r[2], r[0]), 'cost_desc': lambda r: (-r[3], r[0])}

# the parameters of binding.ProfitLab, the session-only legalEntity included, with their types and ranges
INPUT_SCHEMA = {'type': 'object', 'additionalProperties': False, 'properties': {
    'target': {'type': 'integer', 'minimum': 0, 'maximum': 50},
    'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
    'order': {'type': 'string', 'enum': ['job_id', 'profit_asc', 'profit_desc', 'revenue_desc', 'cost_desc']},
    'lossOnly': {'type': 'boolean'},
    'jobId': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,64}$'},
    'legalEntity': {'type': 'string', 'pattern': '^[A-Za-z0-9_-]{1,32}$'},
}}
_ROW = {'type': 'object', 'additionalProperties': False, 'required': ['id', 'route', 'revenueCents', 'costCents'],
        'properties': {'id': {'type': 'string'}, 'route': {'type': 'string'}, 'revenueCents': {'type': 'integer'}, 'costCents': {'type': 'integer'}}}
_TOTALS = {'revenueCents': 'integer', 'costCents': 'integer', 'profitCents': 'integer', 'marginPct': 'number', 'targetPct': 'integer',
           'requiredRevenueCents': 'integer', 'gapCents': 'integer'}
OUTPUT_SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': list(_TOTALS) + ['shipments'],
                 'properties': {**{k: {'type': v} for k, v in _TOTALS.items()}, 'shipments': {'type': 'array', 'items': _ROW}}}

lock = threading.Lock()
calls = []
config = {}


def tool_definition(name):
    return {'name': name, 'description': 'Profit of the shipments (made-up test data)', 'inputSchema': INPUT_SCHEMA, 'outputSchema': OUTPUT_SCHEMA,
            'annotations': {'readOnlyHint': True, 'openWorldHint': False}}


def bad_argument(args):
    """The first argument that breaks INPUT_SCHEMA, or None."""
    for k, v in args.items():
        s = INPUT_SCHEMA['properties'].get(k)
        if s is None:
            return k
        if s['type'] == 'integer':
            if type(v) is not int or not s.get('minimum', v) <= v <= s.get('maximum', v):
                return k
        elif s['type'] == 'boolean':
            if type(v) is not bool:
                return k
        elif type(v) is not str or ('enum' in s and v not in s['enum']) or ('pattern' in s and not re.fullmatch(s['pattern'], v)):
            return k
    return None


def shipment_profit(args):
    """The one object of the source: the rows after lossOnly, jobId, order and limit, and the totals of exactly those rows."""
    target = args.get('target', 22)
    rows = [r for r in SHIPMENTS if (not args.get('lossOnly', True) or r[2] < r[3]) and args.get('jobId') in (None, r[0])]
    rows.sort(key=ORDERS[args.get('order', 'job_id')])
    rows = rows[:args.get('limit', len(rows))]
    revenue, cost = sum(r[2] for r in rows), sum(r[3] for r in rows)
    required = (cost * 100 + (100 - target) - 1) // (100 - target)   # the revenue at which the margin is the target, rounded up
    return {'revenueCents': revenue, 'costCents': cost, 'profitCents': revenue - cost,
            'marginPct': round((revenue - cost) * 100 / revenue, 4) if revenue else 0, 'targetPct': target,
            'requiredRevenueCents': required, 'gapCents': max(0, required - revenue),
            'shipments': [{'id': r[0], 'route': r[1], 'revenueCents': r[2], 'costCents': r[3]} for r in rows]}


def claims_of(assertion):
    try:
        part = assertion.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
    except (AttributeError, IndexError, ValueError):
        return None


class H(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 30

    def log_message(self, *a):
        pass

    def send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)
        print(f'{self.command} {self.path.split("?", 1)[0]} {status}', flush=True)

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == '/healthz':
            return self.send(200, {'ok': True})
        if u.path == '/_test/config':
            with lock:
                return self.send(200, dict(config))
        if u.path == '/_test/calls':
            since = int((urllib.parse.parse_qs(u.query).get('since') or ['0'])[0])
            with lock:
                return self.send(200, [c for c in calls if c['n'] > since])
        self.send(404, {'error': 'not_found'})

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0)
        if not 0 <= n <= MAX_BODY:
            self.close_connection = True
            return self.send(413, {'error': 'too_large'})
        body = self.rfile.read(n)
        path = urllib.parse.urlsplit(self.path).path
        try:
            req = json.loads(body or b'{}')
            assert isinstance(req, dict)
        except (ValueError, AssertionError):
            return self.send(400, {'error': 'bad_request'})
        if path == '/_test/config':
            with lock:
                for k, v in req.items():
                    if v is None:
                        config.pop(k, None)
                    else:
                        config[k] = v
                return self.send(200, dict(config))
        if path != '/mcp':
            return self.send(404, {'error': 'not_found'})
        self.mcp(req)

    def mcp(self, req):
        rid, method, params = req.get('id'), req.get('method'), req.get('params') or {}

        def reply(result):
            self.send(200, {'jsonrpc': '2.0', 'id': rid, 'result': {'resultType': 'complete', **result}})

        def refuse(status, code, message):
            self.send(status, {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': message}})
        if method == 'server/discover':
            return reply({'supportedVersions': [PROTOCOL], 'capabilities': {'tools': {}},
                          '_meta': {'io.modelcontextprotocol/serverInfo': {'name': 'datatool-double', 'version': '1'}}})
        if method == 'tools/list':
            return reply({'tools': [tool_definition(t) for t in TOOLS]})
        if method != 'tools/call':
            return refuse(404, -32601, 'Method not found')
        name, args, meta = params.get('name'), params.get('arguments') or {}, params.get('_meta') or {}
        with lock:
            calls.append({'n': len(calls) + 1, 'tool': name, 'arguments': args, 'caller': meta.get('io.idp.telos/caller'),
                          'claims': claims_of(meta.get('io.idp.telos/caller-assertion'))})
            fail, marker = config.get('fail'), config.get('marker', '')
        if name not in TOOLS or not isinstance(args, dict):
            return refuse(200, -32602, 'Unknown tool')
        wrong = bad_argument(args)
        if wrong is not None:
            return refuse(200, -32602, 'invalid argument ' + wrong)
        if fail == 'rpc':
            return refuse(200, -32603, 'upstream failed: ' + marker)
        if fail == 'tool':
            return reply({'isError': True, 'content': [{'type': 'text', 'text': 'upstream failed: ' + marker}]})
        data = shipment_profit(args)
        if fail == 'schema':
            data['revenueCents'] = marker   # a string where the outputSchema says integer
        reply({'content': [{'type': 'text', 'text': 'see the structured result'}], 'structuredContent': data})


if __name__ == '__main__':
    server = http.server.ThreadingHTTPServer(('0.0.0.0', PORT), H)
    server.daemon_threads = True
    print(f'datatool double listening on :{PORT}', flush=True)
    server.serve_forever()
