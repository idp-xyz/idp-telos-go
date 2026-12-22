# PATH U2: a surface in the member's conversation and the refresh of its data (batches 8 and 9; idp-workspace D43 to D57, idp-host D312 to D319, contract idp.telos.host 1.21.0; docs/adr/workspace-surface-rendering-design.md
# section 4, surface-refresh-design.md section 3). Chromium (playwright-core) signs dave in
# through Keycloak; the steps are in deploy/compose/browser_surface.mjs (the sign-in and the member's context are browser_lib.mjs, shared with PATH U1). This script makes what they need: a surface agent (the data tool double
# fin__shipment_profit, currency CNY), an app whose action asks it, dave in us-ops, the message dave will type (the model double's json: flow: the component graph and the data request it answers with) and what the
# surface must then show, worked out from the double's own rows and EII's currency table (the copy in idp-host). Sourced by deploy/compose/e2e.sh after PATH U1 and before PATH P5, which erases dave (the manifest's `erases`).
# It needs node and the playwright-core of idp-workspace, as PATH U1 does: without them BLOCKED (exit 2). What the caller supplies: WS, HOST, `user_token`, `secret_of`, `call`, `field`, L.
set -u
R2="$(openssl rand -hex 3)"
u2_bad() { echo "FAIL: PATH U2 $*" >&2; exit 1; }
U2_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$U2_PWC/package.json" ]] || { echo "BLOCKED: PATH U2 needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
ALICE2="$(user_token alice)"; HADMIN2="$(user_token hostadmin)"; HAPPROVER2="$(user_token hostapprover)"
A_U2="u2-surface-$R2"; APP_U2="u2board-$R2"; APP_U2_TITLE="U2 surfaces"; ACTION_U2="U2 看板 $R2"
U2_SPEC="$L/u2-spec.json"
(umask 077; python3 -I - "$PWD" "$R2" "$A_U2" "$APP_U2" "$APP_U2_TITLE" "$ACTION_U2" "$L/u2-agent.json" "$L/u2-app.json" "$U2_SPEC" <<'PY'
import json, sys
root, r, agent, app, app_title, action, agent_file, app_file, spec_file = sys.argv[1:10]
sys.path.insert(0, root + '/deploy/compose')
sys.argv = ['u2']   # the double reads its port from argv when it is imported
import datatool_double as double
digits = json.load(open(root + '/idp-host/third_party/idp-eii/catalog/currencies.json', encoding='utf-8'))['minorDigits']
catalog = json.load(open(root + '/idp-host/third_party/idp-eii/catalog/catalog.json', encoding='utf-8'))['catalogId']


def money(n):
    d = digits['CNY']
    s = str(abs(n)).rjust(d + 1, '0')
    whole, frac = s[:len(s) - d], s[len(s) - d:]
    return 'CNY ' + ('-' if n < 0 else '') + f'{int(whole):,}' + (f'.{frac}' if d else '')


params = {'limit': 3, 'order': 'profit_asc', 'lossOnly': True}
target, new_target, label_target = 22, 41, '目标毛利'   # 22 is the Spec's default: neither the graph's request nor the release says a target
views = {t: double.shipment_profit({**params, 'target': t}) for t in (target, new_target)}   # the rows and their totals are the same; what depends on the target is not
data = views[target]
assert data == double.shipment_profit(params) and data['gapCents'] != views[new_target]['gapCents']
AMOUNTS = ('revenueCents', 'costCents', 'profitCents', 'requiredRevenueCents', 'gapCents')   # in the order of the graph's metrics
rows = [[x['id'], x['route'], money(x['revenueCents']), money(x['costCents']), money(x['revenueCents'] - x['costCents'])] for x in data['shipments']]
totals = {t: [money(v[k]) for k in AMOUNTS] for t, v in views.items()}
# every value of the data, as the tool sends it and as the shell writes it: none may be in the browser's storage, its console or the inbox
raw = [v[k] for v in views.values() for k in AMOUNTS] + [x[k] for x in data['shipments'] for k in ('revenueCents', 'costCents')]
secrets = sorted({str(abs(v)) for v in raw} | {m.split(' ')[1].lstrip('-') for m in [m for t in totals.values() for m in t] + [c for row in rows for c in row[2:]]}
                 | {x[k] for x in data['shipments'] for k in ('id', 'route')})
label = 'u2' + r
nodes = [{'id': 'rev', 'component': 'MoneyMetric', 'label': '收入合计 ' + label, 'value': {'@path': '/revenueCents'}},
         {'id': 'cost', 'component': 'MoneyMetric', 'label': '成本合计', 'value': {'@path': '/costCents'}},
         {'id': 'profit', 'component': 'MoneyMetric', 'label': '毛利合计', 'value': {'@path': '/profitCents'}},
         {'id': 'required', 'component': 'MoneyMetric', 'label': '达到目标的收入', 'value': {'@path': '/requiredRevenueCents'}},
         {'id': 'gap', 'component': 'MoneyMetric', 'label': '与目标的差额', 'value': {'@path': '/gapCents'}},
         {'id': 'grid', 'component': 'DataGrid', 'label': '运单明细', 'rows': {'@path': '/shipments'}, 'filter': 'all'},
         {'id': 'chart', 'component': 'RevenueChart', 'label': '收入与成本', 'rows': {'@path': '/shipments'}},
         {'id': 'detail', 'component': 'MasterDetail', 'label': '运单详情', 'rows': {'@path': '/shipments'}},
         {'id': 'target', 'component': 'MarginSlider', 'label': label_target, 'value': {'@path': '/targetPct'}},
         {'id': 'preview', 'component': 'PreviewButton', 'label': '预览目标', 'action': 'previewTarget'},
         {'id': 'review', 'component': 'ApprovalPreview', 'label': '复核运单', 'rows': {'@path': '/shipments'}, 'action': 'previewReview'}]
graph = [{'id': 'root', 'component': 'Column', 'children': [n['id'] for n in nodes]}] + nodes
request = {'id': 'q1', 'source': 'shipment_profit', 'params': {'target': None, 'jobId': None, **params}, 'bind': ['/shipments', '/profitCents']}
message = 'json: ' + json.dumps({'components': graph, 'dataRequests': [request]}, ensure_ascii=False, separators=(',', ':'))
json.dump({'name': agent, 'displayName': agent, 'definition': {
    'instructions': 'Lay out the profit of the shipments.', 'model': {'provider': 'local', 'model': 'fake-1'}, 'tools': {'gateway': 'edge', 'allow': []}, 'confirmation': {'default': 'auto'}, 'limits': {},
    'output': {'format': 'json', 'delivery': 'activity', 'surface': {'catalog': catalog, 'spec': 'profit-lab', 'currency': 'CNY', 'sources': {'shipment_profit': {'tool': 'fin__shipment_profit'}}}}}},
    open(agent_file, 'w', encoding='utf-8'), ensure_ascii=False)
json.dump({'schemaVersion': 'idp.workspace.app/v1', 'name': app, 'version': '1.0.0', 'title': app_title, 'publisher': 'IDP', 'capabilities': [], 'actions': [
    {'name': 'board', 'title': action, 'target': {'kind': 'host.run', 'agent': agent},
     'input': {'type': 'object', 'required': ['message'], 'properties': {'message': {'type': 'string'}}, 'additionalProperties': False}}]}, open(app_file, 'w', encoding='utf-8'), ensure_ascii=False)
json.dump({'catalog': catalog, 'app': app_title, 'action': action, 'label': label, 'message': message, 'totals': totals, 'rows': rows, 'target': target, 'newTarget': new_target, 'targetLabel': label_target, 'secrets': secrets},
          open(spec_file, 'w', encoding='utf-8'), ensure_ascii=False)
PY
) || u2_bad "what the steps need could not be worked out"
call 201 POST "$HOST/api/v1/agents" "$HADMIN2" "$(cat "$L/u2-agent.json")" >/dev/null
REL_U2="$(call 201 POST "$HOST/api/v1/agents/$A_U2/releases" "$HADMIN2" | field "['releaseId']")"
call 200 POST "$HOST/api/v1/releases/$REL_U2/approve" "$HAPPROVER2" >/dev/null
call 201 POST "$WS/api/v1/apps" "$ALICE2" "$(cat "$L/u2-app.json")" >/dev/null
call 201 PUT "$WS/api/v1/workspaces/us-ops/installations/$APP_U2" "$ALICE2" '{"version":"1.0.0"}' >/dev/null
call 200 PUT "$WS/api/v1/workspaces/us-ops/members/dave" "$ALICE2" '{"roles":[]}' >/dev/null
U2_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-u2-artifacts-$R2}"   # CI sets U1_ARTIFACTS (uploaded on failure); not under .local
U2_OUT="$(WS_URL="$WS" DAVE_USER=dave DAVE_PASSWORD="$(secret_of dave)" U2_SPEC="$U2_SPEC" DATATOOL=http://127.0.0.1:8591 ADMIN_TOKEN="$ALICE2" INSTALLATION="$WS/api/v1/workspaces/us-ops/installations/$APP_U2" \
  U1_ARTIFACTS="$U2_ART" PLAYWRIGHT_CORE="$U2_PWC" node deploy/compose/browser_surface.mjs)" \
  || { echo "$U2_OUT" >&2; u2_bad "the browser steps failed (screenshot and trace: $U2_ART)"; }
declare -A U2R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && U2R[$id]="$what"; done <<< "$U2_OUT"
for id in U2a U2b U2c U2d U2e U2f U2g U2h U2i U2j U2k; do [[ -n "${U2R[$id]:-}" ]] || u2_bad "the steps did not report $id: $U2_OUT"; done
echo "PASS: PATH U2a — ${U2R[U2a]}"
echo "PASS: PATH U2b — ${U2R[U2b]}"
echo "PASS: PATH U2c — ${U2R[U2c]}"
echo "PASS: PATH U2d — ${U2R[U2d]}"
echo "PASS: PATH U2e — ${U2R[U2e]}"
echo "PASS: PATH U2f — ${U2R[U2f]}"
echo "PASS: PATH U2g — ${U2R[U2g]}"
echo "PASS: PATH U2h — ${U2R[U2h]}"
echo "PASS: PATH U2i — ${U2R[U2i]}"
echo "PASS: PATH U2j — ${U2R[U2j]}"
echo "PASS: PATH U2k — ${U2R[U2k]}"
