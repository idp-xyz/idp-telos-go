# The tiers of the platform acceptance, shared by deploy/compose/e2e.sh and tests/kind/full.sh, which `source` it (tests/ACCEPTANCE.md).
#   PATHS="A P2 P3"   run only these paths (commas work too; unset or empty: all of them); the ids are those of tests/paths.yaml, and an unknown one
#                     stops the script with 2. `want X` says whether X is selected; a path that is not prints  SKIPPED: PATH X (not selected)
#                     (not NOT_RUN: that one says a path could not run in this environment). Setup always runs. The ordered list for a change:
#                     PATHS="$(python3 -I tools/acceptance.py select --changed idp-cmi)"
#   EMBED=double|real the embedding service: double (default) is deploy/images/embedding-double, deterministic and instant; real is idp-embedding
#                     (text-embeddings-inference with Qwen3-Embedding-0.6B). The steps that need semantic similarity print
#                     NOT_RUN: PATH X needs real embeddings (EMBED=double)  with the double.
#   TIMINGS=FILE      each path's start and end as JSON (default $L/timings.json); acceptance_report prints seconds against budgets and WARNs, never fails
# Needs from the caller: L (the scratch directory, set before sourcing), and optionally ACC_MODE=compose|kind (default compose) and acc_path_hook ID
# (called when a selected path starts: e2e.sh refreshes the members' tokens there, which expire after ten minutes).
_ACC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
_acc() { python3 -I "$_ACC_ROOT/tools/acceptance.py" "$@"; }
PATHS="${PATHS:-}"; PATHS="${PATHS//,/ }"
_acc validate --paths "$PATHS" || exit 2
EMBED="${EMBED:-double}"
case "$EMBED" in double|real) ;; *) echo "BLOCKED: EMBED=$EMBED: double or real" >&2; exit 2;; esac
ACC_MODE="${ACC_MODE:-compose}"
TIMINGS="${TIMINGS:-${L:-$_ACC_ROOT/.local}/timings.json}"
export PATHS EMBED TIMINGS
_ACC_OPEN="" _ACC_T0="" _ACC_RUN0="$(date +%s.%N)"
rm -f "$TIMINGS"; mkdir -p "$(dirname "$TIMINGS")"

want() {   # want ID: is the path selected? (a word match: J does not select J0)
  local p
  p="${PATHS// /}"
  if [[ -z "$p" ]]; then return 0; fi
  [[ " $PATHS " == *" $1 "* ]]
}
path_skip() { echo "SKIPPED: PATH $1 (not selected)"; }
path_needs_real() {   # path_needs_real PASS-ID: a step that needs semantic similarity; true (and silent) when EMBED=real
  if [[ "$EMBED" == real ]]; then return 0; fi
  echo "NOT_RUN: PATH $1 needs real embeddings (EMBED=double)"
  return 1
}
path_start() {
  _ACC_OPEN="$1"; _ACC_T0="$(date +%s.%N)"
  if declare -F acc_path_hook >/dev/null; then acc_path_hook "$1"; fi
}
path_end() {
  if [[ -n "$_ACC_OPEN" ]]; then
    _acc record --timings "$TIMINGS" --id "$_ACC_OPEN" --start "$_ACC_T0" --end "$(date +%s.%N)" || true
    _ACC_OPEN=""
  fi
}
acceptance_report() {   # the table; a path that was open (the script failed inside it) is recorded as incomplete. Never changes the exit status.
  if [[ -n "$_ACC_OPEN" ]]; then
    _acc record --timings "$TIMINGS" --id "$_ACC_OPEN" --start "$_ACC_T0" --end "$(date +%s.%N)" --status incomplete || true
    _ACC_OPEN=""
  fi
  _acc record --timings "$TIMINGS" --id _run --start "$_ACC_RUN0" --end "$(date +%s.%N)" || true
  echo "== acceptance timings ($ACC_MODE, EMBED=$EMBED, PATHS=${PATHS:-all}; $TIMINGS)"
  _acc report --timings "$TIMINGS" --mode "$ACC_MODE" --embed "$EMBED" || true
}

