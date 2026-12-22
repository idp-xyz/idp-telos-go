# PATH S3 (HOST's surface result handler and the refresh of a surface; idp-host ADR-0001 D297 to D319, contract idp.telos.host 1.21.0; docs/adr/host-surface-handler-design.md, surface-refresh-design.md), sourced by deploy/compose/e2e.sh after PATH S2 and before PATH V1.
# The steps are in deploy/compose/s3_check.py. The model is the first double (provider `local`, its json: flow and request-body log); the data tool is deploy/compose/datatool_double.py (service datatool; its test controls and
# call log at 127.0.0.1:8591), registered at the gateway as the target `fin` by mcp_setup.py. The HOST's `dataTools` names fin__shipment_profit and not fin__shipment_profit_unlisted.
# The member is dave; erin has a surface of her own, on which the limit of refreshes a minute is tried, so that dave's minute is free for PATH U2 (P5 erases both later); otto is a member of another tenant. What the caller supplies: HOST, `user_token`, ${C[@]} (compose), L.
set -u
RS3="$(openssl rand -hex 3)"
s3_bad() { echo "FAIL: PATH S3 $*" >&2; exit 1; }
S3_CATALOG="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["catalogId"])' idp-host/third_party/idp-eii/catalog/catalog.json)" || s3_bad "the catalog id of the EII copy in idp-host could not be read"
S3_CURRENCIES="$PWD/idp-host/third_party/idp-eii/catalog/currencies.json"   # EII's table of currencies and the digits of their minor unit, from the copy HOST is built with
[[ -f "$S3_CURRENCIES" ]] || s3_bad "the currency table of the EII copy in idp-host is missing: $S3_CURRENCIES"
S3_CFG="$L/s3-config.json"
(umask 077; python3 - "$S3_CFG" "${C[@]}" <<PY
import json,sys
C=sys.argv[2:]
json.dump({'r': '$RS3', 'host': '$HOST', 'datatool': 'http://127.0.0.1:8591', 'catalog': '$S3_CATALOG', 'currencies': '$S3_CURRENCIES',
  'tokens': {'dave': '$(user_token dave)', 'erin': '$(user_token erin)', 'otto': '$(user_token otto)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'idp_host', '-Atc'],
  'logs': {'model': C + ['logs', '--no-log-prefix', 'fakemodel'], 'host': C + ['logs', '--no-log-prefix', 'host', 'host-worker']}}, open(sys.argv[1], 'w'))
PY
)
S3_OUT="$(python3 -I deploy/compose/s3_check.py "$S3_CFG")" || s3_bad "the steps above failed"
declare -A S3R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && S3R[$id]="$what"; done <<< "$S3_OUT"
for id in S3a S3b S3c S3d S3e S3f S3g S3h S3i S3j S3k; do [[ -n "${S3R[$id]:-}" ]] || s3_bad "the steps did not report $id: $S3_OUT"; done
echo "PASS: PATH S3a — ${S3R[S3a]}"
echo "PASS: PATH S3b — ${S3R[S3b]}"
echo "PASS: PATH S3c — ${S3R[S3c]}"
echo "PASS: PATH S3d — ${S3R[S3d]}"
echo "PASS: PATH S3e — ${S3R[S3e]}"
echo "PASS: PATH S3f — ${S3R[S3f]}"
echo "PASS: PATH S3g — ${S3R[S3g]}"
echo "PASS: PATH S3h — ${S3R[S3h]}"
echo "PASS: PATH S3i — ${S3R[S3i]}"
echo "PASS: PATH S3j — ${S3R[S3j]}"
echo "PASS: PATH S3k — ${S3R[S3k]}"
