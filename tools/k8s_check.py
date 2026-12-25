"""Render every component's Kubernetes manifests and check them as one platform (ADR-0001 P3).

For each integration of catalog/integrations.yaml: the caller's namespace has an egress rule to the
callee's namespace on the callee's port, and the callee's namespace has an ingress rule from the
caller's namespace on that port. For each component: its namespace enforces the restricted pod
security standard and has a default-deny policy. Integrations marked `kubernetes: not-deployed` are
reported, not checked; those marked `kubernetes: full-only` are the platform's own wiring between instances that no
component's manifests carry alone (KB3: the CMI, the system gateway, the ingest sandbox), so only --full checks them, and they
may name the namespace of an end (`from_namespace`, `to_namespace`) where it is not the component's own (the ingest sandbox is
an instance of idp-sandbox in the namespace idp-sandbox-ingest).

  python tools/k8s_check.py [--root DIR]        exit 0 passed, 1 failed, 2 a component could not be rendered
  The sandbox Deployment must be `replicas: 1` with `strategy: Recreate` in both modes (its stages are in memory; idp-sandbox D44).
  python tools/k8s_check.py --full              the same for the full kind overlay (deploy/kubernetes/full), where the
                                                policies are those of the composed platform, every namespace (also PostgreSQL,
                                                Keycloak, Temporal) is restricted and default-deny, and the flows to that
                                                infrastructure (catalog/infrastructure.yaml) are checked too. idp-cmi runs in two forms there
                                                (its ADR-0001 D97): one Deployment idp-cmi (api) and one idp-cmi-worker (worker), each with its
                                                own budgets, and which of their PODS reaches what is checked, not only their namespace;
                                                the same for the browsing sessions of idp-browser (its D34, D37), whose manager is one instance; and where
                                                the gateway has the target `browser`, the HOST and the gateway hold it as docs/adr/browser-layer2-design.md 8c.4 says
  python tools/k8s_check.py --browser-wiring HOST_YAML GATEWAY_CLIENTS_YAML [--gateway NAME ...]
                                                that last rule alone, on the two files that deploy/compose/e2e.sh writes for a platform with the target `browser`
Rendering uses kustomize through `go run sigs.k8s.io/kustomize/kustomize/v5@KUSTOMIZE` (no binary needed).
"""
import re
import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path

import yaml

KUSTOMIZE = "sigs.k8s.io/kustomize/kustomize/v5@v5.7.1"
HERE = Path(__file__).resolve().parents[1]


def render(path):
    out = subprocess.run(["go", "run", KUSTOMIZE, "build", str(path)], capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip().splitlines()[-1] if out.stderr.strip() else "kustomize failed")
    return [d for d in yaml.safe_load_all(out.stdout) if d]


def admits(rule, key, other_labels):
    """whether a rule's from/to selects the namespace with these labels (Kubernetes adds
    kubernetes.io/metadata.name itself). An absent from/to admits every peer."""
    entries = rule.get(key)
    if entries is None:
        return True
    for e in entries:
        selector = e.get("namespaceSelector")
        if selector is None:
            continue  # a podSelector or ipBlock alone stays inside its own namespace or outside the cluster
        wanted = selector.get("matchLabels", {})
        if all(other_labels.get(k) == v for k, v in wanted.items()):
            return True
    return False


def opens(rule, port):
    ports = rule.get("ports")
    return ports is None or any(p.get("port") == port for p in ports)


def allows(policies, direction, other_labels, port):
    key = "from" if direction == "ingress" else "to"
    for p in policies:
        for rule in p["spec"].get(direction, []) or []:
            if admits(rule, key, other_labels) and opens(rule, port):
                return True
    return False


_UNITS = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "MiB": 2**20, "GiB": 2**30, "K": 10**3, "M": 10**6, "G": 10**9}


def _bytes(text):
    """a Kubernetes quantity or a GOMEMLIMIT value (1.5Gi, 1300MiB, 536870912) as bytes"""
    m = re.fullmatch(r"([0-9.]+)\s*([A-Za-z]*)", str(text).strip())
    if not m:
        return 0
    return int(float(m.group(1)) * (_UNITS.get(m.group(2), 1) if m.group(2) else 1))