# ---- the https test sites (deploy/compose/web_origin.py; PATH BR3 and BR4): a certificate of the test CA for these names, with its key in one file, $L/tls/site.pem ----
# Needs from the caller: L with tls/ca.crt and tls/ca.key. Prints the SHA-256 of its public key: Chromium has no test CA, and takes this one key (IDP_BROWSER_TEST_TRUST_SPKI)
site_certificate() {   # site_certificate DAYS NAME...
  local days="$1" t="$L/tls"; shift
  openssl req -newkey rsa:2048 -nodes -subj "/CN=$1" -keyout "$t/site.key" -out "$t/site.csr" 2>/dev/null
  printf 'subjectAltName=%s\n' "$(printf 'DNS:%s,' "$@" | sed 's/,$//')" > "$t/site.ext"
  openssl x509 -req -in "$t/site.csr" -CA "$t/ca.crt" -CAkey "$t/ca.key" -CAcreateserial -days "$days" -extfile "$t/site.ext" -out "$t/site.crt" 2>/dev/null
  cat "$t/site.crt" "$t/site.key" > "$t/site.pem"; chmod 644 "$t/site.pem"   # read by the container's user; a throw-away key
  openssl x509 -in "$t/site.crt" -noout -pubkey | openssl pkey -pubin -outform DER | openssl dgst -sha256 -binary | openssl base64 -A
}

# ---- H6: the CMI's erasure is a four-eyes operation (idp-cmi D82; docs/adr/h6-erasure-design.md section 3) ----
# An eraser (eli, role cmi-eraser) requests with an Idempotency-Key, another eraser (eva) approves, and the erasure takes effect at the approval; the administrator can only read its status.
# Needs from the caller: CMI, `user_token NAME`, `field`. cmi_erasure_request BODY prints the erasure's id (201, awaiting_approval); cmi_erasure_approve ID (200, pending); cmi_erasure_wait ID [SECONDS]
# prints the final status (verified or failed, or the last one after the time); cmi_erasure_get ID prints the erasure.
cmi_erasure_request() {
  local out code
  out="$(mktemp)"; code="$(curl -s --noproxy '*' -o "$out" -w '%{http_code}' -X POST "$CMI/api/v1/erasures" -H "Authorization: Bearer $(user_token eli)" -H 'Content-Type: application/json' -H "Idempotency-Key: er-$(openssl rand -hex 8)" --data "$1")"
  if [[ "$code" != 201 ]]; then echo "FAIL: POST $CMI/api/v1/erasures as the eraser -> $code (want 201): $(cat "$out")" >&2; rm -f "$out"; exit 1; fi
  python3 -c "
import json,sys
d=json.load(open(sys.argv[1]))
if d.get('status')!='awaiting_approval': sys.exit('FAIL: a new erasure is %r, want awaiting_approval (nothing may take effect before the second eraser approves): %s' % (d.get('status'), json.dumps(d)[:300]))
print(d['erasureId'])" "$out" || { rm -f "$out"; exit 1; }
  rm -f "$out"
}
cmi_erasure_approve() {
  local out code
  out="$(mktemp)"; code="$(curl -s --noproxy '*' -o "$out" -w '%{http_code}' -X POST "$CMI/api/v1/erasures/$1/approve" -H "Authorization: Bearer $(user_token eva)")"
  if [[ "$code" != 200 ]]; then echo "FAIL: POST $CMI/api/v1/erasures/$1/approve as the second eraser -> $code (want 200): $(cat "$out")" >&2; rm -f "$out"; exit 1; fi
  rm -f "$out"
}
cmi_erasure_get() { curl -s --noproxy '*' "$CMI/api/v1/erasures/$1" -H "Authorization: Bearer $(user_token eli)"; }
cmi_erasure_wait() {
  local st="" t0; t0=$(date +%s)
  while :; do
    st="$(cmi_erasure_get "$1" | python3 -c "import json,sys; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || true)"
    [[ "$st" == verified || "$st" == failed ]] && break
    (( $(date +%s) - t0 > ${2:-120} )) && break; sleep 1
  done
  echo "$st"
}
