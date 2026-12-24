# What deploy/compose/browse_check.py is told about the platform it runs on, sourced by path_br1.sh and path_br2.sh. The steps are the same on compose and on kind; what differs is here, and the caller (deploy/compose/e2e.sh,
# tests/kind/full.sh) supplies it: BR_MODE (compose or kubernetes), BR_REPLICAS and BR_FRESH_S (the session pods, and how long it takes until all are fresh again), HOST, ISSUER, L, TENANT, the two test sites BR_SITE and
# BR_OFFSITE (host names, two different websites), M6_SSRF_TARGETS, the command lines that print a log BR_LOG_ORIGIN, BR_LOG_OFFSITE, BR_LOG_CANARY, BR_LOG_MANAGER, BR_LOG_PROXY, and BR_PODS (compose: the logs of the session containers
# with their names; Kubernetes: the session pods as JSON); BR_PY, a Python that takes a program and its arguments, where BR_MCP and BR_OPS (the session manager's two ports) and BR_CANARY answer; BR_AUDIENCE, the endpoint as the
# gateway knows it; GATEWAY_AUDIENCE and GATEWAY_LOCAL (the gateway's MCP URI, and where it is reached from here).
BR_GET='import sys, urllib.request; sys.stdout.write(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(sys.argv[1] + "".join(sys.argv[2:]), timeout=20).read().decode())'
# posts {headers, body} from the standard input as they are, and prints {status, body}: no signature or token is on a command line
BR_POST='import json, sys, urllib.error, urllib.request
q = json.load(sys.stdin)
try:
    r = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(sys.argv[1], q["body"].encode(), q["headers"]), timeout=60)
except urllib.error.HTTPError as e:
    r = e
print(json.dumps({"status": r.status, "body": r.read().decode()}))'
br_argv() { python3 -I -c 'import json, sys; print(json.dumps(sys.argv[1:]))' "$@"; }
br_config() { # br_config FILE R [JSON]: writes the configuration; JSON has more fields
  (umask 077; python3 -I - "$1" "$2" "${3:-{\}}" <<PY
import json, sys
json.dump({'mode': '$BR_MODE', 'replicas': $BR_REPLICAS, 'fresh_seconds': $BR_FRESH_S, 'step_seconds': 180, 'r': sys.argv[2], 'host': '$HOST', 'issuer': '$ISSUER', 'ca': '$L/tls/ca.crt', 'clients': '$L/clients.json',
  'site': 'http://$BR_SITE', 'offsite': 'http://$BR_OFFSITE', 'ssrf': '$M6_SSRF_TARGETS'.split(), 'tenant': '$TENANT', 'callerKey': '$L/caller.key', 'audience': '$BR_AUDIENCE',
  'logs': {'origin': $(br_argv "${BR_LOG_ORIGIN[@]}"), 'offsite': $(br_argv "${BR_LOG_OFFSITE[@]}"), 'canary': $(br_argv "${BR_LOG_CANARY[@]}"), 'manager': $(br_argv "${BR_LOG_MANAGER[@]}"), 'proxy': $(br_argv "${BR_LOG_PROXY[@]}"),
           'pods': $(br_argv "${BR_PODS[@]}")},
  'pods': $(br_argv "${BR_PODS[@]}"), 'ops': $(br_argv "${BR_PY[@]}" "$BR_GET" "$BR_OPS"), 'canary': $(br_argv "${BR_PY[@]}" "$BR_GET" "$BR_CANARY/br1-control"), 'post': $(br_argv "${BR_PY[@]}" "$BR_POST" "$BR_MCP"),
  'clientCheck': ['python3', '-I', 'deploy/compose/client_check.py', '$ISSUER', '$L/tls/ca.crt', '$L/clients.json', '$GATEWAY_AUDIENCE', '$GATEWAY_LOCAL', 'browser'], **json.loads(sys.argv[3])}, open(sys.argv[1], 'w'))
PY
  )
}