def sandbox_single_instance_problems(docs, where):
    """idp-sandbox ADR-0001 D44 (delivered-files design v2 section 2.6, the maintainer's decision 3): the staged files of the two-stage delivery are held in the service's memory, so the sandbox
    Deployment must be ONE instance and must never overlap itself: `replicas: 1` and `strategy: Recreate` (a rolling update would run two at once and a commit sent to the other would find no stage).
    The service does not read its own Deployment at start-up (that would need an RBAC permission it does not have), so this is the check, with the RUNBOOK's line. `where` names what was rendered."""
    found = [d for d in docs if d.get("kind") == "Deployment" and d["metadata"].get("name") == "idp-sandbox" and d["metadata"].get("namespace") == "idp-sandbox"]
    if len(found) != 1:
        return [f"{where}: {len(found)} Deployments idp-sandbox in the namespace idp-sandbox, want exactly one"]
    spec = found[0]["spec"]
    problems = []
    if spec.get("replicas") != 1:
        problems.append(f"{where}: Deployment idp-sandbox has replicas {spec.get('replicas')!r}, not 1: its stages are in memory, a second instance would not know them (idp-sandbox D44)")
    if (spec.get("strategy") or {}).get("type") != "Recreate":
        problems.append(f"{where}: Deployment idp-sandbox has strategy {(spec.get('strategy') or {}).get('type')!r}, not Recreate: a rolling update runs two instances at once (idp-sandbox D44)")
    return problems


def selects(selector, labels):
    """whether a label selector (matchLabels and matchExpressions; {} is everything) matches these labels"""
    if any(labels.get(k) != v for k, v in (selector.get("matchLabels") or {}).items()):
        return False
    for e in selector.get("matchExpressions") or []:
        value, values = labels.get(e["key"]), e.get("values") or []
        if not {"In": value in values, "NotIn": value not in values, "Exists": e["key"] in labels, "DoesNotExist": e["key"] not in labels}[e["operator"]]:
            return False
    return True


class Pods:
    """The NetworkPolicies of rendered documents, asked about pods. A pod is (namespace, labels): the ones of a Deployment's template."""

    def __init__(self, docs):
        self.docs = docs
        self.namespaces = {d["metadata"]["name"]: {**(d["metadata"].get("labels") or {}), "kubernetes.io/metadata.name": d["metadata"]["name"]} for d in docs if d["kind"] == "Namespace"}

    def of(self, namespace, deployment):
        for d in self.docs:
            if d["kind"] == "Deployment" and d["metadata"]["name"] == deployment and d["metadata"].get("namespace") == namespace:
                return namespace, d["spec"]["template"]["metadata"].get("labels") or {}
        return None

    def rules(self, direction, pod):
        """(policy name, rule) of every rule that applies to the pod in that direction; they add up"""
        for p in self.docs:
            if p["kind"] == "NetworkPolicy" and p["metadata"].get("namespace") == pod[0] and selects(p["spec"].get("podSelector") or {}, pod[1]):
                for rule in p["spec"].get(direction) or []:
                    yield p["metadata"]["name"], rule

    def allowed_by(self, direction, pod, peer, port):
        """the policies that let the pod exchange with the peer on the port. An ipBlock of more than one address counts as reaching any pod: it may hold the pods' addresses"""
        out = []
        for name, rule in self.rules(direction, pod):
            if not opens(rule, port):
                continue
            peers = rule.get("from" if direction == "ingress" else "to")
            for e in [{"podSelector": {}, "namespaceSelector": {}}] if peers is None else peers:
                if "ipBlock" in e:
                    hit = not e["ipBlock"]["cidr"].endswith(("/32", "/128"))
                else:
                    near = selects(e["namespaceSelector"] or {}, self.namespaces.get(peer[0], {})) if "namespaceSelector" in e else peer[0] == pod[0]
                    hit = near and selects(e.get("podSelector") or {}, peer[1])
                if hit:
                    out.append(name)
                    break
        return out


