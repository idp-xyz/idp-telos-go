# PATH BR2 (the card on which a member allows an address the browser would open: idp-workspace ADR-0001 D105 to D109; docs/adr/browser-layer2-design.md sections 8c.1 and 8c.6), sourced by deploy/compose/e2e.sh after PATH BR1. Compose
# only. The page is deploy/compose/browser_browse.mjs (Chromium; playwright-core of idp-workspace, as PATH U1 and W1: without it BLOCKED, exit 2); what stands around it, the agent and the app before and what the site was asked for after, is
# deploy/compose/browse_check.py. The member is bob. The path takes its app out again and deletes its conversations and its session; its agent stays. The screenshots of the cards stay in U1_ARTIFACTS.
# What the caller supplies: deploy/compose/browse_config.sh, WS and `secret_of`.
set -u
RBR2="$(openssl rand -hex 3)"
br2_bad() { echo "FAIL: PATH BR2 $*" >&2; exit 1; }
BR2_PWC="${PLAYWRIGHT_CORE:-$PWD/idp-workspace/node_modules/playwright-core}"
command -v node >/dev/null && [[ -f "$BR2_PWC/package.json" ]] || { echo "BLOCKED: PATH BR2 needs node and playwright-core (cd idp-workspace && npm ci; PLAYWRIGHT_CORE names the package)" >&2; exit 2; }
source deploy/compose/browse_config.sh
br_config "$L/br2-config.json" "$RBR2" "{\"ws\": \"$WS\", \"spec\": \"$L/br2-page.json\"}" || br2_bad "the configuration of the steps could not be written"
python3 -I deploy/compose/browse_check.py "$L/br2-config.json" br2-before || br2_bad "the agent and the app could not be set up"
BR2_ART="${U1_ARTIFACTS:-${TMPDIR:-/tmp}/idp-br2-artifacts-$RBR2}"
BR2_PAGE="$(WS_URL="$WS" BOB_USER=bob BOB_PASSWORD="$(secret_of bob)" BROWSE_SPEC="$L/br2-page.json" U1_ARTIFACTS="$BR2_ART" PLAYWRIGHT_CORE="$BR2_PWC" node deploy/compose/browser_browse.mjs)" \
  || { echo "$BR2_PAGE" >&2; br2_bad "the browser steps failed (screenshot and trace: $BR2_ART)"; }
mapfile -t BR2_RUNS < <(awk '$1 == "run" {print $2; print $3}' <<< "$BR2_PAGE")
[[ "${#BR2_RUNS[@]}" == 4 ]] || br2_bad "the browser steps named ${#BR2_RUNS[@]} runs and conversations (want two of each): $BR2_PAGE"
python3 -I deploy/compose/browse_check.py "$L/br2-config.json" br2-after "${BR2_RUNS[@]}" || br2_bad "what came of the page's two runs is not what it showed"
BR2A="$(sed -n 's/^BR2a\t//p' <<< "$BR2_PAGE")" BR2B="$(sed -n 's/^BR2b\t//p' <<< "$BR2_PAGE")"
[[ -n "$BR2A" && -n "$BR2B" ]] || br2_bad "the browser steps did not report both cards: $BR2_PAGE"
echo "PASS: PATH BR2a — $BR2A; the site was asked for it once (screenshots: $BR2_ART)"
echo "PASS: PATH BR2b — $BR2B; the call is REJECTED and the site was not asked"
