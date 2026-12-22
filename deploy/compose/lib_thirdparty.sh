# The scripted member's browser and the third party's test controls, for the paths that connect a member to a third party through idp-mcp-bridge: `source`d by
# deploy/compose/path_o.sh (and so by tests/kind/full.sh, which sources that) and by deploy/compose/path_x1.sh. Functions and one array, and nothing is run or reset here.
# The caller sets: TP (the third party's test controls, as the script reaches them), WS (the Workspace), the functions call and field, and bridge_sql SQL (run SQL in the
# bridge's database, -tA; only bridge_rows and bridge_rows_of need it). TP_PATH is the path that a failed `connect` names (default O).
BCHECK=(python3 -I deploy/compose/bridge_check.py)
tp() { curl -sf --noproxy '*' "$TP$1" "${@:2}"; }                 # the third party's test controls and records
tp_mark() { tp /_test/requests | python3 -c 'import json,sys; print(max([r["n"] for r in json.load(sys.stdin)] or [0]))'; }
tp_since() { tp "/_test/requests?since=$1"; }                    # what it received after request number $1
tp_set() { tp /_test/config -X POST --data "$1" >/dev/null; }
tp_tokens_json() { tp /_test/tokens; }
ws_status() { # ws_status METHOD URL TOKEN [BODY]: prints the HTTP status, then the body
  local out status; out="$(mktemp)"
  status="$(curl -s --noproxy '*' -o "$out" -w '%{http_code}' -X "$1" "$2" -H "Authorization: Bearer $3" -H 'Content-Type: application/json' ${4:+--data "$4"})"
  echo "$status"; cat "$out"; rm -f "$out"
}
bridge_rows() { bridge_sql "SELECT coalesce(json_agg(r), '[]') FROM (SELECT tenant, member, connection, reviewer, encode(sealed_access, 'hex') AS sealed_access, encode(sealed_refresh, 'hex') AS sealed_refresh, scope, needed_scope, reauth_reason FROM grants ORDER BY created_at) r"; }
bridge_rows_of() { bridge_rows | python3 -c "import json,sys; print(json.dumps([r for r in json.load(sys.stdin) if r['member'] == sys.argv[1] and r['connection'] == sys.argv[2] and not r['reviewer']]))" "$1" "$2"; }
connect_start() { # connect_start TOKEN CONNECTION [REVIEWER]: the authorization address the Workspace gives the browser
  local body='{}'; [[ -z "${3:-}" ]] || body='{"reviewer":true}'
  call 200 POST "$WS/v1/me/connections/$2/authorization" "$1" "$body" | field "['url']"
}
connect_browser() { "${BCHECK[@]}" consent "$1" "$2"; }           # the third party's page: prints the redirect's query as JSON
connect_callback() { # connect_callback TOKEN QUERY-JSON: what the callback page POSTs (code, state, iss, error as the address carried them)
  ws_status POST "$WS/v1/me/connections/callback" "$1" "$(echo "$2" | python3 -c 'import json,sys; q=json.load(sys.stdin); print(json.dumps({k: q[k] for k in ("code","state","iss","error") if k in q}))')"
}
connect() { # connect TOKEN USER CONNECTION: the whole flow; prints the callback's answer, fails unless it connected
  local url q r; url="$(connect_start "$1" "$3")"; q="$(connect_browser "$url" "$2")"; r="$(connect_callback "$1" "$q")"
  [[ "${r%%$'\n'*}" == 200 ]] || { echo "FAIL: PATH ${TP_PATH:-O}: connecting $3 as $2: $r" >&2; exit 1; }
  echo "${r#*$'\n'}"
}