CMI, CMI_WORKER = ("idp-cmi", "idp-cmi"), ("idp-cmi", "idp-cmi-worker")
SYSTEM_GATEWAY, INGEST_SANDBOX = ("idp-mcp", "idp-mcp-gateway-system"), ("idp-sandbox-ingest", "idp-sandbox-ingest")
# (from, to, port, open): what each form of idp-cmi reaches and who reaches it, by pod. A flow that must be open is open at both ends, one that must not be is closed at both; "refused": the
# target does not admit it (the source's own policy, a component's, opens the whole namespace idp-cmi)
CMI_FLOWS = [
    (CMI_WORKER, SYSTEM_GATEWAY, 3221, True), (CMI, SYSTEM_GATEWAY, 3221, False),
    (INGEST_SANDBOX, CMI_WORKER, 8551, True), (INGEST_SANDBOX, CMI, 8551, False),
    (CMI, ("idp-embedding", "idp-embedding"), 8700, True), (CMI_WORKER, ("idp-embedding", "idp-embedding"), 8700, True), (CMI, ("idp-embedding", "idp-embedding-query"), 8700, True),
    (CMI, ("keycloak", "keycloak"), 7080, True), (CMI_WORKER, ("keycloak", "keycloak"), 7080, True),
    (CMI, ("databases", "postgresql"), 5432, True), (CMI_WORKER, ("databases", "postgresql"), 5432, True),
    (("idp-host", "idp-host"), CMI, 8550, True), (("idp-host", "idp-host"), CMI_WORKER, 8550, "refused"), (("idp-host", "idp-host"), CMI_WORKER, 8551, "refused"),
]
ORIGINALS_PORT = 19510   # the object store of the originals, outside the cluster: an ipBlock

SESSION_MANAGER, SESSION_POD = ("idp-browser", "idp-browser-sessions"), ("idp-browser-sessions", "idp-browser-session")
BROWSER_PROXY, RENDERER, GATEWAY = ("idp-browser", "idp-browser-proxy"), ("idp-browser", "idp-browser"), ("idp-mcp", "idp-mcp-gateway-edge-1")
# the browsing sessions of idp-browser, in the same form. That the gateway reaches the manager (8595) is not here: it is an integration of the catalog (mcp-browser-tools)
BROWSER_FLOWS = [
    (SESSION_MANAGER, SESSION_POD, 8591, True), (SESSION_MANAGER, BROWSER_PROXY, 3129, True), (SESSION_POD, BROWSER_PROXY, 3128, True),
    (SESSION_POD, BROWSER_PROXY, 3129, False), (SESSION_POD, SESSION_MANAGER, 8595, False), (SESSION_POD, SESSION_POD, 8591, False),
    (RENDERER, SESSION_POD, 8591, False), (GATEWAY, SESSION_POD, 8591, False),
]


def flow_problems(pods, flows):
    problems = []
    for a, b, port, want in flows:
        source, target = pods.of(*a), pods.of(*b)
        if source is None or target is None:
            problems.append(f"no Deployment {(a if source is None else b)[1]} in {(a if source is None else b)[0]}: whether {a[1]} reaches {b[1]} cannot be checked")
            continue
        for end, by in (("egress", pods.allowed_by("egress", source, target, port)), ("ingress", pods.allowed_by("ingress", target, source, port))):
            if want is True and not by:
                problems.append(f"the pods of {a[1]} do not reach those of {b[1]} on {port}: no {end} rule allows it")
            if by and (want is False or want == "refused" and end == "ingress"):
                problems.append(f"the pods of {a[1]} must not reach those of {b[1]} on {port}: the {end} policy {', '.join(by)} allows it")
    return problems


