# PATH BR3 (an agent fills in a web form and submits it once the member has confirmed exactly that: idp-browser's layer 2; docs/adr/browser-forms-design.md section 7), sourced by deploy/compose/e2e.sh and tests/kind/full.sh after PATH
# BR1. The steps are in deploy/compose/browse_check.py, the forms in web_origin.py, which serves them over https (a form goes out over nothing else) with a certificate of the test CA. The model is the double and its steps: flow. bob is
# the member. The path makes one agent, which stays (the HOST deletes none), and deletes its conversations and its sessions. It sends four forms: of a member's twenty a day (UTC), which the session manager counts until it is started again.
# What the caller supplies: deploy/compose/browse_config.sh, and BR_NO_FORMS, the tenant that may browse and not send forms.
set -u
br3_bad() { echo "FAIL: PATH BR3 $*" >&2; exit 1; }
source deploy/compose/browse_config.sh
br_config "$L/br3-config.json" "$(openssl rand -hex 3)" "{\"site\": \"https://$BR_SITE\", \"offsite\": \"https://$BR_OFFSITE\", \"noForms\": \"$BR_NO_FORMS\"}" || br3_bad "the configuration of the steps could not be written"
BR3_OUT="$(python3 -I deploy/compose/browse_check.py "$L/br3-config.json" br3)" || br3_bad "failed after these steps: $(cut -f1 <<< "$BR3_OUT" | tr '\n' ' ')"
declare -A BR3R=()
while IFS=$'\t' read -r id what; do [[ -n "$id" ]] && BR3R[$id]="$what"; done <<< "$BR3_OUT"
for id in BR3a BR3b BR3c BR3d BR3e BR3f BR3g BR3h BR3i BR3j BR3z; do [[ -n "${BR3R[$id]:-}" ]] || br3_bad "the steps did not report $id: $BR3_OUT"; done
echo "PASS: PATH BR3a — ${BR3R[BR3a]}"
echo "PASS: PATH BR3b — ${BR3R[BR3b]}"
echo "PASS: PATH BR3c — ${BR3R[BR3c]}"
echo "PASS: PATH BR3d — ${BR3R[BR3d]}"
echo "PASS: PATH BR3e — ${BR3R[BR3e]}"
echo "PASS: PATH BR3f — ${BR3R[BR3f]}"
echo "PASS: PATH BR3g — ${BR3R[BR3g]}"
echo "PASS: PATH BR3h — ${BR3R[BR3h]}"
echo "PASS: PATH BR3i — ${BR3R[BR3i]}"
echo "PASS: PATH BR3j — ${BR3R[BR3j]}"
echo "PASS: PATH BR3z — ${BR3R[BR3z]}"
