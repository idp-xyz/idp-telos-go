"""Tests of tools/ha_check.py (every weakening of the HA PostgreSQL manifests is caught), tools/ha_plugin_manifest.py, tools/mirror_manifest.py and tools/ha_render.py; the pgvector of the HA image; the cluster the scripts under tests/kind/ talk to."""
import base64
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


# as upstream manifests name them
OPERATOR = "ghcr.io/cloudnative-pg/cloudnative-pg:1.30.1"   # mirror:upstream
SIDECAR = "ghcr.io/cloudnative-pg/plugin-barman-cloud-sidecar:v0.16.0"   # mirror:upstream
CONTROLLER = "quay.io/jetstack/cert-manager-controller"   # mirror:upstream
SOLVER = "quay.io/jetstack/cert-manager-" + "acmesolver:v1.21.3"   # not in the list: this platform has no ACME issuer
MIRROR = "ghcr.io/idp-xyz/mirror:"   # mirror:variable
M_OPERATOR = MIRROR + "ghcr.io__cloudnative-pg__cloudnative-pg__1.30.1"
M_SIDECAR = MIRROR + "ghcr.io__cloudnative-pg__plugin-barman-cloud-sidecar__v0.16.0"
M_CONTROLLER = MIRROR + "quay.io__jetstack__cert-manager-controller__v1.21.3"


def workload(kind="Deployment", init=None, **container):
    spec = {"containers": [{"name": "c", "image": OPERATOR, **container}]}
    if init:
        spec["initContainers"] = [{"name": "i", "image": init}]
    return {"apiVersion": "apps/v1", "kind": kind, "metadata": {"name": "w"}, "spec": {"template": {"spec": spec}}}