def cmi_forms_problems(docs):
    """idp-cmi in its two run forms (its ADR-0001 D97, D98; docs/adr/cmi-two-run-forms-design.md section 6): a kustomize patch or a policy that names the wrong one of the two is accepted by everything and
    leaves a loop that nobody runs, or a pod that cannot reach what it needs."""
    problems, container = [], {}
    for (ns, name), form in ((CMI, "api"), (CMI_WORKER, "worker")):
        found = [d for d in docs if d["kind"] == "Deployment" and d["metadata"]["name"] == name and d["metadata"].get("namespace") == ns]
        if len(found) != 1:
            problems.append(f"{len(found)} Deployments {name}, want exactly one, which runs `idp-cmi {form}`")
            continue
        c = container[name] = found[0]["spec"]["template"]["spec"]["containers"][0]
        if (c.get("command") or []) + (c.get("args") or []) != ["/usr/local/bin/idp-cmi", form]:
            problems.append(f"Deployment {name} runs {(c.get('command') or []) + (c.get('args') or [])}, want `idp-cmi {form}`")
    env = {name: {e["name"]: e.get("value") for e in c.get("env", [])} for name, c in container.items()}
    # KB5 (idp-cmi D81): the zip import, which the worker does, is sized for a pod of 1.5 GiB with the Go runtime held to 1300 MiB; a pod limit below that is the failure the RUNBOOK warns of (an OOM kill in
    # the middle of an import). The API receives the archives and has its own budget for that
    if "idp-cmi-worker" in container:
        text = ((container["idp-cmi-worker"].get("resources") or {}).get("limits") or {}).get("memory")
        limit, gomem = _bytes(text or "0"), env["idp-cmi-worker"].get("GOMEMLIMIT")
        if limit < 1536 * 2**20:
            problems.append(f"idp-cmi-worker's memory limit is {text}: the import needs at least 1.5Gi")
        if not 0 < _bytes(gomem or "0") < limit:
            problems.append(f"idp-cmi-worker's GOMEMLIMIT is {gomem!r}: it must be set and below the pod limit (1300MiB)")
    for name, budget in (("idp-cmi-worker", "IDP_CMI_IMPORT_MEMORY_BYTES"), ("idp-cmi", "IDP_CMI_IMPORT_UPLOAD_BYTES")):
        if name in env and not env[name].get(budget):
            problems.append(f"{name} does not set {budget} (the import budgets are written out in the manifests)")
    if len(container) != 2:
        return problems
    pods = Pods(docs)
    labels = {name: pods.of("idp-cmi", name)[1] for name in container}
    for service, owner, other in (("idp-cmi", "idp-cmi", "idp-cmi-worker"), ("idp-cmi-ingest", "idp-cmi-worker", "idp-cmi")):
        found = [d for d in docs if d["kind"] == "Service" and d["metadata"]["name"] == service and d["metadata"].get("namespace") == "idp-cmi"]
        if len(found) != 1:
            problems.append(f"{len(found)} Services {service}, want exactly one")
            continue
        selector = {"matchLabels": found[0]["spec"].get("selector") or {}}
        if not selects(selector, labels[owner]):
            problems.append(f"the Service {service} does not select the pods of {owner}")
        if not selector["matchLabels"] or selects(selector, labels[other]):
            problems.append(f"the Service {service} selects the pods of {other}: it is {owner}'s")
        ports = {p.get("name") for p in container[owner].get("ports") or []} | {p.get("containerPort") for p in container[owner].get("ports") or []}
        for p in found[0]["spec"].get("ports") or []:
            if p.get("targetPort", p.get("port")) not in ports:
                problems.append(f"the Service {service} sends to the port {p.get('targetPort')!r}, which {owner} does not have")
    problems += flow_problems(pods, CMI_FLOWS)
    for name in container:
        if not any("ipBlock" in e for _, rule in pods.rules("egress", ("idp-cmi", labels[name])) if rule.get("ports") and opens(rule, ORIGINALS_PORT) for e in rule.get("to") or []):
            problems.append(f"the pods of {name} have no egress to the originals' store ({ORIGINALS_PORT})")
    return problems


def browser_sessions_problems(docs):
    """the browsing sessions of idp-browser (its ADR-0001 D34, D37) in the composed platform. Its own tests check its own manifests; here an overlay may have added a policy, and policies only add. The
    session manager deletes every session pod it finds at its start: a second one, or one that overlaps the first, deletes the pods that are in use."""
    problems = []
    for d in docs:
        if d["kind"] != "Deployment":
            continue
        name = (d["metadata"].get("namespace"), d["metadata"]["name"])
        if name != SESSION_MANAGER and any("/idp-browser-sessions" in (c.get("command") or []) for c in d["spec"]["template"]["spec"].get("containers") or []):
            problems.append(f"Deployment {name[1]} in {name[0]} runs a second session manager (idp-browser D34)")
        if name == SESSION_MANAGER:
            replicas, strategy = d["spec"].get("replicas"), (d["spec"].get("strategy") or {}).get("type")
            if replicas != 1 or strategy != "Recreate":
                problems.append(f"Deployment {SESSION_MANAGER[1]} has replicas {replicas!r} and strategy {strategy!r}, want 1 and Recreate (idp-browser D34)")
    return problems + flow_problems(Pods(docs), BROWSER_FLOWS)


