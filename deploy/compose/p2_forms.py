"""PATH P2f, the run forms of idp-cmi (its ADR-0001 D97): reads the logs and the metrics of its two forms.

  python3 -I p2_forms.py compose docker compose ...            the services cmi and cmi-worker (their metrics are published on the host)
  python3 -I p2_forms.py kubectl kubectl --context CONTEXT     every running pod of the Deployments idp-cmi and idp-cmi-worker

  * every start of each logged the line "run form", with form=api and form=worker, and with exactly the parts of its half: nothing of the background in the api, nothing of the API in the worker;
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
OFF_HERE = {"consolidation-timer"}   # neither deploy/compose/e2e.sh nor deploy/kubernetes/full configures a consolidation
DID = {"converted an original", "projected events", "embedded rows", "ingested documents", "purged erasures", "expired content", "conversion of originals is on"}
PORTS = {"cmi": 19564, "cmi-worker": 19565}
MODE, COMMAND = sys.argv[1], sys.argv[2:]


def run(*args):
    return subprocess.run([*COMMAND, *args], capture_output=True, text=True, check=True).stdout


def processes(component):
    """the names of the running processes of a form: the compose service, or the pods with that component label (PATH P2's probe pods carry it too, and a label of their own)"""
    if MODE == "compose":
        return [component]
    return run("-n", "idp-cmi", "get", "pod", "-l", f"app.kubernetes.io/component={component},!idp-telos/probe", "--field-selector=status.phase=Running", "-o", "jsonpath={.items[*].metadata.name}").split()


def lines(process):
    text = run("logs", "--no-log-prefix", "--no-color", process) if MODE == "compose" else run("-n", "idp-cmi", "logs", process, "--tail=-1")
    for line in text.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            yield d


def waiting(process):
    if MODE == "compose":
        text = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{PORTS[process]}/metrics", timeout=10).read().decode()
    else:
        text = run("get", "--raw", f"/api/v1/namespaces/idp-cmi/pods/{process}:9565/proxy/metrics", "--request-timeout=10s")
    m = re.search(r"^idp_cmi_erasures_waiting_for_store (\S+)$", text, re.M)
    return m and float(m.group(1))


bad, said = [], []
everyone, converted = [], 0
for component, form, own in (("cmi", "api", API | BOTH), ("cmi-worker", "worker", (BACKGROUND | BOTH) - OFF_HERE)):
    names = processes(component)
    everyone += names
    if not names:
        bad.append(f"{component}: no process of this form is running")
    for name in names:
        log = list(lines(name))
        starts = [d for d in log if d.get("msg") == "run form"]
        if not starts:
            bad.append(f"{name}: no line 'run form' in {len(log)} log lines")
            continue
        for d in starts:
            started = set(filter(None, d.get("started", "").split(",")))
            if d.get("form") != form or started != own:
                bad.append(f"{name}: form={d.get('form')} started {sorted(started)}, want form={form} and {sorted(own)}")
        did = sorted({d["msg"] for d in log if d.get("msg") in DID})
        if form == "api" and did:
            bad.append(f"{name}: the api's log shows background work: {did}")
        if form == "worker" and any(d.get("msg") == "idp-cmi listening" for d in log):
            bad.append(f"{name}: the worker listens as an API")
        converted += form == "worker" and "converted an original" in did
        said.append(f"{name} logged run form={form} started={starts[-1].get('started')}")
if not converted:
    bad.append("no worker's log shows a conversion, and this path has made it convert")
for _ in range(5):
    w = {name: waiting(name) for name in everyone}
    if None not in w.values() and len(set(w.values())) == 1:
        break
    time.sleep(2)   # an erasure that began or ended between the two readings
else:
    bad.append(f"idp_cmi_erasures_waiting_for_store differs or is missing: {w}")
if bad:
    sys.exit("\n".join("FAIL: PATH P2 (f): " + b for b in bad))
print("; ".join(said) + f"; no trace of background work in the api's log; all {len(everyone)} say {int(next(iter(w.values())))} erasures wait for the store")
