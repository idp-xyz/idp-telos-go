#!/bin/bash
# Start text-embeddings-inference on the weights in /model. The API key is read from a FILE (the platform keeps it in a Secret), not from the command line.
# The settings are the ones idp-cmi's evaluation measured (tests/eval/embedding-server.sh): batches of up to 64 texts, 4096 tokens per batch. The instance that only embeds
# questions (idp-cmi embedding.query) takes smaller ones: IDP_EMBEDDING_MAX_BATCH_TOKENS and IDP_EMBEDDING_MAX_CLIENT_BATCH. The warm-up pass runs a full batch, so the
# batch size sets the warm-up time and the peak memory; a text longer than the batch's tokens is refused (413).
# The key does not reach the log: text-embeddings-inference up to 1.9.4 printed its arguments at startup, `api_key: Some("...")` included (1.10.0 redacts it, upstream:
# "Redact --api-key in the startup log"; the image is on 1.10.1 now). The filter stays as defence in depth: a later version, a changed flag or another log line could print
# the key again, and the check costs nothing. TEI runs as a child of this script with its stdout and stderr through `redact` (the key itself, `api_key: Some("...")`
# and bearer tokens; NOT the JSON-escaped form that `--json-output` would print: the platform never passes it, and it must not be passed with a key that contains `"` or `\`), SIGTERM and SIGINT are passed on to it, and its exit status is this script's. bash, not sh, for the process substitutions (the base image has it: Debian 12, bash 5.2).
set -eu
keyfile="${EMBEDDING_API_KEY_FILE:-/run/secrets/embedding/api-key}"
[ -s "$keyfile" ] || { echo "idp-embedding: no API key in $keyfile (EMBEDDING_API_KEY_FILE)" >&2; exit 2; }
API_KEY="$(cat "$keyfile")"; export API_KEY
[ -n "$API_KEY" ] || { echo "idp-embedding: the API key in $keyfile is empty" >&2; exit 2; }   # a file of only a newline passes -s; an empty key would leave the server without auth and the redaction without a pattern
# threads: the CPU limit the container runs under, not the host's cores (a 4-CPU quota on a 20-core host with 20 MKL threads is throttled to a crawl: the model took six
# minutes to warm up). RAYON_NUM_THREADS (the tokenizer, the batcher) and the MKL / OpenMP pools follow IDP_EMBEDDING_THREADS, 4 by default.
t="${IDP_EMBEDDING_THREADS:-4}"; RAYON_NUM_THREADS="$t"; OMP_NUM_THREADS="$t"; MKL_NUM_THREADS="$t"; export RAYON_NUM_THREADS OMP_NUM_THREADS MKL_NUM_THREADS
# The key reaches `sed` through a script file (-f <(...)), never through argv: `ps -eo args` on the host shows every process's command line, and
# printf is a builtin, so the key is on no command line here. Three forms are redacted: the key itself, the key as Rust's Debug prints it (a `"`
# becomes `\"`, a `\` becomes `\\`), and `api_key: Some("...")` whatever it holds (the whole escaped string); plus authorization values and bearer tokens.
esc() { printf '%s' "$1" | sed 's/[][\\/.*^$&|+?(){}]/\\&/g'; }
key_re="$(esc "$API_KEY")"
dbg="${API_KEY//\\/\\\\}"; dbg="${dbg//\"/\\\"}"; dbg_re="$(esc "$dbg")"
rules() {
  printf '%s\n' 's/(api_key: Some\()"([^"\\]|\\.)*"\)/\1"REDACTED")/'
  printf 's/%s/REDACTED/g\n' "$dbg_re"
  printf 's/%s/REDACTED/g\n' "$key_re"
  printf '%s\n' 's/([Aa]uthorization: *)([A-Za-z]+ +)?[^ "]+/\1REDACTED/g' 's/([Bb]earer +)[^ "]+/\1REDACTED/g'
}
redact() { sed -u -E -f <(rules); }
printf 'x\n' | redact > /dev/null || { echo "idp-embedding: the log filter does not work with this key (a newline in the key?); refusing to start with the key in the log" >&2; exit 2; }
child=
trap 'if [ -n "$child" ]; then kill -TERM "$child" 2>/dev/null || true; fi' TERM
trap 'if [ -n "$child" ]; then kill -INT "$child" 2>/dev/null || true; fi' INT
exec > >(redact); out_pid=$!
exec 2> >(redact >&2); err_pid=$!
text-embeddings-router --model-id /model --hostname 0.0.0.0 --port 8700 --prometheus-port 9700 \
  --max-client-batch-size "${IDP_EMBEDDING_MAX_CLIENT_BATCH:-64}" --max-batch-tokens "${IDP_EMBEDDING_MAX_BATCH_TOKENS:-4096}" "$@" &
child=$!
rc=0; wait "$child" || rc=$?
# a signal that the traps handled ends the first wait early with 128+signal, and TEI is only shutting down: wait again for its own status
# (bash answers 127 once the child has been reaped, and then the first answer was already its status)
rc2=0; wait "$child" || rc2=$?
[ "$rc2" -eq 127 ] || rc="$rc2"
exec >&- 2>&-
wait "$out_pid" "$err_pid" 2>/dev/null || true   # the filters end at end of input, after the last line
exit "$rc"
