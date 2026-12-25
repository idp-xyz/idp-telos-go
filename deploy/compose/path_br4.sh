# PATH BR4 (the card on which a member allows the form an agent would submit: idp-workspace ADR-0001 D110 to D117; docs/adr/browser-forms-design.md sections 5.2 and 7), sourced by deploy/compose/e2e.sh after PATH BR3. Compose only. The
# page is deploy/compose/browser_form.mjs (Chromium; playwright-core of idp-workspace, as PATH BR2: without it BLOCKED, exit 2); what stands around it, the agent, the app and the filled form before and what the site got after, is
# deploy/compose/browse_check.py. The member is bob. The path takes its app out again and deletes its conversations and its session; its agent stays. The screenshots of the cards stay in U1_ARTIFACTS.
# What the caller supplies: deploy/compose/browse_config.sh, WS and `secret_of`.
set -u
RBR4="$(openssl rand -hex 3)"
br4_bad() { echo "FAIL: PATH BR4 $*" >&2; exit 1; }
BR4_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$BR4_PWC/package.json" ]] || { echo "BLOCKED: PATH BR4 needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
source deploy/compose/browse_config.sh
br_config "$L/br4-config.json" "$RBR4" "{\"site\": \"https://$BR_SITE\", \"offsite\": \"https://$BR_OFFSITE\", \"ws\": \"$WS\", \"spec\": \"$L/br4-page.json\"}" || br4_bad "the configuration of the steps could not be written"
python3 -I deploy/compose/browse_check.py "$L/br4-config.json" br4-before || br4_bad "the agent, the app and the filled form could not be set up"
BR4_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-br4-artifacts-$RBR4}"
BR4_PAGE="$(WS_URL="$WS" BOB_USER=bob BOB_PASSWORD="$(secret_of bob)" BROWSE_SPEC="$L/br4-page.json" U1_ARTIFACTS="$BR4_ART" PLAYWRIGHT_CORE="$BR4_PWC" node deploy/compose/browser_form.mjs)" \
  || { echo "$BR4_PAGE" >&2; br4_bad "the browser steps failed (screenshot and trace: $BR4_ART)"; }
mapfile -t BR4_RUNS < <(awk '$1 == "run" {print $2; print $3}' <<< "$BR4_PAGE")
[[ "${#BR4_RUNS[@]}" == 4 ]] || br4_bad "the browser steps named ${#BR4_RUNS[@]} runs and conversations (want two of each): $BR4_PAGE"
python3 -I deploy/compose/browse_check.py "$L/br4-config.json" br4-after "${BR4_RUNS[@]}" || br4_bad "what came of the page's two runs is not what it showed"
BR4A="$(sed -n 's/^BR4a\t//p' <<< "$BR4_PAGE")" BR4B="$(sed -n 's/^BR4b\t//p' <<< "$BR4_PAGE")"
[[ -n "$BR4A" && -n "$BR4B" ]] || br4_bad "the browser steps did not report both cards: $BR4_PAGE"
echo "PASS: PATH BR4a — $BR4A; the call is REJECTED and the site was sent nothing (screenshots: $BR4_ART)"
echo "PASS: PATH BR4b — $BR4B; the site was sent the form once, with every value of the card"