class MirrorManifest(unittest.TestCase):
    """tools/mirror_manifest.py: a downloaded manifest names its images as the mirror does, or it is refused"""
    KIND = TOOLS.parent / "tests" / "kind"
    # the owner's cached downloads, only read; elsewhere these tests are skipped
    CACHES = [TOOLS.parent / ".local" / "ha-postgres", *(p / ".local" / "ha-postgres" for p in TOOLS.parents if p.name == "idp-telos-go")]

    def run_tool(self, docs):
        text = docs if isinstance(docs, str) else yaml.safe_dump_all(docs)
        return subprocess.run([sys.executable, "-I", str(TOOLS / "mirror_manifest.py")], input=text, capture_output=True, text=True)

    def rewritten(self, *docs):
        r = self.run_tool(docs)
        self.assertEqual(r.returncode, 0, r.stderr)
        return list(yaml.safe_load_all(r.stdout))

    def refused(self, name, *docs):
        r = self.run_tool(docs)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)   # nothing is printed that could be applied
        self.assertIn(name, r.stderr)

    def test_images_of_every_workload_and_init_container(self):
        cron = {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": {"name": "c"}, "spec": {"jobTemplate": {"spec": {"template": {"spec": {"containers": [{"name": "c", "image": SIDECAR}]}}}}}}
        dep, job, cron = self.rewritten(workload(init=SIDECAR), workload("Job"), cron)
        for d in (dep, job):
            self.assertEqual(d["spec"]["template"]["spec"]["containers"][0]["image"], M_OPERATOR)
        self.assertEqual(dep["spec"]["template"]["spec"]["initContainers"][0]["image"], M_SIDECAR)
        self.assertEqual(cron["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"], M_SIDECAR)

    def test_args_env_configmaps_and_secrets(self):
        dep, cm, secret = self.rewritten(
            workload(args=["--v=2", f"--sidecar-image={SIDECAR}", "--other-image", SIDECAR], env=[{"name": "OPERATOR_IMAGE_NAME", "value": OPERATOR}, {"name": "X", "value": f"a={SIDECAR},b"}]),
            {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "m"}, "data": {"conf": f"pull:\n  what: {SIDECAR}\n", "plain": "text"}},
            {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "s"}, "data": {"SIDECAR_IMAGE": base64.b64encode(SIDECAR.encode()).decode(), "binary": "/w=="}})
        c = dep["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(c["args"], ["--v=2", f"--sidecar-image={M_SIDECAR}", "--other-image", M_SIDECAR])
        self.assertEqual([e["value"] for e in c["env"]], [M_OPERATOR, f"a={M_SIDECAR},b"])
        self.assertEqual(cm["data"], {"conf": f"pull:\n  what: {M_SIDECAR}\n", "plain": "text"})
        self.assertEqual(base64.b64decode(secret["data"]["SIDECAR_IMAGE"]).decode(), M_SIDECAR)
        self.assertEqual(secret["data"]["binary"], "/w==")

    def test_an_image_that_is_not_in_the_list_is_refused(self):
        other = "registry.example.com/team/tool:1.0"   # mirror:upstream
        for bad in (other, "busybox:1.36", "busybox", OPERATOR.replace("1.30.1", "9.9.9"), MIRROR + "not__in__the__list__1"):
            with self.subTest(bad):
                self.refused(bad, workload(image=bad))
                self.refused(bad, workload(env=[{"name": "HELPER_IMAGE", "value": bad}]))
                self.refused(bad, workload(args=[f"--helper-image={bad}"]))
        self.refused(other, workload(args=["run", other]))   # nothing says "image" there, but it is one
        self.refused(other, {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "s"}, "data": {"x": base64.b64encode(other.encode()).decode()}})

    def test_names_that_only_look_like_images_are_left(self):
        doc = workload(args=["--image-pull-policy=Always", "--leader-election-namespace=kube-system", "--url=https://example.com/a:1"],
                       env=[{"name": "IMAGE_PULL_POLICY", "value": "Always"}], imagePullPolicy="Always")
        doc["metadata"]["annotations"] = {"cert-manager.io/inject-ca-from": "cert-manager/cert-manager-webhook"}
        out, = self.rewritten(doc)
        doc["spec"]["template"]["spec"]["containers"][0]["image"] = M_OPERATOR
        self.assertEqual(out, doc)

    def test_a_tag_and_a_digest(self):
        entry = next(e for e in yaml.safe_load((TOOLS.parent / "releases" / "mirror-images.yaml").read_text())["images"] if e["source"].startswith(CONTROLLER + "@"))
        digest = entry["source"].split("@")[1]
        for ref, want in ((f"{CONTROLLER}:v1.21.3", M_CONTROLLER), (f"{CONTROLLER}:v1.21.3@{digest}", f"{M_CONTROLLER}@{digest}"), (f"{CONTROLLER}@{digest}", f"{M_CONTROLLER}@{digest}")):
            with self.subTest(ref):
                self.assertEqual(self.rewritten(workload(image=ref))[0]["spec"]["template"]["spec"]["containers"][0]["image"], want)
        other = "sha256:" + "0" * 64   # another image under a known name: only the listed one is copied
        for ref in (f"{CONTROLLER}:v1.21.3@{other}", f"{CONTROLLER}@{other}", f"{M_CONTROLLER}@{other}"):
            with self.subTest(ref):
                self.refused(ref, workload(image=ref))

    def test_the_acme_solver_is_never_the_upstream_one(self):
        """not in the list and never run here (ha_check: cert-manager reaches the API server only): it gets the name the rule gives it, which nobody can pull, and that is said"""
        r = self.run_tool([workload(args=[f"--acme-http01-solver-image={SOLVER}"])])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(next(yaml.safe_load_all(r.stdout))["spec"]["template"]["spec"]["containers"][0]["args"], [f"--acme-http01-solver-image={MIRROR}quay.io__jetstack__cert-manager-acmesolver__v1.21.3"])
        self.assertIn("NOT MIRRORED", r.stderr)
        self.refused(SOLVER, workload(image=SOLVER))   # that argument only
        self.refused("busybox:1.36", workload(args=["--acme-http01-solver-image=busybox:1.36"]))

    def test_again_changes_nothing(self):
        first = self.run_tool([workload(init=SIDECAR, args=[f"--acme-http01-solver-image={SOLVER}"])])
        again = self.run_tool(first.stdout)
        self.assertEqual((again.returncode, again.stdout), (0, first.stdout), again.stderr)

    def test_an_empty_or_broken_manifest_is_refused(self):
        for text in ("", "---\n", "a: [\n"):
            with self.subTest(text):
                r = self.run_tool(text)
                self.assertEqual((r.returncode, r.stdout), (1, ""))

    def cached(self, name):
        path = next((c / name for c in self.CACHES if (c / name).is_file()), None)
        if path is None:
            self.skipTest(f"{name} has not been downloaded here")
        return path.read_text()

    def test_the_real_manifests_need_only_what_the_script_loads(self):
        script = (self.KIND / "ha-operators.sh").read_text()
        loads = set(re.findall(re.escape(MIRROR) + r"[\w.-]+", script[script.index("for img in"):script.index('load "$img"')]))
        named = set()
        for name in ("cnpg.yaml", "cert-manager-1.21.3.yaml", "plugin-barman-cloud-0.16.0.yaml"):
            text = self.cached(name)
            r = self.run_tool(text)
            self.assertEqual(r.returncode, 0, r.stderr)
            before, after = ([d for d in yaml.load_all(t, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) if d] for t in (text, r.stdout))
            changed = []

            def compare(a, b):
                if isinstance(a, dict):
                    self.assertEqual(list(a), list(b))
                    for k in a:
                        compare(a[k], b[k])
                elif isinstance(a, list):
                    self.assertEqual(len(a), len(b))
                    for x, y in zip(a, b):
                        compare(x, y)
                elif a != b:
                    changed.append(b if MIRROR in b else base64.b64decode(b).decode())
            compare(before, after)
            self.assertTrue(changed, name)
            named |= {m for c in changed for m in re.findall(re.escape(MIRROR) + r"[\w.-]+", c)}
        self.assertEqual({n for n in named if "acmesolver" not in n}, loads)

    def test_no_script_applies_a_download_as_it_came(self):
        downloads = 0
        for script in sorted(self.KIND.glob("*.sh")):
            code = "\n".join(line for line in script.read_text().replace("\\\n", " ").splitlines() if not line.lstrip().startswith("#"))
            for path in set(re.findall(r'(?:\bpinned\s+https://\S+|\bcurl\b[^\n]*?\s-o)\s+("\$L/[^"]+\.yaml")', code)):
                downloads += 1
                with self.subTest(f"{script.name} {path}"):
                    self.assertNotRegex(code, r"apply\b[^|\n]*-f " + re.escape(path))
                    self.assertRegex(code, r"mirror_manifest\.py <\s*" + re.escape(path) + r"|sed -E 's#docker\\.io/calico/.*" + re.escape(path))
        self.assertGreaterEqual(downloads, 5)   # three in ha-operators.sh, one in ha-postgres.sh, Calico in multinode-cluster.sh


