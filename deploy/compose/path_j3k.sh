# PATH J3k (kind only: the Kubernetes backend of the extractor of two-stage delivery; idp-sandbox D44 to D50, delivered-files design v2 section 2.5), sourced by tests/kind/full.sh after PATH L. The steps are in deploy/compose/j3k_check.py
# (one process: its steps share the files and the watch on the check pods). It stages four files through the HOST, the gateway and the model double (the `call:` flow); the sandbox's extractor runs as a Job in the runs namespace, and the
# commit fails on this cluster because the Workspace's file endpoint is not reachable from the sandbox (deploy/kubernetes/full/kustomization.yaml): what each file ended in tells how far it got. Compose prints NOT_RUN for it (e2e.sh).
# What the caller supplies: CLUSTER (the kind cluster: every kubectl of the check names its context), HOST, WS, `user_token`, ALICE, BOB, HADMIN, HAPPROVER, L, AGENT_MODEL, SANDBOX_RUNTIME_CLASS (empty when the cluster has no gVisor).
set -u
RJK="$(openssl rand -hex 3)"
j3k_bad() { echo "FAIL: PATH J3k $*" >&2; exit 1; }
J3K_CFG="$L/j3k-config.json"
(umask 077; python3 - "$J3K_CFG" <<PY
import json,sys
json.dump({'r': '$RJK', 'host': '$HOST', 'ws': '$WS', 'model': '$AGENT_MODEL',
  'tokens': {'alice': '$ALICE', 'bob': '$BOB', 'hostadmin': '$HADMIN', 'hostapprover': '$HAPPROVER'},
  'kubectl': ['kubectl', '--context', 'kind-$CLUSTER'], 'runs_namespace': 'idp-sandbox-runs', 'sandbox': {'namespace': 'idp-sandbox', 'deployment': 'idp-sandbox'}, 'runtime_class': '${SANDBOX_RUNTIME_CLASS:-}'}, open(sys.argv[1], 'w'))
PY
)
J3K_OUT="$(python3 -I deploy/compose/j3k_check.py "$J3K_CFG")" || j3k_bad "the steps above failed"
declare -A J3KR=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && J3KR[$id]="$what"; done <<< "$J3K_OUT"
for id in J3ka J3kb J3kc J3kd J3ke; do [[ -n "${J3KR[$id]:-}" ]] || j3k_bad "the steps did not report $id: $J3K_OUT"; done
echo "PASS: PATH J3ka — ${J3KR[J3ka]}"
echo "PASS: PATH J3kb — ${J3KR[J3kb]}"
echo "PASS: PATH J3kc — ${J3KR[J3kc]}"
echo "PASS: PATH J3kd — ${J3KR[J3kd]}"
echo "PASS: PATH J3ke — ${J3KR[J3ke]}"
