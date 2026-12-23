# PATH V1 (images a member attaches go to the models that can see them, and are shown again in the later questions of the conversation; idp-host ADR-0001 D202 to D214 and D339 to D342, contracts idp.telos.host 1.17.0 and 1.23.0; idp-workspace D40 and D101; docs/adr/image-input-design.md sections 8, 14.5 and 15), sourced by deploy/compose/e2e.sh after PATH S2 and before
# PATH U1 (dave is erased later, by P5). The steps are in deploy/compose/v1_check.py (one process: its steps share the runs they make); it makes its images with the Python standard library, nothing binary is kept in the repository. What e2e.sh and platform.yaml make for it:
# the provider `local-vision` (the first model double, external: false; the model vision-double sees, vision-claimed is said to and cannot), `images:` and `files.viewUrl` (http://workspace:8561/internal/v1/files, viewInsecure: compose is http) in host.yaml, IDP_WORKSPACE_FILE_VIEW=on and IDP_WORKSPACE_FILE_VIEW_EARLIER=on for the
# Workspace (host-worker reaches workspace:8561 on the upstream network) and FAKEMODEL_IMAGE_DIR for the double (the directory the checker reads: what the model was really given). The agents, the app and the files are the checker's own. Needs the double's vision mode.
# The member is dave. What the caller supplies: HOST, WS, `user_token`, ${C[@]} (compose), L, AGENT_MODEL.
set -u
RV="$(openssl rand -hex 3)"
v1_bad() { echo "FAIL: PATH V1 $*" >&2; exit 1; }
V1_CFG="$L/v1-config.json"
(umask 077; python3 - "$V1_CFG" "$PWD/$L/vision-images" "${C[@]}" <<PY
import json,sys
C=sys.argv[3:]
json.dump({'r': '$RV', 'host': '$HOST', 'ws': '$WS', 'model': '$AGENT_MODEL', 'imgdir': sys.argv[2],
  'tokens': {'alice': '$(user_token alice)', 'dave': '$(user_token dave)', 'hostadmin': '$(user_token hostadmin)', 'hostapprover': '$(user_token hostapprover)'},
  'psql': C + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d'],
  'logs': {'all': C + ['logs', '--no-log-prefix'], 'fakemodel': C + ['logs', '--no-log-prefix', 'fakemodel'], 'workspace': C + ['logs', '--no-log-prefix', 'workspace']}}, open(sys.argv[1], 'w'))
PY
)
V1_OUT="$(python3 -I deploy/compose/v1_check.py "$V1_CFG")" || v1_bad "the steps above failed"
declare -A V1R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && V1R[$id]="$what"; done <<< "$V1_OUT"
for id in V1a V1b V1c V1d V1e V1f V1g V1h V1i V1j V1k V1l; do [[ -n "${V1R[$id]:-}" ]] || v1_bad "the steps did not report $id: $V1_OUT"; done
echo "PASS: PATH V1a — ${V1R[V1a]}"
echo "PASS: PATH V1b — ${V1R[V1b]}"
echo "PASS: PATH V1c — ${V1R[V1c]}"
echo "PASS: PATH V1d — ${V1R[V1d]}"
echo "PASS: PATH V1e — ${V1R[V1e]}"
echo "PASS: PATH V1f — ${V1R[V1f]}"
echo "PASS: PATH V1g — ${V1R[V1g]}"
echo "PASS: PATH V1h — ${V1R[V1h]}"
echo "PASS: PATH V1i — ${V1R[V1i]}"
echo "PASS: PATH V1j — ${V1R[V1j]}"
echo "PASS: PATH V1k — ${V1R[V1k]}"
echo "PASS: PATH V1l — ${V1R[V1l]}"