class HaTarget(unittest.TestCase):
    """tools/ha_target.py: the HA cluster's archive and its policy follow the store the run made; a literal port once sent a cluster's backups at another cluster's bucket"""
    KIND = TOOLS.parent / "tests" / "kind"
    STORE = "http://198.51.100.7:19001"

    def tool(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-I", str(TOOLS / "ha_target.py"), *args], input=stdin, capture_output=True, text=True)

    def test_the_archive_goes_to_the_runs_store(self):
        for ns in ("databases", "ha-test"):
            r = self.tool("archive", "--store", self.STORE, "--namespace", ns, stdin=(HA / "pitr.yaml").read_text())
            self.assertEqual(r.returncode, 0, r.stderr)
            docs = list(yaml.safe_load_all(r.stdout))
            self.assertEqual([d["kind"] for d in docs], ["ObjectStore", "ScheduledBackup"])   # the Cluster's patch is ha_render.py's
            self.assertEqual({d["metadata"]["namespace"] for d in docs}, {ns})
            self.assertEqual(docs[0]["spec"]["configuration"]["endpointURL"], self.STORE)
            self.assertNotRegex(r.stdout, r"19000|203\.0\.113")

    def test_the_policy_opens_the_runs_store_only(self):
        source = (HA / "platform.yaml").read_text()
        r = self.tool("policies", "--store", self.STORE, "--api", "198.51.100.8", "--api-pod", "198.51.100.9", stdin=source)
        self.assertEqual(r.returncode, 0, r.stderr)
        docs = list(yaml.safe_load_all(r.stdout))
        rules = [x for x in policy(docs, "databases", "postgresql-ha")["egress"] if x["to"] == [{"ipBlock": {"cidr": "198.51.100.7/32"}}]]
        self.assertEqual([x["ports"] for x in rules], [[{"protocol": "TCP", "port": 19001}]])
        self.assertNotRegex(r.stdout, r"19000|203\.0\.113")
        self.assertEqual(policy(docs, "cnpg-system", "operator")["ingress"][0]["from"], [{"ipBlock": {"cidr": "198.51.100.8/32"}}, {"ipBlock": {"cidr": "198.51.100.9/32"}}])
        self.assertEqual(len(docs), len([d for d in yaml.safe_load_all(source) if d]))   # nothing else is lost

    def test_what_it_does_not_know_is_refused(self):
        pitr, platform = (HA / "pitr.yaml").read_text(), (HA / "platform.yaml").read_text()
        api = ("--api", "198.51.100.8", "--api-pod", "198.51.100.9")
        for args, text in ((("archive", "--store", "http://198.51.100.7"), pitr), (("archive", "--store", "http://store.example:19001"), pitr), (("archive", "--store", self.STORE), "a: 1\n"),
                           (("policies", "--store", self.STORE, *api), platform.replace("203.0.113.20", "203.0.113.21")), (("policies", "--store", self.STORE, "--api", "", "--api-pod", ""), platform)):
            with self.subTest(args):
                r = self.tool(*args, stdin=text)
                self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
                self.assertIn("FAIL", r.stderr)

    def test_the_scripts_have_one_source_for_it(self):
        code = KindContext.code((self.KIND / "full.sh").read_text())
        self.assertEqual(code.count("19000"), 1)   # the default of KIND_BACKUP_PORT
        self.assertIn('BACKUP_PORT="${KIND_BACKUP_PORT:-19000}"', code)
        self.assertNotIn("203.0.113.20", code)
        self.assertEqual(code.count('BACKUP_URL="http://$BACKUP_GW:$BACKUP_PORT"'), 1)
        self.assertIn('--from-literal=S3_ENDPOINT="$BACKUP_URL"', code)
        for command in ("policies", "archive"):
            self.assertRegex(code, rf'tools/ha_target\.py {command} --store "\$BACKUP_URL"')
        code = KindContext.code((self.KIND / "ha-postgres.sh").read_text())
        self.assertNotRegex(code, r"19000|203\.0\.113\.20")
        self.assertIn("tools/ha_target.py archive --store", code)


class S3Owner(unittest.TestCase):
    """tests/kind/s3-owner.sh: a script never takes, nor removes, the object store of another cluster"""
    KIND = TOOLS.parent / "tests" / "kind"
    ADDR = "172.31.0.1"

    def run_script(self, script, *args, ps="", labels=None, env=None):
        """with a docker that lists `ps` (NAME|PORTS), knows the containers `labels` (name -> cluster label) and logs every call"""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "ps").write_text(ps)
            (d / "labels").mkdir()
            for name, cluster in (labels or {}).items():
                (d / "labels" / name).write_text(cluster + "\n")
            (d / "docker").write_text(f"""#!/bin/bash
echo "$*" >> {d}/calls
case "$1 $2" in
  "ps "*) [[ -z "$DOCKER_DOWN" ]] && cat {d}/ps;;
  "container inspect") cat {d}/labels/"${{@: -1}}" 2>/dev/null;;
esac
""")
            (d / "docker").chmod(0o755)
            r = subprocess.run(["bash", str(self.KIND / script), *args], capture_output=True, text=True, env={"PATH": f"{d}:/usr/bin:/bin", "HOME": str(d), **(env or {})})
            r.calls = (d / "calls").read_text().splitlines() if (d / "calls").exists() else []
            return r

    def owner(self, cluster, name, port, **kw):
        return self.run_script("s3-owner.sh", cluster, name, self.ADDR, str(port), **kw)

    MAIN = f"idp-kind-backup-target|9001/tcp, {ADDR}:19000->9000/tcp\nkind-control-plane|127.0.0.1:41000->6443/tcp\n"

    def test_a_port_of_another_container_is_refused(self):
        for ports in (f"{self.ADDR}:19000->9000/tcp", "0.0.0.0:19000->9000/tcp, [::]:19000->9000/tcp", "0.0.0.0:18990-19010->18990-19010/tcp"):
            with self.subTest(ports):
                r = self.owner("x", "x-backup", 19000, ps=f"other-store|{ports}\n")
                self.assertEqual(r.returncode, 2)
                for word in ("BLOCKED", "other-store", "x-backup", f"{self.ADDR}:19000"):
                    self.assertIn(word, r.stderr)

    def test_a_store_of_another_cluster_is_refused(self):
        for cluster, name, label in (("x", "idp-kind-backup-target", ""), ("x", "idp-kind-knowledge-originals", ""), ("x", "idp-kind-backup-target", "kind"), ("kind", "shared", "x"), ("y", "x-backup", "x")):
            with self.subTest((cluster, name, label)):
                r = self.owner(cluster, name, 19001, labels={name: label})
                self.assertEqual(r.returncode, 2)
                self.assertIn(name, r.stderr)

    def test_a_runs_own_store_passes(self):
        for cluster, name, port, label in (("kind", "idp-kind-backup-target", 19000, ""), ("kind", "idp-kind-backup-target", 19000, "kind"), ("x", "x-backup", 19001, "x"), ("x", "x-backup", 19001, "")):
            with self.subTest((cluster, name, label)):
                r = self.owner(cluster, name, port, ps=self.MAIN + f"x-backup|{self.ADDR}:19001->9000/tcp\n", labels={name: label})
                self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(self.owner("idp-telos", "idp-kind-knowledge-originals", 19510).returncode, 0)   # nothing there (CI)
        self.assertEqual(self.owner("x", "x-backup", 19100, ps="blob|127.0.0.1:19100->9000/tcp\nudp|0.0.0.0:19100->53/udp\n").returncode, 0)   # another address, another protocol

    def test_no_answer_from_docker_is_no_pass(self):
        self.assertNotEqual(self.owner("x", "x-backup", 19001, env={"DOCKER_DOWN": "1"}).returncode, 0)

    def test_s3_target_asks_before_it_removes(self):
        keys = {"S3_ACCESS_KEY": "a", "S3_SECRET_KEY": "b", "KIND_CLUSTER": "x"}
        for name, port, kw in (("x-backup", 19000, {"ps": self.MAIN}), ("idp-kind-backup-target", 19001, {"labels": {"idp-kind-backup-target": ""}})):
            with self.subTest(name):
                r = self.run_script("s3-target.sh", name, self.ADDR, str(port), env=keys, **kw)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertFalse([c for c in r.calls if c.startswith(("rm", "volume", "run"))], r.calls)
        r = self.run_script("s3-target.sh", "x-backup", self.ADDR, "19001", env=keys, ps=self.MAIN)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue([c for c in r.calls if c.startswith("run -d --name x-backup") and "--label idp.kind.cluster=x" in c], r.calls)

    def test_the_scripts_ask_first(self):
        code = KindContext.code((self.KIND / "full.sh").read_text())
        first = min(code.index(x) for x in ("kubectl delete ns \"${NAMESPACES[@]}\" --ignore", "kubectl apply", "pin-node-ips.sh") if x in code)
        for name, port in (("BACKUP_NAME", "BACKUP_PORT"), ("KB_NAME", "KB_PORT")):
            self.assertLess(code.index(f'bash tests/kind/s3-owner.sh "$CLUSTER" "${name}" "$BACKUP_GW" "${port}" || exit 2'), first)
        for script in ("full.sh", "ha-postgres.sh", "smoke.sh"):
            for line in KindContext.code((self.KIND / script).read_text()).splitlines():
                if "s3-target.sh" in line:
                    self.assertIn('KIND_CLUSTER="$CLUSTER"', line, script)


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