# What the HOST's entry for the gateway says where the target `browser` is registered (docs/adr/browser-layer2-design.md 6.2, 8.4, 8c.4): (the list, its entries, whether it may have others).
# The three lists of the data-flow rule are these and nothing else: one more name lets a tool through after internal data was read, one fewer refuses a tool the member would confirm.
BROWSER_WIRING = [
    ("externalTools", ["browser__*"], True),
    ("confirmTools", ["browser__browser_open", "browser__browser_navigate", "browser__browser_submit"], True),
    ("sequentialTools", ["browser__*"], True),
    ("publicResultTools", ["web__*", "browser__*"], False),
    ("guardedTools", ["browser__*"], False),
    ("afterInternalTools", ["browser__browser_open", "browser__browser_navigate", "browser__browser_snapshot", "browser__browser_link", "browser__browser_extract", "browser__browser_form", "browser__browser_submit", "browser__browser_close"], False),
]

BROWSER_TOOLS = ["browser__browser_" + t for t in ("open", "navigate", "follow", "scroll", "back", "snapshot", "link", "extract", "form", "submit", "close")]


def list_problems(where, got, want, others):
    got = got or []
    problems = [f"{where} does not have {w}" for w in want if w not in got]
    return problems + [f"{where} has {g}, which does not belong there" for g in got if g not in want and not others]


def browser_wiring_problems(host, clients, names=()):
    """what is wrong in the HOST's configuration and the gateway's clients file (both parsed) of a platform whose gateway has the target `browser`. The lists count for one gateway each:
    every gateway of the HOST has to hold them, or those in `names`, where only these have the target"""
    entries, clients = {g.get("name"): g for g in (host or {}).get("gateways") or []}, clients or {}
    problems = [] if entries else ["the HOST has no gateway, and the target browser is registered"]
    for name in names or entries:
        if name not in entries:
            problems.append(f"the HOST has no gateway {name}, and the target browser is registered")
            continue
        for key, want, others in BROWSER_WIRING:
            problems += list_problems(f"the HOST's gateway {name}: {key}", entries[name].get(key), want, others)
    # a client that is not the HOST asks no member: neither an exception nor a second `host: true` may give it these tools (idp-mcp ADR-0001 D48; the patterns are Go's path.Match)
    problems += list_problems("the gateway's clients: hostOnlyTools", clients.get("hostOnlyTools"), ["browser__*"], True)
    for pattern in [str(e.get("pattern")) for e in clients.get("hostOnlyExcept") or []]:
        if fnmatch.filter(BROWSER_TOOLS, pattern.replace("[^", "[!")):
            problems.append(f"the gateway's clients: hostOnlyExcept has {pattern}, which gives browser tools to clients that ask no member")
    hosts = sorted(c for c, v in (clients.get("clients") or {}).items() if (v or {}).get("host"))
    if len(hosts) != 1:
        problems.append(f"the gateway's clients: host: true is written at {', '.join(hosts) or 'nobody'}, want one client")
    return problems


def full_wiring_problems(docs):
    """browser_wiring_problems for rendered manifests. The target is registered by a person, later; that it is meant to be is said by the registry, which takes only upstreams it is told of"""
    def data(namespace, name, key):
        for d in docs:
            if d["kind"] == "ConfigMap" and (d["metadata"].get("namespace"), d["metadata"]["name"]) == (namespace, name):
                return (d.get("data") or {}).get(key) or ""
        return ""

    hosts = [h.strip() for h in data("idp-mcp", "idp-mcp-registry", "IDP_ALLOWED_UPSTREAM_HOSTS").split(",")]
    if not any((h + ".").startswith("idp-browser-sessions.idp-browser.") for h in hosts):
        return []
    return browser_wiring_problems(yaml.safe_load(data("idp-host", "idp-host-providers", "host.yaml")), yaml.safe_load(data("idp-mcp", "idp-mcp-gateway-edge-1-clients", "clients.yaml")))


