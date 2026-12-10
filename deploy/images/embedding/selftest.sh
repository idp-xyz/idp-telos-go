#!/usr/bin/env bash
# Self-test of the embedding image: a vector must not depend on what else is in its batch.
# Why: text-embeddings-inference up to 1.9.4 skipped the attention mask of a Qwen3 batch with more than one sequence and no padding (upstream issue 882, fixed by
# PR 883 in 1.10.0): the vectors of a batch of equal-length texts were wrong, silently. TEI forces max_batch_requests=4 on CPU and equal-length chunks are common, so
# production vectors could be wrong, not only a test's. This test fails on such an image and passes on a fixed one.
#   (a) one request with 4 IDENTICAL inputs, and the same text alone;
#   (b) one request with 4 DIFFERENT inputs of exactly the same token length (found with the server's own /tokenize), and each of them alone.
# Every vector of a batch must have cosine >= MIN_COSINE (0.999) to the same text embedded alone.
# The container has no network (--network none), a read-only root, and a throw-away key in a file; requests go through `docker exec ... curl` inside it, the key is read
# from a curl header file (never argv). The container is removed on exit, whatever happens.
#   bash deploy/images/embedding/selftest.sh [IMAGE]     default idp-embedding:dev
#   SELFTEST_TIMEOUT=600   seconds to wait for the server to be ready          MIN_COSINE=0.999
#   TMPDIR=...             where the key files go (a directory you own)
set -euo pipefail
IMAGE="${1:-idp-embedding:dev}"
MIN_COSINE="${MIN_COSINE:-0.999}"
WAIT="${SELFTEST_TIMEOUT:-600}"
NAME="idp-embedding-selftest-$$-$(date +%s)"
DIR="$(mktemp -d)"
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; rm -rf "$DIR"; }
trap cleanup EXIT
KEY="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
printf '%s' "$KEY" > "$DIR/api-key"
printf 'Authorization: Bearer %s\n' "$KEY" > "$DIR/header"
chmod 0755 "$DIR"; chmod 0444 "$DIR/api-key" "$DIR/header"   # read by uid 10700 in the container; the key is random and lives for this run only
docker run -d --name "$NAME" --network none --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --cpus 4 --memory 4g -e IDP_EMBEDDING_MAX_BATCH_TOKENS=1024 -e IDP_EMBEDDING_MAX_CLIENT_BATCH=8 \
  -v "$DIR:/run/secrets/embedding:ro" "$IMAGE" >/dev/null
echo "== $IMAGE: waiting up to ${WAIT}s for the server"
deadline=$((SECONDS + WAIT))
until docker exec "$NAME" curl -sf http://127.0.0.1:8700/health >/dev/null 2>&1; do
  [[ "$(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null)" == true ]] || { echo "FAIL: the container stopped"; docker logs --tail 20 "$NAME" 2>&1 | tail -20; exit 1; }
  ((SECONDS < deadline)) || { echo "FAIL: not ready after ${WAIT}s"; docker logs --tail 20 "$NAME" 2>&1 | tail -20; exit 1; }
  sleep 3
done
echo "== ready after $((WAIT - (deadline - SECONDS)))s: $(docker exec "$NAME" text-embeddings-router --version 2>&1 | head -1)"
SELFTEST_CONTAINER="$NAME" MIN_COSINE="$MIN_COSINE" python3 -I - <<'PY'
import json, math, os, random, subprocess, sys

name, min_cos = os.environ["SELFTEST_CONTAINER"], float(os.environ["MIN_COSINE"])

def post(path, body):
    r = subprocess.run(["docker", "exec", "-i", name, "curl", "-sS", "-f", "-H", "@/run/secrets/embedding/header", "-H", "Content-Type: application/json",
                        "--data-binary", "@-", "http://127.0.0.1:8700" + path], input=json.dumps(body).encode(), capture_output=True, timeout=300)
    if r.returncode != 0:
        sys.exit("FAIL: POST %s: curl exit %d: %s" % (path, r.returncode, r.stderr.decode()[:300]))
    return json.loads(r.stdout)

def embed(texts):
    out = post("/v1/embeddings", {"input": texts, "model": "m"})["data"]
    return [d["embedding"] for d in sorted(out, key=lambda d: d["index"])]

def ntokens(texts):
    return [len(t) for t in post("/tokenize", {"inputs": texts, "add_special_tokens": True})]

def cos(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))

words = ("river lantern copper meadow window harvest violin granite orchard compass blanket thunder pepper marble saddle feather "
         "kettle glacier anchor ribbon pillow tunnel bridge candle forest silver pocket garden mirror engine basket cotton").split()
rng = random.Random(7)
failures = []

def check(label, texts):
    batch = embed(texts)                       # one request: the server batches the sequences together
    worst = 1.0
    for i, t in enumerate(texts):
        alone = embed([t])[0]                  # the same text, alone
        c = cos(batch[i], alone)
        worst = min(worst, c)
        print("   %-34s item %d: cosine(batched, alone) = %.6f" % (label, i, c))
    if worst < min_cos:
        failures.append("%s: worst cosine %.6f < %s" % (label, worst, min_cos))
    return worst

print("== (a) 4 identical inputs")
same = "The quarterly report says the harvest moved to the river meadow before the thunder came."
print("   tokens:", ntokens([same])[0])
check("a: 4 identical", [same] * 4)

print("== (b) 4 different inputs of exactly equal token length")
by_len = {}
chosen = None
for _ in range(400):
    cand = [" ".join(rng.sample(words, 14)) for _ in range(8)]
    for t, n in zip(cand, ntokens(cand)):
        by_len.setdefault(n, []).append(t)
        if len(set(by_len[n])) >= 4:
            chosen = sorted(set(by_len[n]))[:4]; break
    if chosen: break
if not chosen:
    sys.exit("FAIL: no 4 texts of equal token length found (selftest bug)")
lens = ntokens(chosen)
assert len(set(lens)) == 1 and len(set(chosen)) == 4, lens
print("   tokens each:", lens[0])
check("b: 4 different, equal length", chosen)

if failures:
    print("FAIL: " + "; ".join(failures))
    sys.exit(1)
print("OK: batched vectors equal the single ones (cosine >= %s)" % min_cos)
PY
