"""Tests of tools/ha_check.py (every weakening of the HA PostgreSQL manifests is caught), tools/ha_plugin_manifest.py and tools/ha_render.py; the pgvector of the HA image; the cluster the scripts under tests/kind/ talk to."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
HA = TOOLS.parent / "deploy" / "kubernetes" / "ha-postgres"


def find(docs, kind=None, name=None, ns=None):
    for d in docs:
        if kind is None and "kind" not in d:
            return d
        if kind and d.get("kind") == kind and (name is None or d["metadata"]["name"] == name) and (ns is None or d["metadata"].get("namespace") == ns):
            return d
    raise KeyError((kind, name, ns))


def policy(docs, ns, name):
    return find(docs, "NetworkPolicy", name, ns)["spec"]


# file -> a change that weakens it; ha_check must fail on each
WEAKENINGS = {
    "the in-tree barmanObjectStore back": ("pitr.yaml", lambda ds: find(ds)["spec"].__setitem__("backup", {"barmanObjectStore": find(ds, "ObjectStore")["spec"]["configuration"]})),
    "the patch keeps spec.backup": ("pitr.yaml", lambda ds: find(ds)["spec"].pop("backup")),
    "a ScheduledBackup not through the plugin": ("pitr.yaml", lambda ds: find(ds, "ScheduledBackup")["spec"].pop("method")),
    "the archiver names another ObjectStore": ("pitr.yaml", lambda ds: find(ds)["spec"]["plugins"][0]["parameters"].__setitem__("barmanObjectName", "other")),
    "the plugin is not the WAL archiver": ("pitr.yaml", lambda ds: find(ds)["spec"]["plugins"][0].__setitem__("isWALArchiver", False)),
    "credentials inline": ("pitr.yaml", lambda ds: find(ds, "ObjectStore")["spec"]["configuration"]["s3Credentials"].__setitem__("accessKeyId", "AKIA123")),
    "the WAL archive not encrypted": ("pitr.yaml", lambda ds: find(ds, "ObjectStore")["spec"]["configuration"]["wal"].pop("encryption")),
    "the base backups not encrypted": ("pitr.yaml", lambda ds: find(ds, "ObjectStore")["spec"]["configuration"]["data"].pop("encryption")),
    "no retention": ("pitr.yaml", lambda ds: find(ds, "ObjectStore")["spec"].pop("retentionPolicy")),
    "serverName on the ObjectStore": ("pitr.yaml", lambda ds: find(ds, "ObjectStore")["spec"]["configuration"].__setitem__("serverName", "x")),
    "no archive_timeout": ("pitr.yaml", lambda ds: find(ds)["spec"]["postgresql"]["parameters"].pop("archive_timeout")),
    "the primary restarted in place": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"].__setitem__("primaryUpdateMethod", "restart")),
    "instances may share a node": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"]["affinity"].__setitem__("podAntiAffinityType", "preferred")),
    "the anti-affinity on the zone (ignored without zone labels)": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"]["affinity"].__setitem__("topologyKey", "topology.kubernetes.io/zone")),
    "no spreading over the zones": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"].pop("topologySpreadConstraints")),
    "a zone spread that is only a wish": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"]["topologySpreadConstraints"][0].__setitem__("whenUnsatisfiable", "ScheduleAnyway")),
    "the one-node patch relaxes more": ("single-node.yaml", lambda ds: ds[0]["spec"].__setitem__("instances", 1)),
    "a second budget over the instances (the pods cannot be evicted)": ("cluster.yaml", lambda ds: ds.append({"apiVersion": "policy/v1", "kind": "PodDisruptionBudget",
        "metadata": {"name": "postgresql-instances", "namespace": "databases"},
        "spec": {"minAvailable": 2, "selector": {"matchLabels": {"cnpg.io/cluster": "postgresql", "cnpg.io/podRole": "instance"}}}})),
    "CloudNativePG's budgets off": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"].__setitem__("enablePDB", False)),
    "asynchronous replication": ("cluster.yaml", lambda ds: find(ds, "Cluster")["spec"]["postgresql"]["synchronous"].__setitem__("dataDurability", "preferred")),
    "the operator policy selects every Pod": ("platform.yaml", lambda ds: policy(ds, "cnpg-system", "operator").__setitem__("podSelector", {})),
    "the operator cannot reach the plugin": ("platform.yaml", lambda ds: policy(ds, "cnpg-system", "operator")["egress"].pop()),
    "the plugin open to its namespace": ("platform.yaml", lambda ds: policy(ds, "cnpg-system", "barman-cloud")["ingress"][0].__setitem__("from", [{"podSelector": {}}])),
    "the plugin open to everyone": ("platform.yaml", lambda ds: policy(ds, "cnpg-system", "barman-cloud")["ingress"][0].pop("from")),
    "the plugin's egress to all Pods": ("platform.yaml", lambda ds: policy(ds, "cnpg-system", "barman-cloud")["egress"].append({"to": [{"namespaceSelector": {}}]})),
    "no policy for the plugin": ("platform.yaml", lambda ds: ds.remove(find(ds, "NetworkPolicy", "barman-cloud", "cnpg-system"))),
    "no default-deny in cnpg-system": ("platform.yaml", lambda ds: ds.remove(find(ds, "NetworkPolicy", "default-deny", "cnpg-system"))),
    "no default-deny in cert-manager": ("platform.yaml", lambda ds: ds.remove(find(ds, "NetworkPolicy", "default-deny", "cert-manager"))),
    "cert-manager's webhook from anywhere": ("platform.yaml", lambda ds: policy(ds, "cert-manager", "webhook")["ingress"][0]["from"][0]["ipBlock"].__setitem__("cidr", "0.0.0.0/0")),
    "cert-manager to the internet (ACME)": ("platform.yaml", lambda ds: policy(ds, "cert-manager", "cert-manager")["egress"].append({"to": [{"ipBlock": {"cidr": "0.0.0.0/0"}}], "ports": [{"port": 443}]})),
}


class HaCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "tools").mkdir()
        shutil.copy(TOOLS / "ha_check.py", self.tmp / "tools")
        shutil.copytree(HA, self.tmp / "deploy" / "kubernetes" / "ha-postgres")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def check(self):
        return subprocess.run([sys.executable, "-I", str(self.tmp / "tools" / "ha_check.py")], capture_output=True, text=True)

    def test_the_manifests_pass(self):
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_every_weakening_fails(self):
        for name, (file, change) in WEAKENINGS.items():
            with self.subTest(name):
                path = self.tmp / "deploy" / "kubernetes" / "ha-postgres" / file
                original = path.read_text()
                docs = [d for d in yaml.safe_load_all(original) if d]
                change(docs)
                path.write_text(yaml.safe_dump_all(docs))
                try:
                    r = self.check()
                    self.assertEqual(r.returncode, 1, f"not caught: {name}\n{r.stdout}")
                finally:
                    path.write_text(original)


MANIFEST = [
    {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": "plugin-barman-cloud", "namespace": "cnpg-system"}},
    {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": "plugin-barman-cloud-binding"},
     "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "plugin-barman-cloud"},
     "subjects": [{"kind": "ServiceAccount", "name": "plugin-barman-cloud", "namespace": "cnpg-system"}]},
    {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "barman-cloud", "namespace": "cnpg-system"},
     "spec": {"replicas": 1, "template": {"metadata": {"labels": {"app": "barman-cloud"}},
              "spec": {"containers": [{"name": "barman-cloud", "env": [{"name": "SIDECAR_IMAGE", "value": "x"}]}]}}}},
]


class PluginScope(unittest.TestCase):
    def scope(self, docs, *namespaces):
        return subprocess.run([sys.executable, "-I", str(TOOLS / "ha_plugin_manifest.py"), *namespaces],
                              input=yaml.safe_dump_all(docs), capture_output=True, text=True)

    def test_binds_in_the_namespaces_only(self):
        r = self.scope(MANIFEST, "databases", "other")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = [d for d in yaml.safe_load_all(r.stdout) if d]
        self.assertFalse([d for d in out if d["kind"] == "ClusterRoleBinding"])
        bindings = [d for d in out if d["kind"] == "RoleBinding"]
        self.assertEqual(sorted(b["metadata"]["namespace"] for b in bindings), ["databases", "other"])
        self.assertTrue(all(b["roleRef"]["name"] == "plugin-barman-cloud" for b in bindings))
        env = find(out, "Deployment")["spec"]["template"]["spec"]["containers"][0]["env"]
        self.assertIn({"name": "WATCH_NAMESPACE", "value": "databases,other"}, env)
        self.assertIn({"name": "SIDECAR_IMAGE", "value": "x"}, env)
        deploy = find(out, "Deployment")["spec"]
        self.assertEqual(deploy["replicas"], 2)
        spread = deploy["template"]["spec"]["topologySpreadConstraints"][0]
        self.assertEqual((spread["topologyKey"], spread["whenUnsatisfiable"], spread["maxSkew"], spread["labelSelector"]["matchLabels"]),
                         ("kubernetes.io/hostname", "DoNotSchedule", 1, {"app": "barman-cloud"}))

    def test_an_unexpected_manifest_is_refused(self):
        self.assertEqual(self.scope(MANIFEST[:1] + MANIFEST[2:], "databases").returncode, 1)
        self.assertEqual(self.scope(MANIFEST).returncode, 2)   # no namespace given


def node(name, zone=None, control_plane=False, cordoned=False):
    n = {"metadata": {"name": name, "labels": {"topology.kubernetes.io/zone": zone} if zone else {}}, "spec": {}}
    if control_plane:
        n["spec"]["taints"] = [{"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"}]
    if cordoned:
        n["spec"]["unschedulable"] = True
    return n


class Render(unittest.TestCase):
    def render(self, *args, nodes=None):
        r = subprocess.run([sys.executable, "-I", str(TOOLS / "ha_render.py"), *args, *(["--nodes", "-"] if nodes is not None else [])],
                           input=json.dumps({"items": nodes}) if nodes is not None else "", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        docs = list(yaml.safe_load_all(r.stdout))
        self.assertEqual([d["kind"] for d in docs], ["Cluster"])
        return docs[0], r.stderr

    def test_three_zoned_workers_keep_the_spreading(self):
        c, note = self.render("--namespace", "ha-test", nodes=[node("cp", control_plane=True)] + [node(f"w{i}", f"z{i}") for i in range(3)])
        self.assertEqual(c["metadata"]["namespace"], "ha-test")
        self.assertEqual(c["spec"]["affinity"]["podAntiAffinityType"], "required")
        self.assertTrue(c["spec"]["topologySpreadConstraints"])
        self.assertEqual(note, "")

    def test_one_node_or_a_cordoned_worker_relaxes_it_and_says_so(self):
        for nodes in ([node("kind-control-plane")], [node("w0", "z0"), node("w1", "z1"), node("w2", "z2", cordoned=True)]):
            c, note = self.render(nodes=nodes)
            self.assertEqual(c["spec"]["affinity"]["podAntiAffinityType"], "preferred")
            self.assertNotIn("topologySpreadConstraints", c["spec"])
            self.assertIn("single-node.yaml", note)

    def test_the_pitr_patch_merges(self):
        c, _ = self.render("--merge", str(HA / "pitr.yaml"))
        self.assertNotIn("backup", c["spec"])
        self.assertTrue(c["spec"]["plugins"][0]["isWALArchiver"])
        self.assertEqual(c["spec"]["postgresql"]["parameters"]["archive_timeout"], "60")
        self.assertEqual(c["spec"]["postgresql"]["parameters"]["password_encryption"], "scram-sha-256")   # merged, not replaced


class ImagePgvector(unittest.TestCase):
    """deploy/images/postgres-ha: the image keeps the pgvector the platform is tested with (the tag of its PostgreSQL in the mirror list), whatever the package repository has by now"""
    ROOT = TOOLS.parent
    PACKAGE = "postgresql-17-pgvector"

    def setUp(self):
        text = (self.ROOT / "deploy" / "images" / "postgres-ha" / "Dockerfile").read_text()
        self.lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        # the commands of the RUN instructions, in order
        self.commands = [c.strip() for run in re.findall(r"^RUN (.*)", "\n".join(self.lines).replace("\\\n", " "), re.M) for c in re.split(r"&&|\|\||;", run)]

    def test_the_expected_version_is_the_platforms(self):
        images = yaml.safe_load((self.ROOT / "releases" / "mirror-images.yaml").read_text())["images"]
        tags = [i["tag"] for i in images if i["source"].startswith("docker.io/pgvector/pgvector@")]
        self.assertEqual(len(tags), 1, tags)
        expected = [line.removeprefix("ARG PGVECTOR_VERSION=") for line in self.lines if line.startswith("ARG PGVECTOR_VERSION=")]
        self.assertEqual(expected, [tags[0].removesuffix("-pg17")])

    def test_pgvector_is_not_installed(self):
        self.assertEqual([c for c in self.commands if re.match(r"apt(-get)?\b.*\binstall\b", c) and "pgvector" in c], [])

    def test_pgvector_is_held_before_the_upgrade(self):
        hold = [i for i, c in enumerate(self.commands) if c == f"apt-mark hold {self.PACKAGE}"]
        upgrade = [i for i, c in enumerate(self.commands) if re.match(r"apt(-get)?\b.*\b(dist-|full-)?upgrade\b", c)]
        self.assertEqual((len(hold), len(upgrade)), (1, 1), self.commands)
        self.assertLess(hold[0], upgrade[0])
        self.assertFalse([c for c in self.commands if c.startswith("apt-mark unhold") or "--ignore-hold" in c])


class KindContext(unittest.TestCase):
    """No script under tests/kind/ talks to whatever cluster kubectl's current context names. A script either defines the wrapper, kubectl() { command kubectl --context "kind-$..." "$@"; },
    before its first call, or gives --context "kind-$..." on every call. In a script with the wrapper too, a call that a function does not reach (timeout, xargs, env, command...) names it itself.
    Exempt: `kubectl config`, which reads and writes the kubeconfig and asks no cluster (multinode-cluster.sh puts the current context back after `kind create cluster`)."""
    KIND = TOOLS.parent / "tests" / "kind"
    WRAPPER = re.compile(r'^kubectl\(\) \{ command kubectl --context "kind-\$[^"]+" "\$@"; \}', re.M)
    CALL = re.compile(r"(?<![\w./-])kubectl(?=\s+(\S+)(?:\s+(\S+))?)")
    PAST_THE_FUNCTION = re.compile(r"\b(command|exec|env|xargs|timeout|nohup|setsid)\b[^|;&()]*$")
    # names the main cluster's node on purpose: it borrows that node's Calico images (and is there to run beside it)
    MAIN_NODE = {"multinode-cluster.sh"}

    @staticmethod
    def code(text):
        return "\n".join("" if line.lstrip().startswith("#") else line for line in text.splitlines())

    def without_context(self, text):
        code = self.code(text)
        wrapper = self.WRAPPER.search(code)
        bad = []
        for m in self.CALL.finditer(code):
            if m[1] == "config" or (m[1] == "--context" and (m[2] or "").startswith('"kind-$')):
                continue
            line = code[code.rfind("\n", 0, m.start()) + 1:m.start()]
            if wrapper and m.start() > wrapper.end() and not self.PAST_THE_FUNCTION.search(line):
                continue
            bad.append(code.count("\n", 0, m.start()) + 1)
        return bad

    def test_every_call_names_the_cluster(self):
        callers = set()
        for script in sorted(self.KIND.glob("*.sh")):
            text = script.read_text()
            if self.CALL.search(self.code(text)):
                callers.add(script.name)
            with self.subTest(script.name):
                self.assertEqual(self.without_context(text), [], f"{script.name}: kubectl without a context on these lines")
        self.assertLessEqual({"backup-drill.sh", "failover-drill.sh", "pitr-drill.sh", "smoke.sh", "forward.sh", "full.sh", "multinode-cluster.sh"}, callers)   # the test sees the calls

    def test_no_script_names_the_main_clusters_node(self):
        for script in sorted(self.KIND.glob("*.sh")):
            if script.name not in self.MAIN_NODE:
                with self.subTest(script.name):
                    self.assertNotIn("kind-control-plane", self.code(script.read_text()))

    def test_the_rule_itself(self):
        wrapper = 'kubectl() { command kubectl --context "kind-$CLUSTER" "$@"; }\n'
        for text, bad in ((wrapper + "kubectl get ns\n", []), ("kubectl get ns\n" + wrapper, [1]), (wrapper + "timeout 5 kubectl get ns\n", [2]), (wrapper + "x | xargs kubectl delete\n", [2]),
                          ('K=(kubectl --context "kind-$CLUSTER")\n', []), ("kubectl --context kind-ha get ns\n", [1]), ("kubectl config current-context\n# kubectl get ns\n", []),
                          ('kubectl() { command kubectl "$@"; }\nkubectl get ns\n', [1, 2])):
            with self.subTest(text):
                self.assertEqual(self.without_context(text), bad)


class InotifyCheck(unittest.TestCase):
    """tests/kind/inotify-check.sh, which full.sh and multinode-cluster.sh run before they do anything: a host with the default limit is refused with what to do"""
    KIND = TOOLS.parent / "tests" / "kind"

    def check(self, limit):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "limit"
            if limit is not None:
                f.write_text(f"{limit}\n")
            return subprocess.run(["bash", str(self.KIND / "inotify-check.sh")], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "INOTIFY_LIMIT_FILE": str(f)})

    def test_too_few_are_refused(self):
        for n in (128, 511):
            r = self.check(n)
            self.assertEqual(r.returncode, 2)
            self.assertIn(f"BLOCKED: fs.inotify.max_user_instances is {n}", r.stderr)
            self.assertIn("sysctl -w fs.inotify.max_user_instances=", r.stderr)

    def test_enough_or_unknown_passes(self):
        for n in (512, 8192, None):
            r = self.check(n)
            self.assertEqual((r.returncode, r.stderr), (0, ""))

    def test_both_scripts_ask_before_they_make_anything(self):
        for script, before in (("full.sh", "kubectl delete ns"), ("multinode-cluster.sh", "kind create cluster")):
            text = (self.KIND / script).read_text()
            code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
            asks = next(i for i, line in enumerate(code) if "inotify-check.sh || exit 2" in line)
            self.assertLess(asks, next(i for i, line in enumerate(code) if before in line), script)


if __name__ == "__main__":
    unittest.main()
