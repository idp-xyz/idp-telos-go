"""Tests of the rules of tools/k8s_check.py that look at one component. The sandbox (idp-sandbox D44): the staged files of the two-stage delivery live in the service's memory, so the sandbox Deployment is
one instance that never overlaps itself (replicas 1, strategy Recreate). The render itself needs Go and the network (kustomize); these tests give the rule rendered documents."""
import contextlib
import copy
import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, TOOLS)
import k8s_check  # noqa: E402
sys.path.remove(TOOLS)   # tools/platform.py would shadow the standard library's platform for the tests imported after this one

GOOD = {"kind": "Deployment", "metadata": {"name": "idp-sandbox", "namespace": "idp-sandbox"}, "spec": {"replicas": 1, "strategy": {"type": "Recreate"}}}


def problems(*docs):
    return k8s_check.sandbox_single_instance_problems(list(docs), "test")


class SandboxSingleInstance(unittest.TestCase):
    def test_the_shipped_shape_passes(self):
        self.assertEqual(problems(GOOD), [])

    def test_two_replicas_fail(self):
        d = copy.deepcopy(GOOD)
        d["spec"]["replicas"] = 2
        self.assertTrue(any("replicas 2" in p for p in problems(d)))

    def test_no_replicas_field_fails(self):   # an absent field is the cluster's default, 1 today, but the rule wants it written
        d = copy.deepcopy(GOOD)
        del d["spec"]["replicas"]
        self.assertTrue(any("replicas None" in p for p in problems(d)))

    def test_rolling_update_fails(self):
        d = copy.deepcopy(GOOD)
        d["spec"]["strategy"] = {"type": "RollingUpdate"}
        self.assertTrue(any("RollingUpdate" in p for p in problems(d)))

    def test_default_strategy_fails(self):
        d = copy.deepcopy(GOOD)
        del d["spec"]["strategy"]
        self.assertTrue(any("strategy None" in p for p in problems(d)))

    def test_missing_deployment_fails(self):
        self.assertEqual(len(problems()), 1)

    def test_the_ingest_instance_is_not_this_one(self):
        other = copy.deepcopy(GOOD)
        other["metadata"] = {"name": "idp-sandbox-ingest", "namespace": "idp-sandbox-ingest"}
        other["spec"]["replicas"] = 3
        self.assertEqual(problems(GOOD, other), [])


def deployment(ns, name, component, command=("run",), **container):
    return {"kind": "Deployment", "metadata": {"name": name, "namespace": ns}, "spec": {"template": {
        "metadata": {"labels": component if isinstance(component, dict) else {"app.kubernetes.io/component": component}},
        "spec": {"containers": [{"command": list(command), **container}]}}}}


