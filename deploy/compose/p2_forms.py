"""PATH P2f, the run forms of idp-cmi (its ADR-0001 D97): `python3 -I p2_forms.py COMPOSE-COMMAND...` reads the logs of the services cmi and cmi-worker and the metrics of both.

  * the last start of each logged the line "run form", with form=api and form=worker, and with exactly the parts of its half: nothing of the background in the api, nothing of the API in the worker;
  * no line of the api's log is the trace of background work, and the worker's has some (this path has made it convert);
  * both export the same number of erasures that wait for the object store (it comes from the database).

Prints one line of evidence, or says what is wrong on stderr and exits 1."""
import json
import re
import subprocess
import sys
import time
import urllib.request

API = {"api", "query-endpoint-probe"}
BACKGROUND = {"expiry-sweep", "conversion-and-file-endpoint", "archive-import", "projection-and-backfill", "consolidation-timer", "connectors-and-erasure-purge"}
BOTH = {"originals-gate"}
OFF_HERE = {"consolidation-timer"}   # deploy/compose/e2e.sh configures no consolidation
DID = {"converted an original", "projected events", "embedded rows", "ingested documents", "purged erasures", "expired content", "conversion of originals is on"}
PORTS = {"cmi": 19564, "cmi-worker": 19565}


def lines(svc):
    out = subprocess.run(sys.argv[1:] + ["logs", "--no-log-prefix", "--no-color", svc], capture_output=True, text=True, check=True).stdout
    for text in out.splitlines():
        try:
            d = json.loads(text)
        except ValueError:
            continue
        if isinstance(d, dict):
            yield d


def waiting(svc):
    text = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{PORTS[svc]}/metrics", timeout=10).read().decode()
    m = re.search(r"^idp_cmi_erasures_waiting_for_store (\S+)$", text, re.M)
    return m and float(m.group(1))


bad, said = [], []
for svc, form, own in (("cmi", "api", API | BOTH), ("cmi-worker", "worker", (BACKGROUND | BOTH) - OFF_HERE)):
    log = list(lines(svc))
    starts = [d for d in log if d.get("msg") == "run form"]
    if not starts:
        bad.append(f"{svc}: no line 'run form' in {len(log)} log lines")
        continue
    for d in starts:
        started = set(filter(None, d.get("started", "").split(",")))
        if d.get("form") != form or started != own:
            bad.append(f"{svc}: form={d.get('form')} started {sorted(started)}, want form={form} and {sorted(own)}")
    did = sorted({d["msg"] for d in log if d.get("msg") in DID})
    if form == "api" and did:
        bad.append(f"{svc}: the api's log shows background work: {did}")
    if form == "worker" and "converted an original" not in did:
        bad.append(f"{svc}: the worker's log shows no conversion, only {did}")
    if form == "worker" and any(d.get("msg") == "idp-cmi listening" for d in log):
        bad.append(f"{svc}: the worker listens as an API")
    said.append(f"{svc} logged run form={form} started={starts[-1].get('started')}")
for _ in range(5):
    w = {svc: waiting(svc) for svc in PORTS}
    if None not in w.values() and len(set(w.values())) == 1:
        break
    time.sleep(2)   # an erasure that began or ended between the two readings
else:
    bad.append(f"idp_cmi_erasures_waiting_for_store differs or is missing: {w}")
if bad:
    sys.exit("\n".join("FAIL: PATH P2 (f): " + b for b in bad))
print("; ".join(said) + f"; no trace of background work in the api's log; both say {int(w['cmi'])} erasures wait for the store")