def check_full(root):
    """the composed platform of deploy/kubernetes/full: every namespace restricted and default-deny, every integration of
    the catalog (between components) and every flow to the in-cluster infrastructure open at both ends"""
    docs = render(root / "deploy/kubernetes/full")
    namespaces = {d["metadata"]["name"]: {**d["metadata"].get("labels", {}), "kubernetes.io/metadata.name": d["metadata"]["name"]}
                  for d in docs if d["kind"] == "Namespace"}
    policies = {n: [d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"].get("namespace") == n] for n in namespaces}
    problems = []
    for n, labels in namespaces.items():
        if labels.get("pod-security.kubernetes.io/enforce") != "restricted":
            problems.append(f"namespace {n} does not enforce the restricted pod security standard")
        if not any(p["spec"].get("podSelector") == {} and set(p["spec"].get("policyTypes", [])) == {"Ingress", "Egress"}
                   and not p["spec"].get("ingress") and not p["spec"].get("egress") for p in policies[n]):
            problems.append(f"no default-deny NetworkPolicy in {n}")
    flows = [(i["id"], i.get("from_namespace", i["from"]), i.get("to_namespace", i["to"]), i["port"]) for i in
             yaml.safe_load((root / "catalog/integrations.yaml").read_text())["integrations"] if i.get("kubernetes") != "not-deployed"]
    flows += [(f["id"], f["from"], f["to"], f["port"]) for f in yaml.safe_load((root / "catalog/infrastructure.yaml").read_text())["flows"]]
    for fid, a, b, port in flows:
        if a not in namespaces or b not in namespaces:
            problems.append(f"{fid}: namespace {a if a not in namespaces else b} is not in the full overlay")
            continue
        if not allows(policies[a], "egress", namespaces[b], port):
            problems.append(f"{fid}: {a} has no egress to {b}:{port}")
        if not allows(policies[b], "ingress", namespaces[a], port):
            problems.append(f"{fid}: {b} admits no ingress from {a} on {port}")
    problems += sandbox_single_instance_problems(docs, "the full overlay")
    problems += cmi_forms_problems(docs)
    problems += browser_sessions_problems(docs)
    problems += full_wiring_problems(docs)
    for line in problems:
        print("FAIL:", line)
    if problems:
        return 1
    print(f"PASSED: the full overlay has {len(namespaces)} namespaces, all restricted and default-deny; {len(flows)} flows are allowed at both ends")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=HERE)
    ap.add_argument("--full", action="store_true", help="check the composed platform of deploy/kubernetes/full instead of each component")
    ap.add_argument("--allow-missing", action="append", default=[], metavar="NAME",
                    help="a component that cannot be checked out here (a private repository in CI) is reported, not failed")
    ap.add_argument("--browser-wiring", nargs=2, type=Path, metavar=("HOST_YAML", "GATEWAY_CLIENTS_YAML"), help="only the HOST's and the gateway's lists for the target browser, in these two files")
    ap.add_argument("--gateway", action="append", default=[], metavar="NAME", help="with --browser-wiring: a gateway of the HOST that has the target (default: every one)")
    args = ap.parse_args(argv)
    if args.browser_wiring:
        problems = browser_wiring_problems(*(yaml.safe_load(f.read_text()) for f in args.browser_wiring), args.gateway)
        for line in problems:
            print("FAIL:", line)
        if not problems:
            print("PASSED: the HOST and the gateway hold the browser tools as docs/adr/browser-layer2-design.md 8c.4 says")
        return 1 if problems else 0
    root = args.root
    if args.full:
        try:
            return check_full(root)
        except RuntimeError as e:
            print("FAIL: kustomize:", e)
            return 2
    components = yaml.safe_load((root / "catalog/components.yaml").read_text())["components"]
    integrations = yaml.safe_load((root / "catalog/integrations.yaml").read_text())["integrations"]
    rendered, problems, not_run, notes = {}, [], [], []
    for c in components:
        if c.get("kubernetes") == "not-deployed":
            notes.append(f"{c['name']}: no Kubernetes manifests (catalog: kubernetes: not-deployed)")
            continue
        path = root / c["name"] / "deploy/kubernetes"
        if not path.exists():
            not_run.append(f"{c['name']}: no deploy/kubernetes in the checkout")
            continue
        try:
            rendered[c["name"]] = render(path)
        except RuntimeError as e:
            problems.append(f"{c['name']}: kustomize: {e}")
        if c["name"] == "idp-sandbox" and c["name"] in rendered:
            problems += sandbox_single_instance_problems(rendered[c["name"]], "idp-sandbox's own manifests")
    namespace_of, labels_of, policies_of = {}, {}, {}
    for name, docs in rendered.items():
        namespaces = [d for d in docs if d["kind"] == "Namespace"]
        # a component may own more than one namespace (idp-sandbox: the service, and where it runs untrusted code);
        # the one named like the component is the one integrations talk to
        primary = [n for n in namespaces if n["metadata"]["name"] == name] if len(namespaces) > 1 else namespaces
        if len(primary) != 1:
            problems.append(f"{name}: {len(namespaces)} namespaces, none named {name}" if namespaces else f"{name}: no namespace")
            continue
        ns = primary[0]
        namespace_of[name] = ns["metadata"]["name"]
        labels_of[name] = {**ns["metadata"].get("labels", {}), "kubernetes.io/metadata.name": ns["metadata"]["name"]}
        policies_of[name] = [d for d in docs if d["kind"] == "NetworkPolicy" and d["metadata"].get("namespace") == ns["metadata"]["name"]]
        for n in namespaces:  # every namespace of the component: restricted pod security and a default-deny policy
            nname = n["metadata"]["name"]
            if n["metadata"].get("labels", {}).get("pod-security.kubernetes.io/enforce") != "restricted":
                problems.append(f"{name}: namespace {nname} does not enforce the restricted pod security standard")
            if not any(d["kind"] == "NetworkPolicy" and d["metadata"].get("namespace") == nname and d["spec"].get("podSelector") == {}
                       and set(d["spec"].get("policyTypes", [])) == {"Ingress", "Egress"} and not d["spec"].get("ingress") and not d["spec"].get("egress")
                       for d in docs):
                problems.append(f"{name}: no default-deny NetworkPolicy in {nname}")
    # a peer selector that points into another namespace must not carry the policy owner's own
    # app.kubernetes.io/name: that is kustomize commonLabels rewriting selectors (it replaces the
    # peer's label, e.g. postgresql, by the component's), and the rule then matches nothing
    for name, policies in policies_of.items():
        own = labels_of.get(name, {}).get("app.kubernetes.io/name")
        for p in policies:
            for direction, key in (("ingress", "from"), ("egress", "to")):
                for rule in p["spec"].get(direction, []) or []:
                    for peer in rule.get(key, []) or []:
                        target = (peer.get("namespaceSelector") or {}).get("matchLabels", {}).get("kubernetes.io/metadata.name")
                        pod = (peer.get("podSelector") or {}).get("matchLabels", {})
                        if target and target != namespace_of.get(name) and own and pod.get("app.kubernetes.io/name") == own:
                            problems.append(f"{name}: NetworkPolicy {p['metadata']['name']} selects pods in {target} by its own name label "
                                            f"({pod}) - commonLabels rewrote the peer selector, the rule matches nothing")
    for i in integrations:
        if i.get("kubernetes") == "not-deployed":
            notes.append(f"{i['id']}: not deployed by the manifests ({i['from']} -> {i['to']})")
            continue
        if i.get("kubernetes") == "full-only":
            notes.append(f"{i['id']}: the platform's own wiring, checked by --full ({i['from']} -> {i['to']})")
            continue
        a, b, port = i["from"], i["to"], i["port"]
        if a not in rendered or b not in rendered:
            not_run.append(f"{i['id']}: {a if a not in rendered else b} not rendered")
            continue
        if not allows(policies_of[a], "egress", labels_of[b], port):
            problems.append(f"{i['id']}: {a} has no egress to {namespace_of[b]}:{port}")
        if not allows(policies_of[b], "ingress", labels_of[a], port):
            problems.append(f"{i['id']}: {b} admits no ingress from {namespace_of[a]} on {port}")
    for line in problems:
        print("FAIL:", line)
    for line in not_run:
        print("NOT_RUN:", line)
    for line in notes:
        print("NOTE:", line)
    if problems:
        return 1
    if any(not any(a in line for a in args.allow_missing) for line in not_run):
        return 2
    print(f"PASSED: {len(rendered)} components rendered; every deployed integration is allowed at both ends")
    return 0


if __name__ == "__main__":
    sys.exit(main())