def peer(ns, *components, key="app.kubernetes.io/component"):
    pods = {"matchLabels": {key: components[0]}} if len(components) == 1 else {"matchExpressions": [{"key": key, "operator": "In", "values": list(components)}]}
    return {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": ns}}, **({"podSelector": pods} if components else {})}


def policy(ns, name, components, egress=(), ingress=(), key="app.kubernetes.io/component"):
    """egress and ingress: (peer, port) pairs"""
    return {"kind": "NetworkPolicy", "metadata": {"name": name, "namespace": ns}, "spec": {
        "podSelector": peer(ns, *components, key=key)["podSelector"] if components else {},
        "egress": [{"to": [p], "ports": [{"protocol": "TCP", "port": n}]} for p, n in egress], "ingress": [{"from": [p], "ports": [{"protocol": "TCP", "port": n}]} for p, n in ingress]}}


def service(name, component, port):
    return {"kind": "Service", "metadata": {"name": name, "namespace": "idp-cmi"}, "spec": {"selector": {"app.kubernetes.io/component": component}, "ports": [{"port": 1, "targetPort": port}]}}


NAME = "app.kubernetes.io/name"
BOTH = ("cmi", "cmi-worker")


def platform():
    """what the full overlay has of idp-cmi and its neighbours, by name so that a test can break one thing"""
    ports = {"ports": [{"name": "api", "containerPort": 8550}, {"name": "metrics", "containerPort": 9565}]}
    docs = [{"kind": "Namespace", "metadata": {"name": n}} for n in ("idp-cmi", "idp-mcp", "idp-sandbox-ingest", "idp-embedding", "keycloak", "databases", "idp-host")]
    docs += [
        deployment("idp-cmi", "idp-cmi", "cmi", ("/usr/local/bin/idp-cmi", "api"), env=[{"name": "IDP_CMI_IMPORT_UPLOAD_BYTES", "value": "268435456"}], **ports),
        deployment("idp-cmi", "idp-cmi-worker", "cmi-worker", ("/usr/local/bin/idp-cmi", "worker"), env=[{"name": "GOMEMLIMIT", "value": "1300MiB"}, {"name": "IDP_CMI_IMPORT_MEMORY_BYTES", "value": "536870912"}],
                   resources={"limits": {"memory": "1.5Gi"}}, ports=[{"name": "metrics", "containerPort": 9565}, {"name": "ingest", "containerPort": 8551}]),
        deployment("idp-mcp", "idp-mcp-gateway-system", "gateway-system"), deployment("idp-sandbox-ingest", "idp-sandbox-ingest", "sandbox-ingest"),
        deployment("idp-embedding", "idp-embedding", "embedding"), deployment("idp-embedding", "idp-embedding-query", "embedding"), deployment("idp-host", "idp-host", "host"),
        deployment("keycloak", "keycloak", {NAME: "keycloak"}), deployment("databases", "postgresql", {NAME: "postgresql"}),
        service("idp-cmi", "cmi", "api"), service("idp-cmi-ingest", "cmi-worker", "ingest"),
        policy("idp-cmi", "default-deny", ()),
        policy("idp-cmi", "cmi", ("cmi",), egress=[(peer("databases", "postgresql", key=NAME), 5432)], ingress=[(peer("idp-host"), 8550)]),
        policy("idp-cmi", "cmi-worker", ("cmi-worker",), egress=[(peer("databases", "postgresql", key=NAME), 5432)]),
        policy("idp-cmi", "cmi-embedding", BOTH, egress=[(peer("idp-embedding", "embedding"), 8700)]),
        policy("idp-cmi", "cmi-originals", BOTH, egress=[({"ipBlock": {"cidr": "203.0.113.40/32"}}, 19510)]),
        policy("idp-cmi", "keycloak-cmi", BOTH, egress=[(peer("keycloak", "keycloak", key=NAME), 7080)]),
        policy("idp-cmi", "cmi-system-gateway", ("cmi-worker",), egress=[(peer("idp-mcp", "gateway-system"), 3221)]),
        policy("idp-cmi", "cmi-ingest-files", ("cmi-worker",), ingress=[(peer("idp-sandbox-ingest", "sandbox-ingest"), 8551)]),
        policy("idp-mcp", "gateway-system", ("gateway-system",), ingress=[(peer("idp-cmi", "cmi-worker"), 3221)]),
        policy("idp-sandbox-ingest", "sandbox-ingest", ("sandbox-ingest",), egress=[(peer("idp-cmi", "cmi-worker"), 8551)]),
        policy("idp-embedding", "embedding-ingress", ("embedding",), ingress=[(peer("idp-cmi", *BOTH), 8700)]),
        policy("keycloak", "keycloak", ("keycloak",), ingress=[(peer("idp-cmi"), 7080)], key=NAME),
        policy("databases", "postgresql", ("postgresql",), ingress=[(peer("idp-cmi"), 5432)], key=NAME),
        policy("idp-host", "host", ("host",), egress=[(peer("idp-cmi"), 8550)]),
    ]
    return {(d["kind"], d["metadata"]["name"]): d for d in docs if d["metadata"]["name"] != "default-deny"} | {("NetworkPolicy", "default-deny"): next(d for d in docs if d["metadata"]["name"] == "default-deny")}


class CmiInTwoForms(unittest.TestCase):
    """idp-cmi D97, D98: the API and the worker are two Deployments; each test breaks one thing of a platform that passes"""

    def setUp(self):
        self.p = platform()

    def container(self, name):
        return self.p["Deployment", name]["spec"]["template"]["spec"]["containers"][0]

    def says(self, *parts, count=1):
        got = k8s_check.cmi_forms_problems(list(self.p.values()))
        self.assertEqual(len(got), count, got)
        for part in parts:
            self.assertTrue(any(part in g for g in got), (part, got))

    def test_the_shipped_shape_passes(self):
        self.says(count=0)

    def test_the_api_that_still_does_everything_fails(self):
        self.container("idp-cmi")["command"][1] = "serve"
        self.says("Deployment idp-cmi runs", "want `idp-cmi api`")

    def test_no_worker_fails(self):
        del self.p["Deployment", "idp-cmi-worker"]
        self.says("0 Deployments idp-cmi-worker")

    def test_a_worker_that_runs_the_api_fails(self):
        self.container("idp-cmi-worker")["command"][1] = "api"
        self.says("Deployment idp-cmi-worker runs", "want `idp-cmi worker`")

    def test_a_small_worker_fails(self):
        self.container("idp-cmi-worker")["resources"]["limits"]["memory"] = "1Gi"
        self.says("memory limit is 1Gi", "GOMEMLIMIT is '1300MiB'", count=2)

    def test_a_worker_without_gomemlimit_fails(self):
        del self.container("idp-cmi-worker")["env"][0]
        self.says("GOMEMLIMIT is None")

    def test_the_budgets_belong_to_their_form(self):
        a, w = self.container("idp-cmi"), self.container("idp-cmi-worker")
        a["env"], w["env"][1] = [w["env"][1]], a["env"][0]
        self.says("idp-cmi-worker does not set IDP_CMI_IMPORT_MEMORY_BYTES", "idp-cmi does not set IDP_CMI_IMPORT_UPLOAD_BYTES", count=2)

    def test_the_file_endpoints_service_on_the_api_fails(self):
        self.p["Service", "idp-cmi-ingest"]["spec"]["selector"] = {"app.kubernetes.io/component": "cmi"}
        self.says("idp-cmi-ingest does not select the pods of idp-cmi-worker", "idp-cmi-ingest selects the pods of idp-cmi", count=2)

    def test_a_service_that_selects_both_fails(self):
        for name in ("idp-cmi", "idp-cmi-worker"):
            self.p["Deployment", name]["spec"]["template"]["metadata"]["labels"]["app"] = "cmi"
        self.p["Service", "idp-cmi"]["spec"]["selector"] = {"app": "cmi"}
        self.says("the Service idp-cmi selects the pods of idp-cmi-worker")

    def test_a_worker_without_the_file_endpoints_port_fails(self):
        self.container("idp-cmi-worker")["ports"].pop()
        self.says("sends to the port 'ingest', which idp-cmi-worker does not have")

    def test_the_file_endpoints_policy_on_the_api_fails(self):   # as before the forms: the sandbox would reach the API's pods and not the worker's
        self.p["NetworkPolicy", "cmi-ingest-files"]["spec"]["podSelector"] = peer("idp-cmi", "cmi")["podSelector"]
        self.says("idp-sandbox-ingest do not reach those of idp-cmi-worker on 8551: no ingress", "must not reach those of idp-cmi on 8551: the ingress policy cmi-ingest-files", count=2)

    def test_the_sandboxes_peer_left_behind_fails(self):
        self.p["NetworkPolicy", "sandbox-ingest"]["spec"]["egress"][0]["to"] = [peer("idp-cmi", "cmi")]
        self.says("do not reach those of idp-cmi-worker on 8551: no egress", "must not reach those of idp-cmi on 8551: the egress policy sandbox-ingest", count=2)

    def test_an_api_that_may_go_to_the_system_gateway_fails(self):
        self.p["NetworkPolicy", "cmi-system-gateway"]["spec"]["podSelector"] = peer("idp-cmi", *BOTH)["podSelector"]
        self.says("the pods of idp-cmi must not reach those of idp-mcp-gateway-system on 3221: the egress policy cmi-system-gateway")

    def test_a_wide_address_block_counts_as_the_system_gateway(self):
        self.p["NetworkPolicy", "cmi"]["spec"]["egress"].append({"to": [{"ipBlock": {"cidr": "10.0.0.0/8"}}]})
        self.says("must not reach those of idp-mcp-gateway-system on 3221: the egress policy cmi")

    def test_a_system_gateway_that_admits_the_api_fails(self):
        self.p["NetworkPolicy", "gateway-system"]["spec"]["ingress"][0]["from"] = [peer("idp-cmi")]
        self.says("must not reach those of idp-mcp-gateway-system on 3221: the ingress policy gateway-system")

    def test_a_worker_cut_off_from_what_both_need_fails(self):   # a selector that kept the one label: every flow of the namespace still exists
        for name in ("cmi-embedding", "cmi-originals", "keycloak-cmi"):
            self.p["NetworkPolicy", name]["spec"]["podSelector"] = peer("idp-cmi", "cmi")["podSelector"]
        self.says("idp-cmi-worker do not reach those of idp-embedding on 8700", "idp-cmi-worker do not reach those of keycloak on 7080", "idp-cmi-worker have no egress to the originals' store", count=3)

    def test_a_worker_that_others_may_call_fails(self):
        self.p["NetworkPolicy", "cmi-worker"]["spec"]["ingress"].append({"from": [peer("idp-host")]})
        self.says("on 8550: the ingress policy cmi-worker", "on 8551: the ingress policy cmi-worker", count=2)

    def test_a_neighbour_that_is_not_there_is_said(self):
        del self.p["Deployment", "idp-mcp-gateway-system"]
        self.says("no Deployment idp-mcp-gateway-system in idp-mcp", count=2)


def browser():
    """what the full overlay has of idp-browser's browsing sessions and their neighbours"""
    B, S = "idp-browser", "idp-browser-sessions"
    docs = [{"kind": "Namespace", "metadata": {"name": n}} for n in (B, S, "idp-mcp")]
    docs += [
        deployment(B, "idp-browser", "renderer"), deployment(B, "idp-browser-proxy", "proxy"), deployment(B, "idp-browser-sessions", "sessions"),
        deployment(S, "idp-browser-session", "session"), deployment("idp-mcp", "idp-mcp-gateway-edge-1", "gateway"),
        policy(B, "renderer-egress", ("renderer",), egress=[(peer(B, "proxy"), 3128), (peer(B, "proxy"), 3129)]),
        policy(B, "proxy-ingress", ("proxy",), ingress=[(peer(B, "renderer"), 3128), (peer(B, "renderer"), 3129), (peer(S, "session"), 3128), (peer(B, "sessions"), 3129)]),
        policy(B, "sessions-ingress", ("sessions",), ingress=[(peer("idp-mcp", "gateway"), 8595)]),
        policy(B, "sessions-egress", ("sessions",), egress=[({"ipBlock": {"cidr": "203.0.113.20/32"}}, 6443), (peer(S, "session"), 8591), (peer(B, "proxy"), 3129)]),
        policy(S, "session-ingress", ("session",), ingress=[(peer(B, "sessions"), 8591)]),
        policy(S, "session-egress", ("session",), egress=[(peer(B, "proxy"), 3128)]),
    ]
    named = {(d["kind"], d["metadata"]["name"]): d for d in docs}
    named["Deployment", "idp-browser-sessions"]["spec"].update(replicas=1, strategy={"type": "Recreate"})
    return named


class BrowsingSessions(unittest.TestCase):
    """idp-browser D34, D37: who reaches the session pods, what they reach, and one session manager"""

    def setUp(self):
        self.p = browser()

    def says(self, *parts, count=1):
        got = k8s_check.browser_sessions_problems(list(self.p.values()))
        self.assertEqual(len(got), count, got)
        for part in parts:
            self.assertTrue(any(part in g for g in got), (part, got))

    def test_the_shipped_shape_passes(self):
        self.says(count=0)

    def test_two_managers_fail(self):
        self.p["Deployment", "idp-browser-sessions"]["spec"]["replicas"] = 2
        self.says("idp-browser-sessions has replicas 2")

    def test_a_second_deployment_of_the_manager_fails(self):
        other = deployment("idp-browser", "idp-browser-sessions-b", "other")
        other["spec"]["template"]["spec"] = {"containers": [{"name": "sessions", "command": ["/idp-browser-sessions"]}]}
        self.p["Deployment", "idp-browser-sessions-b"] = other
        self.says("Deployment idp-browser-sessions-b in idp-browser runs a second session manager")

    def test_managers_that_overlap_fail(self):
        self.p["Deployment", "idp-browser-sessions"]["spec"]["strategy"] = {"type": "RollingUpdate"}
        self.says("strategy 'RollingUpdate'")

    def test_an_added_policy_that_opens_the_session_pods_fails(self):
        self.p["NetworkPolicy", "added"] = policy("idp-browser-sessions", "added", (), ingress=[(peer("idp-browser"), 8591)])
        self.says("the pods of idp-browser must not reach those of idp-browser-session on 8591: the ingress policy added")

    def test_an_added_way_out_of_the_session_pods_fails(self):
        self.p["NetworkPolicy", "added"] = policy("idp-browser-sessions", "added", ("session",), egress=[(peer("idp-browser"), 3129), (peer("idp-browser"), 8595)])
        self.says("idp-browser-session must not reach those of idp-browser-proxy on 3129: the egress policy added", "those of idp-browser-sessions on 8595: the egress policy added", count=2)

    def test_a_manager_cut_off_from_its_pods_fails(self):
        del self.p["NetworkPolicy", "sessions-egress"]["spec"]["egress"][1]
        self.says("idp-browser-sessions do not reach those of idp-browser-session on 8591: no egress")

    def test_session_pods_that_are_not_there_are_said(self):
        del self.p["Deployment", "idp-browser-session"]
        self.says("no Deployment idp-browser-session in idp-browser-sessions", count=7)


AFTER_INTERNAL = ["open", "navigate", "snapshot", "link", "extract", "form", "submit", "close"]


class BrowserWiring(unittest.TestCase):
    """docs/adr/browser-layer2-design.md 8.4, 8c.5: what the HOST and the gateway say where the target `browser` is registered"""

    # the names each list must have, written out here and not taken from the check: a row that goes missing there is red here
    WANTED = {
        "externalTools": ["browser__*"],
        "confirmTools": ["browser__browser_open", "browser__browser_navigate", "browser__browser_submit"],
        "sequentialTools": ["browser__*"],
        "publicResultTools": ["web__*", "browser__*"],
        "guardedTools": ["browser__*"],
        "afterInternalTools": ["browser__browser_" + t for t in AFTER_INTERNAL],
    }

    def setUp(self):
        self.gateway = {
            "name": "edge",
            "externalTools": ["web__*", "browser__*"],
            "confirmTools": ["web__web_open_url", "browser__browser_open", "browser__browser_navigate", "browser__browser_submit"],
            "sequentialTools": ["browser__*"],
            "publicResultTools": ["web__*", "browser__*"],
            "guardedTools": ["browser__*"],
            "afterInternalTools": ["browser__browser_" + t for t in AFTER_INTERNAL],
        }
        self.clients = {"clients": {"idp-host": {"kind": "platform", "host": True}}, "hostOnlyTools": ["web__*", "browser__*"]}

    def says(self, *want, others=(), names=()):
        self.assertEqual(k8s_check.browser_wiring_problems({"gateways": [self.gateway, *others]}, self.clients, names), list(want))

    def test_the_lists_of_the_design_pass(self):
        self.says()

    def test_each_name_that_is_missing_is_said(self):
        for key, wanted in self.WANTED.items():
            for name in wanted:
                with self.subTest(key=key, name=name):
                    self.setUp()
                    self.gateway[key].remove(name)
                    self.says(f"the HOST's gateway edge: {key} does not have {name}")

    def test_a_list_that_is_not_there_is_said(self):
        for key, wanted in self.WANTED.items():
            with self.subTest(key=key):
                self.setUp()
                del self.gateway[key]
                self.says(*(f"the HOST's gateway edge: {key} does not have {name}" for name in wanted))

    def test_one_name_too_many_in_the_three_lists_of_the_rule_is_said(self):
        for key, extra in (("publicResultTools", "github__*"), ("guardedTools", "web__*"), ("afterInternalTools", "browser__browser_follow")):
            with self.subTest(key=key):
                self.setUp()
                self.gateway[key].append(extra)
                self.says(f"the HOST's gateway edge: {key} has {extra}, which does not belong there")

    def test_a_wildcard_after_internal_data_is_said(self):
        self.gateway["afterInternalTools"] = ["browser__*"]
        self.says(*(f"the HOST's gateway edge: afterInternalTools does not have browser__browser_{t}" for t in AFTER_INTERNAL),
                  "the HOST's gateway edge: afterInternalTools has browser__*, which does not belong there")

    def test_other_tools_in_the_other_lists_are_nobodys_business(self):
        for key in ("externalTools", "confirmTools", "sequentialTools"):
            self.gateway[key].append("github__*")
        self.says()

    def test_browser_tools_that_are_not_the_hosts_alone_are_said(self):
        want = "the gateway's clients: hostOnlyTools does not have browser__*"
        self.clients["hostOnlyTools"] = ["web__*"]
        self.says(want)
        del self.clients["hostOnlyTools"]
        self.says(want)
        self.clients = None   # an empty file
        self.says(want, "the gateway's clients: host: true is written at nobody, want one client")

    def test_every_gateway_of_the_host_has_the_lists_unless_the_ones_with_the_target_are_named(self):
        bare = {"name": "edge-b", "externalTools": ["web__*"]}
        found = k8s_check.browser_wiring_problems({"gateways": [self.gateway, bare]}, self.clients)
        self.assertEqual(len(found), 16)
        self.assertTrue(all("gateway edge-b: " in f for f in found), found)
        self.says(others=[bare], names=["edge"])
        self.assertEqual(k8s_check.browser_wiring_problems({"gateways": [self.gateway, bare]}, self.clients, ["edge-b"]), found)

    def test_a_host_without_the_gateway_is_said(self):
        self.says("the HOST has no gateway other, and the target browser is registered", names=["edge", "other"])
        self.assertEqual(k8s_check.browser_wiring_problems({"gateways": []}, self.clients), ["the HOST has no gateway, and the target browser is registered"])

    def test_an_exception_that_lets_another_client_have_a_browser_tool_is_said(self):
        for pattern in ("browser__*", "*", "browser__browser_open", "browser__browser_submit", "[^w]*"):
            with self.subTest(pattern=pattern):
                self.clients["hostOnlyExcept"] = [{"pattern": "web__web_search", "reason": "a pilot"}, {"pattern": pattern, "reason": "a pilot"}]
                self.says(f"the gateway's clients: hostOnlyExcept has {pattern}, which gives browser tools to clients that ask no member")

    def test_a_second_client_that_is_the_host_is_said(self):
        self.clients["clients"]["reports"] = {"kind": "platform", "host": True}
        self.says("the gateway's clients: host: true is written at idp-host, reports, want one client")
        self.clients["clients"] = {"reports": {"kind": "platform"}}
        self.says("the gateway's clients: host: true is written at nobody, want one client")

    def docs(self, hosts):
        def config(namespace, name, **data):
            return {"kind": "ConfigMap", "metadata": {"namespace": namespace, "name": name}, "data": data}
        return [config("idp-mcp", "idp-mcp-registry", IDP_ALLOWED_UPSTREAM_HOSTS=hosts), config("idp-host", "idp-host-providers", **{"host.yaml": yaml.safe_dump({"gateways": [self.gateway]})}),
                config("idp-mcp", "idp-mcp-gateway-edge-1-clients", **{"clients.yaml": yaml.safe_dump(self.clients)})]

    def test_a_platform_without_the_target_passes_untouched(self):
        self.gateway, self.clients = {"name": "edge", "externalTools": ["web__*"]}, {"hostOnlyTools": ["web__*"]}
        self.assertEqual(k8s_check.full_wiring_problems(self.docs("idp-web.idp-web.svc.cluster.local,idp-sandbox.idp-sandbox.svc.cluster.local")), [])
        self.assertEqual(k8s_check.full_wiring_problems([]), [])

    def test_a_platform_with_the_target_and_an_unconfigured_host_fails(self):
        hosts = "idp-web.idp-web.svc.cluster.local, idp-browser-sessions.idp-browser.svc.cluster.local"
        self.assertEqual(k8s_check.full_wiring_problems(self.docs(hosts)), [])
        self.gateway = {"name": "edge", "externalTools": ["web__*"], "confirmTools": ["web__web_open_url"]}
        self.assertEqual(len(k8s_check.full_wiring_problems(self.docs(hosts))), sum(map(len, self.WANTED.values())))

    def test_the_command_on_two_files(self):
        with tempfile.TemporaryDirectory() as d:
            host, clients = Path(d, "host.yaml"), Path(d, "clients.yaml")
            for names, code, said in ((["web__*", "browser__*"], 0, "PASSED"), (["web__*"], 1, "FAIL: the gateway's clients: hostOnlyTools does not have browser__*")):
                host.write_text(yaml.safe_dump({"gateways": [self.gateway]}))
                clients.write_text(yaml.safe_dump({**self.clients, "hostOnlyTools": names}))
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(k8s_check.main(["--browser-wiring", str(host), str(clients)]), code)
                self.assertIn(said, out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(k8s_check.main(["--browser-wiring", str(host), str(clients), "--gateway", "other"]), 1)
            self.assertIn("the HOST has no gateway other", out.getvalue())


if __name__ == "__main__":
    unittest.main()
