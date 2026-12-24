# PATH BR1 (an agent browses a site the member confirmed: idp-browser's layer 2; docs/adr/browser-layer2-design.md sections 6.2, 8c.4 and 8c.6), sourced by deploy/compose/e2e.sh and tests/kind/full.sh after PATH M6. The steps are in
# deploy/compose/browse_check.py, the pages in web_origin.py (a small catalogue, a link to another site, M6's SSRF page). The model is the double and its steps: flow (idp-host tests/fixtures/fakemodel). bob browses, dave is the other
# member. The path makes two agents, which stay (the HOST deletes none), and deletes its conversations and its sessions. What the caller supplies: deploy/compose/browse_config.sh.
set -u
br1_bad() { echo "FAIL: PATH BR1 $*" >&2; exit 1; }
source deploy/compose/browse_config.sh
br_config "$L/br1-config.json" "$(openssl rand -hex 3)" || br1_bad "the configuration of the steps could not be written"
BR1_OUT="$(python3 -I deploy/compose/browse_check.py "$L/br1-config.json" br1)" || br1_bad "failed after these steps: $(cut -f1 <<< "$BR1_OUT" | tr '\n' ' ')"
declare -A BR1R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && BR1R[$id]="$what"; done <<< "$BR1_OUT"
for id in BR1a BR1b BR1c BR1d BR1e BR1f BR1g BR1h BR1i BR1j BR1k BR1z; do [[ -n "${BR1R[$id]:-}" ]] || br1_bad "the steps did not report $id: $BR1_OUT"; done
echo "PASS: PATH BR1a — ${BR1R[BR1a]}"
echo "PASS: PATH BR1b — ${BR1R[BR1b]}"
echo "PASS: PATH BR1c — ${BR1R[BR1c]}"
echo "PASS: PATH BR1d — ${BR1R[BR1d]}"
echo "PASS: PATH BR1e — ${BR1R[BR1e]}"
echo "PASS: PATH BR1f — ${BR1R[BR1f]}"
echo "PASS: PATH BR1g — ${BR1R[BR1g]}"
echo "PASS: PATH BR1h — ${BR1R[BR1h]}"
echo "PASS: PATH BR1i — ${BR1R[BR1i]}"
echo "PASS: PATH BR1j — ${BR1R[BR1j]}"
echo "PASS: PATH BR1k — ${BR1R[BR1k]}"
echo "PASS: PATH BR1z — ${BR1R[BR1z]}"
